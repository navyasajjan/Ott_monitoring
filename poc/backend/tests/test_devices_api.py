"""Devices API (D-127) without a real device: what adb sees, the test apps' versions, a screenshot only for a listed
serial, and a plain note when this computer has no Android tools."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from api.app import app  # noqa: E402
from api.routes import devices as route  # noqa: E402
from monitor.devices.adb import AdbError  # noqa: E402


class FakeAdb:
    def __init__(self, serial: str) -> None:
        self.serial = serial

    def shell(self, *args: str) -> str:
        if args[:2] == ("getprop", "ro.product.model"):
            return "Pixel\n"
        if args[:2] == ("getprop", "ro.build.version.release"):
            return "17\n"
        return "    versionName=1.9.0\n" if args[-1] == "androidx.media3.demo.main" else ""

    def run(self, *args: str) -> bytes:
        return b"\x89PNG fake"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(route, "devices", lambda: ["emulator-5554"])
    monkeypatch.setattr(route, "Adb", FakeAdb)
    monkeypatch.setattr(route, "playing_now", lambda: [
        {"device": "web", "chrome": 2, "run": 7, "project": "aha", "what": "Tv9 Telugu", "since": "12:00:00", "by": "Run now"},
        {"device": "android", "chrome": 1, "run": 8, "project": "test-streams", "what": "Demo", "since": "12:01:00", "by": "Run now"}])
    return TestClient(app)


def test_lists_devices_with_their_test_app_versions(client: TestClient) -> None:
    d = client.get("/api/devices").json()
    phone = d["devices"][0]
    assert {k: phone[k] for k in ("serial", "model", "android", "emulator", "apps")} == {
        "serial": "emulator-5554", "model": "Pixel", "android": "17", "emulator": True, "apps": {"media3_demo": "1.9.0"}}
    assert [p["what"] for p in phone["playing"]] == ["Demo"]  # what the phone plays now
    assert d["web"]["chromes"] >= 1 and [p["what"] for p in d["web"]["playing"]] == ["Tv9 Telugu"]


def test_screenshot_only_for_a_listed_device(client: TestClient) -> None:
    r = client.get("/api/devices/emulator-5554/screen")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get("/api/devices/..%2Fetc/screen").status_code == 404
    assert client.get("/api/devices/emulator-5556/screen").status_code == 404


def test_no_android_tools_is_a_note_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> list[str]:
        raise AdbError("adb not found")

    monkeypatch.setattr(route, "devices", missing)
    monkeypatch.setattr(route, "playing_now", lambda: [])
    d = TestClient(app).get("/api/devices").json()
    assert d["devices"] == [] and d["note"] == "adb not found" and d["web"]["playing"] == []  # Chrome still listed


def test_live_run_sound_is_on_by_default_and_switches_only_for_a_playing_session(pg: None) -> None:
    from monitor import db, livewatch

    con = db.connect()
    wid = con.execute("INSERT INTO live_watch (project, target) VALUES ('aha', 'myplex-stag') RETURNING id").fetchone()["id"]
    done = con.execute("INSERT INTO live_watch (project, target, ended_at) VALUES ('aha', 'x', now()) RETURNING id").fetchone()["id"]
    try:
        assert not livewatch.muted(wid)  # D-129: sound on, never muted by itself
        c = TestClient(app, headers={"X-Monitor-Request": "1"})
        assert c.put(f"/api/devices/live-watch/{wid}/sound", json={"muted": True}).json() == {"watch": wid, "muted": True}
        assert livewatch.muted(wid)
        assert c.put(f"/api/devices/live-watch/{wid}/sound", json={"muted": False}).json()["muted"] is False
        assert not livewatch.muted(wid)
        assert c.put(f"/api/devices/live-watch/{done}/sound", json={"muted": False}).status_code == 404  # ended
        assert c.put(f"/api/devices/live-watch/{wid}/sound", json={"muted": "loud"}).status_code == 422
    finally:
        con.execute("DELETE FROM live_watch WHERE id IN (%s, %s)", (wid, done))
