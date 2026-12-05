"""D-86: the scheduler plans slots on a fixed grid (no drift), queues each slot once, never overlaps a run of the same
group, never bursts after a gap, and ticks apart from the worker, so a long check does not delay the next slot."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
import pytest
from psycopg.types.json import Jsonb

from monitor import config, db, jobqueue, monitors, scheduler

TARGETS = [{"name": "live1", "live": True, "kind": "hls", "source": "test", "url": "https://x/a.m3u8"}]
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


@pytest.fixture(autouse=True)
def _targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])


def mk(every: int = 15) -> int:
    con = db.connect()
    con.execute("UPDATE projects SET min_interval_min=15, paused=false, state='active' WHERE id='test-streams'")
    items = [{"kind": "check", "target": "live1", "tests": ["freeze-detection"], "on_fail": "continue"}]
    return con.execute("INSERT INTO monitors (project, name, items, live_every_min, mode, state, next_live_at, created_at, updated_at) "
                       "VALUES ('test-streams','m',%s,%s,'scheduled','running',%s,'t','t') RETURNING id",
                       (Jsonb(items), every, T0)).fetchone()["id"]


def runs(mid: int) -> list[dict[str, Any]]:
    return db.connect().execute("SELECT * FROM monitor_runs WHERE monitor_id=%s ORDER BY id", (mid,)).fetchall()


def finish_all() -> None:
    db.connect().execute("UPDATE monitor_runs SET state='passed'")


def test_a_late_tick_keeps_the_planned_grid(pg: None) -> None:
    mid = mk()
    monitors.tick(at(7))  # the tick came 7 min late (before D-86: the next slot became 12:22)
    assert runs(mid)[0]["planned_at"] == T0
    assert monitors.get(mid)["next_live_at"] == at(15)


def test_slots_missed_while_nothing_ticked_are_skipped_not_caught_up(pg: None) -> None:
    mid = mk()
    assert len(monitors.tick(at(67))) == 1  # one hour down: one run, not four
    assert monitors.get(mid)["next_live_at"] == at(75)  # next slot on the grid, in the future
    finish_all()
    assert monitors.tick(at(68)) == []


def test_a_slot_waits_for_the_previous_run_then_runs_once(pg: None) -> None:
    mid = mk()
    monitors.tick(at(0))
    db.connect().execute("UPDATE monitor_runs SET state='running'")
    assert monitors.tick(at(15)) == [] and monitors.tick(at(29)) == []  # no overlap
    finish_all()
    assert len(monitors.tick(at(33))) == 1  # the 12:15 slot, late, once (12:30 is skipped: no burst)
    r = runs(mid)[-1]
    assert r["planned_at"] == at(15) and r["queued_at"] is not None
    assert monitors.get(mid)["next_live_at"] == at(45)


def test_the_same_slot_is_never_queued_twice(pg: None) -> None:
    mid = mk()
    m = monitors.get(mid)
    items = m["items"]
    monitors.enqueue(m, items, "a", "live", planned_at=T0)
    with pytest.raises(psycopg.errors.UniqueViolation):
        monitors.enqueue(m, items, "b", "live", planned_at=T0)
    assert len(runs(mid)) == 1 and jobqueue.recent(10)[0]["state"] == "queued" and len(jobqueue.recent(10)) == 1


def test_two_ticks_at_once_queue_one_run(pg: None) -> None:
    mid = mk()
    assert len(monitors.tick(at(1))) == 1 and monitors.tick(at(1)) == []
    assert len(runs(mid)) == 1


def test_the_scheduler_queues_while_a_job_plays(pg: None) -> None:
    mid = mk()
    jobqueue.add("live", {}, "me")
    assert jobqueue.claim()  # the worker is busy with a long check
    assert len(monitors.tick(at(0))) == 1  # before D-86 the worker only ticked between jobs
    assert runs(mid)[0]["state"] == "queued"


def test_the_kill_switch_queues_nothing(pg: None, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    mk()
    (tmp_path / "own-PAUSE").write_text("x")
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "own-PAUSE")
    assert scheduler.tick_once() == []


def test_a_shorter_interval_applies_at_once(pg: None) -> None:
    mid = mk(every=1440)
    db.connect().execute("UPDATE monitors SET next_live_at=%s WHERE id=%s", (at(1440), mid))
    db.connect().execute("UPDATE monitors SET live_every_min=15 WHERE id=%s", (mid,))
    monitors.reslot(mid, at(0))
    assert monitors.get(mid)["next_live_at"] == at(15)


def test_the_scheduler_thread_ticks_on_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    calls = threading.Event()
    monkeypatch.setattr(scheduler, "TICK_S", 0.01)
    monkeypatch.setattr(monitors, "tick", lambda *a: calls.set() or [])
    stop = scheduler.start()
    try:
        assert calls.wait(2)
    finally:
        stop.set()
