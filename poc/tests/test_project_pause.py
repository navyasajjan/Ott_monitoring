"""Per-project pause (D-68): a paused project is never scheduled, queued, started or run; other projects still run;
an unknown pause state (database configured but down) counts as paused; the global kill switch still wins."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from psycopg import OperationalError
from psycopg.types.json import Jsonb

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, flowstore, jobqueue, monitors, pause, runner, sweep, worker  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402
from monitor.detection.rules import Verdict  # noqa: E402
from monitor.flow.validate import validate  # noqa: E402

TARGETS = [{"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live", "live": True},
           {"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8"}]
FLOW = {"schema": 1, "name": "f", "objective": "o", "target": "test",
        "steps": [{"id": "s1", "action": "open_app"}, {"id": "s2", "action": "start_playback"}, {"id": "s3", "action": "watch_playback"}]}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(sweep, "TARGET", "chan")  # Check live TV and the sweep play aha's live target
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "pass"])
    db.connect().execute("UPDATE projects SET state='active', paused=false, min_interval_min=15")
    db.connect().execute("UPDATE projects SET paused=true WHERE id='aha'")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)
    db.connect().execute("UPDATE projects SET paused=(id='aha'), state=CASE WHEN id='manorama' THEN 'blocked' ELSE 'active' END")


def mon(project: str, target: str) -> int:
    items = [{"kind": "check", "target": target, "tests": ["black-screen"], "on_fail": "continue"}]
    return db.connect().execute(
        "INSERT INTO monitors (project, name, items, live_every_min, vod_every_min, mode, state, created_at, updated_at) "
        "VALUES (%s,'m',%s,15,15,'scheduled','running','t','t') RETURNING id", (project, Jsonb(items))).fetchone()["id"]


def test_scheduler_skips_a_paused_project_only(client: TestClient) -> None:
    aha, ts = mon("aha", "chan"), mon("test-streams", "test")
    made = monitors.tick(datetime(2026, 12, 2, 12, tzinfo=timezone.utc))
    assert [monitors.run(r)["monitor_id"] for r in made] == [ts]
    assert aha not in {monitors.run(r)["monitor_id"] for r in made}


def test_manual_runs_refused_for_a_paused_project(client: TestClient) -> None:
    aha = mon("aha", "chan")
    r = client.post(f"/api/monitors/{aha}/run")
    assert r.status_code == 409 and "paused" in r.json()["detail"]
    assert client.post(f"/api/monitors/{aha}/state", json={"state": "running"}).status_code == 409
    assert client.post("/api/run/start", json={"kind": "live", "project": "aha"}).status_code == 409  # Check live TV = aha
    assert client.post("/api/run/start", json={"kind": "sweep", "limit": 5, "project": "aha"}).status_code == 409
    assert client.post("/api/projects/aha/accounts/chan/login").status_code == 409
    assert jobqueue.recent() == []
    ts = mon("test-streams", "test")
    assert client.post(f"/api/monitors/{ts}/run").status_code == 200  # other projects still run


def test_flow_trial_refused_before_any_run_row_when_paused(client: TestClient) -> None:
    fid = flowstore.create("test-streams", FLOW)
    flowstore.set_checked(fid, 1, validate(FLOW)[0], [])
    client.post("/api/projects/test-streams/pause", json={"paused": True})
    assert client.post(f"/api/flows/{fid}/trial").status_code == 409
    assert flowstore.runs(fid) == []


def test_worker_cancels_a_queued_job_of_a_project_paused_later(client: TestClient) -> None:
    rid = monitors.run_now(mon("test-streams", "test"), "me")
    client.post("/api/projects/test-streams/pause", json={"paused": True})
    assert worker.run_next()
    job = jobqueue.get(monitors.run(rid)["job_id"])
    assert job["state"] == "cancelled" and "test-streams is paused" in job["note"]


def test_terminal_check_skips_paused_project_targets(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    async def fake(pw, t, want):  # noqa: ANN001
        seen.append(t["name"])
        return Verdict(True, []), config.RUNS

    monkeypatch.setattr(runner.browser, "check_target", fake)
    asyncio.run(runner.main(None, False))
    assert seen == ["test"]


def test_unknown_pause_state_counts_as_paused(monkeypatch: pytest.MonkeyPatch) -> None:
    def down() -> None:
        raise OperationalError("connection refused")
    monkeypatch.setattr(pause.db, "url", lambda: "postgresql://x@127.0.0.1:1/x")
    monkeypatch.setattr(pause.db, "connect", down)
    assert pause.paused_projects() is None and pause.is_paused("test-streams")


def test_no_database_configured_means_kill_switch_only(monkeypatch: pytest.MonkeyPatch) -> None:
    def unset() -> str:
        raise OperationalError("DATABASE_URL is not set")
    monkeypatch.setattr(pause.db, "url", unset)
    assert pause.paused_projects() == set() and not pause.is_paused("aha")


def test_kill_switch_still_wins_and_pause_changes_are_audited(client: TestClient) -> None:
    ts = mon("test-streams", "test")
    (config.RUNS / "PAUSE").write_text("x")  # the global kill switch
    assert client.post(f"/api/monitors/{ts}/run").status_code == 409
    (config.RUNS / "PAUSE").unlink()
    ok = {"paused": False, "confirm": "aha", "reason": "platform OK for today's run"}
    assert client.post("/api/projects/aha/pause", json=ok).json()["paused"] is False
    row = json.loads((config.RUNS / "audit.jsonl").read_text().splitlines()[-1])
    assert row["action"] == "project-resume" and row["project"] == "aha" and row["reason"] == ok["reason"]


def test_resume_needs_the_typed_project_id_and_a_reason(client: TestClient) -> None:
    """D-74: one stray click or a script cannot resume a project; pausing stays one click."""
    for body in ({"paused": False}, {"paused": False, "confirm": "aha"}, {"paused": False, "reason": "because"},
                 {"paused": False, "confirm": "test-streams", "reason": "because"},
                 {"paused": False, "confirm": "aha", "reason": "   ok   "}):
        assert client.post("/api/projects/aha/pause", json=body).status_code == 422, body
        assert pause.is_paused("aha"), body
    assert client.post("/api/projects/test-streams/pause", json={"paused": True}).json()["paused"] is True
    assert client.post("/api/projects/test-streams/pause",
                       json={"paused": False, "confirm": " test-streams ", "reason": "back on"}).json()["paused"] is False


def test_a_project_without_its_platform_ok_runs_nothing_on_any_path(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """D-89: 'not active' (no written platform OK, Safety 3) holds like a pause on every path: API, worker, monitor
    runner, terminal check, scheduler. Before, Check live TV and the sweep only asked about pause."""
    db.connect().execute("UPDATE projects SET paused=false, state='blocked' WHERE id='aha'")
    assert pause.is_paused("aha") and not pause.is_paused("test-streams")
    assert client.post("/api/run/start", json={"kind": "live", "project": "aha"}).status_code == 409
    assert client.post("/api/run/start", json={"kind": "sweep", "limit": 5, "project": "aha"}).status_code == 409
    jid = jobqueue.add("sweep", {"project": "aha", "limit": 5}, "queued before the OK was withdrawn")
    assert worker.run_next() and jobqueue.get(jid)["state"] == "cancelled"
    seen: list[str] = []

    async def fake(pw, t, want):  # noqa: ANN001
        seen.append(t["name"])
        return Verdict(True, []), config.RUNS
    monkeypatch.setattr(runner.browser, "check_target", fake)
    asyncio.run(runner.main(None, False))
    assert seen == ["test"]
    aha = mon("aha", "chan")
    assert monitors.tick(datetime(2026, 12, 2, 12, tzinfo=timezone.utc)) == []
    with pytest.raises(jobqueue.Refused):
        monitors.run_now(aha, "me")


def test_one_bad_monitor_never_stops_the_others_schedule(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    bad, good = mon("test-streams", "test"), mon("test-streams", "test")
    real = monitors.calendar
    monkeypatch.setattr(monitors, "calendar", lambda m: (_ for _ in ()).throw(ValueError("broken schedule")) if m["id"] == bad else real(m))
    made = monitors.tick(datetime(2026, 12, 2, 12, tzinfo=timezone.utc))
    assert [monitors.run(r)["monitor_id"] for r in made] == [good]


def test_only_one_worker_runs(pg: None) -> None:
    """D-89: a second worker would end the first one's running jobs as orphans and play a second stream at once."""
    first = worker.only_worker()
    assert first is not None and worker.only_worker() is None
    first.close()  # the first worker ends (or crashes): its lock goes with its connection
    again = worker.only_worker()
    assert again is not None
    again.close()


def test_a_worker_whose_lock_died_takes_it_again_or_stops(pg: None) -> None:
    """D-89 review: the lock dies with its connection (Postgres restart); the worker must not run on without it."""
    first = worker.only_worker()
    first.close()  # what a database restart does to it
    again = worker.keep_only_worker(first)
    assert again is not first and worker.only_worker() is None
    again.close()
    other = worker.only_worker()  # another worker got it while this one's connection was down
    with pytest.raises(SystemExit):
        worker.keep_only_worker(again)
    other.close()
