"""The Action Library for user-made flows (P1, D-54): page steps, assertions and playback checks, built on the
playback session in playback/browser.py and the checks in checks/. Elements and pages are names from the
project's app_map.yaml (`elements:`, `nav:`), never raw selectors (CLAUDE.md rule 11). Importing this module
registers the actions with the engine. The built-in actions (open_app, start_playback, watch_playback,
screenshot) live next to the playback loop in browser.py.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from monitor.checks import availability, controls, subtitles
from monitor.flow.engine import NotTested, StepFailed, action
from monitor.playback.browser import APP, Play

PAGE = ("page",)  # page steps need a platform page, not our local test player
WAIT_MAX_S = 60


class _P(BaseModel):
    model_config = {"extra": "forbid"}


class Navigate(_P):
    to: str = Field(description="Page name from the app map (nav)", json_schema_extra={"ref": "nav"})


class Element(_P):
    element: str = Field(description="Element name from the app map", json_schema_extra={"ref": "elements"})


class WaitFor(Element):
    timeout_s: int = Field(15, ge=1, le=WAIT_MAX_S, description="Wait up to (s)")


class Visible(WaitFor):
    min: int = Field(1, ge=1, le=500, description="At least this many visible")


class Text(_P):
    element: str | None = Field(None, description="Element name (empty: the whole page)", json_schema_extra={"ref": "elements"})
    contains: str = Field(min_length=1, max_length=200, description="Text that must appear (case does not matter)")
    timeout_s: int = Field(10, ge=1, le=WAIT_MAX_S, description="Wait up to (s)")


class Fill(Element):
    text: str = Field(min_length=1, max_length=100, description="Text to type")


class Scroll(_P):
    pixels: int = Field(1500, ge=100, le=20000, description="How far down (px)")


class Subs(_P):
    langs: list[str] = Field(min_length=1, max_length=5, description="Expected subtitle languages, e.g. en, te")


def selector(name: str) -> str:
    try:
        return APP["elements"][name]
    except KeyError:
        raise StepFailed(f"element {name!r} is not in the app map", "a mapped element", "unknown name") from None


async def _visible_count(p: Play, sel: str) -> int:
    return await p.page.locator(f"{sel} >> visible=true").count()


@action("navigate", title="Go to a page", group="App and pages", params=Navigate, kinds=PAGE, needs=("page",),
        gives=("page",), public=True)
async def navigate(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """Open one of the app's pages (Home, Movies, Search ...) on the target's own site."""
    path = APP.get("nav", {}).get(params["to"])
    if not path:
        raise StepFailed(f"page {params['to']!r} is not in the app map", "a mapped page", "unknown name")
    u = urlsplit(p.target["url"])
    p.say(f"go to {params['to']} ({path})")
    await p.page.goto(f"{u.scheme}://{u.netloc}{path}", wait_until="domcontentloaded")
    now = urlsplit(p.page.url).path
    if not now.startswith(path.rstrip("/")):
        raise StepFailed(f"went to {now}, not {path}", path, now)
    return {"expected": path, "actual": now}


@action("wait_for", title="Wait for an element", group="Checks", params=WaitFor, kinds=PAGE, needs=("page",),
        asserts=True, public=True)
async def wait_for(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """Wait until an element shows; fails if it does not within the time."""
    sel = selector(params["element"])
    try:
        await p.page.locator(f"{sel} >> visible=true").first.wait_for(state="visible", timeout=params["timeout_s"] * 1000)
    except Exception:  # noqa: BLE001  # Playwright timeout: the assertion failed
        raise StepFailed(f"{params['element']} not shown", f"visible within {params['timeout_s']} s", "not visible") from None
    return {"expected": f"visible within {params['timeout_s']} s", "actual": "visible"}


@action("assert_visible", title="Check elements are shown", group="Checks", params=Visible, kinds=PAGE,
        needs=("page",), asserts=True, public=True)
async def assert_visible(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """At least N of an element are visible (e.g. content cards on Movies)."""
    sel, want = selector(params["element"]), params["min"]
    end, n = time.monotonic() + params["timeout_s"], 0
    while True:
        n = await _visible_count(p, sel)
        if n >= want or time.monotonic() >= end:
            break
        await asyncio.sleep(0.5)
    if n < want:
        raise StepFailed(f"{n} {params['element']} shown", f"at least {want}", str(n))
    return {"expected": f"at least {want}", "actual": str(n)}


@action("assert_text", title="Check text is shown", group="Checks", params=Text, kinds=PAGE, needs=("page",),
        asserts=True, public=True)
async def assert_text(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """An element (or the page) shows the given text."""
    sel = selector(params["element"]) if params.get("element") else "body"
    want = params["contains"].lower()
    end, seen = time.monotonic() + params["timeout_s"], ""
    while True:
        try:
            seen = " ".join((await p.page.locator(sel).first.inner_text(timeout=2000)).split())
        except Exception:  # noqa: BLE001  # not there yet
            seen = ""
        if want in seen.lower() or time.monotonic() >= end:
            break
        await asyncio.sleep(0.5)
    if want not in seen.lower():
        raise StepFailed(f"text {params['contains']!r} not shown", params["contains"], seen[:120] or "(nothing)")
    return {"expected": params["contains"], "actual": seen[:120]}


@action("click", title="Click an element", group="App and pages", params=WaitFor, kinds=PAGE, needs=("page",),
        public=True, note="Clicks the first visible one. Never use it on sign-out, purchase or account buttons.")
async def click(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """Click the first visible element with this name."""
    sel = selector(params["element"])
    try:
        await p.page.locator(f"{sel} >> visible=true").first.click(timeout=params["timeout_s"] * 1000)
    except Exception:  # noqa: BLE001
        raise StepFailed(f"could not click {params['element']}", "clickable", "not found or covered") from None
    p.say(f"clicked {params['element']}")
    return {"expected": "clicked", "actual": f"clicked, now on {urlsplit(p.page.url).path}"}


@action("fill_text", title="Type into a field", group="App and pages", params=Fill, kinds=PAGE, needs=("page",),
        public=True, note="For search boxes. Never for login, OTP or payment fields.")
async def fill_text(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """Type text into a mapped field (e.g. the search box)."""
    sel = selector(params["element"])
    try:
        await p.page.locator(f"{sel} >> visible=true").first.fill(params["text"], timeout=10000)
    except Exception:  # noqa: BLE001
        raise StepFailed(f"could not type into {params['element']}", "a visible field", "not found") from None
    p.say(f"typed into {params['element']}")
    return {"expected": "typed", "actual": "typed"}


@action("scroll", title="Scroll down", group="App and pages", params=Scroll, kinds=PAGE, needs=("page",), public=True)
async def scroll(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """Scroll the page down (loads lazy rows)."""
    await p.page.mouse.wheel(0, params["pixels"])
    await asyncio.sleep(1)
    return {"expected": f"scrolled {params['pixels']} px", "actual": "scrolled"}


@action("check_login", title="Check still logged in", group="Account", kinds=PAGE, needs=("page",), gives=("page",),
        asserts=True, public=True,
        note="Only checks the saved login. Logging in stays with a person: python check.py --login <target>.")
async def check_login(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """Open the account page and read whether the saved login still works."""
    path = APP["nav"][APP["login_check_page"]]
    u = urlsplit(p.target["url"])
    await p.page.goto(f"{u.scheme}://{u.netloc}{path}", wait_until="domcontentloaded")
    end = time.monotonic() + 15
    while time.monotonic() < end:
        text = await p.page.locator("body").inner_text()
        if APP["logged_in"] in text:
            return {"expected": "logged in", "actual": "logged in"}
        if APP["logged_out"] in text:
            raise StepFailed("logged out: re-login needed (python check.py --login)", "logged in", "logged out")
        await asyncio.sleep(0.5)
    raise NotTested("the account page showed neither the logged-in nor the logged-out sign within 15 s")


@action("assert_no_app_error", title="Check no error message", group="Checks", kinds=PAGE, needs=("page",),
        asserts=True, public=True)
async def assert_no_app_error(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """The app shows no error or 'not available' message."""
    seen = await availability.read_page(p.page, APP)
    r = availability.app_error_result(seen["dialog"], APP)
    if r["status"] == "FAIL":
        raise StepFailed(r["reason"], "no error message", seen["dialog"][:120])
    return {"expected": "no error message", "actual": r["reason"]}


@action("check_controls", title="Check pause, resume and seek", group="Playback", needs=("playing",), asserts=True,
        public=True, note="Puts the video back where it was afterwards.")
async def check_controls(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """Pause, resume and (on demand) seek, through the player's own controls."""
    r = controls.controls_result(await controls.run_controls(p.page, p.target["live"], APP.get("player_container")),
                                 p.target["live"])
    p.shadow.append(r)
    if r["status"] == "FAIL":
        raise StepFailed(r["reason"], "pause, resume and seek work", f"{r['code']}: {r['reason']}")
    if r["status"] != "PASS":
        raise NotTested(r["reason"])
    return {"expected": "pause, resume and seek work", "actual": r["reason"]}


@action("check_subtitles", title="Check subtitles", group="Audio and subtitles", params=Subs, needs=("playing",),
        asserts=True, public=True, note="Present, loads, shows on screen, turns off, right language.")
async def check_subtitles(p: Play, params: dict[str, Any]) -> dict[str, str]:
    """Each expected subtitle language: present, loads, shows on screen in time, turns off, right script."""
    rs = await subtitles.run_subtitles(p.page, APP, [x.strip().lower() for x in params["langs"]])
    p.shadow.extend(rs)
    bad = [r for r in rs if r["status"] == "FAIL"]
    if bad:
        raise StepFailed("; ".join(f"{r['code']}: {r['reason']}" for r in bad)[:300], "subtitles work",
                         ", ".join(sorted({r["code"] for r in bad if r["code"]})))
    if not rs or all(r["status"] != "PASS" for r in rs):
        raise NotTested("; ".join(r["reason"] for r in rs)[:300] or "no subtitle result")
    return {"expected": f"subtitles work: {', '.join(params['langs'])}", "actual": f"{sum(r['status'] == 'PASS' for r in rs)} checks passed"}


_SAFE_TEXT = re.compile(r"sign ?out|log ?out|delete|pay|purchase|buy|subscribe|otp|password", re.I)


def unsafe_text(text: str) -> bool:
    """Text a flow must not type or click on (validator): account, payment and login actions."""
    return bool(_SAFE_TEXT.search(text))
