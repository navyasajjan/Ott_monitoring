"""Android test cases (D-144): written from what Discover found on the app, run on the platform's devices.

Same model as the web (generate.py + execute.py): each test has a stable key, steps with a picture after each, expected
vs actual, a reason when it fails, and a failure picture, screen recording and app log. The web's own test code is not
used or changed here; the shared parts are reused as they are: Steps (step pictures), Fail / Skip, the outcome words,
storage, the run log and the dashboard.

Kinds: screen (opens, not empty, no error text), health (no crash or freeze, opens in time), a11y (buttons and images
named, touch areas big enough), launch (cold start time), rotation (turning the phone keeps the app working), back (Back
returns to the screen before), tab / card / button / menu_item (each control does what it did in Discover), player
(plays, pauses, resumes; at most `player.max_at_once` at once), search (when the platform says where its search is),
flow (journeys: the start screen to every screen class, plus the platform's and people's own).

Recovery: every test starts the app from its start screen; a crash or freeze fails that test (with the log lines) and
the next test starts clean; a broken Appium session is replaced; a device that goes offline stops its lane and its
remaining tests go to the other devices (never run twice, never lost: tests left when every device is gone are
reported as "could not run")."""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from psycopg.types.json import Jsonb

from funtest import actions as A
from funtest import platforms, store
from funtest.execute import Fail, Skip, Steps
from funtest.generate import KIND_OF, key, user_journey
from monitor.devices.adb import devices
from monitor.devices.appium import AppiumError

from funtest.droid import DeviceGone, Droid, online

call = asyncio.to_thread
TEST_TIMEOUT_S = 90       # an app start, a few taps and settling take longer than a page load
NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


# ---- names ----------------------------------------------------------------------------------------------------------
def screen_name(tpl: str) -> str:
    """'/SampleChooserActivity' -> 'Sample Chooser' (the screen class in words)."""
    w = re.sub(r"(Activity|Fragment|Screen)$", "", A.page_name(tpl)) or "App"
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", w)


def where(tpl: str, path: list[dict[str, Any]]) -> str:
    """'Player (via card "HD" > press "Settings")': the screen, and the taps from the app's start that reach it."""
    return screen_name(tpl) + (f" (via {' > '.join(A.label(a) for a in path)})" if path else "")


def _path(url: str) -> str:
    """app://pkg/Screen?s=fp -> /Screen?s=fp (stored like a web page's path)."""
    m = re.match(r"app://[^/]+(/[^#]*)", url)
    return m.group(1) if m else url


# ---- writing the tests ----------------------------------------------------------------------------------------------
def generate(p: dict[str, Any], pages: list[dict[str, Any]], actions: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    tests: list[dict[str, Any]] = []
    name, chk, actions = p["name"], p["checks"], actions or []

    def add(kind: str, title: str, spec: dict[str, Any]) -> None:
        k = key(name, kind, spec)
        if all(t["key"] != k for t in tests):
            tests.append({"key": k, "platform": name, "kind": kind, "name": title, "spec": spec})

    by_fp = {}
    for pg in pages:
        f = pg.get("facts") or pg
        tpl = f.get("template") or platforms.template(pg["url"])
        path = f.get("path") or []
        here = where(tpl, path)
        base = {"url": _path(pg["url"]), "path": path, "screen": here}
        by_fp[(pg["url"].split("?s=") + [""])[1]] = {**base, "video": bool(f.get("video"))}
        add("screen", f"Screen opens: {here}", base)
        if chk.get("health"):
            add("health", f"Screen health: {here} (no crash or freeze)", base)
        if chk.get("a11y"):
            add("a11y", f"Accessibility: {here}: buttons and images have names, touch areas at least {p['min_touch_dp']} dp", base)
    starts = [pg for pg in pages if not ((pg.get("facts") or pg).get("path") or [])]
    if starts and chk.get("launch"):
        add("launch", f"App starts in under {p['launch_s']} s", {"url": _path(starts[0]["url"]), "path": []})
    if chk.get("rotation"):
        seen: set[str] = set()
        for pg in pages:  # once per screen class: its first screen
            tpl = (pg.get("facts") or pg).get("template") or platforms.template(pg["url"])
            if tpl not in seen:
                seen.add(tpl)
                path = (pg.get("facts") or pg).get("path") or []
                add("rotation", f"Turn the phone: {where(tpl, path)} keeps working", {"url": _path(pg["url"]), "path": path, "screen": where(tpl, path)})
    played = 0
    pl = p.get("player") or {}
    for a in actions:
        if a["status"] not in ("done", "blocked", "failed"):
            continue  # 'budget': not tried, shown as a coverage gap
        kind = KIND_OF.get(a["action"]["role"], "button")
        here = where(a["template"], a["path"])
        spec = {"url": _path(a["url"]), "path": a["path"], "action": a["action"], "screen": here}
        if a["status"] == "blocked":
            add(kind, f"{here}: {a['label']} (never pressed: {a['reason']})", {**spec, "blocked": a["reason"]})
            continue
        o = a.get("outcome") or {"kind": "any"}
        if a["status"] == "failed" or o["kind"] in ("none", "crash"):  # broke or did nothing: it must at least respond
            add(kind, f"{here}: {a['label']} responds", {**spec, "expect": {"kind": "any"}})
            continue
        add(kind, f"{here}: {a['label']} {A.says(o)}", {**spec, "expect": {k: o[k] for k in ("kind", "to") if k in o}})
        if chk.get("back") and o["kind"] in ("navigates", "dialog"):
            add("back", f"{here}: {a['label']}, then Back returns", {**spec, "back": True})
        target = by_fp.get(a.get("to_fp") or "")
        if p["allow_playback"] and target and target["video"] and played < int(pl.get("pages", 1)):
            played += 1
            add("player", f"Player after {here}: {a['label']}: plays, pauses, resumes",
                {**spec, "start_s": int(pl.get("start_s", 20))})
    s = p.get("search") or {}
    if s.get("path") is not None:
        for q in s.get("queries") or []:
            what = "finds nothing" if q.get("expect_none") else f"finds \"{q['expect']}\""
            add("search", f"Search \"{q['q']}\" {what}", {"path": s["path"], "q": q["q"], "expect": q.get("expect"), "expect_none": bool(q.get("expect_none"))})
    for f in p.get("flows") or []:
        add("flow", f"Journey: {f['name']}", {"steps": f["steps"]})
    for j in journeys(p, actions):
        add("flow", j["name"], j["spec"])
    return tests


def journeys(p: dict[str, Any], actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The fewest taps from the app's start screen to every screen class Discover reached (like the web's journeys)."""
    edges: dict[str, dict[str, list[dict[str, Any]]]] = {}
    start = None
    for a in actions:
        if not a["path"] and start is None:
            start = a["template"]
        o = a.get("outcome") or {}
        if a["status"] == "done" and o.get("kind") == "navigates" and o["to"] != a["template"]:
            edges.setdefault(a["template"], {}).setdefault(o["to"], [{"do": x} for x in [*a["path"], a["action"]]])
    if start is None:
        return []
    route, queue = {start: []}, [start]
    while queue:
        here = queue.pop(0)
        for to, steps in sorted(edges.get(here, {}).items()):
            if to not in route:
                route[to] = [*route[here], (to, steps)]
                queue.append(to)
    out = []
    for to, hops in route.items():
        if not hops:
            continue
        steps: list[dict[str, Any]] = [{"goto": "/"}]
        for tpl, hop in hops:
            steps += [*hop, {"expect_page": tpl}]
        out.append({"name": f"Journey: {screen_name(start)} → {screen_name(to)}", "spec": {"steps": steps, "source": "auto", "to": to}})
    return out


# ---- running one test -----------------------------------------------------------------------------------------------
class Shot:
    """What Steps takes a step picture of: the device (instead of a browser page)."""

    def __init__(self, d: Droid) -> None:
        self.d = d

    def is_closed(self) -> bool:
        return not self.d.alive

    async def screenshot(self, path: str, **_: Any) -> None:
        t = time.time()
        await call(self.d.picture, Path(path), t)


def _how(d: Droid, a: dict[str, Any]) -> str:
    """What act() does, shown with each step (the web shows its Playwright call)."""
    if a["role"] == "card":
        return f"UiAutomator2 page source -> first list item of kind {a['to']} -> adb shell input tap x y"
    return f"UiAutomator2 page source -> {a['role']} \"{a['name']}\" -> adb shell input tap x y"


async def _reach(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> float:
    say("start the app on its start screen", call=f"adb shell am force-stop {p['package']}; am start -W -n {p['package']}/{d.launch}")
    secs = await call(d.home)
    for a in s.get("path") or []:
        say(A.label(a), call=_how(d, a))
        try:
            await call(d.act, a)
        except (LookupError, AppiumError) as e:
            raise Fail(f"could not reach the screen: {A.label(a)} failed", f"{A.label(a)} works as it did in Discover",
                       str(e).splitlines()[0][:200], in_step=True) from None
    return secs


async def _in_front(d: Droid, p: dict[str, Any], want: str) -> None:
    front = await call(d.foreground)
    if front != p["package"]:
        raise Fail("the app is not on the screen any more" + (f" ({front} is)" if front else " (it closed)"), want, f"in front: {front or 'nothing'}")


def _err(p: dict[str, Any], st: dict[str, Any]) -> str | None:
    m = re.search(p["error_text"], f"{st['title']} {st['text'][:400]}", re.I)
    return m.group(0) if m else None


async def t_screen(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _reach(d, p, s, say)
    exp = "the screen shows content, the app stays open, no error text"
    await _in_front(d, p, exp)
    st = await call(d.state)
    if e := _err(p, st):
        raise Fail(f"the screen shows \"{e}\"", exp, f"error text \"{e}\" on {screen_name(platforms.template(st['url']))}")
    if not st["_controls"] and len(st["text"].strip()) < 10:
        raise Fail("the screen is empty", exp, f"no controls, {len(st['text'].strip())} characters of text")
    return f"{screen_name(platforms.template(st['url']))} \"{st['title'][:60]}\", {len(st['_controls'])} controls"


async def t_health(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    mark = await call(d.mark)
    secs = await _reach(d, p, s, say)  # the app's own start time as Android measures it (our taps and waits do not count)
    say("watch the app for 2 s", call="adb logcat -b crash,system (crash / ANR of this app)")
    await asyncio.sleep(2)
    exp = f"no crash, no freeze (ANR), starts under {p['slow_s']} s"
    bad = await call(d.health, mark)
    if bad:
        raise Fail("the app crashed" if "ANR" not in bad[0] else "the app froze (not responding)", exp, " · ".join(bad)[:400])
    await _in_front(d, p, exp)
    if secs > p["slow_s"]:
        raise Fail(f"slow: {secs:.1f} s to start (limit {p['slow_s']} s)", exp, f"Android measured {secs:.2f} s")
    return f"healthy, the app started in {secs:.2f} s"


async def t_a11y(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _reach(d, p, s, say)
    ctl = (await call(d.state))["_controls"]
    small = [c for c in ctl if min(d.dp(c["bounds"][2] - c["bounds"][0]), d.dp(c["bounds"][3] - c["bounds"][1])) < p["min_touch_dp"]]
    unnamed = [c for c in ctl if c["image"] and not c["named"]]
    bad = [x for x in [f"{len(unnamed)} image button(s) without a label (TalkBack reads nothing)" if unnamed else "",
                       f"{len(small)} touch area(s) under {p['min_touch_dp']} dp: " + ", ".join(dict.fromkeys(f"\"{c['name']}\" "
                       f"{d.dp(c['bounds'][2] - c['bounds'][0]):.0f}x{d.dp(c['bounds'][3] - c['bounds'][1]):.0f} dp" for c in small[:4])) if small else ""] if x]
    if bad:
        raise Fail(bad[0][:140], f"every button and image has a label; every touch area is at least {p['min_touch_dp']} dp", " · ".join(bad))
    return f"{len(ctl)} controls named, all at least {p['min_touch_dp']} dp"


async def t_launch(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    say("stop the app and start it cold", call=f"adb shell am force-stop {p['package']}; am start -W (TotalTime)")
    secs = await call(d.home)
    exp = f"the start screen is up in under {p['launch_s']} s"
    await _in_front(d, p, exp)
    if secs > p["launch_s"]:
        raise Fail(f"slow start: {secs:.1f} s (limit {p['launch_s']} s)", exp, f"Android measured {secs:.2f} s")
    return f"started in {secs:.2f} s"


async def t_rotation(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _reach(d, p, s, say)
    mark = await call(d.mark)
    exp = "after turning the phone the app is still open, shows the screen and has not crashed"
    try:
        say("turn the phone to landscape", call='Appium POST /orientation {"orientation": "LANDSCAPE"}')
        await call(d.rotate, True)
        await call(d.settle, 4)
        await _in_front(d, p, exp)
        st = await call(d.state)
    finally:
        with contextlib.suppress(Exception):
            await call(d.rotate, False)
    bad = await call(d.health, mark)
    if bad:
        raise Fail("the app crashed when the phone turned", exp, " · ".join(bad)[:400])
    if not st["_controls"] and len(st["text"].strip()) < 10:
        raise Fail("the screen is empty in landscape", exp, "no controls, no text")
    return f"landscape: {len(st['_controls'])} controls, \"{st['title'][:50]}\""


async def t_action(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    if s.get("blocked"):
        raise Skip(f"Blocked: {s['blocked']}")
    await _reach(d, p, s, say)
    exp = s["expect"]
    want = "responds with a visible change" if exp["kind"] == "any" else A.says(exp)
    mark = await call(d.mark)
    before = await call(d.state)
    say(A.label(s["action"]), call=_how(d, s["action"]))
    try:
        await call(d.act, s["action"])
    except LookupError as e:
        raise Fail("the control is not on the screen", f"{A.label(s['action'])} on {s['screen']}", str(e), in_step=True) from None
    front, after = await call(d.after)
    if after is None:
        crash = await call(d.health, mark)
        o = {"kind": "crash"} if crash or not front else {"kind": "leaves", "to": front}
        if exp["kind"] == o["kind"] and exp.get("to") == o.get("to"):
            return A.says(o)
        raise Fail("the app crashed" if o["kind"] == "crash" else f"it {A.says(o)}", want, " · ".join(crash)[:300] if crash else A.says(o))
    o = A.outcome(before, after)
    if e := _err(p, after):
        raise Fail(f"it leads to an error (\"{e}\")", want, f"{screen_name(platforms.template(after['url']))}: \"{after['title']}\"")
    if o["kind"] == "none":
        raise Fail("it did nothing visible", want, f"no new screen, dialog, content or video change after {1.2 + 0.4:.1f} s")
    if exp["kind"] != "any" and (o["kind"] != exp["kind"] or o.get("to") != exp.get("to")):
        raise Fail(f"it {A.says(o)} instead", want, A.says(o))
    return A.says(o)


async def t_back(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _reach(d, p, s, say)
    before = await call(d.state)
    say(A.label(s["action"]), call=_how(d, s["action"]))
    try:
        await call(d.act, s["action"])
    except LookupError as e:
        raise Fail("the control is not on the screen", f"{A.label(s['action'])} on {s['screen']}", str(e), in_step=True) from None
    after = await call(d.state)
    if A.fingerprint(after) == A.fingerprint(before):
        raise Fail("it did not open another screen, so there is nothing to go back from", f"{A.label(s['action'])} opens a screen",
                   "same screen", in_step=True)
    say("press Back", call="adb shell input keyevent 4 (KEYCODE_BACK)")
    await call(d.back)
    exp = f"Back returns to {s['screen']}"
    await _in_front(d, p, exp)
    got = await call(d.state)
    # the same screen, with no more dialogs than before (its controls may differ: a player hides its own after a while)
    if platforms.template(got["url"]) != platforms.template(before["url"]) or got["dialogs"] > before["dialogs"]:
        raise Fail("Back did not return to the screen before", exp,
                   f"Back went to {screen_name(platforms.template(got['url']))} \"{got['title'][:60]}\""
                   + (" with a dialog still open" if got["dialogs"] > before["dialogs"] else ""))
    return f"Back returned to {screen_name(platforms.template(got['url']))}"


async def t_player(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    if not p["allow_playback"]:
        raise Skip("playback is not allowed for functional tests on this platform")
    await _reach(d, p, s, say)
    say(A.label(s["action"]), call=_how(d, s["action"]))
    await call(d.act, s["action"])
    say("wait for the picture to start", call="adb shell dumpsys media_session (state PLAYING, position moving)")
    first = None
    for _ in range(int(s.get("start_s", 20))):
        st, pos = await call(d.playback)
        if st == 3:  # PLAYING
            if first is None:
                first = pos
            elif pos > first + 0.5:
                break
        await asyncio.sleep(1)
    else:
        raise Fail("the video did not play", f"plays within {s.get('start_s', 20)} s", f"media session state {st}, position {pos:.1f} s")
    say("pause", call="adb shell input keyevent 127 (KEYCODE_MEDIA_PAUSE)")
    await call(d.key, "pause")
    await asyncio.sleep(1)
    st1, p1 = await call(d.playback)
    await asyncio.sleep(1)
    st2, p2 = await call(d.playback)
    if st2 != 2 or p2 - p1 > 0.3:  # PAUSED, clock stopped
        raise Fail("pause did not stop the video", "the clock stops after pause", f"state {st2}, {p1:.1f} -> {p2:.1f} s")
    say("play again", call="adb shell input keyevent 126 (KEYCODE_MEDIA_PLAY)")
    await call(d.key, "play")
    for _ in range(8):  # right after resume a stream often buffers a moment first: wait for PLAYING with the clock moving
        await asyncio.sleep(1)
        st3, p3 = await call(d.playback)
        if st3 == 3 and p3 > p2:
            break
    if st3 != 3 or p3 <= p2:
        raise Fail("resume did not restart the video", "the clock moves again", f"state {st3}, {p2:.1f} -> {p3:.1f} s")
    return f"played ({first:.1f} -> {pos:.1f} s), paused at {p2:.1f} s, resumed to {p3:.1f} s"


async def t_search(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    await _reach(d, p, s, say)
    st = await call(d.state)
    box = next((c for c in st["_controls"] if c["role"] == "input"), None)
    if not box:
        raise Fail("no search box", "a search box on the search screen", "no text field on the screen")
    say(f"search \"{s['q']}\"", call=f'tap the text field; adb shell input text "{s["q"]}"; keyevent 66 (Enter)')
    await call(d.act, {"role": "input", "name": box["name"]})
    await call(d.type, s["q"])
    await call(d.key, "enter")
    await asyncio.sleep(2)
    text = (await call(d.state))["text"]
    if s["expect_none"]:
        if re.search(r"no results?|no matches|nothing found|0 results", text, re.I):
            return "said: no results"
        raise Fail("nonsense search did not say 'no results'", "a 'no results' message", text[:150].replace("\n", " "))
    if s["expect"].lower() not in text.lower():
        raise Fail(f"\"{s['expect']}\" is not in the results", f"results include \"{s['expect']}\"", text[:200].replace("\n", " "))
    return f"results include \"{s['expect']}\""


async def t_flow(d: Droid, p: dict[str, Any], s: dict[str, Any], say: Any) -> str:
    for n, st in enumerate(s["steps"], 1):
        what = next(iter(st))
        try:
            if what == "goto":  # an app has one door: its start screen
                await _reach(d, p, {"path": []}, say)
            elif what in ("do", "click"):
                a = st["do"] if what == "do" else {"role": "button", "name": st["click"]}
                if platforms.blocked(p, a.get("name", "")):
                    raise Skip(f"step {n}: \"{a.get('name')}\" is never pressed on this platform (safety)")
                say(A.label(a), call=_how(d, a))
                await call(d.act, a)
            elif what == "expect_page":
                say(f"be on a {screen_name(st['expect_page'])} screen", call="Appium current_activity")
                await _in_front(d, p, f"a {screen_name(st['expect_page'])} screen")
                got = await call(d.state)
                tpl = platforms.template(got["url"])
                if tpl != st["expect_page"]:
                    raise Fail(f"step {n}: ended on {screen_name(tpl)}", f"the {screen_name(st['expect_page'])} screen", screen_name(tpl), in_step=True)
                if e := _err(p, got):
                    raise Fail(f"step {n}: the {screen_name(tpl)} screen shows \"{e}\"", f"a working {screen_name(tpl)} screen", got["title"], in_step=True)
            elif what == "expect_text":
                say(f"see \"{st['expect_text']}\"", call="UiAutomator2 page source (up to 8 s)")
                for _ in range(8):
                    if st["expect_text"].lower() in (await call(d.state))["text"].lower():
                        break
                    await asyncio.sleep(1)
                else:
                    raise Fail(f"step {n}: \"{st['expect_text']}\" is not on the screen", f"the screen shows \"{st['expect_text']}\"", "not found", in_step=True)
            elif what == "press":
                say(f"press {st['press']}", call=f"adb shell input keyevent ({st['press']})")
                await call(d.key, st["press"])
            elif what == "fill":
                say(f"type \"{st['value']}\" into \"{st['fill']}\"", call=f'tap "{st["fill"]}"; adb shell input text')
                await call(d.act, {"role": "input", "name": st["fill"]})
                await call(d.type, str(st["value"]))
            else:
                raise Fail(f"step {n}: {what!r} is not an app step (goto, do, click, expect_page, expect_text, press, fill)")
        except (Fail, Skip):
            raise
        except Exception as e:  # noqa: BLE001  # the step itself failed: say which one and how
            raise Fail(f"step {n} ({what} {st[what]!r}) failed", f"step {n}: {what} {st[what]!r}",
                       f"{type(e).__name__}: {str(e).splitlines()[0][:160] if str(e) else ''}", in_step=True) from None
    return f"all {len(s['steps'])} steps passed"


EXPECT = {"screen": "shows content, the app stays open, no error text", "health": "no crash, no freeze, opens in time",
          "a11y": "buttons and images are named, touch areas big enough", "launch": "starts in time", "rotation": "keeps working when turned",
          "back": "Back returns to the screen before", "player": "plays, pauses, resumes", "search": "the title is in the results",
          "flow": "every step of the journey works"}
RUN = {"screen": t_screen, "health": t_health, "a11y": t_a11y, "launch": t_launch, "rotation": t_rotation, "back": t_back,
       "tab": t_action, "card": t_action, "button": t_action, "menu_item": t_action, "filter": t_action,
       "player": t_player, "search": t_search, "flow": t_flow}


async def run_one(d: Droid, p: dict[str, Any], t: dict[str, Any], shots: Path,
                  live: Callable[[str], None] | None = None) -> dict[str, Any]:
    """One test, from the app's start screen; never raises except DeviceGone (the lane gives the test to another device)."""
    folder = shots / t["key"]
    folder.mkdir(parents=True, exist_ok=True)
    say = Steps(folder, live)
    say.page = Shot(d)
    exp = t["spec"].get("expect")
    expected = (A.says(exp) if exp["kind"] != "any" else "responds with a visible change") if isinstance(exp, dict) else EXPECT.get(t["kind"], "")
    t0, res, in_step = time.time(), {"state": "passed", "reason": "", "expected": expected, "actual": ""}, False
    mark = await call(d.mark)
    await call(d.record_start, t["key"][:8])
    try:
        res["actual"] = await asyncio.wait_for(RUN[t["kind"]](d, p, t["spec"], say), TEST_TIMEOUT_S)
    except Skip as e:
        res.update(state="skipped", reason=str(e))
    except Fail as e:
        res.update(state="failed", reason=e.reason, expected=e.expected or res["expected"], actual=e.actual)
        in_step = e.in_step
    except asyncio.TimeoutError:
        res.update(state="failed", reason=f"took longer than {TEST_TIMEOUT_S} s")
    except Exception as e:  # noqa: BLE001  # our side broke (Appium, adb): an error, not the app's fault
        if d.serial not in await call(devices):
            raise DeviceGone(f"{d.serial} went offline during \"{t['name']}\"") from None
        res.update(state="error", reason=f"{type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
    if res["state"] in ("passed", "failed") and t["kind"] not in ("health", "rotation"):  # a crash anywhere in the test fails it
        with contextlib.suppress(Exception):
            if bad := await call(d.health, mark):
                res.update(state="failed", reason="the app crashed during the test" if "ANR" not in bad[0] else "the app froze during the test",
                           actual=" · ".join(bad)[:400])
    steps = await say.finish(res["state"], res["expected"], res["actual"] or res["reason"], in_step)
    bad_end = res["state"] in ("failed", "error")
    shot = video = log = None
    with contextlib.suppress(Exception):
        if bad_end:
            shot = shots / f"{t['key']}.jpg"
            await call(d.picture, shot)
    with contextlib.suppress(Exception):
        video = await call(d.record_stop, folder / "failure.mp4" if bad_end else None)
    with contextlib.suppress(Exception):
        if bad_end:  # the app's own log lines of this test (secrets hidden)
            log = folder / "device.log"
            log.write_text("\n".join(await call(d.logs, mark)) + "\n", encoding="utf-8")
    say.log.append(f"{time.strftime('%H:%M:%S')}  {res['state'].upper()}{': ' + res['reason'] if res['reason'] else ''}")
    if live:
        live(f"{res['state'].upper()}{': ' + res['reason'] if res['reason'] else ''}")
    return {**res, "log": say.log, "steps": steps, "seconds": round(time.time() - t0, 1), "device": d.serial,
            "shot": str(shot) if shot and shot.exists() else None, "video": str(video) if video else None,
            "device_log": str(log) if log and log.exists() else None}


async def execute(p: dict[str, Any], tests: list[dict[str, Any]], serials: list[str], shots: Path,
                  on_result: Callable[[dict[str, Any], dict[str, Any]], Awaitable[None] | None],
                  cancelled: Callable[[], bool], say: Callable[[str], None] | None = None) -> int:
    """Run every test on up to `parallel` devices sharing one list; returns how many devices ran."""
    shots.mkdir(parents=True, exist_ok=True)
    todo = deque(tests)
    lanes = max(1, min(p["parallel"], len(serials), len(tests)))
    playing = asyncio.Semaphore(int((p.get("player") or {}).get("max_at_once", 1)))

    async def out(t: dict[str, Any], r: dict[str, Any]) -> None:
        x = on_result(t, r)
        if asyncio.iscoroutine(x):
            await x

    async def lane(n: int, serial: str) -> None:
        tell = (lambda m: say(f"[device {n}] {m}")) if say else (lambda m: None)  # noqa: E731
        d = Droid(p, serial, n, shots / f"live-{n}.jpg")
        try:
            await call(d.start)
        except Exception as e:  # noqa: BLE001
            tell(f"could not start on {serial}: {type(e).__name__}: {str(e)[:160]}")
            return
        tell(f"{serial} ready")
        try:
            while todo:
                t = todo.popleft()
                if cancelled():
                    await out(t, {"state": "skipped", "reason": "aborted before it ran", "expected": "", "actual": "", "log": [], "shot": None, "seconds": 0})
                    continue
                tell(f"START {t['name']}")
                try:
                    async with playing if t["kind"] == "player" else contextlib.nullcontext():
                        r = await run_one(d, p, t, shots, live=lambda m: tell(f"  {m}"))
                except DeviceGone as e:
                    tell(f"device gone: {e}; its tests go to the other devices")
                    todo.appendleft(t)
                    return
                if r["state"] == "error":  # the session may be broken: the next test gets a new one (recovery)
                    try:
                        await call(d.restart)
                    except Exception as e:  # noqa: BLE001
                        await out(t, r)
                        tell(f"could not restart: {type(e).__name__}; this device stops")
                        return
                await out(t, r)
        finally:
            await call(d.stop)

    await asyncio.gather(*(lane(n + 1, s) for n, s in enumerate(serials[:lanes])))
    while todo:  # every device is gone: say so for each test left, never drop it silently
        await out(todo.popleft(), {"state": "error", "reason": "no device left to run it (all went offline)", "expected": "", "actual": "",
                                   "log": [], "shot": None, "seconds": 0})
    return lanes


# ---- one run (Discover / Fill gaps / Run tests), called by funtest.cli -------------------------------------------------
async def run(rid: int, r: dict[str, Any], p: dict[str, Any], shots: Path, say: Callable[[str], None]) -> str:
    from funtest import apk, crawl as web_crawl, droid_crawl

    serials = online(p)
    if not serials:
        note = ("no device: start the Android emulator" + (" or connect a phone" if p.get("real_devices") else "")
                + " (adb devices shows none this platform may use)")
        store.update(rid, state="error", note=note, ended_at=NOW())
        say(f"not run: {note}")
        return "error"
    with contextlib.suppress(Exception):
        store.update(rid, app_version=apk.installed_version(serials[0], p["package"]))
    if not any(apk.installed_version(s, p["package"]) for s in serials[:1]):
        note = f"{p['package']} is not installed on {serials[0]}: install the APK first (Functional Tests > the app card > Install)"
        store.update(rid, state="error", note=note, ended_at=NOW())
        say(f"not run: {note}")
        return "error"
    cancelled = lambda: bool((store.run(rid) or {}).get("cancel"))  # noqa: E731
    lanes = min(p["parallel"], len(serials))
    if r["kind"] == "discover":
        say(f"Discover {p['title']}: up to {lanes} device(s) ({', '.join(serials[:lanes])}), {p['max_pages']} screens, "
            f"{p['max_depth']} taps deep, {p['max_actions']} controls, {p['max_minutes']} min")
        c = await droid_crawl.crawl(p, serials, shots, say, cancelled)
        store.save_map(rid, c.screens, c.actions)
        store.save_pages(rid, c.pages)
        found = generate(p, c.pages, c.actions) + [user_journey(p["name"], j) for j in store.user_journeys(p["name"])]
        n = store.save_tests(p["name"], found)
        bad = sum(1 for pg in c.pages if pg.get("error"))
        note = (f"{len(c.pages)} screens ({bad} with an error or crash), {c.pressed} controls tried, "
                f"{n['tests']} test cases ({n['new']} new, {n['retired']} retired)")
        store.update(rid, state="aborted" if cancelled() else "passed", total=len(c.pages), done=len(c.pages), note=note, ended_at=NOW(), lanes=lanes)
        say(note)
        return "passed"
    keys = r["test_keys"]
    if r["kind"] == "gaps":
        disc, pages0, _, acts0 = store.last_map(p["name"])
        seed = web_crawl.gap_seed(p, pages0, acts0) if disc else None
        if not seed or not seed["tasks"]:
            note = "no gaps: everything the last Discover found was tried" if disc else "no Discover yet: run Discover first"
            store.update(rid, state="passed" if disc else "error", note=note, ended_at=NOW())
            say(note)
            return "passed" if disc else "error"
        for t in seed["tasks"]:  # an app task is "start the app, then these taps": its screen comes from the path
            t["url"] = p["base_url"] + "/"
        say(f"Fill gaps of Discover #{disc}: {len(seed['tasks'])} screens left, up to {lanes} device(s)")
        c = await droid_crawl.crawl(p, serials, shots, say, cancelled, seed)
        store.save_map(rid, c.screens, c.actions)
        store.save_pages(rid, c.pages)
        found = generate(p, c.pages, c.actions)
        store.save_tests(p["name"], found, retire=False)
        keys = [t["key"] for t in found]
        store.update(rid, test_keys=Jsonb(keys))
    todo = store.tests(p["name"], keys)
    store.update(rid, total=len(todo))
    say(f"Run {len(todo)} test cases on {p['title']}, up to {lanes} device(s) at once")

    def on_result(t: dict[str, Any], res: dict[str, Any]) -> None:
        store.add_result(rid, t, res)
        say(f"  {res['state'].upper():7} {t['name']}{' · ' + res['reason'] if res['reason'] else ''}")
    used = await execute(p, todo, serials, shots, on_result, cancelled, say)
    row = store.run(rid)
    final = "aborted" if row["cancel"] else "failed" if row["failed"] or row["errors"] else "passed"
    store.update(rid, state=final, lanes=used, ended_at=NOW(),
                 note=f"{row['passed']} passed, {row['failed']} failed, {row['errors']} could not run, {row['skipped']} skipped")
    say(f"run {rid}: {final.upper()} · {row['passed']} passed, {row['failed']} failed, {row['errors']} errors, {row['skipped']} skipped")
    return final
