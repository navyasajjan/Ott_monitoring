"""One isolated browser context per lane (D-134): the platform's saved login read only, addresses that match
block_url never opened, and the built-in demo site served from funtest/demo/ (no network)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from funtest import platforms

DEMO = Path(__file__).parent / "demo"


def demo_page(path: str) -> tuple[int, str]:
    """The demo site's page for a path: (status, html); unknown paths are a real 404."""
    name = "index.html" if path in ("", "/") else path.lstrip("/")
    if not name.endswith(".html"):
        name += ".html"
    f = (DEMO / name).resolve()
    status = 200 if f.is_file() and DEMO.resolve() in f.parents and not f.name.startswith("_") else 404  # never outside demo/
    html = (f if status == 200 else DEMO / "404.html").read_text(encoding="utf-8")
    return status, html.replace("<!--NAV-->", (DEMO / "_nav.html").read_text(encoding="utf-8"))


# a red dot that follows the mouse (bigger on a click) and an outline on the field being typed in, drawn only in our
# own browser so the live screens show what the test is doing; outside <body>, so page-text checks never see it
CURSOR_JS = r"""(() => { if (window.__ftCursor) return; window.__ftCursor = 1;
  const add = () => { if (!document.documentElement) return setTimeout(add, 50);
    const d = document.createElement('div');
    d.style.cssText = 'position:fixed;left:-40px;top:-40px;width:18px;height:18px;margin:-9px 0 0 -9px;border-radius:50%;' +
      'background:rgba(255,40,40,.85);border:2px solid #fff;box-shadow:0 0 6px #000;z-index:2147483647;pointer-events:none;transition:transform .15s';
    document.documentElement.appendChild(d);
    addEventListener('mousemove', (e) => { d.style.left = e.clientX + 'px'; d.style.top = e.clientY + 'px'; }, true);
    addEventListener('mousedown', () => { d.style.transform = 'scale(2.2)'; setTimeout(() => { d.style.transform = ''; }, 300); }, true);
    addEventListener('focusin', (e) => { const t = e.target; if (t && t.style && /INPUT|TEXTAREA|SELECT/.test(t.tagName)) t.style.outline = '3px solid rgba(255,40,40,.9)'; }, true);
    addEventListener('focusout', (e) => { const t = e.target; if (t && t.style) t.style.outline = ''; }, true);
  };
  add(); })();"""

LIVE: dict[int, Any] = {}  # browser number -> its context, for the live screens


NEW_PAGE_S = 20  # Chrome sometimes never answers "open a tab" (seen 2026-12-10): give up and use a fresh browser


async def new_page(ctx: Any) -> Any:
    """A new tab, or RuntimeError after NEW_PAGE_S (the caller then replaces the browser context)."""
    try:
        return await asyncio.wait_for(ctx.new_page(), NEW_PAGE_S)
    except asyncio.TimeoutError:
        raise RuntimeError(f"the browser did not open a new tab within {NEW_PAGE_S} s") from None


async def close(ctx: Any) -> None:
    """Close a browser context without ever waiting forever on a stuck one."""
    with contextlib.suppress(Exception):
        await asyncio.wait_for(ctx.close(), 10)


WATCH_FRESH_S = 4  # the dashboard refreshes runs/funtest/<run>/watching while a live stream is open


def _write(f: Path, data: bytes) -> None:
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(data)
    try:
        os.replace(tmp, f)
    except OSError:  # Windows: the API is reading it right now
        f.write_bytes(data)


class Screencast:
    """Live video of each browser (D-140): Chrome's own screencast (CDP Page.startScreencast) sends a frame each time
    the page paints; each frame replaces live-<n>.jpg, which the API streams to the dashboard. Only while someone is
    watching (the API touches the 'watching' file), so it costs nothing when nobody looks."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.on: dict[int, tuple[Any, Any]] = {}   # browser -> (page, CDP session)
        self.last: dict[int, float] = {}           # browser -> when its last frame came

    def watching(self) -> bool:
        f = self.folder / "watching"
        return f.exists() and time.time() - f.stat().st_mtime < WATCH_FRESH_S

    async def tick(self) -> None:
        want = self.watching()
        for lane, ctx in list(LIVE.items()):
            pages = [pg for pg in ctx.pages if not pg.is_closed()]
            cur = pages[-1] if pages else None
            have = self.on.get(lane)
            if have and (not want or have[0] is not cur or have[0].is_closed()):
                await self.stop(lane)
            if want and cur is not None and lane not in self.on:
                with contextlib.suppress(Exception):  # a tab that is closing or busy must never stall the pictures
                    cdp = await asyncio.wait_for(ctx.new_cdp_session(cur), 3)
                    cdp.on("Page.screencastFrame", lambda ev, lane=lane, cdp=cdp: asyncio.ensure_future(self.frame(lane, cdp, ev)))
                    await asyncio.wait_for(cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 55, "maxWidth": 960, "maxHeight": 600}), 3)
                    self.on[lane] = (cur, cdp)

    async def frame(self, lane: int, cdp: Any, ev: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            _write(self.folder / f"live-{lane}.jpg", base64.b64decode(ev["data"]))
            self.last[lane] = time.time()
            await asyncio.wait_for(cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]}), 3)

    async def stop(self, lane: int) -> None:
        page, cdp = self.on.pop(lane)
        with contextlib.suppress(Exception):
            if not page.is_closed():
                await asyncio.wait_for(cdp.send("Page.stopScreencast"), 3)
            await asyncio.wait_for(cdp.detach(), 3)


async def snap(folder: Path, stop: asyncio.Event, every: float = 1.0) -> None:
    """What each browser shows now, for the dashboard: live video while someone watches (Screencast), otherwise a
    small picture every second (live-<n>.jpg; also the last screen kept after the run)."""
    folder.mkdir(parents=True, exist_ok=True)
    cast, next_shot = Screencast(folder), 0.0
    try:
        while not stop.is_set():
            await cast.tick()
            if time.time() >= next_shot:
                next_shot = time.time() + every
                for lane, ctx in list(LIVE.items()):
                    if time.time() - cast.last.get(lane, 0) < 1.5:
                        continue  # the live video already keeps this browser's picture fresh
                    pages = [pg for pg in ctx.pages if not pg.is_closed()]
                    if pages:
                        with contextlib.suppress(Exception):
                            _write(folder / f"live-{lane}.jpg", await asyncio.wait_for(pages[-1].screenshot(type="jpeg", quality=45), 3))
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), 0.25)
    finally:
        for lane in list(cast.on):
            await cast.stop(lane)


async def new_context(browser: Any, p: dict[str, Any], lane: int = 1, video: Path | None = None,
                      viewport: dict[str, int] | None = None, live: bool = True) -> Any:
    """video: record every page into this folder (the test runner keeps only failed tests' videos, D-140).
    viewport: another screen size (the phone check); live=False: not shown as one of the run's browsers."""
    sess = platforms.session_file(p)
    rec = {"record_video_dir": str(video), "record_video_size": {"width": 960, "height": 600}} if video else {}
    ctx = await browser.new_context(viewport=viewport or {"width": 1280, "height": 800},
                                    storage_state=str(sess) if sess and sess.is_file() else None, **rec)

    async def guard(route: Any) -> None:
        url, req = route.request.url, route.request
        if req.is_navigation_request() and platforms.blocked_url(p, url):
            await route.abort("blockedbyclient")  # Safety: never open logout / payment pages
            return
        if p["demo"] and url.startswith(p["base_url"]):
            status, html = demo_page(urlsplit(url).path)
            await route.fulfill(status=status, content_type="text/html; charset=utf-8", body=html)
            return
        await route.continue_()
    await ctx.route("**/*", guard)
    await ctx.add_init_script(CURSOR_JS)
    if live:
        LIVE[lane] = ctx
    return ctx
