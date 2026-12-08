"""D-78: one Chrome shared by a run's items, a fresh context per item, and the three safeguards
(leftover window -> new Chrome, crash -> new Chrome, new Chrome every BROWSER_RESTART_EVERY items).
Fake Chrome: no real browser starts here."""

from __future__ import annotations

import asyncio
from typing import Any

import playwright.async_api
import pytest

from monitor import config
from monitor.detection.rules import Verdict
from monitor.flow import engine
from monitor.playback import browser


class FakeCtx:
    def __init__(self, b: FakeBrowser, kw: dict[str, Any]) -> None:
        self.b, self.kw = b, kw

    async def route(self, url: str, handler: object) -> None:  # the test-stream host guard (D-97)
        pass

    async def add_init_script(self, script: str) -> None:  # the DRM start-up timeline (D-89)
        self.init = script

    async def new_page(self) -> Any:
        page = type("Page", (), {"on": lambda *a: None})()
        return page

    async def close(self) -> None:
        if self in self.b.contexts and not self.b.stuck:
            self.b.contexts.remove(self)


class FakeBrowser:
    def __init__(self, n: int) -> None:
        self.n, self.contexts, self.made, self.connected, self.closed, self.stuck = n, [], 0, True, False, False
        self.kws: list[dict[str, Any]] = []

    async def new_context(self, **kw: Any) -> FakeCtx:
        c = FakeCtx(self, kw)
        self.contexts.append(c)
        self.made += 1
        self.kws.append(kw)
        return c

    def is_connected(self) -> bool:
        return self.connected and not self.closed

    async def close(self) -> None:
        self.closed = True


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> dict[str, Any]:
    """Every launch makes a new FakeBrowser; steps 'play' unless the test says crash; judging always passes."""
    s: dict[str, Any] = {"browsers": [], "crash": set(), "item": 0, "on_item": None}

    async def launch(pw: Any) -> FakeBrowser:
        b = FakeBrowser(len(s["browsers"]) + 1)
        s["browsers"].append(b)
        return b

    async def run_steps(p: Any, steps: Any, rows: Any, clock: Any) -> None:
        s["item"] += 1
        if s["on_item"]:
            s["on_item"](s)
        if s["item"] in s["crash"]:
            s["browsers"][-1].connected = False  # Chrome died mid-check
            raise RuntimeError("Target page, context or browser has been closed")

    async def judge(p: Any) -> Verdict:
        return Verdict(True, [], {})

    class FakePW:
        async def start(self) -> Any:
            return object()

        async def stop(self) -> None:
            pass

    monkeypatch.setattr(browser, "launch", launch)
    monkeypatch.setattr(engine, "run_steps", run_steps)
    monkeypatch.setattr(browser, "_judge", judge)
    monkeypatch.setattr(playwright.async_api, "async_playwright", lambda: type("X", (), {"start": FakePW().start})())
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(browser, "linux_capture", lambda: False)
    monkeypatch.delenv("BROWSER_REUSE", raising=False)
    monkeypatch.delenv("BROWSER_RESTART_EVERY", raising=False)
    return s


TARGET = {"name": "t", "kind": "hls", "url": "https://example.test/a.m3u8", "window_s": 10, "live": False}


async def _items(n: int, shared: bool = True) -> list[str]:
    """Run n checks, one after another, like a monitor run; returns PASS / ERROR per item."""
    out: list[str] = []

    async def body() -> None:
        for _ in range(n):
            try:
                v, _ = await browser.check_once(None, TARGET)  # type: ignore[arg-type]
                out.append("PASS" if v.ok else "FAIL")
            except Exception:
                out.append("ERROR")
    if shared:
        async with browser.reuse():
            await body()
    else:
        await body()
    return out


def test_items_share_one_chrome_each_in_its_own_fresh_context(fake: dict[str, Any]) -> None:
    assert asyncio.run(_items(3)) == ["PASS"] * 3
    [b] = fake["browsers"]
    assert b.made == 3 and b.contexts == [] and b.closed  # 3 contexts, all closed; Chrome closed at the end


def test_a_new_chrome_after_every_n_items(fake: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BROWSER_RESTART_EVERY", "2")
    asyncio.run(_items(5))
    assert [b.made for b in fake["browsers"]] == [2, 2, 1] and all(b.closed for b in fake["browsers"])


def test_the_default_restart_threshold_is_20(fake: dict[str, Any]) -> None:
    assert browser.restart_every() == 20
    asyncio.run(_items(21))
    assert [b.made for b in fake["browsers"]] == [20, 1]


def test_a_crash_is_an_error_for_that_item_only_and_the_next_item_gets_a_new_chrome(fake: dict[str, Any]) -> None:
    fake["crash"] = {2}
    assert asyncio.run(_items(4)) == ["PASS", "ERROR", "PASS", "PASS"]  # never retried (BR-001), never a FAIL
    assert [b.made for b in fake["browsers"]] == [2, 2]
    assert (config.RUNS / next(p.name for p in config.RUNS.iterdir() if (p / "result.json").exists())).is_dir()


def test_chrome_dying_after_the_last_step_is_an_error_never_a_pass(fake: dict[str, Any]) -> None:
    def die(s: dict[str, Any]) -> None:
        if s["item"] == 2:
            s["browsers"][-1].connected = False  # every step done, then Chrome goes before the window closes
    fake["on_item"] = die
    assert asyncio.run(_items(3)) == ["PASS", "ERROR", "PASS"]  # review 2026-12-04: was judged (could PASS)
    assert [b.made for b in fake["browsers"]] == [2, 1]


def test_a_typo_in_the_restart_setting_keeps_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BROWSER_RESTART_EVERY", "20 items")
    assert browser.restart_every() == 20


def test_a_window_left_open_by_the_last_item_means_a_new_chrome(fake: dict[str, Any]) -> None:
    def stick(s: dict[str, Any]) -> None:
        s["browsers"][-1].stuck = s["item"] == 1  # item 1's context will not close
    fake["on_item"] = stick
    asyncio.run(_items(2))
    assert [b.made for b in fake["browsers"]] == [1, 1]  # item 2 never shares a Chrome that still shows item 1


def test_browser_reuse_0_is_the_old_fresh_chrome_per_check(fake: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BROWSER_REUSE", "0")
    asyncio.run(_items(3))
    assert [b.made for b in fake["browsers"]] == [1, 1, 1] and all(b.closed for b in fake["browsers"])


def test_outside_a_run_a_check_still_gets_its_own_chrome(fake: dict[str, Any]) -> None:
    asyncio.run(_items(2, shared=False))  # check.py, inject.py, flow tests: unchanged
    assert [b.made for b in fake["browsers"]] == [1, 1] and all(b.closed for b in fake["browsers"])


def test_a_nested_run_keeps_the_outer_chrome(fake: dict[str, Any]) -> None:
    async def nested() -> None:
        async with browser.reuse():
            await browser.check_once(None, TARGET)  # type: ignore[arg-type]
            async with browser.reuse():  # runner.main inside a monitor run
                await browser.check_once(None, TARGET)  # type: ignore[arg-type]
            await browser.check_once(None, TARGET)  # type: ignore[arg-type]
    asyncio.run(nested())
    [b] = fake["browsers"]
    assert b.made == 3


def test_each_item_keeps_its_own_evidence_folder_and_login(fake: dict[str, Any], tmp_path: Any) -> None:
    page = {**TARGET, "name": "p", "kind": "page", "state": str(tmp_path / "login.json")}
    (tmp_path / "login.json").write_text("{}")

    async def two() -> list[Any]:
        async with browser.reuse():
            return [(await browser.check_once(None, t))[1] for t in (TARGET, page)]  # type: ignore[arg-type]
    a, b = asyncio.run(two())
    assert a != b and a.name.endswith("_t") and b.name.endswith("_p")
    kws = fake["browsers"][0].kws
    assert len(kws) == 2 and kws[0]["storage_state"] is None and kws[1]["storage_state"] == page["state"]
    assert kws[0]["record_video_dir"] == str(a / "pwvideo") and kws[1]["record_video_dir"] == str(b / "pwvideo")
    assert "shared Chrome #1, item 2" in (b / "log.txt").read_text(encoding="utf-8")
