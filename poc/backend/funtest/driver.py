"""The device seam of the explorer (D-138): the only five things crawl.py asks of a screen. WebDriver does them with
Playwright in Chrome. A later Android (Appium, monitor/devices/appium.py) or TV driver implements the same five and
the explorer, test writing, storage and dashboard stay as they are; controls keep the same shape (role, name,
value / label, in_nav, in_form, card + href) and states the same keys (url, title, dialogs, expanded, hidden,
selected, selects, text, links, videos, controls)."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any, Protocol

from funtest import actions as A


class Driver(Protocol):
    async def open(self, url: str) -> int | None: ...            # load an address; its status if known
    async def controls(self) -> list[dict[str, Any]]: ...      # what a user can use on the screen now
    async def act(self, action: dict[str, Any]) -> None: ...   # use one control and let the screen settle
    async def state(self) -> dict[str, Any]: ...               # what the screen shows now (for fingerprints and outcomes)
    async def screenshot(self, path: str) -> None: ...


class WebDriver:
    def __init__(self, page: Any) -> None:
        self.page = page

    async def open(self, url: str) -> int | None:
        resp = await self.page.goto(url, wait_until="domcontentloaded", timeout=20_000)
        with contextlib.suppress(Exception):
            await self.page.wait_for_load_state("networkidle", timeout=5_000)
        await A.ready(self.page)
        return resp.status if resp else None

    async def controls(self) -> list[dict[str, Any]]:
        return await asyncio.wait_for(self.page.evaluate(A.ACTIONS_JS), 10)

    async def act(self, action: dict[str, Any]) -> None:
        await A.act(self.page, action)
        await self.page.wait_for_timeout(A.SETTLE_MS)

    async def state(self) -> dict[str, Any]:
        return await A.snap(self.page)

    async def screenshot(self, path: str) -> None:
        await self.page.screenshot(path=path)
