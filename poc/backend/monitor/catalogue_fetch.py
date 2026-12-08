"""Get latest (D-117): re-read the platform's title lists the way its own web app does, then load them (catalogue.apply).

A hidden Chrome opens the app's home page with the saved login (no playback), copies the few headers the app's own row
request carries (kept in memory only, never written), then reads: the menu -> each listed page's rows -> each row, 50
titles at a time. One request at a time, a short gap between them, at most MAX_REQUESTS. Facts (API address, menu group,
pages, header names) come from app_map.yaml `catalogue_api`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

MAX_REQUESTS = 600  # hard cap per Get latest (23 Nov: 69 rows; 2026-12-08 allMovies alone 762 titles = 16 pages)
MAX_PAGES_PER_ROW = 40
GAP_S = 0.3  # between two requests: gentle on staging


class TooManyRequests(RuntimeError):
    pass


async def walk(get: Callable[[str], Awaitable[dict[str, Any]]], api: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """menu -> pages -> rows -> titles. `get(path)` answers one API path (JSON). Returns (titles in the catalogue file's
    format, rows read). A title in several rows is kept once, with the first row and page it was seen on."""
    size, items, rows_read = int(api["page_size"]), {}, 0
    for m in (await get(f"_info?group={api['menu_group']}&version=1")).get("results") or []:
        if m.get("actionUrl") not in api["pages"]:
            continue
        for row in (await get(f"_info?group={m['name']}&version=1")).get("results") or []:
            rows_read += 1
            start = 1
            for _ in range(MAX_PAGES_PER_ROW):
                j = await get(f"{row['name']}?startIndex={start}&count={size}&fields=generalInfo")
                res = j.get("results") or []
                for x in res:
                    gi = x.get("generalInfo") or {}
                    kind, code = gi.get("type"), gi.get("code")
                    if x.get("_id") is None or not kind:
                        continue
                    items.setdefault(str(x["_id"]), {
                        "id": str(x["_id"]), "title": gi.get("title") or x.get("title") or str(x["_id"]), "type": kind,
                        "code": code, "path": f"/{kind}/{code}" if code else None, "access": gi.get("accessControl"),
                        "row": row["name"], "section": "/" + m["actionUrl"]})
                total = j.get("totalhits")
                start += size
                if not res or (total is None and len(res) < size) or (total is not None and start > int(total)):
                    break
    return list(items.values()), rows_read


async def fetch(target: dict[str, Any], say: Callable[[str], None] = print) -> tuple[list[dict[str, Any]], int, int]:
    """Read the platform's lists with the target's saved login. Returns (titles, rows read, requests made)."""
    from playwright.async_api import async_playwright

    from monitor import config
    from monitor.playback.browser import APP, LOGGED_OUT, LoggedOut, launch

    api = APP["catalogue_api"]
    async with async_playwright() as pw:
        b = await launch(pw)
        try:
            ctx = await b.new_context(storage_state=str(config.ROOT / config.state_path(target)))
            page = await ctx.new_page()
            hdr: dict[str, str] = {}
            page.on("request", lambda r: r.url.startswith(api["base"]) and not hdr and hdr.update(
                {k: v for k, v in r.headers.items() if k in api["copy_headers"]}))
            say(f"open {target.get('login_url') or target['url']} (saved login, no playback)")
            await page.goto(target.get("login_url") or target["url"], wait_until="networkidle", timeout=60_000)
            if APP.get("logged_out") and APP["logged_out"] in await page.locator("body").inner_text():
                raise LoggedOut(LOGGED_OUT)
            if not hdr:
                raise RuntimeError("the app made no row request on its home page: its lists cannot be read the same way")
            made = 0

            async def get(path: str) -> dict[str, Any]:
                nonlocal made
                made += 1
                if made > MAX_REQUESTS:
                    raise TooManyRequests(f"stopped at {MAX_REQUESTS} requests (the hard cap): nothing loaded")
                r = await ctx.request.get(api["base"] + path, headers=hdr, timeout=30_000)
                if r.status != 200:
                    raise RuntimeError(f"{path.split('?')[0]}: HTTP {r.status}")
                await asyncio.sleep(GAP_S)
                return await r.json()

            items, rows = await walk(get, api)
            return items, rows, made
        finally:
            await b.close()
