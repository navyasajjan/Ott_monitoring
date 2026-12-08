"""Dashboard audit 2026-12-04, Phase 2 (D-79): ad-hoc runs queue up (one stream at a time) without editing any
monitor; a flow run shows its steps and log while it plays; a monitor's "alert after N" and "recovery" are obeyed;
the worker hides Chrome unless told not to (login keeps its window); worker and database health on every page."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from psycopg.types.json import Jsonb

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, jobqueue, monitors, state, worker  # noqa: E402
from monitor.cli import runmonitor  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402
from monitor.dashboard.routes import flows as flow_routes  # noqa: E402
from monitor.detection.rules import Verdict  # noqa: E402

TARGETS = [{"name": "live1", "live": True, "kind": "hls", "source": "test", "url": "https://streams.example.org/a.m3u8"},
           {"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live"}]
CHECK = {"kind": "check", "target": "live1", "tests": ["black-screen"], "on_fail": "continue"}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "pass"])
    db.connect().execute("UPDATE projects SET state='active', paused=false, min_interval_min=15 WHERE id IN ('aha', 'test-streams')")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)


# ---- ad-hoc runs queue up ---------------------------------------------------------------------------------------

def test_two_ad_hoc_runs_both_wait_and_the_first_is_not_cancelled(client: TestClient) -> None:
    a = client.post("/api/projects/test-streams/run-now", json={"name": "x", "items": [CHECK]}).json()["run"]
    b = client.post("/api/projects/test-streams/run-now", json={"name": "x", "items": [{**CHECK, "tests": ["freeze-detection"]}]}).json()["run"]
    ra, rb = monitors.run(a), monitors.run(b)
    assert ra["state"] == rb["state"] == "queued" and ra["monitor_id"] == rb["monitor_id"]
    assert ra["definition"]["items"][0]["tests"] == ["black-screen"] and rb["definition"]["items"][0]["tests"] == ["freeze-detection"]
    assert [j["state"] for j in jobqueue.recent()] == ["queued", "queued"]
    m = monitors.get(ra["monitor_id"])
    assert m["name"] == "Run now" and m["mode"] == "once"


def test_ad_hoc_run_is_checked_like_a_monitor(client: TestClient) -> None:
    r = client.post("/api/projects/test-streams/run-now", json={"name": "x", "items": [{**CHECK, "target": "chan"}]})
    assert r.status_code == 422 and "chan is not a target of test-streams" in json.dumps(r.json()) and jobqueue.recent() == []
    db.connect().execute("UPDATE projects SET paused=true WHERE id='test-streams'")
    assert client.post("/api/projects/test-streams/run-now", json={"name": "x", "items": [CHECK]}).status_code == 409


def test_each_ad_hoc_run_keeps_its_own_settings_and_the_holder_stays_hidden(client: TestClient) -> None:
    rules = {"slack": True, "after": 3, "recovery": False}
    a = client.post("/api/projects/test-streams/run-now", json={"name": "x", "items": [CHECK], "window_s": 60, "alerts": rules}).json()["run"]
    b = client.post("/api/projects/test-streams/run-now", json={"name": "x", "items": [CHECK]}).json()["run"]
    da, db_ = monitors.run(a)["definition"], monitors.run(b)["definition"]
    assert (da["window_s"], da["alerts"]) == (60, rules) and db_["window_s"] is None and db_["alerts"]["after"] == 2
    assert monitors.get(monitors.run(a)["monitor_id"])["window_s"] is None  # the shared holder was not edited
    assert "Run now" not in [m["name"] for m in client.get("/api/projects/test-streams/monitors").json()]


def test_nobody_can_name_their_monitor_like_the_ad_hoc_holder(client: TestClient) -> None:
    r = client.post("/api/projects/test-streams/monitors", json={"name": "run now", "items": [CHECK], "mode": "once"})
    assert r.status_code == 422 and "ad-hoc" in json.dumps(r.json())


@pytest.mark.parametrize("mode", ["scheduled", "once"])
def test_a_monitors_own_run_now_still_never_piles_up_runs(client: TestClient, mode: str) -> None:
    mid = db.connect().execute("INSERT INTO monitors (project, name, items, live_every_min, mode, state, created_at, updated_at) "
                               "VALUES ('test-streams','s',%s,15,%s,'running','t','t') RETURNING id", (Jsonb([CHECK]), mode)).fetchone()["id"]
    monitors.run_now(mid, "t")
    with pytest.raises(jobqueue.Refused):  # a double click
        monitors.run_now(mid, "t")


# ---- live flow steps --------------------------------------------------------------------------------------------

def test_a_playing_flow_shows_done_running_and_waiting_steps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "RUNS", tmp_path)
    (tmp_path / "F").mkdir()
    (tmp_path / "F" / "steps.json").write_text(json.dumps([
        {"n": 1, "id": "s1", "action": "open_app", "status": "PASSED", "start_s": 0, "end_s": 1},
        {"n": 2, "id": "s2", "action": "watch_playback", "start_s": 1}]))
    r = {"run_id": "F", "definition": {"steps": [{"id": "s1", "action": "open_app"}, {"id": "s2", "action": "watch_playback"},
                                                 {"id": "s3", "action": "screenshot"}]}}
    assert [s["status"] for s in flow_routes._live_steps(r)] == ["PASSED", "RUNNING", "WAITING"]
    assert [s["status"] for s in flow_routes._live_steps({**r, "run_id": None})] == ["WAITING"] * 3  # browser not open yet
    (tmp_path / "F" / "steps.json").write_text("[{")  # caught mid-write: no error, next refresh reads it
    assert [s["status"] for s in flow_routes._live_steps(r)] == ["WAITING"] * 3


# ---- alert after N / recovery -----------------------------------------------------------------------------------

@pytest.fixture()
def sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    out: list[str] = []
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(state.alerts, "slack", lambda text, evidence=None: out.append(text))
    return out


def test_alert_after_n_failures_in_a_row(sent: list[str], tmp_path: Path) -> None:
    bad = Verdict(False, ["BLACK"])
    for n in range(1, 4):
        state.update_state("ch", bad, tmp_path, True, after=3)
        assert len(sent) == (1 if n == 3 else 0)
    assert "Failed 3 checks in a row" in sent[0]
    state.update_state("ch2", bad, tmp_path, True, after=1)
    assert len(sent) == 2


def test_recovery_message_only_when_asked(sent: list[str], tmp_path: Path) -> None:
    bad, good = Verdict(False, ["BLACK"]), Verdict(True)
    for name, rec in (("a", True), ("b", False)):
        for v in (bad, bad, good):
            state.update_state(name, v, tmp_path, True, after=2, recovery=rec)
    assert [m.split()[0] for m in sent] == [":red_circle:", ":white_check_mark:", ":red_circle:"]
    assert json.loads((tmp_path / "state.json").read_text())["b"] == {"fails": 0, "down": False}  # still recovered


def test_repeated_monitor_errors_tell_the_maintainer_once_and_a_real_result_resets(sent: list[str], tmp_path: Path) -> None:
    err, bad = Verdict(False, ["MONITOR_ERROR:TargetClosedError"]), Verdict(False, ["BLACK"])
    for name in ("a", "b", "c"):  # crashes on different channels add up: it is our browser, not them
        state.update_state(name, err, tmp_path, True, after=2)
    assert len(sent) == 1 and sent[0].startswith(":warning: MONITOR ERROR") and "`b`" in sent[0]
    state.update_state("a", bad, tmp_path, True, after=2)  # a real result: the monitor works again
    s = json.loads((tmp_path / "state.json").read_text())
    assert s[state.MONITOR_KEY] == {"fails": 0, "down": False} and s["a"]["fails"] == 1 and "b" not in s


def test_monitor_alert_settings_reach_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert runmonitor.alert_rules({"alerts": {"slack": True, "after": 4, "recovery": False}}) == (True, 4, False)
    assert runmonitor.alert_rules({}) == (False, 2, True)
    seen: list[Any] = []

    async def fake_main(*a: Any) -> int:
        seen.append(a[-3:-1])
        return 0
    monkeypatch.setattr(runmonitor.config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    from monitor import runner
    monkeypatch.setattr(runner, "main", fake_main)
    import asyncio
    asyncio.run(runmonitor.run_item(CHECK, {"alerts": {"after": 5, "recovery": False}}, None))
    assert seen == [(5, False)]


# ---- hidden Chrome, health --------------------------------------------------------------------------------------

def test_worker_hides_chrome_by_default_but_never_the_login_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEADLESS", raising=False)
    assert worker.child_env("monitor")["HEADLESS"] == "1" and worker.child_env("flow")["HEADLESS"] == "1"
    assert "HEADLESS" not in worker.child_env("login")
    monkeypatch.setenv("HEADLESS", "0")  # someone wants to watch: their choice
    assert worker.child_env("monitor")["HEADLESS"] == "0"


def test_in_docker_the_worker_shows_chrome_on_the_recorded_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEADLESS", raising=False)
    monkeypatch.setattr(worker, "linux_capture", lambda: True)  # Xvfb + ffmpeg: a hidden Chrome = blank clips
    assert worker.child_env("monitor")["HEADLESS"] == "0"


def test_health_shows_worker_and_database_even_with_an_empty_queue(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    h = client.get("/api/status").json()["health"]
    assert h["db"] is True and h["worker"] is False  # never checked in
    jobqueue.beat()
    assert client.get("/api/status").json()["health"]["worker"] is True
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
    s = client.get("/api/status").json()
    assert s["health"] == {"db": False, "worker": None, "worker_seen_s": None} and s["job"] is None
