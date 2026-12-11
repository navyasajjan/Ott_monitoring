"""Discover on an Android app (D-144): the web explorer's rules (crawl.py) on a device.

The shared parts come from crawl.Crawl unchanged: one task list for every device, a control is claimed before it is
pressed (never twice, header / tab-bar controls once for the whole app), budgets (controls, per screen, depth,
minutes), never-press words recorded as Blocked, forms never filled. What differs on a phone:
- a task is "start the app, then do these taps" (an app has no addresses to open);
- every new screen is a "page" (its id is its screen class + fingerprint), so Screen Health and coverage list screens;
- a content card is any item of a list of the same kind (one test per kind of card, as on the web);
- a tap that leaves the app (a browser, the store) is recorded as "opens another app" and the app is started again;
  a crash is recorded as "closes the app" with its log lines.
Lanes are devices (the platform's `devices`, or every emulator adb sees), each with its own Appium session."""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from typing import Any, Callable

from funtest import actions as A
from funtest import platforms
from funtest.crawl import Crawl, claim_key
from funtest.droid import DeviceGone, Droid

call = asyncio.to_thread


def screen_url(p: dict[str, Any], state: dict[str, Any], fp: str) -> str:
    """app://<package>/<screen class>?s=<fingerprint>: one "page" per screen; its type is the screen class."""
    return f"{state['url']}?s={fp}"


def card_key(tpl: str, a: dict[str, Any]) -> tuple[Any, ...]:
    return ("card", tpl, a["to"])


class DroidCrawl(Crawl):
    def __init__(self, p: dict[str, Any], shots: Path, say: Callable[[str], None], cancelled: Callable[[], bool],
                 seed: dict[str, Any] | None = None) -> None:
        start = {"urls": set(), "claimed": set(), "tasks": [{"url": p["base_url"] + "/", "path": [], "depth": 0}]}
        super().__init__(p, shots, say, cancelled, seed or start)
        self.fps: set[str] = set()

    def out_of_budget(self) -> str | None:
        why = super().out_of_budget()
        if not why and len(self.pages) >= self.p["max_pages"]:
            return f"screen budget ({self.p['max_pages']}) used"
        return why

    async def worker(self, n: int, serial: str) -> None:  # type: ignore[override]
        tell = lambda m: self.say(f"[device {n}] {m}")  # noqa: E731
        d = Droid(self.p, serial, n, self.shots / f"live-{n}.jpg")
        try:
            await call(d.start)
        except Exception as e:  # noqa: BLE001
            tell(f"could not start on {serial}: {type(e).__name__}: {str(e)[:160]}")
            return
        tell(f"{serial} ready (screen {d.dims[0]}x{d.dims[1]}, start screen {d.launch})")
        try:
            while not self.out_of_budget():
                if not self.queue:
                    if not self.active:
                        return
                    await asyncio.sleep(0.2)
                    continue
                task = self.queue.popleft()
                self.active += 1
                try:
                    await self.expand(d, task, n)
                except DeviceGone as e:
                    tell(f"device gone: {e}; its task goes back to the list")
                    self.queue.appendleft(task)
                    return
                except Exception as e:  # noqa: BLE001  # this task failed: note it, new session, next task
                    tell(f"task failed: {type(e).__name__}: {str(e).splitlines()[0][:150] if str(e) else ''}")
                    try:
                        await call(d.restart)
                    except DeviceGone:
                        return
                finally:
                    self.active -= 1
        finally:
            await call(d.stop)

    async def reach(self, d: Droid, task: dict[str, Any]) -> dict[str, Any]:  # type: ignore[override]
        await call(d.home)
        for a in task["path"]:
            await call(d.act, a)
        st = (await call(d.after))[1] if task["path"] else None  # the layout the last tap waited for (see Droid.after)
        return st or await call(d.state)

    async def expand(self, d: Droid, task: dict[str, Any], n: int) -> None:  # type: ignore[override]
        p, say = self.p, lambda m: self.say(f"[device {n}] {m}")
        where = "start" + "".join(f" > {A.label(a)}" for a in task["path"])
        say(f"open {where}")
        mark = await call(d.mark)
        t0 = time.time()
        try:
            st = await self.reach(d, task)
        except LookupError as e:
            say(f"could not reach {where}: {e}")
            return
        secs = round(time.time() - t0, 1)
        fp = A.fingerprint(st)
        url = screen_url(p, st, fp)
        if task.get("gap"):  # Fill gaps: a known screen, only its controls not tried yet
            await self.try_controls(d, task, st, fp, url, n)
            return
        if fp in self.fps or not self.claim(("screen", fp)):
            say(f"already explored this kind of screen ({where})")
            return
        self.fps.add(fp)
        crashes = await call(d.health, mark)
        shot = self.shots / f"page-{len(self.pages) + 1}.jpg"
        await call(d.picture, shot)
        ctl = st["_controls"]
        err = re.search(p["error_text"], f"{st['title']} {st['text'][:400]}", re.I)
        page = {"url": url, "final_url": url, "status": None, "depth": task["depth"], "shot": str(shot) if shot.exists() else None,
                "title": st["title"], "template": platforms.template(url), "activity": st["url"].rsplit("/", 1)[-1], "path": task["path"],
                "links": [], "buttons": [{"name": c["name"], "in_form": c["in_form"], "in_nav": c["in_nav"]} for c in ctl if not c["card"]],
                "inputs": [{"name": c["name"], "type": "text", "required": False} for c in ctl if c["role"] == "input"], "forms": [],
                "search": any(c["role"] == "input" for c in ctl), "video": bool(st["videos"]), "text": st["text"][:2000],
                "error": bool(err) or bool(crashes), "load_s": secs, "crashes": crashes,
                "unnamed": sum(1 for c in ctl if c["image"] and not c["named"]),
                "small_targets": sum(1 for c in ctl if min(d.dp(c["bounds"][2] - c["bounds"][0]), d.dp(c["bounds"][3] - c["bounds"][1])) < p["min_touch_dp"]),
                "no_alt": 0, "unlabeled": 0, "js_errors": crashes, "bad_requests": [], "broken_images": []}
        self.pages.append(page)
        say(f"screen {len(self.pages)}: {page['activity']} \"{st['title'][:40]}\" · {len(ctl)} controls" + (" · CRASH" if crashes else ""))
        self.screens.append({"fp": fp, "url": url, "template": page["template"], "path": task["path"], "depth": task["depth"],
                             "title": st["title"], "controls": len(ctl), "browser": n})
        await self.try_controls(d, task, st, fp, url, n)

    async def try_controls(self, d: Droid, task: dict[str, Any], st: dict[str, Any], fp: str, url: str, n: int) -> None:  # type: ignore[override]
        p, say = self.p, lambda m: self.say(f"[device {n}] {m}")
        here = platforms.template(url)
        on_screen, cur = 0, fp
        for a in st["_controls"]:
            k = card_key(here, a) if a["card"] else claim_key(here, a)
            if not self.claim(k):
                continue
            if platforms.skipped(p, a["name"]):
                continue
            rec = lambda status, o=None, reason="", secs=0.0, to_fp=None: self.actions.append(  # noqa: E731
                self.record_at(url, task, fp, n, a, status, o, reason, secs, to_fp))
            if platforms.blocked(p, a["name"]):
                rec("blocked", reason="never pressed on this platform (safety)")
                continue
            if a["in_form"] and p["forms"] != "validate":
                rec("blocked", reason="forms are not filled on this platform")
                continue
            if self.pressed >= p["max_actions"] or on_screen >= p["max_screen_actions"] or self.out_of_budget():
                rec("budget", reason="not tried: exploring budget used")
                continue
            self.pressed += 1
            on_screen += 1
            t0 = time.time()
            try:
                if cur != fp:
                    again = await self.reach(d, task)
                    if A.fingerprint(again) != fp:
                        rec("failed", reason="the screen looked different when reached again", secs=time.time() - t0)
                        continue
                    cur = fp
                say(f"{A.label(a)} on {here}")
                mark = await call(d.mark)
                before = await call(d.state)
                await call(d.act, a)
                front, after = await call(d.after)
            except DeviceGone:
                raise
            except Exception as e:  # noqa: BLE001  # the control broke or hung: it fails alone
                msg = f"{type(e).__name__}: {str(e).splitlines()[0][:150] if str(e) else ''}"
                say(f"  FAILED: {msg}")
                rec("failed", reason=msg, secs=time.time() - t0)
                cur = None
                continue
            if after is None:  # left the app, or it closed
                crash = await call(d.health, mark)
                o = {"kind": "crash"} if crash or not front else {"kind": "leaves", "to": front}
                say(f"  -> {A.says(o)}" + (f": {crash[0]}" if crash else ""))
                rec("done", o, reason="; ".join(crash)[:300], secs=time.time() - t0)
                cur = None
                continue
            o = A.outcome(before, after)
            to_fp = A.fingerprint(after)
            say(f"  -> {A.says(o)}")
            rec("done", o, secs=time.time() - t0, to_fp=to_fp)
            if o["kind"] != "none":
                cur = None
                if task["depth"] + 1 <= p["max_depth"] and to_fp not in self.fps:
                    self.queue.append({"url": task["url"], "path": [*task["path"], A.key(a)], "depth": task["depth"] + 1})

    def record_at(self, url: str, task: dict[str, Any], fp: str, n: int, a: dict[str, Any], status: str, o: dict[str, Any] | None,
                  reason: str = "", secs: float = 0, to_fp: str | None = None) -> dict[str, Any]:
        """crawl.record with the screen's own id (an app task's url is only the app)."""
        r = self.record({**task, "url": url}, fp, n, a, status, o, reason, secs, to_fp, card=a["card"])
        return r


async def crawl(p: dict[str, Any], serials: list[str], shots: Path, say: Callable[[str], None],
                cancelled: Callable[[], bool] = lambda: False, seed: dict[str, Any] | None = None) -> DroidCrawl:
    shots.mkdir(parents=True, exist_ok=True)
    c = DroidCrawl(p, shots, say, cancelled, seed)
    await asyncio.gather(*(c.worker(n + 1, s) for n, s in enumerate(serials[:p["parallel"]])))
    why = c.out_of_budget()
    say(f"Discover ended{': ' + why if why else ''}: {len(c.pages)} screens, {c.pressed} controls pressed, "
        f"{sum(a['status'] == 'blocked' for a in c.actions)} blocked, {sum(a['status'] == 'failed' for a in c.actions)} failed, "
        f"{c.duplicates} repeats avoided")
    return c
