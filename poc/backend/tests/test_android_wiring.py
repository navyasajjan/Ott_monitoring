"""Android wiring (D-127) without an emulator: web stays the default everywhere, Android plays one at a time, the
web fault test refuses Android targets, and the emulator lab server serves and breaks only our own files."""

from __future__ import annotations

import asyncio
import urllib.error
import urllib.request
from typing import Any

import pytest

from monitor import runner
from monitor.cli import inject_android, runmonitor
from monitor.devices import android
from monitor.faults import android_lab
from monitor.faults.cases import pick_target

WEB = {"name": "web1", "source": "test", "kind": "hls", "url": "https://example.org/a.m3u8", "window_s": 5, "live": False}
PHONE = {**WEB, "name": "phone1", "device": "android", "app": "media3_demo"}


def test_every_target_run_stays_web_only_and_android_runs_when_named(monkeypatch) -> None:
    played: list[tuple[str, str]] = []

    async def web(pw: Any, t: dict[str, Any], want: Any) -> Any:
        played.append(("web", t["name"]))
        raise RuntimeError("stop here")

    async def phone(t: dict[str, Any], want: Any) -> Any:
        played.append(("android", t["name"]))
        raise RuntimeError("stop here")

    monkeypatch.setattr(runner.config, "load_targets", lambda: [dict(WEB), dict(PHONE)])
    monkeypatch.setattr(runner.pause, "paused_projects", lambda: set())
    monkeypatch.setattr(runner.browser, "check_target", web)
    monkeypatch.setattr(android, "check_target", phone)
    monkeypatch.setattr(runner.state, "update_state", lambda *a, **k: None)
    asyncio.run(runner.main(None, alert=False))
    assert played == [("web", "web1")]  # cron / check.py alone: never the phone
    played.clear()
    asyncio.run(runner.main(["phone1"], alert=False))
    assert played == [("android", "phone1")]


def test_a_run_with_an_android_item_plays_one_at_a_time(monkeypatch) -> None:
    monkeypatch.delenv("PARALLEL", raising=False)
    monkeypatch.setattr(runmonitor, "linux_capture", lambda: False, raising=False)
    items = [{"kind": "check", "target": n} for n in ("web1", "phone1")]
    web2 = {**WEB, "name": "web2"}
    assert runmonitor.lanes(items, [WEB, PHONE]) == 1
    assert runmonitor.lanes([{"kind": "check", "target": n} for n in ("web1", "web2")], [WEB, web2]) == 2


def test_web_fault_test_refuses_an_android_target() -> None:
    with pytest.raises(SystemExit, match="plays on android"):
        pick_target([PHONE], "phone1")


def test_launch_args_open_the_stream_and_add_widevine_only_with_a_licence() -> None:
    app = android.load_apps()["media3_demo"]
    args = android.launch_args(app, PHONE)
    assert args[:3] == ["am", "start", "-W"] and PHONE["url"] in args and "--es" not in args
    drm = android.launch_args(app, {**PHONE, "license_url": "https://lic.example/x"})
    assert drm[-6:] == ["--es", "drm_scheme", "widevine", "--es", "drm_license_uri", "https://lic.example/x"]


def _get(url: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url.replace(android_lab.EMULATOR_HOST, "127.0.0.1"), timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def test_lab_server_serves_our_folder_and_breaks_it_on_request(tmp_path) -> None:
    (tmp_path / "live.m3u8").write_bytes(b"#EXTM3U\n")
    (tmp_path / "a.ts").write_bytes(b"seg")
    with android_lab.serve("ok", tmp_path) as url:
        assert url.startswith(f"http://{android_lab.EMULATOR_HOST}:")
        assert _get(url) == (200, b"#EXTM3U\n")
        assert _get(url.replace("live.m3u8", "a.ts")) == (200, b"seg")
        assert _get(url.replace("live.m3u8", "missing.ts"))[0] == 404
    with android_lab.serve("block_playlist", tmp_path) as url:
        assert _get(url)[0] == 503
    with pytest.raises(ValueError):
        with android_lab.serve("bogus", tmp_path):
            pass


def test_fault_rows_are_judged_by_their_codes() -> None:
    assert inject_android.caught([], True, None)
    assert not inject_android.caught(["BLACK"], False, None)  # a clean row must PASS
    assert inject_android.caught(["FROZEN"], False, ("FROZEN", "BUFFERING"))
    assert not inject_android.caught(["NO_START"], False, ("BLACK",))
