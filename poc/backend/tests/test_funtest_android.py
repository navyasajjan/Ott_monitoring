"""Functional Tests on Android apps (D-144): reading a screen, platform settings and safety, writing tests, running
them on several devices with recovery, APK facts, and the API. No device needed: real screen layouts of the Media3
demo app are in fixtures/android/ (home list, player, the track dialog)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from funtest import actions as A
from funtest import apk, droid, droid_tests, platforms
from monitor import config

FIX = Path(__file__).parent / "fixtures" / "android"
PKG = "androidx.media3.demo.main"
SIZE = (1080, 2424)


def xml(name: str) -> str:
    return (FIX / f"{name}.xml").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _own_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "RUNS", tmp_path)


# ---- reading a screen ------------------------------------------------------------------------------------------

def test_controls_of_a_list_screen() -> None:
    ctl = droid.controls_from(xml("home"), PKG)
    cards = [c for c in ctl if c["card"]]
    assert len(cards) == 14 and {c["to"] for c in cards} == {"sample_list|sample_title", "sample_list|text1"}  # two kinds of list item
    assert cards[0]["name"] == "HD (cenc)"  # a row's own Download button is not part of the row's name
    downloads = [c for c in ctl if c["name"] == "Download"]
    assert len(downloads) == 5 and all(c["role"] == "button" and c["image"] and c["named"] for c in downloads)
    assert not any(c["in_nav"] for c in ctl)  # AppCompat's action_bar_root frame is not a header


def test_state_fingerprint_ignores_content_and_sees_dialogs_and_video() -> None:
    home = droid.state_from(xml("home"), PKG, "SampleChooserActivity", SIZE)
    assert home["url"] == f"app://{PKG}/SampleChooserActivity" and home["title"] == "ExoPlayer" and home["dialogs"] == 0
    assert home["controls"] == ["Download"] and home["links"] == 14  # list items are content, not the screen's controls
    player = droid.state_from(xml("player"), PKG, "PlayerActivity", SIZE)
    assert player["videos"] == "SurfaceView" and player["dialogs"] == 0
    dialog = droid.state_from(xml("dialog"), PKG, "PlayerActivity", SIZE)
    assert dialog["dialogs"] == 1  # inset from the screen edges: a dialog
    assert A.outcome(player, dialog)["kind"] == "dialog"
    assert A.outcome(home, player) == {"kind": "navigates", "to": "/PlayerActivity", "to_url": "/PlayerActivity"}
    assert A.fingerprint(home) != A.fingerprint(player)
    other = {**home, "text": "different titles", "title": "x"}
    assert A.fingerprint(other) == A.fingerprint(home)  # content does not make another screen


def test_the_option_already_chosen_is_not_a_control_and_front_app_is_read() -> None:
    names = [c["name"] for c in droid.controls_from(xml("dialog"), PKG)]
    assert "Auto" not in names and "None" in names and "CANCEL" in names and "OK" in names
    assert droid.front_package(xml("dialog")) == PKG and droid.front_package(xml("home")) == PKG
    assert droid.screen_class(".PlayerActivity", PKG) == "PlayerActivity"
    assert droid.screen_class("com.yvs.ottfalcon.splashScreen.SplashActivity", "ahaflix.tv") == "SplashActivity"


def test_app_logs_never_keep_secrets() -> None:
    line = 'D/Http( 123): Authorization: Bearer abc.def token=xyz password="p4ss" cookie=SID=1'
    out = droid.redact(line)
    assert "abc.def" not in out and "xyz" not in out and "p4ss" not in out and "SID=1" not in out and "[hidden]" in out


# ---- platform settings and safety -------------------------------------------------------------------------------

def test_android_platforms_load_and_aha_app_is_staging_only() -> None:
    d = platforms.load("demo-android")
    assert d and d["device"] == "android" and d["base_url"] == f"app://{PKG}" and not d["demo"] and platforms.why_not(d) is None
    assert platforms.blocked(d, "Download") and set(d["checks"]) >= {"launch", "rotation", "back", "a11y", "health"}
    aha = platforms.load("aha-android")
    assert aha and aha["package"] == "ahaflix.tv" and not aha["real_devices"]
    assert platforms.why_not(aha) is None and aha["staging_only"]  # D-145: approved, staging build only
    assert "not approved" in (platforms.why_not({**aha, "approved": False}) or "")
    for word in ("Play", "Watch Now", "Subscribe", "Download", "Log out"):
        assert platforms.blocked(aha, word)
    bad = {**d, "package": "not a package"}
    assert "package" in (platforms.why_not(bad) or "")


def test_web_platforms_are_unchanged() -> None:
    w = platforms.load("demo")
    assert w and w["device"] == "web" and w["base_url"] == "https://demo.funtest.local" and w["demo"]
    assert set(w["checks"]) == {"health", "template", "menu", "mobile", "a11y", "back"} and platforms.why_not(w) is None
    assert "not supported" in (platforms.why_not({**w, "device": "tv"}) or "")


def test_only_emulators_unless_real_phones_are_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(droid, "devices", lambda: ["emulator-5554", "R5CT1234", "emulator-5556"])
    p = platforms.load("demo-android")
    assert droid.online(p) == ["emulator-5554", "emulator-5556"]
    assert droid.online({**p, "real_devices": True}) == ["emulator-5554", "R5CT1234", "emulator-5556"]
    assert droid.online({**p, "devices": ["emulator-5556", "emulator-9999"]}) == ["emulator-5556"]


# ---- writing tests ----------------------------------------------------------------------------------------------

def _map() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    home = droid.state_from(xml("home"), PKG, "SampleChooserActivity", SIZE)
    player = droid.state_from(xml("player"), PKG, "PlayerActivity", SIZE)
    fh, fp = A.fingerprint(home), A.fingerprint(player)
    card = {"role": "card", "name": "HD (cenc)", "to": "sample_list|sample_title"}
    pages = [{"url": f"{home['url']}?s={fh}", "template": "/SampleChooserActivity", "path": [], "video": False},
             {"url": f"{player['url']}?s={fp}", "template": "/PlayerActivity", "path": [card], "video": True}]
    acts = [{"url": pages[0]["url"], "template": "/SampleChooserActivity", "path": [], "action": card, "label": 'card "HD (cenc)"',
             "status": "done", "outcome": {"kind": "navigates", "to": "/PlayerActivity"}, "to_fp": fp, "reason": ""},
            {"url": pages[0]["url"], "template": "/SampleChooserActivity", "path": [], "action": {"role": "button", "name": "Download"},
             "label": 'press "Download"', "status": "blocked", "outcome": None, "reason": "never pressed on this platform (safety)"},
            {"url": pages[1]["url"], "template": "/PlayerActivity", "path": [card], "action": {"role": "button", "name": "Settings"},
             "label": 'press "Settings"', "status": "budget", "outcome": None, "reason": "not tried"}]
    return pages, acts


def test_generate_writes_every_kind_from_the_map_and_keys_are_stable() -> None:
    p = platforms.load("demo-android")
    pages, acts = _map()
    tests = droid_tests.generate(p, pages, acts)
    kinds = sorted({t["kind"] for t in tests})
    assert kinds == ["a11y", "back", "button", "card", "flow", "health", "launch", "player", "rotation", "screen"]
    blocked = next(t for t in tests if t["kind"] == "button")
    assert blocked["spec"]["blocked"] and "never pressed" in blocked["name"]
    assert not any("Settings" in t["name"] for t in tests)  # not tried in Discover: a coverage gap, no test
    card = next(t for t in tests if t["kind"] == "card")
    assert card["spec"]["expect"] == {"kind": "navigates", "to": "/PlayerActivity"} and card["spec"]["url"].startswith("/SampleChooserActivity?s=")
    flow = next(t for t in tests if t["kind"] == "flow")
    assert flow["spec"]["steps"] == [{"goto": "/"}, {"do": acts[0]["action"]}, {"expect_page": "/PlayerActivity"}]
    assert flow["name"] == "Journey: Sample Chooser → Player"
    assert next(t for t in tests if t["kind"] == "screen" and t["spec"]["path"])["name"] == 'Screen opens: Player (via card "HD (cenc)")'
    again = droid_tests.generate(p, *_map())
    assert [t["key"] for t in again] == [t["key"] for t in tests]
    no_play = droid_tests.generate({**p, "allow_playback": False, "checks": {**p["checks"], "rotation": False, "launch": False}}, *_map())
    assert not {"player", "rotation", "launch"} & {t["kind"] for t in no_play}


# ---- running on several devices, recovery ---------------------------------------------------------------------

class FakeDroid:
    started: list[str] = []

    def __init__(self, p: Any, serial: str, lane: int = 1, live: Any = None) -> None:
        self.serial, self.lane = serial, lane

    def start(self) -> None:
        FakeDroid.started.append(self.serial)

    def stop(self) -> None:
        pass

    def restart(self) -> None:
        FakeDroid.started.append(self.serial)


def _fake_run(monkeypatch: pytest.MonkeyPatch, gone_after: dict[str, int], every_error: int = 0) -> dict[str, int]:
    n: dict[str, int] = {}
    FakeDroid.started = []
    monkeypatch.setattr(droid_tests, "Droid", FakeDroid)

    async def run_one(d: Any, p: Any, t: dict[str, Any], shots: Path, live: Any = None) -> dict[str, Any]:
        n[d.serial] = n.get(d.serial, 0) + 1
        if d.serial in gone_after and n[d.serial] > gone_after[d.serial]:
            raise droid.DeviceGone(f"{d.serial} went offline")
        await asyncio.sleep(0.001)
        bad = every_error and t["i"] % every_error == 0
        return {"state": "error" if bad else "passed", "reason": "", "expected": "", "actual": "", "log": [], "shot": None, "seconds": 0}
    monkeypatch.setattr(droid_tests, "run_one", run_one)
    return n


def test_two_devices_share_the_list_each_test_once_and_errors_get_a_new_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    n = _fake_run(monkeypatch, {}, every_error=25)
    tests = [{"i": i, "key": f"k{i}", "name": f"t{i}", "kind": "screen", "spec": {}} for i in range(200)]
    seen: list[str] = []
    lanes = asyncio.run(droid_tests.execute({"parallel": 4}, tests, ["emulator-5554", "emulator-5556"], tmp_path,
                                            lambda t, r: seen.append(t["key"]), lambda: False))
    assert lanes == 2 and sorted(seen) == sorted(t["key"] for t in tests)  # never more lanes than devices; each test once
    assert n["emulator-5554"] > 20 and n["emulator-5556"] > 20  # both devices worked
    assert len(FakeDroid.started) == 2 + 8  # recovery: a new session after each of the 8 errors


def test_a_device_going_offline_hands_its_tests_to_the_other(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_run(monkeypatch, {"emulator-5556": 3})
    tests = [{"i": i, "key": f"k{i}", "name": f"t{i}", "kind": "screen", "spec": {}} for i in range(60)]
    got: dict[str, str] = {}
    asyncio.run(droid_tests.execute({"parallel": 2}, tests, ["emulator-5554", "emulator-5556"], tmp_path,
                                    lambda t, r: got.__setitem__(t["key"], r["state"]), lambda: False))
    assert len(got) == 60 and set(got.values()) == {"passed"}  # none lost, none twice: the other device ran them


def test_every_device_gone_reports_the_rest_as_could_not_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_run(monkeypatch, {"emulator-5554": 5})
    tests = [{"i": i, "key": f"k{i}", "name": f"t{i}", "kind": "screen", "spec": {}} for i in range(20)]
    got: list[dict[str, Any]] = []
    asyncio.run(droid_tests.execute({"parallel": 1}, tests, ["emulator-5554"], tmp_path, lambda t, r: got.append(r), lambda: False))
    assert len(got) == 20 and sum(r["state"] == "passed" for r in got) == 5
    assert all("no device left" in r["reason"] for r in got if r["state"] == "error")


def test_abort_skips_the_rest_on_devices_too(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_run(monkeypatch, {})
    tests = [{"i": i, "key": f"k{i}", "name": f"t{i}", "kind": "screen", "spec": {}} for i in range(30)]
    states: list[str] = []
    asyncio.run(droid_tests.execute({"parallel": 2}, tests, ["emulator-5554", "emulator-5556"], tmp_path,
                                    lambda t, r: states.append(r["state"]), lambda: len(states) >= 6))
    assert len(states) == 30 and states.count("skipped") >= 20


# ---- APK facts --------------------------------------------------------------------------------------------------

BADGING = """package: name='com.example.ott' versionCode='42' versionName='2.3.1' platformBuildVersionName='14'
sdkVersion:'24'
targetSdkVersion:'34'
uses-permission: name='android.permission.INTERNET'
uses-permission: name='android.permission.INTERNET'
application-label:'Example OTT'
launchable-activity: name='com.example.ott.MainActivity'  label='Example OTT' icon=''
native-code: 'arm64-v8a' 'x86_64'
"""

MANIFEST = """N: android=http://schemas.android.com/apk/res/android
  E: manifest (line=2)
      E: activity (line=10)
        A: http://schemas.android.com/apk/res/android:name(0x01010003)="com.example.Splash" (Raw: "com.example.Splash")
      E: activity-alias (line=20)
        A: http://schemas.android.com/apk/res/android:name(0x01010003)="com.example.GoldAlias" (Raw: "com.example.GoldAlias")
        A: http://schemas.android.com/apk/res/android:enabled(0x0101000e)=false
          E: intent-filter (line=21)
              E: category (line=22)
                A: http://schemas.android.com/apk/res/android:name(0x01010003)="android.intent.category.LAUNCHER" (Raw: "android.intent.category.LAUNCHER")
      E: activity-alias (line=30)
        A: http://schemas.android.com/apk/res/android:name(0x01010003)="com.example.DefaultAlias" (Raw: "com.example.DefaultAlias")
          E: intent-filter (line=31)
              E: category (line=32)
                A: http://schemas.android.com/apk/res/android:name(0x01010003)="android.intent.category.LAUNCHER" (Raw: "android.intent.category.LAUNCHER")
"""


def test_apk_facts_and_the_start_screen_behind_an_alias() -> None:
    f = apk.parse_badging(BADGING)
    assert (f["package"], f["version_name"], f["version_code"], f["label"]) == ("com.example.ott", "2.3.1", "42", "Example OTT")
    assert f["launch_activity"] == "com.example.ott.MainActivity" and f["min_sdk"] == "24" and f["target_sdk"] == "34"
    assert f["permissions"] == ["android.permission.INTERNET"] and f["abis"] == ["arm64-v8a", "x86_64"] and not f["leanback"]
    assert apk.launcher_from_manifest(MANIFEST) == "com.example.DefaultAlias"  # the switched-off alias is skipped
    assert apk.launcher_from_manifest(MANIFEST.replace("category.LAUNCHER", "category.LEANBACK_LAUNCHER")) == "com.example.DefaultAlias"
    with pytest.raises(ValueError):
        apk.analyse(FIX / "home.xml")


# ---- API --------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(pg: None, monkeypatch: pytest.MonkeyPatch) -> Any:
    from fastapi.testclient import TestClient

    from api.app import app
    import monitor.devices.adb as adb
    monkeypatch.setattr(adb, "devices", lambda: [])  # no adb calls from tests
    return TestClient(app, headers={"X-Monitor-Request": "1"})


def test_api_lists_android_platforms_with_their_devices(client: Any) -> None:
    ps = {p["name"]: p for p in client.get("/api/projects/test-streams/funtest").json()["platforms"]}
    assert ps["demo-android"]["device"] == "android" and ps["demo-android"]["package"] == PKG and ps["demo-android"]["devices"] == []
    assert ps["demo"]["device"] == "web" and "package" not in ps["demo"]
    aha = {p["name"]: p for p in client.get("/api/projects/aha/funtest").json()["platforms"]}
    assert aha["aha-android"]["staging_only"] is True and ps["demo-android"]["staging_only"] is False  # D-145


def test_api_registers_only_the_platforms_own_apk(client: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    base = "/api/projects/test-streams/funtest"
    f = tmp_path / "app.apk"
    f.write_bytes(b"x")
    assert client.post(f"{base}/apps", json={"platform": "demo", "path": str(f)}).status_code == 409  # a web platform
    assert client.post(f"{base}/apps", json={"platform": "demo-android", "path": str(tmp_path / "none.apk")}).status_code == 422
    monkeypatch.setattr(apk, "analyse", lambda path: {**apk.parse_badging(BADGING), "sha256": "ab" * 32, "size_mb": 1.0, "file": "app.apk"})
    r = client.post(f"{base}/apps", json={"platform": "demo-android", "path": str(f)})
    assert r.status_code == 409 and "com.example.ott" in r.json()["detail"]  # another app's APK
    monkeypatch.setattr(apk, "analyse", lambda path: {**apk.parse_badging(BADGING.replace("com.example.ott'", PKG + "'")), "sha256": "cd" * 32,
                                                      "size_mb": 1.0, "file": "app.apk"})
    row = client.post(f"{base}/apps", json={"platform": "demo-android", "path": str(f)}).json()
    assert row["package"] == PKG and row["version_name"] == "2.3.1"
    assert client.get(f"{base}/apps", params={"platform": "demo-android"}).json()[0]["id"] == row["id"]
    r = client.post(f"{base}/apps/{row['id']}/install", json={"serial": "emulator-5554"})
    assert r.status_code == 409 and "not connected" in r.json()["detail"]  # no devices in tests


def test_api_upload_keeps_only_the_platforms_own_apk(client: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from monitor import config
    monkeypatch.setattr(config, "RUNS", tmp_path)
    up = "/api/projects/test-streams/funtest/apps/upload"
    assert client.post(up, params={"platform": "demo-android", "name": "notes.txt"}, content=b"x").status_code == 422
    assert client.post(up, params={"platform": "demo", "name": "a.apk"}, content=b"x").status_code == 409  # a web platform
    r = client.post(up, params={"platform": "demo-android", "name": "a.apk"}, content=b"not an app")
    assert r.status_code == 422 and "not an Android app" in r.json()["detail"]
    monkeypatch.setattr(apk, "analyse", lambda path: path.suffix == ".apk" and {**apk.parse_badging(BADGING), "sha256": "ab" * 32, "size_mb": 1.0, "file": "a.apk"})
    assert client.post(up, params={"platform": "demo-android", "name": "a.apk"}, content=b"x").status_code == 409  # another app
    assert not list((tmp_path / "apks").iterdir())  # refused uploads leave nothing behind
    monkeypatch.setattr(apk, "analyse", lambda path: path.suffix == ".apk" and {**apk.parse_badging(BADGING.replace("com.example.ott'", PKG + "'")), "sha256": "ef" * 32,
                                                      "size_mb": 1.0, "file": "a.apk"})
    one = client.post(up, params={"platform": "demo-android", "name": "My App.APK"}, content=b"apk bytes").json()
    two = client.post(up, params={"platform": "demo-android", "name": "copy.apk"}, content=b"apk bytes").json()
    assert one["id"] == two["id"] and one["version_name"] == "2.3.1"  # the same file twice = one APK
    assert [p.name for p in (tmp_path / "apks").iterdir()] == [f"{PKG}-{one['version_code']}-efefefef.apk"]


def test_api_staging_only_installs_nothing_but_a_marked_staging_apk(client: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """D-145: aha-android is approved for the staging build only; Install refuses an APK nobody marked "staging build"."""
    from monitor import config, db
    from monitor.devices import adb
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(adb, "devices", lambda: [])
    monkeypatch.setattr(apk, "analyse", lambda path: path.suffix == ".apk" and {
        **apk.parse_badging(BADGING.replace("com.example.ott'", "ahaflix.tv'")), "sha256": "5a" * 32, "size_mb": 1.0, "file": "a.apk"})
    base = "/api/projects/aha/funtest"
    row = client.post(f"{base}/apps/upload", params={"platform": "aha-android", "name": "aha-stag.apk"}, content=b"apk").json()
    try:
        r = client.post(f"{base}/apps/{row['id']}/install", json={"serial": "emulator-5554"})
        assert r.status_code == 409 and "staging build" in r.json()["detail"]
        assert client.post(f"{base}/apps/{row['id']}/staging").json() == {"id": row["id"], "staging": True}
        r = client.post(f"{base}/apps/{row['id']}/install", json={"serial": "emulator-5554"})
        assert r.status_code == 409 and "not connected" in r.json()["detail"]  # past the staging rule
        aha = next(p for p in client.get(base).json()["platforms"] if p["name"] == "aha-android")
        assert aha["staging_only"] is True and aha["why_not"] is None
    finally:
        db.connect().execute("DELETE FROM ft_apps WHERE id=%s", (row["id"],))  # keep the real aha card clean


def test_api_uninstall_removes_only_the_platforms_own_app(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from monitor.devices import adb
    gone: list[tuple[str, str]] = []
    monkeypatch.setattr(adb, "devices", lambda: ["emulator-5554", "R58M123"])
    monkeypatch.setattr(apk, "is_emulator", lambda s: s.startswith("emulator-"))
    monkeypatch.setattr(apk, "uninstall", lambda s, pkg: gone.append((s, pkg)))
    url = "/api/projects/aha/funtest/apps/uninstall"
    assert client.post(url, json={"platform": "aha-android", "serial": "emulator-5556"}).status_code == 409  # not connected
    assert client.post(url, json={"platform": "aha-android", "serial": "R58M123"}).status_code == 409       # a real phone
    assert client.post("/api/projects/test-streams/funtest/apps/uninstall", json={"platform": "demo", "serial": "emulator-5554"}).status_code == 409
    assert client.post(url, json={"platform": "aha-android", "serial": "emulator-5554"}).json() == {"serial": "emulator-5554", "installed": None}
    assert gone == [("emulator-5554", "ahaflix.tv")]


def test_home_waits_past_a_splash_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    """aha shows a still logo (nothing to tap) for seconds after start; Discover read that as the start screen."""
    from types import SimpleNamespace
    monkeypatch.setattr(droid.time, "sleep", lambda s: None)
    splash = f'<hierarchy><node package="{PKG}" class="android.widget.ImageView" bounds="[0,0][1080,2400]" /></hierarchy>'
    home = (f'<hierarchy><node package="{PKG}" class="android.widget.Button" text="Movies" clickable="true" enabled="true" '
            f'bounds="[0,2200][300,2400]" /></hierarchy>')
    reads = iter([splash, splash, splash, home])
    d = SimpleNamespace(pkg=PKG, launch="x.Start", p={"slow_s": 15}, settle=lambda: next(reads),
                        adb=SimpleNamespace(shell=lambda *a, **k: "TotalTime: 1234"))
    assert droid.Droid.home(d) == 1.234
    assert next(reads, "done") == "done"  # read until the screen had something to tap
