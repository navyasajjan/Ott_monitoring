"""Run test cases (D-134): every test in a fresh page of its lane's own browser context, so one failure never spoils
the next; a lane whose context broke gets a new one. Up to the platform's `parallel` lanes take tests from one shared
list (nothing runs twice). Each result: passed / failed / error (our side) / skipped, the reason, expected vs actual,
a screenshot when it did not pass, and its own log. Abort is checked before every test."""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit

from playwright.async_api import TimeoutError as PwTimeout

from funtest import actions as A
from funtest import platforms, session
from funtest.explore import norm, page_facts, watch

TEST_TIMEOUT_S = 60
STATE_JS = """() => ({ url: location.href, text: (document.body ? document.body.innerText : '').slice(0, 5000),
  expanded: [...document.querySelectorAll('[aria-expanded]')].map((e) => e.getAttribute('aria-expanded')).join(','),
  hidden: [...document.querySelectorAll('[hidden]')].length, dialogs: document.querySelectorAll('[role=dialog], dialog[open]').length,
  videos: [...document.querySelectorAll('video')].map((v) => [v.paused, v.muted, !!(v.src || v.srcObject)].join('/')).join(',') })"""
VIDEO_JS = "() => { const v = document.querySelector('video'); return v ? { t: v.currentTime, paused: v.paused, muted: v.muted } : null; }"


class Fail(Exception):
    """The test's own failure: (reason, expected, actual). in_step: a step itself failed (could not open, click,
    reach the screen), not the final check."""

    def __init__(self, reason: str, expected: str = "", actual: str = "", in_step: bool = False) -> None:
        super().__init__(reason)
        self.reason, self.expected, self.actual, self.in_step = reason, expected, actual, in_step


class Steps:
    """A test's steps (D-138): each say() starts one (what is done, the Playwright call); when it ends it gets its time
    and a picture of the screen after it. finish() adds the check (expected vs actual) and marks the failure point."""

    def __init__(self, folder: Path, live: Callable[[str], None] | None) -> None:
        self.items: list[dict[str, Any]] = []
        self.log: list[str] = []
        self.folder, self.live, self.page, self.t0 = folder, live, None, time.time()
        self.jobs: list[Any] = []

    def __call__(self, text: str, call: str = "") -> None:
        self.end("passed")
        self.items.append({"n": len(self.items) + 1, "text": text, "call": call, "status": "running", "ms": 0, "shot": None})
        self.log.append(f"{time.strftime('%H:%M:%S')}  {text}")
        if self.live:
            self.live(text)
        self.t0 = time.time()

    def end(self, status: str) -> None:
        if not self.items or self.items[-1]["status"] != "running":
            return
        st = self.items[-1]
        st.update(status=status, ms=int(1000 * (time.time() - self.t0)))
        if self.page is not None and not self.page.is_closed():
            f = self.folder / f"step-{st['n']}.jpg"
            st["shot"] = str(f)
            self.jobs.append(asyncio.ensure_future(self.page.screenshot(path=str(f), type="jpeg", quality=40, timeout=5_000)))

    async def finish_pictures(self) -> None:
        """Take the running step's picture now (its page is about to close)."""
        self.end("passed")
        await asyncio.gather(*self.jobs, return_exceptions=True)

    async def finish(self, state: str, expected: str, actual: str, in_step: bool) -> list[dict[str, Any]]:
        self.end("failed" if state == "error" or (state == "failed" and in_step) else "passed")
        verdict = {"passed": "passed", "failed": "failed", "error": "not reached", "skipped": "blocked"}[state]
        if state == "failed" and in_step:
            verdict = "not reached"
        self.items.append({"n": len(self.items) + 1, "text": "check", "call": "", "status": verdict, "ms": 0, "shot": None,
                           "expected": expected, "actual": actual})
        await asyncio.gather(*self.jobs, return_exceptions=True)
        for st in self.items:
            if st["shot"] and not Path(st["shot"]).is_file():
                st["shot"] = None
        return self.items


def _abs(p: dict[str, Any], path: str) -> str:
    return path if path.startswith("http") else p["base_url"] + (path if path.startswith("/") else "/" + path)


async def _open(page: Any, p: dict[str, Any], path: str, say: Any) -> Any:
    say(f"open {path}", call=f'page.goto("{_abs(p, path)}")')
    resp = await page.goto(_abs(p, path), wait_until="domcontentloaded", timeout=20_000)
    with contextlib.suppress(Exception):
        await page.wait_for_load_state("networkidle", timeout=4_000)
    await A.ready(page)
    return resp


async def _target(page: Any, name: str, roles: tuple[str, ...] = ("button", "link")) -> Any:
    for role in roles:
        loc = page.get_by_role(role, name=name, exact=True)
        if await loc.count():
            return loc.first
    loc = page.get_by_text(name, exact=True)
    if await loc.count():
        return loc.first
    raise Fail(f"\"{name}\" is not on the page", f"a control named \"{name}\"", "not found")


def _err(p: dict[str, Any], facts: dict[str, Any]) -> str | None:
    m = re.search(p["error_text"], f"{facts['title']} {facts['text'][:400]}", re.I)
    return m.group(0) if m else None


async def t_page(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    resp = await _open(page, p, s["url"], say)
    facts = await page_facts(page, p)
    exp = "opens (status below 400), has a title and content, no error text"
    if resp is not None and resp.status >= 400:
        raise Fail(f"status {resp.status}", exp, f"status {resp.status}, title \"{facts['title']}\"")
    if e := _err(p, facts):
        raise Fail(f"the page shows \"{e}\"", exp, f"error text \"{e}\" on \"{facts['title']}\"")
    if not facts["title"].strip() or len(facts["text"].strip()) < 20:
        raise Fail("the page is empty", exp, f"title \"{facts['title']}\", {len(facts['text'].strip())} characters of text")
    return f"status {resp.status if resp else '?'}, \"{facts['title']}\""


async def t_link(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _open(page, p, s["from"], say)
    start = norm(page.url)
    say(f"click link \"{s['name']}\"", call=f'page.get_by_role("link", name="{s["name"]}", exact=True).click()')
    async with page.expect_navigation(wait_until="domcontentloaded", timeout=15_000):
        await (await _target(page, s["name"], ("link",))).click(timeout=15_000)
    with contextlib.suppress(Exception):
        await page.wait_for_load_state("networkidle", timeout=4_000)
    facts = await page_facts(page, p)
    exp = f"opens {s['href']}, a working page"
    if e := _err(p, facts):
        raise Fail(f"the link leads to an error page (\"{e}\")", exp, f"{urlsplit(page.url).path}: \"{facts['title']}\"")
    where = urlsplit(page.url).path or "/"
    if norm(page.url) != norm(_abs(p, s["href"])) and where == (urlsplit(_abs(p, s["from"])).path or "/"):
        raise Fail("the link did not go anywhere", exp, f"still on {where}")
    moved = "" if norm(page.url) == norm(_abs(p, s["href"])) else f" (redirected to {where})"
    if s.get("back") and norm(page.url) != start:  # a link to the page itself (Home on Home) has nothing to go back from
        say("press Back", call="page.go_back()")
        await page.go_back(wait_until="domcontentloaded", timeout=15_000)
        await page.wait_for_timeout(800)
        if norm(page.url) != start:
            raise Fail("Back did not return to the page", f"Back returns to {urlsplit(start).path or '/'}", f"Back went to {urlsplit(page.url).path or '/'}")
        moved += ", Back returned"
    return f"{where}: \"{facts['title']}\"{moved}"


async def t_action(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    """A control from the screen map (D-138): reach its screen, use it, and expect what Discover saw it do."""
    if s.get("blocked"):
        raise Skip(f"Blocked: {s['blocked']}")
    await _open(page, p, s["url"], say)
    for i, a in enumerate(s["path"], 1):
        say(A.label(a), call=A.call(a))
        try:
            await A.act(page, a)
        except Exception as e:  # noqa: BLE001
            raise Fail(f"could not reach the screen: {A.label(a)} failed", f"{A.label(a)} works as it did in Discover",
                       f"{type(e).__name__}: {str(e).splitlines()[0][:160]}", in_step=True) from None
        await page.wait_for_timeout(A.SETTLE_MS)
    exp = s["expect"]
    want = "responds with a visible change" if exp["kind"] == "any" else A.says(exp)
    before = await A.snap(page)
    say(A.label(s["action"]), call=A.call(s["action"]))
    try:
        await A.act(page, s["action"])
        await page.wait_for_timeout(A.SETTLE_MS)
        after = await A.snap(page)
    except LookupError as e:
        raise Fail("the control is not on the screen", f"{A.label(s['action'])} on {s['screen']}", str(e), in_step=True) from None
    except (PwTimeout, asyncio.TimeoutError) as e:  # Playwright's or ours: the page stopped answering after the press
        raise Fail("the page stopped responding (froze)", want, f"{type(e).__name__}: {str(e).splitlines()[0][:160]}", in_step=True) from None
    o = A.outcome(before, after)
    facts = await page_facts(page, p)
    if e := _err(p, facts):
        raise Fail(f"it leads to an error (\"{e}\")", want, f"{urlsplit(page.url).path}: \"{facts['title']}\"")
    if o["kind"] == "none":
        raise Fail("it did nothing visible", want, "no new page, dialog, section, content or video change after 1.2 s")
    if exp["kind"] != "any" and (o["kind"] != exp["kind"] or o.get("to") != exp.get("to")):
        raise Fail(f"it {A.says(o)} instead", want, A.says(o) + (f" ({o['to_url']})" if o.get("to_url") else ""))
    return A.says(o) + (f" ({o['to_url']})" if o.get("to_url") else "")


async def t_button(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    if "action" in s:
        return await t_action(page, p, s, say)
    if platforms.blocked(p, s["name"]):
        raise Skip(f"\"{s['name']}\" is never pressed on this platform (safety)")
    await _open(page, p, s["url"], say)
    before = await page.evaluate(STATE_JS)
    say(f"press \"{s['name']}\"", call=f'page.get_by_role("button", name="{s["name"]}", exact=True).click()')
    await (await _target(page, s["name"], ("button",))).click(timeout=10_000)
    await page.wait_for_timeout(1_200)
    after = await page.evaluate(STATE_JS)
    changes = [w for w, k in (("went to another page", "url"), ("text changed", "text"), ("opened / closed a section", "expanded"),
                              ("showed / hid content", "hidden"), ("opened a dialog", "dialogs"), ("the video changed", "videos"))
               if before[k] != after[k]]
    if not changes:
        raise Fail("pressing it did nothing visible", "the page changes (navigation, text, a section, a dialog or the video)",
                   "no navigation, no text, section, dialog or video change after 1.2 s")
    return ", ".join(changes)


async def t_search(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _open(page, p, s["url"], say)
    box = page.locator(s["input"]).first
    if not await box.count():
        raise Fail("no search box", "a search box", f"nothing matches {s['input']}")
    say(f"search \"{s['q']}\"", call=f'page.locator("{s["input"]}").fill("{s["q"]}"); .press("Enter")')
    await box.fill(s["q"])
    await box.press("Enter")
    await page.wait_for_timeout(2_000)
    text = (await page.evaluate("() => document.body.innerText"))
    if s["expect_none"]:
        if re.search(r"no results?|no matches|nothing found|0 results", text, re.I):
            return "said: no results"
        raise Fail("nonsense search did not say 'no results'", "a 'no results' message", text[:150].replace("\n", " "))
    if s["expect"].lower() not in text.lower():
        raise Fail(f"\"{s['expect']}\" is not in the results", f"results include \"{s['expect']}\"", text[:200].replace("\n", " "))
    return f"results include \"{s['expect']}\""


async def t_redirect(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _open(page, p, s["from"], say)
    await page.wait_for_timeout(1_000)
    got = urlsplit(page.url).path
    if got != (urlsplit(_abs(p, s["to"])).path):
        raise Fail(f"ended on {got}", f"ends on {s['to']}", got)
    return f"ended on {got}"


async def t_form(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    if p["forms"] != "validate":
        raise Skip("forms are never submitted on this platform (safety)")
    await _open(page, p, s["url"], say)
    form = page.locator("form").nth(s["index"])
    before = page.url
    say("submit the form empty", call=f'page.locator("form").nth({s["index"]}).locator("[type=submit]").click()')
    await form.locator("button[type=submit], input[type=submit], button:not([type])").first.click(timeout=10_000)
    await page.wait_for_timeout(800)
    msg = await page.evaluate("""(i) => { const f = document.querySelectorAll('form')[i]; const bad = f ? f.querySelectorAll(':invalid').length : 0;
      const al = [...document.querySelectorAll('[role=alert], .error, .err')].map((e) => e.innerText.trim()).filter(Boolean).join(' ');
      return { bad, al }; }""", s["index"])
    exp = "stays on the page and says what is missing"
    if norm(page.url) != norm(before):
        raise Fail("the empty form was accepted (the page moved on)", exp, page.url)
    if not msg["al"] and not msg["bad"]:
        raise Fail("no message about the empty fields", exp, "no alert text, no invalid field")
    return f"refused: \"{msg['al'] or 'fields marked invalid'}\""


async def t_player(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    if not p["allow_playback"]:
        raise Skip("playback is not allowed for functional tests on this platform")
    await _open(page, p, s["url"], say)
    say("press play", call=f'page.locator("{s["play"]}").first.click()')
    await page.locator(s["play"]).first.click(timeout=10_000)
    say("wait for the picture to start", call="page.evaluate(video.currentTime)")
    a = b = None
    for _ in range(int(s.get("start_s", 20))):  # DRM players take a while: wait up to start_s for the clock to move
        await page.wait_for_timeout(1_000)
        b = await page.evaluate(VIDEO_JS)
        if a and b and b["t"] > a["t"] and b["t"] > 0.5:
            break
        a = b
    if not a or not b or b["t"] <= a["t"]:
        raise Fail("the video did not play", f"the video clock moves within {s.get('start_s', 20)} s of Play", f"{a} -> {b}")
    await page.evaluate("() => document.querySelector('video').pause()")
    await page.wait_for_timeout(1_000)
    c = await page.evaluate(VIDEO_JS)
    await page.wait_for_timeout(800)
    d = await page.evaluate(VIDEO_JS)
    if not c["paused"] or d["t"] - c["t"] > 0.2:
        raise Fail("pause did not stop the video", "the clock stops after pause", f"{c} -> {d}")
    await page.evaluate("() => document.querySelector('video').play()")
    await page.wait_for_timeout(1_200)
    e = await page.evaluate(VIDEO_JS)
    if e["paused"] or e["t"] <= d["t"]:
        raise Fail("resume did not restart the video", "the clock moves again", f"{d} -> {e}")
    await page.evaluate("() => { const v = document.querySelector('video'); v.muted = !v.muted; }")
    f = await page.evaluate(VIDEO_JS)
    if f["muted"] == e["muted"]:
        raise Fail("mute did not change", "muted flips", f"{e['muted']} -> {f['muted']}")
    return f"played ({a['t']:.1f} -> {b['t']:.1f} s), paused, resumed, mute toggled"


async def t_flow(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    for n, st in enumerate(s["steps"], 1):
        what = next(iter(st))
        try:
            if what == "goto":
                await _open(page, p, st["goto"], say)
            elif what == "click":
                if platforms.blocked(p, st["click"]):
                    raise Skip(f"step {n}: \"{st['click']}\" is never pressed on this platform (safety)")
                say(f"click \"{st['click']}\"", call=f'page.get_by_role(..., name="{st["click"]}").click()')
                await (await _target(page, st["click"])).click(timeout=10_000)
                with contextlib.suppress(Exception):
                    await page.wait_for_load_state("domcontentloaded", timeout=8_000)
            elif what == "click_card":  # any content card that opens a page of this type (titles change)
                say(f"open a {A.page_name(st['click_card'])} card", call=A.call({"role": "card", "name": "", "to": st["click_card"]}))
                await A.act(page, {"role": "card", "name": "", "to": st["click_card"]})
                with contextlib.suppress(Exception):
                    await page.wait_for_load_state("domcontentloaded", timeout=8_000)
            elif what == "do":  # a control from the screen map: a tab, menu item, filter, button or link
                a = st["do"]
                if platforms.blocked(p, a.get("name", "")):
                    raise Skip(f"step {n}: \"{a.get('name')}\" is never pressed on this platform (safety)")
                say(A.label(a), call=A.call(a))
                await A.act(page, a)
                await page.wait_for_timeout(A.SETTLE_MS)
            elif what == "expect_page":  # on a page of this type, and not an error page
                say(f"be on a {A.page_name(st['expect_page'])} page", call=f'expect page type {st["expect_page"]}')
                with contextlib.suppress(Exception):
                    await page.wait_for_load_state("domcontentloaded", timeout=8_000)
                got = platforms.template(page.url)
                if got != st["expect_page"]:
                    raise Fail(f"step {n}: ended on a {A.page_name(got)} page", f"a {A.page_name(st['expect_page'])} page ({st['expect_page']})",
                               f"{urlsplit(page.url).path} ({got})", in_step=True)
                facts = await page_facts(page, p)
                if e := _err(p, facts):
                    raise Fail(f"step {n}: the {A.page_name(got)} page shows \"{e}\"", f"a working {A.page_name(got)} page",
                               f"{urlsplit(page.url).path}: \"{facts['title']}\"", in_step=True)
            elif what == "fill":
                say(f"type \"{st['value']}\" into \"{st['fill']}\"", call=f'page.get_by_label("{st["fill"]}").fill("{st["value"]}")')
                box = page.get_by_label(st["fill"]).or_(page.get_by_placeholder(st["fill"])).first
                await box.fill(str(st["value"]), timeout=10_000)
            elif what == "press":
                say(f"press key {st['press']}", call=f'page.keyboard.press("{st["press"]}")')
                await page.keyboard.press(st["press"])
                await page.wait_for_timeout(800)
            elif what == "expect_text":
                say(f"see \"{st['expect_text']}\"", call=f'page.get_by_text("{st["expect_text"]}").first.wait_for()')
                await page.get_by_text(st["expect_text"]).first.wait_for(timeout=8_000)
            elif what == "expect_url":
                say(f"be on {st['expect_url']}", call=f'page.wait_for_url(".*{st["expect_url"]}.*")')
                await page.wait_for_url(re.compile(re.escape(st["expect_url"])), timeout=8_000)
            else:
                raise Fail(f"step {n}: unknown step {what!r}")
        except (Fail, Skip):
            raise
        except Exception as e:  # noqa: BLE001  # the step itself failed: say which one and how
            raise Fail(f"step {n} ({what} {st[what]!r}) failed", f"step {n}: {what} {st[what]!r}", f"{type(e).__name__}: {str(e).splitlines()[0][:160]}",
                       in_step=True) from None  # the step that broke is the failure point
    return f"all {len(s['steps'])} steps passed"


class Skip(Exception):
    pass


async def t_health(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    seen = watch(page, p)
    t0 = time.time()
    await _open(page, p, s["url"], say)
    secs = time.time() - t0
    await page.wait_for_timeout(1_500)  # late scripts and images
    facts = await page_facts(page, p)
    bad = [x for x in [
        f"{len(seen['js_errors'])} browser error(s): {seen['js_errors'][0]}" if seen["js_errors"] else "",
        f"{len(seen['bad_requests'])} failed request(s): {', '.join(dict.fromkeys(seen['bad_requests']))}"[:300] if seen["bad_requests"] else "",
        f"{len(facts['broken_images'])} broken image(s): {facts['broken_images'][0]}" if facts["broken_images"] else "",
        f"slow: {secs:.1f} s to open (limit {p['slow_s']} s)" if secs > p["slow_s"] else "",
    ] if x]
    if bad:
        raise Fail(bad[0][:140], f"no browser errors, no failed requests, every image loads, opens under {p['slow_s']} s", " · ".join(bad))
    return f"clean, opened in {secs:.1f} s"


def _names(facts: dict[str, Any]) -> set[str]:
    return {x["name"] for x in facts["buttons"] + facts["links"] if x["name"]}


async def t_template(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _open(page, p, s["url"], say)
    await page.wait_for_timeout(1_000)
    facts = await page_facts(page, p)
    exp = "like the other " + s["template"] + " pages: " + ", ".join([*(f'"{n}"' for n in s["names"]), *(["a heading"] if s["h1"] else []), *(["a video"] if s["video"] else [])])
    if e := _err(p, facts):
        raise Fail(f"the page shows \"{e}\"", exp, f"error text \"{e}\" on \"{facts['title']}\"")
    have = _names(facts)
    missing = [f'"{n}"' for n in s["names"] if n not in have] + (["a heading"] if s["h1"] and not facts["h1"] else []) + (["a video"] if s["video"] and not facts["video"] else [])
    if missing:
        raise Fail(f"missing {', '.join(missing[:4])}", exp, f"missing: {', '.join(missing)}")
    return f"has all {len(s['names'])} shared buttons" + (", heading" if s["h1"] else "") + (", video" if s["video"] else "")


async def t_menu(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _open(page, p, s["url"], say)
    facts = await page_facts(page, p)
    missing = [n for n in s["names"] if n not in set(facts.get("menu") or []) | _names(facts)]
    if missing:
        raise Fail(f"menu items missing: {', '.join(missing[:4])}", "every site menu item: " + ", ".join(s["names"]), "missing: " + ", ".join(missing))
    return f"all {len(s['names'])} menu items present"


async def t_mobile(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    # its own phone-sized browser: resizing a recorded page can hang the recording (D-140)
    phone = await session.new_context(page.context.browser, p, viewport={"width": 390, "height": 844}, live=False)
    try:
        m = await session.new_page(phone)
        if isinstance(say, Steps):
            say.page = m  # step pictures show the phone screen
        say("phone screen 390 x 844", call='browser.new_context(viewport={"width": 390, "height": 844})')
        await _open(m, p, s["url"], say)
        await m.wait_for_timeout(800)
        d = await m.evaluate("() => ({ w: document.documentElement.scrollWidth, vw: innerWidth, t: (document.body ? document.body.innerText : '').trim().length })")
        if isinstance(say, Steps):
            await say.finish_pictures()
    finally:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(phone.close(), 10)
    exp = "fits 390 px wide (no sideways scrolling) and shows content"
    if d["w"] > d["vw"] + 8:
        raise Fail(f"wider than the phone screen ({d['w']} px > {d['vw']} px)", exp, f"page is {d['w']} px wide")
    if d["t"] < 20:
        raise Fail("nothing shown on a phone screen", exp, f"{d['t']} characters of text")
    return f"fits ({d['w']} px)"


async def t_a11y(page: Any, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _open(page, p, s["url"], say)
    facts = await page_facts(page, p)
    bad = [x for x in [f"{facts['no_alt']} image(s) without alt text" if facts["no_alt"] else "",
                       f"{facts['unnamed']} button(s) / link(s) without a name" if facts["unnamed"] else "",
                       f"{facts['unlabeled']} field(s) without a label" if facts["unlabeled"] else ""] if x]
    if bad:
        raise Fail(bad[0], "every image has alt text, every button / link and field has a name a screen reader can read", " · ".join(bad))
    return "images, buttons and fields are named"


EXPECT = {"page": "opens (status below 400), has a title and content, no error text", "health": "no browser errors, failed requests or broken images; opens in time",
          "template": "has what the other pages of its type have", "menu": "every site menu item is there", "mobile": "fits a phone screen",
          "a11y": "images, buttons and fields have names", "link": "opens a working page; Back returns", "search": "the title is in the results",
          "redirect": "ends on the right page", "form": "refuses empty fields with a message", "player": "plays, pauses, resumes, mutes",
          "flow": "every step of the journey works"}

RUN = {"tab": t_action, "menu_item": t_action, "filter": t_action, "card": t_action, "health": t_health, "template": t_template, "menu": t_menu, "mobile": t_mobile, "a11y": t_a11y, "page": t_page, "link": t_link, "button": t_button, "search": t_search, "redirect": t_redirect, "form": t_form,
       "player": t_player, "flow": t_flow}


async def run_one(ctx: Any, p: dict[str, Any], t: dict[str, Any], shots: Path,
                  live: Callable[[str], None] | None = None) -> dict[str, Any]:
    """One test in a fresh page; never raises (a crash is an 'error' result). Each step also goes to `live` (run log)."""
    folder = shots / t["key"]
    folder.mkdir(parents=True, exist_ok=True)
    say = Steps(folder, live)
    exp = t["spec"].get("expect")  # a screen-map test expects what Discover saw the control do (search: a title)
    if isinstance(exp, dict):
        expected = A.says(exp) if exp["kind"] != "any" else "responds with a visible change"
    else:
        expected = EXPECT.get(t["kind"], "") if not exp else f"results include \"{exp}\""
    t0, res = time.time(), {"state": "passed", "reason": "", "expected": expected, "actual": ""}
    page, in_step = None, False
    try:
        page = say.page = await session.new_page(ctx)
        actual = await asyncio.wait_for(RUN[t["kind"]](page, p, t["spec"], say), TEST_TIMEOUT_S)
        res.update(actual=actual)
    except Skip as e:
        res.update(state="skipped", reason=str(e))
    except Fail as e:
        res.update(state="failed", reason=e.reason, expected=e.expected or res["expected"], actual=e.actual)
        in_step = e.in_step
    except asyncio.TimeoutError:
        res.update(state="failed", reason=f"took longer than {TEST_TIMEOUT_S} s")
    except Exception as e:  # noqa: BLE001  # our side broke (browser, driver): an error, not the platform's fault
        res.update(state="error", reason=f"{type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
    steps = await say.finish(res["state"], res["expected"], res["actual"] or res["reason"], in_step)
    shot = None
    if page is not None and res["state"] in ("failed", "error"):
        shot = shots / f"{t['key']}.png"
        if say.page is not page and (say.page is None or say.page.is_closed()):
            # the test used its own tab, already closed (the phone check): its last step picture shows the failure
            pics = [Path(st["shot"]) for st in steps if st.get("shot") and Path(st["shot"]).is_file()]
            shot = pics[-1] if pics else shot
        else:
            with contextlib.suppress(Exception):
                await (say.page or page).screenshot(path=str(shot))
    video = None
    if page is not None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(page.close(), 10)
        v = page.video
        if v is not None:  # every page is recorded; only a failed test keeps its video (evidence, small disk use)
            with contextlib.suppress(Exception):
                if res["state"] in ("failed", "error"):
                    video = folder / "failure.webm"
                    await asyncio.wait_for(v.save_as(str(video)), 30)
                await asyncio.wait_for(v.delete(), 30)
    say.log.append(f"{time.strftime('%H:%M:%S')}  {res['state'].upper()}{': ' + res['reason'] if res['reason'] else ''}")
    if live:
        live(f"{res['state'].upper()}{': ' + res['reason'] if res['reason'] else ''}")
    return {**res, "log": say.log, "steps": steps, "video": str(video) if video and video.is_file() else None, "shot": str(shot) if shot and shot.exists() else None, "seconds": round(time.time() - t0, 1)}


async def execute(browser: Any, p: dict[str, Any], tests: list[dict[str, Any]], shots: Path,
                  on_result: Callable[[dict[str, Any], dict[str, Any]], Awaitable[None] | None],
                  cancelled: Callable[[], bool], say: Callable[[str], None] | None = None) -> int:
    """Run every test, up to the platform's parallel lanes at once; returns how many lanes ran."""
    shots.mkdir(parents=True, exist_ok=True)
    todo = iter(tests)
    lanes = max(1, min(p["parallel"], len(tests)))
    playing = asyncio.Semaphore(int((p.get("player") or {}).get("max_at_once", 1)))  # streams: at most this many players at once

    async def lane(n: int) -> None:
        tell = (lambda m: say(f"[browser {n}] {m}")) if say else None  # noqa: E731
        vids = shots / "video" / f"browser-{n}" if p.get("video_failures") else None
        ctx = await session.new_context(browser, p, n, vids)
        try:
            for t in todo:
                if cancelled():
                    r = {"state": "skipped", "reason": "aborted before it ran", "expected": "", "actual": "", "log": [], "shot": None, "seconds": 0}
                else:
                    if tell:
                        tell(f"START {t['name']}")
                    try:
                        async with playing if t["kind"] == "player" else contextlib.nullcontext():
                            r = await run_one(ctx, p, t, shots, live=(lambda m: tell(f"  {m}")) if tell else None)
                    except Exception as e:  # noqa: BLE001  # never lose the other tests over one
                        r = {"state": "error", "reason": f"{type(e).__name__}: {str(e)[:200]}", "expected": "", "actual": "", "log": [], "steps": [],
                             "shot": None, "seconds": 0}
                    if r["state"] == "error":  # the context may be broken: the next test gets a new one (recovery)
                        await session.close(ctx)
                        ctx = await session.new_context(browser, p, n, vids)
                out = on_result(t, r)
                if asyncio.iscoroutine(out):
                    await out
        finally:
            await session.close(ctx)
    await asyncio.gather(*(lane(n + 1) for n in range(lanes)))
    return lanes
