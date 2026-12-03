"""Search monitors (D-76): find a typed name the way a viewer does, then play it.

The viewer opens Search, types the name, waits for the results, reads the visible cards and opens the one that
matches. It never takes the first result just because it is first: exactly one card must fit the name and the
hints (type, language, season, episode) the cards show, else the result is NOT_FOUND or AMBIGUOUS. A live entry
that search does not find is looked for in the Live TV section, if the app map names one. Every selector and text
comes from app_map.yaml `search:` (rule 11); nothing here is specific to one platform.

Stage codes (each a result, never a monitor error): SEARCH_FAILED, NOT_FOUND, AMBIGUOUS, CONTENT_UNAVAILABLE,
NOT_ENTITLED, NAVIGATION_FAILED, SESSION_EXPIRED. Playback problems after that keep their usual codes.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

from monitor.checks import availability
from monitor.detection.rules import PLAY_WAIT_S
from monitor.flow.engine import JourneyFailed, action
from monitor.playback.browser import APP, Play

STAGES = {"SEARCH_FAILED": "Search failed", "NOT_FOUND": "Not found in search", "AMBIGUOUS": "Several results match",
          "CONTENT_UNAVAILABLE": "Not available", "NOT_ENTITLED": "Needs a subscription",
          "NAVIGATION_FAILED": "Could not open it", "SESSION_EXPIRED": "Login expired"}
TYPES = ("any", "live", "movie", "series", "episode")
LANGS = {"te": "telugu", "ta": "tamil", "hi": "hindi", "ml": "malayalam", "kn": "kannada", "en": "english",
         "bn": "bengali", "mr": "marathi", "gu": "gujarati", "pa": "punjabi", "or": "odia"}
OVERHEAD_S = 25  # open the app, search, read results, open the title: the estimate's seconds per entry
RESULTS_WAIT_S = 15
MAX_CARDS = 60

CARDS_JS = """(els, max) => els.slice(0, max).map((e, i) => {
  const lines = (e.innerText || "").split("\\n").map((s) => s.trim()).filter(Boolean);
  const alt = [...e.querySelectorAll("img[alt]")].map((x) => x.alt).filter(Boolean).join(" ");
  const a = e.closest("a") || e.querySelector("a");
  return {i, title: lines[0] || alt || e.getAttribute("aria-label") || "",
          text: [lines.join(" "), alt, e.getAttribute("aria-label") || ""].join(" "),
          href: a ? a.getAttribute("href") || "" : ""};
})"""


def norm(s: str | None) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", (s or "").lower()).split())


def lang_name(x: str | None) -> str | None:
    """'te' or 'Telugu' -> 'telugu'; unknown -> None."""
    n = norm(x)
    return LANGS.get(n) or (n if n in LANGS.values() else None)


def key(entry: dict[str, Any]) -> str:
    """Stable id of one entry (its run folders, history and alert state): a readable slug plus a short hash."""
    hints = {k: entry.get(k) for k in ("type", "language", "season", "episode") if entry.get(k) not in (None, "", "any")}
    h = hashlib.sha1(json.dumps([norm(entry["name"]), hints], sort_keys=True).encode()).hexdigest()[:6]
    return f"{'-'.join(norm(entry['name']).split())[:28] or 'x'}-{h}"


def season_of(t: str) -> int | None:
    m = re.search(r"\bseason\s*0*(\d{1,2})\b|\bs0*(\d{1,2})(?:e\d|\b)", norm(t))
    return int(m.group(1) or m.group(2)) if m else None


def episode_of(t: str) -> int | None:
    m = re.search(r"\bepisode\s*0*(\d{1,4})\b|\bep\s*0*(\d{1,4})\b|\bs\d{1,2}e0*(\d{1,4})\b", norm(t))
    return int(next(g for g in m.groups() if g)) if m else None


def lang_of(t: str) -> str | None:
    words = set(norm(t).split())
    return next((n for n in LANGS.values() if n in words), None)


def type_of(t: str, app: dict[str, Any]) -> str | None:
    return next((k for k, pat in (app.get("card_types") or {}).items() if re.search(pat, t, re.I)), None)


def _bare(t: str) -> str:
    """A title without language, season and 'live' words: 'News (Telugu)' and 'News' are the same title."""
    t = re.sub(r"\bseason\s*\d+\b|\bs\d{1,2}\b|\blive\b", " ", norm(t))
    return " ".join(w for w in t.split() if w not in LANGS.values())


def pick(entry: dict[str, Any], cards: list[dict[str, Any]], app: dict[str, Any]) -> dict[str, Any]:
    """Which card is the entry (pure). {"status": FOUND | NOT_FOUND | AMBIGUOUS, "card": the card or None, "why": ...}.
    A hint narrows the choice only where the cards show it; a card that shows the wrong value is never picked."""
    name, q, ep = entry["name"], norm(entry["name"]), entry.get("episode")
    uniq: dict[tuple[str, str], dict[str, Any]] = {}
    for n, c in enumerate(cards):  # the same link shown twice (two rows or tabs) is one result; no link: never merged
        uniq.setdefault((norm(c["title"]), c.get("href") or f"#{n}"), c)
    cards = list(uniq.values())
    if ep:
        cands = [c for c in cards if q in norm(c["text"]) and episode_of(c["text"]) == int(ep)]
    else:
        cands = [c for c in cards if norm(c["title"]) == q or (_bare(c["title"]) and _bare(c["title"]) == _bare(q))]
    if not cands:
        close = [c["title"] for c in cards if q and (q in norm(c["title"]) or (norm(c["title"]) and norm(c["title"]) in q))][:5]
        what = f"episode {ep} of '{name}'" if ep else f"'{name}'"
        return {"status": "NOT_FOUND", "card": None,
                "why": f"no result is {what} ({len(cards)} result{'' if len(cards) == 1 else 's'}" + (f"; close: {'; '.join(close)})" if close else ")")}
    notes = []
    hints = (("type", None if entry.get("type") in (None, "any") else entry["type"], lambda c: type_of(c["text"], app)),
             ("language", lang_name(entry.get("language")), lambda c: lang_of(c["text"])),
             ("season", entry.get("season") and int(entry["season"]), lambda c: season_of(c["text"])))
    for label, want, attr in hints:
        if not want or (label == "type" and want == "episode" and ep):
            continue
        if all(attr(c) is None for c in cands):
            notes.append(f"{label} not shown on the results")
            continue
        same = [c for c in cands if attr(c) == want]
        cands = same or [c for c in cands if attr(c) is None]
        if not cands:
            return {"status": "NOT_FOUND", "card": None, "why": f"'{name}' is listed, but not with {label} {want}"}
    if len(cands) > 1:
        return {"status": "AMBIGUOUS", "card": None,
                "why": f"{len(cands)} results match '{name}': {'; '.join(c['title'] for c in cands[:5])}. "
                       "Add the type, language or season to tell them apart" + (f" ({', '.join(notes)})" if notes else "")}
    return {"status": "FOUND", "card": cands[0], "why": "; ".join(notes)}


def target_for(base: dict[str, Any], entry: dict[str, Any], live: bool, window_s: int) -> dict[str, Any]:
    """The check target of one entry: the platform's home page with the saved login; never a content URL."""
    site = urljoin(base.get("login_url") or base["url"], "/")
    return {**base, "name": f"search-{key(entry)}", "url": urljoin(site, (APP.get("nav") or {}).get("home", "/")),
            "live": live, "window_s": window_s, "play_selector": APP["play_button"], "search": entry, "expected": {}}


async def _fail(p: Play, code: str, why: str, expected: str = "", actual: str = "") -> None:
    p.search["stage"] = code
    p.say(f"{STAGES.get(code, code)}: {why}")
    try:
        await p.page.screenshot(path=str(p.out / "fail-search.png"))
        p.search["evidence"] = "fail-search.png"
    except Exception:  # noqa: BLE001  # evidence is best effort
        pass
    raise JourneyFailed(code, why, expected, actual)


async def _logged_out(p: Play) -> bool:
    try:
        return APP["logged_out"] in await p.page.locator("body").inner_text(timeout=2000)
    except Exception:  # noqa: BLE001  # page busy: can't tell
        return False


async def _cards(p: Play, sel: str) -> list[dict[str, Any]]:
    return await p.page.locator(f"{sel} >> visible=true").evaluate_all(CARDS_JS, MAX_CARDS)


async def _search(p: Play, s: dict[str, Any], name: str) -> list[dict[str, Any]]:
    """Open Search like a viewer, type the name, wait for results; the visible cards ([] = 'no results')."""
    page = p.page
    try:
        if s.get("link") and await page.locator(s["link"]).first.is_visible():
            await page.locator(s["link"]).first.click(timeout=10000)
            p.say("opened Search from the menu")
        else:
            await page.goto(urljoin(page.url, APP["nav"]["search"]), wait_until="domcontentloaded")
            p.say("opened the Search page (no Search link visible)")
        box = page.locator(f"{s['box']} >> visible=true").first
        await box.wait_for(timeout=RESULTS_WAIT_S * 1000)
        await box.click()
        await box.press_sequentially(name, delay=60)  # typed like a person, so live results update as they do
    except Exception as e:  # noqa: BLE001
        if await _logged_out(p):
            await _fail(p, "SESSION_EXPIRED", "the app shows the logged-out page")
        await _fail(p, "SEARCH_FAILED", f"could not open Search or type in it ({type(e).__name__})", "search box", "not usable")
    p.say(f"typed '{name}', waiting for results")
    end = time.monotonic() + RESULTS_WAIT_S
    while time.monotonic() < end:
        await asyncio.sleep(0.5)
        if await page.locator(s["results"]).first.is_visible():
            await asyncio.sleep(1)  # results stream in as you type: let the last ones land
            return await _cards(p, s["card"])
        if s.get("no_results") and await page.get_by_text(re.compile(s["no_results"], re.I)).first.is_visible():
            return []
    if await _logged_out(p):
        await _fail(p, "SESSION_EXPIRED", "the app shows the logged-out page")
    await _fail(p, "SEARCH_FAILED", f"no results and no 'nothing found' message within {RESULTS_WAIT_S} s",
                "results or a 'nothing found' message", "neither")
    return []


async def _live_section(p: Play, s: dict[str, Any]) -> list[dict[str, Any]]:
    """The Live TV section's channel cards, opened from its menu link like a viewer."""
    try:
        await p.page.locator(s["live_link"]).first.click(timeout=10000)
        await p.page.locator(f"{s['live_card']} >> visible=true").first.wait_for(timeout=RESULTS_WAIT_S * 1000)
    except Exception as e:  # noqa: BLE001
        await _fail(p, "NAVIGATION_FAILED", f"could not open the Live TV section ({type(e).__name__})")
    await asyncio.sleep(1)
    return await _cards(p, s["live_card"])


async def _detail(p: Play, title: str) -> None:
    """After opening a result: wait for the Play button, or say why there is none."""
    page, end = p.page, time.monotonic() + PLAY_WAIT_S
    subscribe = page.get_by_role("button", name=re.compile(APP["subscribe_button"], re.I))
    while time.monotonic() < end:
        if await page.locator(APP["play_button"]).count():
            p.say(f"opened '{title}': play button shown ({urlsplit(page.url).path})")
            return
        seen = await availability.read_page(page, APP)
        if name := availability.unavailable(f"{seen['dialog']}\n{seen['page']}", APP):
            await _fail(p, "CONTENT_UNAVAILABLE", f"'{title}': {name.replace('_', ' ')}", "playable", name)
        if await subscribe.filter(visible=True).count():
            await _fail(p, "NOT_ENTITLED", f"'{title}' offers subscribe / buy instead of play: this account is not entitled",
                        "play button", "subscribe button")
        if APP["logged_out"] in seen["page"]:
            await _fail(p, "SESSION_EXPIRED", "the app shows the logged-out page")
        await asyncio.sleep(0.5)
    await _fail(p, "NAVIGATION_FAILED", f"opened '{title}' (now {urlsplit(page.url).path}) but no play button, message or "
                f"subscribe button within {PLAY_WAIT_S} s", "title page with a play button", "none")


@action("find_content", title="Find by search", group="App and pages", kinds=("page",), needs=("page",),
        gives=("page",), note="Search for the monitor entry's name and open the one matching result (D-76).")
async def find_content(p: Play, params: dict[str, Any]) -> dict[str, str]:
    entry, s = p.target["search"], APP["search"]
    name = entry["name"]
    p.search.update(query=name, method="search")
    cards = await _search(p, s, name)
    p.search.update(results=len(cards), seen=[c["title"] for c in cards[:10]])
    p.say(f"{len(cards)} results: {'; '.join(c['title'] for c in cards[:8]) or '(none)'}")
    r = pick(entry, cards, s)
    if r["status"] != "FOUND" and entry.get("type") == "live":
        if s.get("live_link"):
            p.say(f"search: {r['why']}; looking in the Live TV section")
            p.search["method"] = "live_tv_section"
            cards = await _live_section(p, s)
            p.search.update(results=len(cards), seen=[c["title"] for c in cards[:10]])
            r = pick(entry, cards, s)
        else:
            p.search["note"] = "no Live TV section in the app map: search only"
    if r["status"] != "FOUND":
        await _fail(p, r["status"], r["why"], f"one result for '{name}'", "; ".join(p.search["seen"][:5]) or "no results")
    card = r["card"]
    p.search.update(picked=card["title"], href=urlsplit(card.get("href") or "").path, why=r["why"])
    p.say(f"picked '{card['title']}' ({p.search['method']})" + (f": {r['why']}" if r["why"] else ""))
    if entry.get("type") in (None, "any") and type_of(card["text"], s) == "live":
        p.target["live"] = True  # the card says live: judge it as a live stream
    p.target["expected"] = {"title": card["title"]}  # TC-D1: the player must show what was opened
    sel = s["live_card"] if p.search["method"] == "live_tv_section" else s["card"]
    try:
        await p.page.locator(f"{sel} >> visible=true").nth(card["i"]).click(timeout=10000)
    except Exception as e:  # noqa: BLE001
        await _fail(p, "NAVIGATION_FAILED", f"could not open '{card['title']}' ({type(e).__name__})")
    await _detail(p, card["title"])
    return {"expected": f"one result for '{name}'", "actual": f"{card['title']} via {p.search['method']}"}
