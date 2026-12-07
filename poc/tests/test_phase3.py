"""Dashboard Phase 3 (docs/dashboard-phase3-plan.md): manual Retry (D-90), schedule list."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from psycopg.types.json import Jsonb

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, jobqueue, monitors, worker  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402

TARGETS = [{"name": "live1", "live": True, "kind": "hls", "source": "test", "url": "https://x/a.m3u8"},
           {"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live"}]
CHECK = {"kind": "check", "target": "live1", "tests": ["black-screen"], "on_fail": "continue"}
AHA = {"kind": "check", "target": "chan", "tests": ["black-screen"], "on_fail": "continue"}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "pass"])
    db.connect().execute("UPDATE projects SET state='active', paused=false, min_interval_min=15 WHERE id IN ('aha', 'test-streams')")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})


def finished(project: str, items: list[dict[str, Any]], states: list[str]) -> int:
    """A monitor run that already played: its items ended in `states`; its job is done."""
    mid = db.connect().execute("INSERT INTO monitors (project, name, items, mode, created_at, updated_at) "
                               "VALUES (%s,'m',%s,'once','t','t') RETURNING id", (project, Jsonb(items))).fetchone()["id"]
    rid = monitors.run_now(mid, "t")
    jobqueue.finish(monitors.run(rid)["job_id"], 0) if hasattr(jobqueue, "finish") else \
        db.connect().execute("UPDATE jobs SET state='done'")
    rows = [{"n": n, "kind": it["kind"], "item": it, "state": s} for n, (it, s) in enumerate(zip(items, states), 1)]
    monitors.update_run(rid, state="failed", ended_at="t", results={"items": rows})
    return rid


def retry(client: TestClient, rid: int, n: int, **body: Any):
    return client.post(f"/api/monitor-runs/{rid}/items/{n}/retry", json=body)


def test_retry_queues_exactly_that_one_item_with_the_runs_own_settings(client: TestClient) -> None:
    rid = finished("test-streams", [CHECK, {**CHECK, "tests": ["freeze-detection"]}], ["PASSED", "FAILED"])
    r = retry(client, rid, 2)
    assert r.status_code == 200, r.text
    new = monitors.run(r.json()["run"])
    assert new["state"] == "queued" and new["monitor_id"] == monitors.run(rid)["monitor_id"]
    assert new["definition"]["items"] == [{**CHECK, "tests": ["freeze-detection"]}]
    assert new["definition"]["retry_of"] == {"run": rid, "item": 2}
    assert [j["state"] for j in jobqueue.recent()].count("queued") == 1


def test_retry_refuses_passed_items_running_runs_sweeps_and_missing_items(client: TestClient) -> None:
    rid = finished("test-streams", [CHECK, {"kind": "sweep", "limit": 5}], ["PASSED", "FAILED"])
    assert retry(client, rid, 1).status_code == 409  # passed
    assert "never retried" in retry(client, rid, 2).json()["detail"]  # catalogue batch (Safety 5)
    assert retry(client, rid, 9).status_code == 404
    monitors.update_run(rid, state="running")
    assert retry(client, rid, 1).status_code == 409


def test_retry_refused_while_the_same_item_waits_and_on_a_paused_project(client: TestClient) -> None:
    rid = finished("test-streams", [CHECK], ["ERROR"])
    assert retry(client, rid, 1).status_code == 200
    assert "already waiting" in retry(client, rid, 1).json()["detail"]  # a double click queues one retry
    rid2 = finished("test-streams", [CHECK], ["FAILED"])
    db.connect().execute("UPDATE projects SET paused=true WHERE id='test-streams'")
    assert retry(client, rid2, 1).status_code == 409


def test_retry_on_a_platform_needs_the_persons_confirm(client: TestClient) -> None:
    rid = finished("aha", [AHA], ["FAILED"])
    r = retry(client, rid, 1)
    assert r.status_code == 428 and "aha" in r.json()["detail"] and not [j for j in jobqueue.recent() if j["state"] == "queued"]
    assert retry(client, rid, 1, confirm=True).status_code == 200


def test_retry_refused_on_a_not_active_project_and_under_the_kill_switch(client: TestClient) -> None:
    rid = finished("aha", [AHA], ["FAILED"])
    db.connect().execute("UPDATE projects SET state='blocked' WHERE id='aha'")
    assert retry(client, rid, 1, confirm=True).status_code == 409
    db.connect().execute("UPDATE projects SET state='active' WHERE id='aha'")
    (config.RUNS / "PAUSE").write_text("x")  # the kill switch as the dashboard reads it
    assert retry(client, rid, 1, confirm=True).status_code == 409


# ---- schedule list -------------------------------------------------------------------------------------------------

def scheduled(project: str, name: str, mode: str = "scheduled", state: str = "running", **cols: Any) -> int:
    cols = {"live_every_min": None, "vod_every_min": None, "schedule": None, **cols}
    return db.connect().execute(
        "INSERT INTO monitors (project, name, items, mode, state, live_every_min, vod_every_min, schedule, created_at, updated_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'t','t') RETURNING id",
        (project, name, Jsonb([CHECK]), mode, state, cols["live_every_min"], cols["vod_every_min"],
         Jsonb(cols["schedule"]) if cols["schedule"] else None)).fetchone()["id"]


def test_schedule_list_shows_every_project_and_matches_the_preview(client: TestClient) -> None:
    daily = {"type": "daily", "tz": "UTC", "times": ["06:00", "18:00"]}
    a = scheduled("test-streams", "clock", schedule=daily)
    monitors.reslot(a)
    b = scheduled("aha", "every 30", live_every_min=30)
    monitors.reslot(b)
    scheduled("test-streams", "paused one", state="paused", live_every_min=30)
    scheduled("test-streams", "one-off", mode="once")
    rows = {r["name"]: r for r in client.get("/api/schedules").json()}
    assert set(rows) == {"clock", "every 30", "paused one"}  # run-once monitors have no schedule
    assert rows["clock"]["next"] == [t.isoformat() for t in monitors.preview(daily, 15)]
    t = [datetime.fromisoformat(x) for x in rows["every 30"]["next"]]
    assert len(t) == 3 and t[1] - t[0] == t[2] - t[1] == timedelta(minutes=30)
    assert rows["paused one"]["next"] == [] and rows["every 30"]["project"] == "aha"


def test_schedule_list_shows_nothing_due_on_a_held_project_and_pause_works_from_it(client: TestClient) -> None:
    a = scheduled("test-streams", "s", live_every_min=30)
    monitors.reslot(a)
    db.connect().execute("UPDATE projects SET paused=true WHERE id='test-streams'")
    row = client.get("/api/schedules").json()[0]
    assert row["project_held"] and row["next"] == []
    db.connect().execute("UPDATE projects SET paused=false WHERE id='test-streams'")
    assert client.post(f"/api/monitors/{a}/state", json={"state": "paused"}).status_code == 200
    assert client.get("/api/schedules").json()[0]["state"] == "paused"


def test_upcoming_never_shows_a_slot_in_the_past(pg: None) -> None:
    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    m = {"state": "running", "mode": "scheduled", "project": "test-streams", "schedule": None, "live_every_min": 20,
         "vod_every_min": None, "next_live_at": now - timedelta(minutes=5), "next_vod_at": None}
    assert monitors.upcoming(m, now=now)[0] == now


# ---- incidents: acknowledge, resolve, false alarm, notes (D-92) ----------------------------------------------------

def failed_run(name: str, ok: bool = False) -> str:
    d = config.RUNS / name
    d.mkdir()
    (d / "result.json").write_text(json.dumps({"ok": ok, "reasons": [] if ok else ["BLACK"], "stats": {"start_s": 2.0}}))
    (d / "samples.json").write_text("[]")
    return name


def incident(client: TestClient) -> dict[str, Any]:
    return client.get("/api/overview").json()["incidents"][0]


def act(client: TestClient, key: str, action: str, note: str | None = None):
    return client.post(f"/api/incidents/{key}/action", json={"action": action, "note": note})


def test_acknowledge_then_resolve_by_hand_and_a_new_failure_opens_it_again(client: TestClient) -> None:
    failed_run("20261207-100000_chan")
    failed_run("20261207-101500_chan")
    i = incident(client)
    assert i["key"] == "chan@20261207-100000_chan" and i["status"] == "open"
    assert act(client, i["key"], "acknowledge", "looking at the CDN").json()["status"] == "acknowledged"
    i = incident(client)
    assert i["acknowledged"]["at"] and i["history"][0]["note"] == "looking at the CDN"
    assert act(client, i["key"], "resolve").json()["status"] == "resolved_by_hand"
    failed_run("20991231-235900_chan")  # a run that fails after the hand resolve: open again, same incident
    assert incident(client)["status"] == "acknowledged"
    failed_run("21000101-000000_chan", ok=True)
    assert incident(client)["status"] == "resolved"  # the pass closes it, as before


def test_false_alarm_labels_every_run_of_the_incident(client: TestClient) -> None:
    runs = [failed_run(f"20261207-10{m}00_chan") for m in ("00", "15", "30")]
    key = incident(client)["key"]
    assert act(client, key, "false_alarm", "staging was down for a deploy").json()["false_alarm"] is True
    labels = [json.loads(line) for line in (config.RUNS / "labels.jsonl").read_text().splitlines()]
    assert {(r["run_id"], r["label"]) for r in labels} == {(r, "false") for r in runs}
    assert act(client, key, "real").json()["false_alarm"] is False  # changed mind: the newest wins


def test_incident_actions_refuse_unknown_incidents_empty_notes_and_bad_actions(client: TestClient) -> None:
    failed_run("20261207-100000_chan")
    failed_run("20261207-101500_chan")
    key = incident(client)["key"]
    assert act(client, "chan@nope", "acknowledge").status_code == 404
    assert act(client, key, "note", "   ").status_code == 422
    assert act(client, key, "delete").status_code == 422
    assert act(client, key, "note", "x" * 1001).status_code == 422
    assert client.post(f"/api/incidents/{key}/action", json={"action": "note", "note": "hi"},
                       headers={"X-Monitor-Request": ""}).status_code == 403  # no CSRF header (D-84)


def test_an_operator_acts_only_on_incidents_of_its_own_projects(client: TestClient) -> None:
    from monitor.dashboard import security

    failed_run("20261207-100000_chan")  # chan belongs to aha
    op, ui = security.User("op", "operator", frozenset({"test-streams"})), {"x-monitor-request": "1"}
    path = "/api/incidents/chan@20261207-100000_chan/action"
    assert security.refuse("POST", path, ui, op) == (403, "op may not change project aha")
    assert security.refuse("POST", path, ui, security.User("o2", "operator", frozenset({"aha"}))) is None
