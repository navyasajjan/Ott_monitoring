"""D-73: a lock is held exactly while its owner runs (never released under a running owner, freed once it has
ended); a restarted worker ends only its own orphaned runner (same pid AND start time); a runner with no output for
too long is aborted as stuck, so nothing blocks the queue forever."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from monitor import config, jobqueue, procs, state, worker

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


def dead_owner() -> str:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    owner = f"{p.pid} {procs.ident(p.pid)}"
    p.wait()
    return owner


def test_a_process_is_named_by_pid_and_start_time() -> None:
    assert procs.running(procs.me()) is True
    assert procs.running(dead_owner()) is False
    assert procs.running(f"{os.getpid()} 12345") is False  # same pid, other start time: a reused pid never matches
    assert procs.running("") is None and procs.running("garbage") is None


@pytest.fixture()
def lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(config, "LOCK_FILE", tmp_path / ".lock")
    return tmp_path / ".lock"


def test_a_lock_is_never_taken_from_a_running_owner_however_old(lock: Path) -> None:
    lock.write_text(procs.me())
    old = time.time() - 7200
    os.utime(lock, (old, old))
    assert state.lock_held() and not state.acquire_lock()
    assert lock.read_text() == procs.me()


def test_a_lock_whose_owner_ended_is_taken_at_once(lock: Path) -> None:
    lock.write_text(dead_owner())
    assert not state.lock_held() and state.acquire_lock()
    assert lock.read_text() == procs.me()


def test_an_old_empty_lock_keeps_the_30_min_rule(lock: Path) -> None:
    lock.touch()
    assert state.lock_held()
    old = time.time() - 3600
    os.utime(lock, (old, old))
    assert not state.lock_held()


@pytest.fixture()
def q(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None) -> Path:
    runs = tmp_path / "runs"
    (runs / "jobs").mkdir(parents=True)
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(worker.pause, "paused_projects", lambda: set())
    return runs


def test_a_restarted_worker_ends_only_its_own_orphan(q: Path) -> None:
    orphan = subprocess.Popen(SLEEP, start_new_session=os.name != "nt")
    other = subprocess.Popen(SLEEP, start_new_session=os.name != "nt")
    try:
        worker.owner_path(1).write_text(f"{orphan.pid} {procs.ident(orphan.pid)}")
        worker.owner_path(2).write_text(f"{other.pid} 999")  # pid of a live process, but not the one recorded
        assert worker.end_orphans([1, 2, 3]) == 1
        orphan.wait(timeout=15)
        assert other.poll() is None  # never an unrelated process
        assert not worker.owner_path(1).exists()
    finally:
        other.kill()
        orphan.kill()


def test_a_runner_with_no_output_is_aborted_as_stuck_and_frees_the_queue(q: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "command", lambda kind, args: SLEEP)
    monkeypatch.setattr(worker, "STUCK_S", 2)
    jid = jobqueue.add("live", {}, "me")
    assert worker.run_next()
    j = jobqueue.get(jid)
    assert j["state"] == "aborted" and "stuck" in j["note"] and not worker.owner_path(jid).exists()
