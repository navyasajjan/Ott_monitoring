"""Backend B2: the job queue in Postgres and the worker that runs one job at a time."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from monitor import config, db, jobqueue, worker

OK = [sys.executable, "-c", "print('ran')"]


@pytest.fixture()
def q(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None) -> Path:
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(worker, "command", lambda kind, args: OK)
    monkeypatch.setattr(worker.pause, "paused_projects", lambda: set())  # queue order here; pausing: test_project_pause.py
    return runs


def test_jobs_run_one_after_another_in_order(q: Path) -> None:
    a = jobqueue.add("live", {}, "me")
    b = jobqueue.add("monitor", {"monitor_run": 1}, "me")
    assert jobqueue.get(b)["state"] == "queued"  # the second one waits
    assert worker.run_next()
    assert jobqueue.get(a)["state"] == "done" and jobqueue.get(b)["state"] == "queued"
    assert worker.run_next()
    assert jobqueue.get(b)["state"] == "done" and jobqueue.get(b)["exit_code"] == 0
    assert not worker.run_next()  # queue empty
    assert (q / "jobs" / f"{b}.log").read_text().strip() == "ran"


def test_claim_never_hands_out_the_same_job_twice(q: Path) -> None:
    jobqueue.add("live", {}, "me")
    jobqueue.add("sweep", {"limit": 5}, "me")
    first, second = jobqueue.claim(), jobqueue.claim()
    assert first and second and first["id"] != second["id"]
    assert jobqueue.claim() is None


def test_duplicates_and_a_second_sweep_are_refused(q: Path) -> None:
    jobqueue.add("sweep", {"limit": 5}, "me")
    for kind, args in (("sweep", {"limit": 5}), ("sweep", {"limit": 9})):
        with pytest.raises(jobqueue.Refused):
            jobqueue.add(kind, args, "me")
    jobqueue.add("live", {}, "me")  # something else may wait behind it


def test_pause_and_lock_keep_jobs_waiting(q: Path) -> None:
    jid = jobqueue.add("live", {}, "me")
    (q / "PAUSE").touch()
    assert not worker.run_next()
    (q / "PAUSE").unlink()
    (q / ".lock").touch()  # cron or terminal check running
    assert not worker.run_next()
    assert jobqueue.get(jid)["state"] == "queued"
    (q / ".lock").unlink()
    assert worker.run_next() and jobqueue.get(jid)["state"] == "done"


def test_cancel_a_queued_job(q: Path) -> None:
    jid = jobqueue.add("live", {}, "me")
    assert jobqueue.cancel(jid)["state"] == "cancelled"
    assert not worker.run_next()


def test_a_job_cut_off_by_a_worker_stop_is_aborted_as_interrupted_not_rerun(q: Path) -> None:
    jid = jobqueue.add("live", {}, "me")
    jobqueue.claim()  # the worker took it, then died
    assert jobqueue.lost() == 1
    j = jobqueue.get(jid)
    assert j["state"] == "aborted" and "interrupted" in j["note"] and "crash or restart" in j["note"]
    assert not worker.run_next()  # never re-run by itself (BR-001)


def test_a_bad_job_fails_with_its_reason(q: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(kind: str, args: dict) -> list[str]:
        raise ValueError("not in targets.yaml: ['evil']")
    monkeypatch.setattr(worker, "command", refuse)
    jid = jobqueue.add("monitor", {"monitor_run": 1}, "me")
    assert worker.run_next()
    j = jobqueue.get(jid)
    assert j["state"] == "failed" and "evil" in j["note"]


def test_jobs_survive_a_restart(q: Path) -> None:
    jid = jobqueue.add("live", {}, "me")
    db.connect().close()  # next call opens a new connection, as a restarted API would
    assert jobqueue.get(jid)["state"] == "queued"


def test_worker_heartbeat(q: Path) -> None:
    assert jobqueue.worker_seen_s() is None
    jobqueue.beat()
    assert jobqueue.worker_seen_s() < 5
