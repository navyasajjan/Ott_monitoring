"""D-97: a test stream is checked before every play on every path, and its browser fetches only from public,
non-platform hosts. Platform targets (Safety 3) and lab streams (inject.py) are not touched by these checks."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from monitor import config, streams
from monitor.cli import runmonitor
from monitor.playback import browser

OK = {"name": "s", "source": "test", "kind": "hls", "url": "https://streams.example.org/live/a.m3u8"}


def test_every_test_stream_in_targets_yaml_may_play() -> None:
    tests = [t for t in config.load_targets(config.ROOT / "config" / "targets.yaml") if t.get("source") == "test"]
    assert tests and [t["name"] for t in tests if streams.play_problem(t)] == []


def test_platform_and_lab_targets_are_not_checked_here() -> None:
    assert streams.play_problem({"source": "platform", "kind": "page", "url": "https://falcon-stagweb.myplex.com/live/x"}) is None
    assert streams.play_problem({"source": "lab", "kind": "hls", "url": "http://127.0.0.1:8000/lab.m3u8"}) is None


@pytest.mark.parametrize("change, why", [
    ({"url": "https://streams.example.org/a.m3u8?token=abc"}, "query string"),
    ({"url": "http://streams.example.org/a.m3u8"}, "https://"),
    ({"url": "https://user:pw@streams.example.org/a.m3u8"}, "user name"),
    ({"url": "https://cdn.myplex.com/live/a.m3u8"}, "platform"),
    ({"url": "https://media.aha.video/a.m3u8"}, "platform"),
    ({"url": "https://streams.example.org/a.mp4"}, "end with"),
    ({"kind": "page"}, "HLS or DASH"),
    ({"kind": "dash", "license_url": "https://lic.example.org/wv?key=1"}, "license_url"),
])
def test_a_bad_test_stream_is_refused_on_every_path(change: dict[str, Any], why: str) -> None:
    t = {**OK, **change}
    assert why in streams.play_problem(t)
    assert why in runmonitor.where(t, {})  # worker: the item is not played (ERROR with the reason)


def test_a_private_host_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(streams, "_public_ip", lambda host: None)
    assert "not a public internet address" in streams.play_problem(OK)


def test_check_once_refuses_before_any_browser_starts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """check.py, the worker, sweeps and flows all play through check_once: a refused target never opens a browser."""
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(browser, "launch", lambda pw: pytest.fail("a browser was started"))
    with pytest.raises(streams.NotAllowed):
        asyncio.run(browser.check_once(None, {**OK, "url": "https://cdn.myplex.com/a.m3u8", "window_s": 5}))  # type: ignore[arg-type]
    out = max(config.RUNS.glob("*_s"))
    assert json.loads((out / "result.json").read_text())["reasons"] == ["MONITOR_ERROR:NotAllowed"]
    assert "not played: url: this looks like a platform" in (out / "log.txt").read_text()


class Route:
    def __init__(self, url: str) -> None:
        self.request = type("Req", (), {"url": url})()
        self.did: str | None = None

    async def abort(self, code: str) -> None:
        self.did = "abort"

    async def continue_(self) -> None:
        self.did = "continue"


def test_the_browser_fetches_only_from_public_non_platform_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    looked: list[str] = []
    monkeypatch.setattr(streams, "_public_ip", lambda host: looked.append(host) or (None if host == "10.0.0.5" else "93.184.216.34"))
    said: list[str] = []
    guard = asyncio.run(browser._guard(said.append, ["https://streams.example.org/a.m3u8", ""]))

    def go(url: str) -> str | None:
        r = Route(url)
        asyncio.run(guard(r))
        return r.did

    assert go("https://streams.example.org/a/seg1.ts") == "continue"
    assert go("https://streams.example.org/a/seg2.ts") == "continue"
    assert go("http://10.0.0.5/admin") == "abort"  # a manifest naming our own network
    assert go("https://akamai.myplex.com/x/seg.ts") == "abort"  # a platform CDN (Safety 3)
    assert go("data:text/plain,hi") == "continue"
    assert looked.count("streams.example.org") == 1  # one DNS check per host per run
    assert said == ["blocked 10.0.0.5: not a public internet address (D-97)",
                    "blocked akamai.myplex.com: a platform host (Safety 3) (D-97)"]
