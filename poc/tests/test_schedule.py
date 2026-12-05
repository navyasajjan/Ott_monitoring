"""D-72: clock schedules (once, daily, weekly, custom; timezone; project minimum; no catch-up bursts; no overlap),
stopping a run (Cancel while waiting, Abort while running, worker crash) without touching its schedule, and
schedule management (duplicate paused, delete keeps history, next run shown before saving)."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from psycopg.types.json import Jsonb

from monitor import config, db, flowstore, jobqueue, monitors

IST = ZoneInfo("Asia/Kolkata")
TARGETS = [{"name": "live1", "live": True, "kind": "hls", "source": "test", "url": "https://x/a.m3u8"},
           {"name": "vod1", "live": False, "kind": "hls", "source": "test", "url": "https://x/b.m3u8"}]
ITEMS = [{"kind": "check", "target": "live1", "tests": ["black-screen"], "on_fail": "continue"},
         {"kind": "check", "target": "vod1", "tests": ["black-screen"], "on_fail": "continue"}]


def at(day: int, h: int, m: int = 0) -> datetime:
    """A time in December 2026, India time (1 Dec 2026 is a Tuesday)."""
    return datetime(2026, 12, day, h, m, tzinfo=IST)


@pytest.fixture(autouse=True)
def _targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])


def mk(schedule: dict[str, Any] | None, state: str = "running", floor: int = 15) -> int:
    con = db.connect()
    con.execute("UPDATE projects SET min_interval_min=%s, state='active' WHERE id='test-streams'", (floor,))
    return con.execute("INSERT INTO monitors (project, name, items, mode, schedule, state, created_at, updated_at) "
                       "VALUES ('test-streams','m',%s,'scheduled',%s,%s,'t','t') RETURNING id",
                       (Jsonb(ITEMS), Jsonb(schedule), state)).fetchone()["id"]


def runs_of(mid: int) -> list[dict[str, Any]]:
    return db.connect().execute("SELECT * FROM monitor_runs WHERE monitor_id=%s ORDER BY id", (mid,)).fetchall()


# ---------------------------------------------------------------- slots


def test_daily_weekly_custom_and_once_slots_in_their_timezone() -> None:
    daily = {"type": "daily", "tz": "Asia/Kolkata", "times": ["18:00"]}
    assert monitors.next_slot(daily, at(1, 17)) == at(1, 18)
    assert monitors.next_slot(daily, at(1, 18)) == at(2, 18)  # strictly after
    weekly = {"type": "weekly", "tz": "Asia/Kolkata", "days": [0], "times": ["06:30"]}  # Mondays
    assert monitors.next_slot(weekly, at(1, 12)) == at(7, 6, 30)
    custom = {"type": "custom", "tz": "Asia/Kolkata", "days": [1, 3], "times": ["18:00", "09:00"]}  # Tue, Thu
    assert monitors.next_slot(custom, at(1, 10)) == at(1, 18) and monitors.next_slot(custom, at(1, 19)) == at(3, 9)
    once = {"type": "once", "tz": "Asia/Kolkata", "at": "2026-12-05T07:15"}
    assert monitors.next_slot(once, at(1, 0)) == at(5, 7, 15) and monitors.next_slot(once, at(5, 8)) is None
    utc = {"type": "daily", "tz": "UTC", "times": ["00:00"]}
    assert monitors.next_slot(utc, at(1, 12)) == datetime(2026, 12, 2, tzinfo=timezone.utc)  # 05:30 India time


def test_the_project_minimum_skips_a_slot_too_close_and_preview_shows_it() -> None:
    s = {"type": "custom", "tz": "Asia/Kolkata", "days": list(range(7)), "times": ["10:00", "10:10", "11:00"]}
    assert monitors.after_run(s, at(1, 10), 15) == at(1, 11)
    assert monitors.preview(s, 15, at(1, 9)) == [at(1, 10), at(1, 11), at(2, 10)]


# ---------------------------------------------------------------- scheduler


def test_a_daily_schedule_runs_at_its_time_and_a_long_outage_never_bursts(pg) -> None:
    mid = mk({"type": "daily", "tz": "Asia/Kolkata", "times": ["18:00"]})
    monitors.reslot(mid, at(1, 12))
    assert monitors.get(mid)["next_live_at"] == at(1, 18)
    assert monitors.tick(at(1, 17, 59)) == []
    assert len(monitors.tick(at(1, 18))) == 2  # Live TV and VOD, one job each
    assert monitors.get(mid)["next_vod_at"] == at(2, 18)
    db.connect().execute("UPDATE monitor_runs SET state='passed'")
    assert len(monitors.tick(at(5, 9))) == 2  # worker down three days: one run per group, not three
    assert monitors.get(mid)["next_live_at"] == at(5, 18)


def test_a_one_time_schedule_runs_once_then_stops(pg) -> None:
    mid = mk({"type": "once", "tz": "Asia/Kolkata", "at": "2026-12-03T07:00"})
    monitors.reslot(mid, at(1, 12))
    assert len(monitors.tick(at(3, 7))) == 2
    m = monitors.get(mid)
    assert m["state"] == "stopped" and m["next_live_at"] is None and m["next_vod_at"] is None
    assert monitors.tick(at(4, 7)) == []


def test_a_group_still_running_is_not_queued_again_and_runs_once_when_free(pg) -> None:
    mid = mk({"type": "custom", "tz": "Asia/Kolkata", "days": list(range(7)), "times": ["10:00", "12:00"]})
    monitors.reslot(mid, at(1, 9))
    monitors.tick(at(1, 10))
    db.connect().execute("UPDATE monitor_runs SET state='running'")
    assert monitors.tick(at(1, 12)) == []  # no overlap with the run still playing
    db.connect().execute("UPDATE monitor_runs SET state='passed'")
    assert len(monitors.tick(at(1, 12, 5))) == 2 and monitors.get(mid)["next_live_at"] == at(2, 10)


def test_run_now_refuses_while_any_run_of_the_monitor_waits(pg) -> None:
    mid = mk(None, state="stopped")
    monitors.run_now(mid, "me")
    with pytest.raises(jobqueue.Refused):
        monitors.run_now(mid, "me")


# ---------------------------------------------------------------- stopping a run


def _running_run(mid: int) -> tuple[int, int]:
    rid = monitors.run_now(mid, "me")
    job = jobqueue.claim()
    monitors.update_run(rid, state="running", results={"items": [
        {"n": 1, "state": "PASSED", "run_id": "r1"}, {"n": 2, "state": "RUNNING"}, {"n": 3, "state": "QUEUED"}]})
    return rid, job["id"]


def test_cancel_while_waiting_closes_the_run_as_cancelled(pg) -> None:
    mid = mk(None, state="stopped")
    rid = monitors.run_now(mid, "me")
    jobqueue.cancel(monitors.run(rid)["job_id"])
    assert monitors.settle() == 1
    assert monitors.run(rid)["state"] == "cancelled"


def test_abort_keeps_finished_items_marks_the_playing_one_aborted_and_the_rest_cancelled(pg) -> None:
    mid = mk({"type": "daily", "tz": "Asia/Kolkata", "times": ["18:00"]})
    monitors.reslot(mid, at(1, 12))
    before = monitors.get(mid)
    rid, jid = _running_run(mid)
    jobqueue.cancel(jid)
    r = monitors.run(rid)
    assert r["state"] == "running" and r["job_cancel"] is True  # shown as Aborting until the worker has ended it
    assert monitors.settle() == 0
    jobqueue.finish(jid, "aborted", note="aborted by hand")  # what the worker writes once the tree is gone
    monitors.settle()
    r = monitors.run(rid)
    assert r["state"] == "aborted" and [i["state"] for i in r["results"]["items"]] == ["PASSED", "ABORTED", "CANCELLED"]
    assert r["results"]["items"][0]["run_id"] == "r1" and r["ended_at"]
    after = monitors.get(mid)  # only this run stopped: the schedule carries on
    assert after["state"] == "running" and after["next_live_at"] == before["next_live_at"]
    monitors.update_run(rid, state="passed")  # a runner left over cannot undo it
    assert monitors.run(rid)["state"] == "aborted"


def test_a_worker_crash_marks_the_run_aborted_as_interrupted_never_running(pg) -> None:
    mid = mk(None, state="stopped")
    rid, _ = _running_run(mid)
    assert jobqueue.lost() == 1
    monitors.settle()
    r = monitors.run(rid)
    assert r["state"] == "aborted" and "crash or restart" in r["results"]["note"]
    assert not jobqueue.claim()  # never re-run by itself (BR-001)


def test_flow_runs_of_a_stopped_job_are_closed_too(pg) -> None:
    con = db.connect()
    fid = con.execute("INSERT INTO flows (project, name, created_at, updated_at) VALUES ('test-streams','f','t','t') RETURNING id").fetchone()["id"]
    run_ids = [flowstore.add_run(fid, 1, True, {"target": "live1"}, {}) for _ in range(2)]
    jid = jobqueue.add("flow", {"flow_runs": run_ids}, "me")
    flowstore.link_job(run_ids, jid)
    jobqueue.claim()
    flowstore.start_run(run_ids[0])
    jobqueue.finish(jid, "aborted", note="aborted by hand")
    monitors.settle()
    assert [flowstore.run(i)["state"] for i in run_ids] == ["aborted", "cancelled"]


# ---------------------------------------------------------------- API


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from monitor import worker
    from monitor.dashboard.app import app as dash_app

    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "PAUSE_FILE", runs / "PAUSE")
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "import time; time.sleep(60)"])
    db.connect().execute("UPDATE projects SET min_interval_min=15, state='active' WHERE id='test-streams'")
    return TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)


def body(**kw: Any) -> dict[str, Any]:
    return {"name": "Evening", "items": [ITEMS[0]], "mode": "scheduled", **kw}


@pytest.mark.parametrize("sched,why", [
    ({"type": "once", "at": "2020-01-01T10:00"}, "already passed"),
    ({"type": "weekly", "times": ["06:00"]}, "pick at least one day"),
    ({"type": "daily", "times": ["06:00", "07:00"]}, "use Custom"),
    ({"type": "custom", "days": [0], "times": ["06:00", "06:10"]}, "minimum of 15 min apart"),
    ({"type": "daily", "times": ["25:00"]}, "HH:MM"),
    ({"type": "daily", "tz": "Mars/Base", "times": ["06:00"]}, "unknown timezone"),
])
def test_bad_schedules_are_refused_in_plain_words(client, sched, why) -> None:
    r = client.post("/api/projects/test-streams/monitors", json=body(schedule=sched))
    assert r.status_code == 422 and why in r.text


def test_create_shows_next_runs_edit_reslots_duplicate_is_paused_delete_keeps_history(client) -> None:
    sched = {"type": "custom", "tz": "Asia/Kolkata", "days": [0, 1, 2, 3, 4, 5, 6], "times": ["06:00", "18:00"]}
    p = client.post("/api/projects/test-streams/schedule-preview", json={"schedule": sched}).json()
    assert len(p["next"]) == 3 and p["problem"] is None
    m = client.post("/api/projects/test-streams/monitors", json=body(schedule=sched)).json()
    assert m["schedule"] == {**sched, "times": ["06:00", "18:00"]}
    m = client.post(f"/api/monitors/{m['id']}/state", json={"state": "running"}).json()
    assert m["next_live_at"] and m["next_vod_at"] is None  # only Live TV items
    e = client.put(f"/api/monitors/{m['id']}", json=body(items=ITEMS, schedule={**sched, "times": ["07:00"]})).json()
    assert e["next_vod_at"] and datetime.fromisoformat(e["next_live_at"]).astimezone(IST).strftime("%H:%M") == "07:00"
    run = client.post(f"/api/monitors/{m['id']}/run").json()["run"]
    d = client.post(f"/api/monitors/{m['id']}/duplicate").json()
    assert d["state"] == "paused" and d["name"] == "Evening (copy)" and d["next_live_at"] is None and d["id"] != m["id"]
    gone = client.delete(f"/api/monitors/{m['id']}").json()
    assert gone["archived"] is True and gone["state"] == "stopped"
    assert client.get(f"/api/monitor-runs/{run}").json()["state"] == "cancelled"  # its waiting run stopped, row kept
    assert any(r["id"] == run for r in client.get("/api/projects/test-streams/monitor-runs").json())


def test_cancel_endpoint_closes_a_waiting_run_at_once(client) -> None:
    m = client.post("/api/projects/test-streams/monitors", json=body(mode="once")).json()
    run = client.post(f"/api/monitors/{m['id']}/run").json()["run"]
    job = client.get(f"/api/monitor-runs/{run}").json()["job_id"]
    assert client.post(f"/api/jobs/{job}/cancel").status_code == 200
    assert client.get(f"/api/monitor-runs/{run}").json()["state"] == "cancelled"
