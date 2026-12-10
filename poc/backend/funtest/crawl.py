"""Recursive Discover (D-138): use the platform like a viewer, with up to `parallel` browsers sharing one task list.

A task is "open this address, then do these actions" (a page, or a screen inside a page such as an open menu). Each
browser takes the next task, records the page (its facts feed the per-page checks), then tries every eligible control
once: it notes what the control did (another page, a dialog, a section, new content, nothing) and queues any new
screen or page it led to, so screens behind menus, tabs and filters are explored too.

No double work and no endless exploring:
- a screen (page type + open parts + controls, content ignored) is explored once; a control is claimed before it is
  pressed, so two browsers never press the same one: header / menu controls once for the whole site, the others once
  per page type (a control already tried is not tried again on another tab or menu of the same page);
- at most `per_template` pages per page type, `max_depth` steps from the start, `max_actions` presses,
  `max_screen_actions` per screen and `max_minutes` in all;
- a loop (A -> B -> A) ends because A is already known.
Safety: never-click words are recorded as Blocked and never pressed; forms only where `forms: validate`; never-open
addresses are not queued; a control that hangs or breaks the page fails alone (new page, next task)."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

from funtest import actions as A
from funtest import platforms, session
from funtest.driver import Driver, WebDriver
from funtest.explore import norm, page_facts, watch


class Crawl:
    def __init__(self, p: dict[str, Any], shots: Path, say: Callable[[str], None], cancelled: Callable[[], bool],
                 seed: dict[str, Any] | None = None) -> None:
        self.p, self.shots, self.say, self.cancelled = p, shots, say, cancelled
        self.host = urlsplit(p["base_url"]).netloc
        self.queue: deque[dict[str, Any]] = deque()
        self.seen_urls: set[str] = set()
        self.per_type: dict[str, int] = {}
        self.screens_seen: set[str] = set()
        self.claimed: set[Any] = set()
        self.pages: list[dict[str, Any]] = []
        self.screens: list[dict[str, Any]] = []
        self.actions: list[dict[str, Any]] = []
        self.pressed = 0
        self.duplicates = 0  # controls / screens another browser (or an earlier step) already took
        self.active = 0
        self.deadline = time.time() + 60 * float(p["max_minutes"])
        if seed:  # Fill gaps: only what the last Discover left, nothing it already did
            self.seen_urls |= seed["urls"]
            self.claimed |= seed["claimed"]
            self.queue.extend(seed["tasks"])
            return
        for s in p["start"]:
            self.add_page(urljoin(p["base_url"] + "/", s.lstrip("/")), 0)

    # ---- the shared task list ------------------------------------------------------------------------------------
    def add_page(self, url: str, depth: int) -> None:
        n = norm(url)
        if (urlsplit(n).netloc != self.host or n in self.seen_urls or depth > self.p["max_depth"]
                or platforms.blocked_url(self.p, n)):
            return
        self.seen_urls.add(n)
        self.queue.append({"url": n, "path": [], "depth": depth})

    def out_of_budget(self) -> str | None:
        if self.cancelled():
            return "stopped"
        if time.time() > self.deadline:
            return f"time budget ({self.p['max_minutes']} min) used"
        if len(self.pages) >= self.p["max_pages"] and not any(t["path"] for t in self.queue):
            return f"page budget ({self.p['max_pages']}) used"
        return None

    def claim(self, k: Any) -> bool:
        """True for the first browser to ask; everyone else skips it (no double work)."""
        if k in self.claimed:
            self.duplicates += 1
            return False
        self.claimed.add(k)
        return True

    # ---- one browser --------------------------------------------------------------------------------------------
    async def worker(self, n: int, browser: Any) -> None:
        ctx = await session.new_context(browser, self.p, n)
        try:
            while not self.out_of_budget():
                if not self.queue:
                    if not self.active:
                        return
                    await asyncio.sleep(0.2)  # another browser may still add tasks
                    continue
                task = self.queue.popleft()
                if not task["path"] and not task.get("gap"):  # a page: at most per_template of each page type
                    kind = platforms.template(task["url"])
                    if self.per_type.get(kind, 0) >= self.p["per_template"] or len(self.pages) >= self.p["max_pages"]:
                        continue
                    self.per_type[kind] = self.per_type.get(kind, 0) + 1
                self.active += 1
                try:
                    await self.expand(ctx, task, n)
                except Exception as e:  # noqa: BLE001  # this task failed: note it, fresh context, next task
                    self.say(f"[browser {n}] task failed: {type(e).__name__}: {str(e).splitlines()[0][:150] if str(e) else ''}")
                    await session.close(ctx)
                    ctx = await session.new_context(browser, self.p, n)
                finally:
                    self.active -= 1
        finally:
            await session.close(ctx)

    async def reach(self, dev: Driver, task: dict[str, Any]) -> int | None:
        """Open the task's address and redo its actions; returns the page status."""
        status = await dev.open(task["url"])
        for a in task["path"]:
            await dev.act(a)
        return status

    async def expand(self, ctx: Any, task: dict[str, Any], n: int) -> None:
        p, say = self.p, lambda m: self.say(f"[browser {n}] {m}")
        page = await session.new_page(ctx)
        seen_now = watch(page, p)
        where = platforms.template(task["url"]) + "".join(f" > {A.label(a)}" for a in task["path"])
        say(f"open {task['url']}" + "".join(f" > {A.label(a)}" for a in task["path"]))
        try:
            t0 = time.time()
            try:
                status = await self.reach(WebDriver(page), task)
            except Exception as e:  # noqa: BLE001
                if not task["path"] and not task.get("gap"):
                    self.pages.append({"url": task["url"], "final_url": task["url"], "status": None, "depth": task["depth"], "shot": None,
                                       "title": "", "links": [], "buttons": [], "inputs": [], "forms": [], "search": False, "video": False,
                                       "text": "", "error": True, "template": platforms.template(task["url"]),
                                       "open_error": f"{type(e).__name__}: {str(e)[:200]}"})
                say(f"could not open {where}: {type(e).__name__}")
                return
            if not task["path"] and not task.get("gap"):  # Fill gaps reopens known pages only to reach their controls
                facts = {**await page_facts(page, p), **seen_now, "load_s": round(time.time() - t0, 1), "template": platforms.template(task["url"])}
                shot = self.shots / f"page-{len(self.pages) + 1}.png"
                with contextlib.suppress(Exception):
                    await page.screenshot(path=str(shot))
                self.pages.append({"url": task["url"], "final_url": norm(page.url), "status": status,
                                   "depth": task["depth"], "shot": str(shot) if shot.exists() else None, **facts})
                say(f"page {len(self.pages)}: {task['url']} · {status or '?'}" + (" · ERROR TEXT" if facts["error"] else ""))
                for ln in facts["links"]:  # always: two pages of one kind have different links (level 1 -> level 2)
                    self.add_page(ln["href"], task["depth"] + 1)
            state = await WebDriver(page).state()
            fp = A.fingerprint(state)
            if not task.get("gap") and not self.claim(("screen", fp)):
                say(f"already explored this kind of screen ({where})")
                return
            self.screens.append({"fp": fp, "url": task["url"], "template": platforms.template(task["url"]), "path": task["path"],
                                 "depth": task["depth"], "title": state["title"], "controls": len(state["controls"]), "browser": n})
            page = await self.try_controls(ctx, page, task, fp, n)
        finally:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(page.close(), 5)

    async def try_controls(self, ctx: Any, page: Any, task: dict[str, Any], fp: str, n: int) -> Any:
        """Press each eligible control once; returns the page now open (it may have been reopened)."""
        p, say = self.p, lambda m: self.say(f"[browser {n}] {m}")
        here = platforms.template(task["url"])
        dev = WebDriver(page)
        cands = await dev.controls()
        for a in (c for c in cands if c["role"] == "link"):  # links: new pages to open (cards: one test per card type)
            self.add_page(a["href"], task["depth"] + 1)
            to = platforms.template(a["href"])
            if a["card"] and urlsplit(a["href"]).netloc == self.host and self.claim(("card", here, to)):
                self.actions.append(self.record(task, fp, n, {"role": "card", "name": a["name"], "to": to}, "done",
                                                {"kind": "navigates", "to": to}, card=True))
        on_screen = 0
        cur: str | None = fp  # which screen the page shows now (None = changed: reload before the next control)
        for a in (c for c in cands if c["role"] != "link"):
            # header / menu controls once for the site; others once per page type (not again on each open tab / menu of it)
            k = claim_key(here, a)
            if not self.claim(k):
                continue
            if platforms.skipped(p, a["name"]):
                continue
            if platforms.blocked(p, a["name"]) or platforms.blocked(p, a.get("label") or ""):
                self.actions.append(self.record(task, fp, n, a, "blocked", None, reason="never pressed on this platform (safety)"))
                continue
            if a["in_form"] and p["forms"] != "validate":
                self.actions.append(self.record(task, fp, n, a, "blocked", None, reason="forms are not filled on this platform"))
                continue
            if self.pressed >= p["max_actions"] or on_screen >= p["max_screen_actions"] or self.out_of_budget():
                self.actions.append(self.record(task, fp, n, a, "budget", None, reason="not tried: exploring budget used"))
                continue
            self.pressed += 1
            on_screen += 1
            t0 = time.time()
            try:
                if cur != fp:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(page.close(), 5)
                    page = await session.new_page(ctx)
                    dev = WebDriver(page)
                    await self.reach(dev, task)
                    cur = fp
                say(f"{A.label(a)} on {here}")
                before = await dev.state()
                await dev.act(a)
                after = await dev.state()
            except Exception as e:  # noqa: BLE001  # the control broke or hung: it fails alone, the page is reopened
                msg = f"{type(e).__name__}: {str(e).splitlines()[0][:150] if str(e) else ''}"
                say(f"  FAILED: {msg}")
                self.actions.append(self.record(task, fp, n, a, "failed", None, reason=msg, secs=time.time() - t0))
                cur = None
                continue
            o = A.outcome(before, after)
            say(f"  -> {A.says(o)}")
            self.actions.append(self.record(task, fp, n, a, "done", o, secs=time.time() - t0, to_fp=A.fingerprint(after)))
            if o["kind"] == "navigates":
                self.add_page(after["url"], task["depth"] + 1)
                cur = None
            elif o["kind"] != "none":
                if task["depth"] + 1 <= p["max_depth"] and A.fingerprint(after) not in {s["fp"] for s in self.screens}:
                    self.queue.append({"url": task["url"], "path": [*task["path"], A.key(a)], "depth": task["depth"] + 1})
                cur = None
        return page

    def record(self, task: dict[str, Any], fp: str, n: int, a: dict[str, Any], status: str, o: dict[str, Any] | None,
               reason: str = "", secs: float = 0, to_fp: str | None = None, card: bool = False) -> dict[str, Any]:
        return {"from_fp": fp, "url": task["url"], "template": platforms.template(task["url"]), "path": task["path"], "action": A.key(a),
                "label": A.label({**a, "card": card or a.get("card")}), "in_nav": bool(a.get("in_nav")), "card": card, "status": status,
                "outcome": o, "reason": reason, "seconds": round(secs, 1), "to_fp": to_fp, "browser": n}


def claim_key(template: str, a: dict[str, Any]) -> tuple[Any, ...]:
    return (a["role"], a["name"], a.get("value")) if a.get("in_nav") else (template, a["role"], a["name"], a.get("value"))


def gap_seed(p: dict[str, Any], pages: list[dict[str, Any]], actions: list[dict[str, Any]]) -> dict[str, Any]:
    """What a Discover left (D-138): screens with controls it did not try (budget), and page types it saw links to but
    never opened. Everything it did try is pre-claimed, so Fill gaps never repeats it."""
    claimed: set[Any] = set()
    tasks: list[dict[str, Any]] = []
    for a in actions:
        act = a["action"]
        if act["role"] == "card":
            claimed.add(("card", a["template"], act["to"]))
        elif a["status"] != "budget":
            claimed.add(claim_key(a["template"], {**act, "in_nav": a["in_nav"]}))
    for (url, path) in dict.fromkeys((a["url"], A.json_key(a["path"])) for a in actions if a["status"] == "budget"):
        tasks.append({"url": url, "path": A.from_json_key(path), "depth": 1, "gap": True})
    urls = {norm(x["url"]) for x in pages}
    seen_types = {x.get("template") or platforms.template(x["url"]) for x in pages}
    host = urlsplit(p["base_url"]).netloc
    for x in pages:
        for ln in (x.get("facts") or x).get("links") or []:
            n = norm(ln["href"])
            if (urlsplit(n).netloc == host and n not in urls and platforms.template(n) not in seen_types
                    and not platforms.blocked_url(p, n)):
                urls.add(n)
                seen_types.add(platforms.template(n))  # one page of each new type is enough to start
                tasks.append({"url": n, "path": [], "depth": 1, "new_type": True})
    return {"urls": {norm(x["url"]) for x in pages}, "claimed": claimed, "tasks": tasks}


async def crawl(browser: Any, p: dict[str, Any], shots: Path, say: Callable[[str], None],
                cancelled: Callable[[], bool] = lambda: False, seed: dict[str, Any] | None = None) -> Crawl:
    shots.mkdir(parents=True, exist_ok=True)
    c = Crawl(p, shots, say, cancelled, seed)
    await asyncio.gather(*(c.worker(n + 1, browser) for n in range(p["parallel"])))
    why = c.out_of_budget()
    say(f"Discover ended{': ' + why if why else ''}: {len(c.pages)} pages, {len(c.screens)} screens, {c.pressed} controls pressed, "
        f"{sum(a['status'] == 'blocked' for a in c.actions)} blocked, {sum(a['status'] == 'failed' for a in c.actions)} failed, "
        f"{c.duplicates} repeats avoided")
    return c
