"""Run state: DOWN / RESOLVED alerts after 2 failures in a row, and the one-check-at-a-time lock."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from monitor import alerts, config, procs
from monitor.detection.rules import Verdict, summary


def update_state(name: str, v: Verdict, out: Path, alert: bool, after: int = 2, recovery: bool = True) -> None:
    """Fail `after` times in a row (a monitor's "alert after N", default 2, BR-001) -> DOWN alert. First PASS after
    DOWN -> RESOLVED alert, unless the monitor turned recovery messages off. A monitor error (our browser crashed,
    not the stream) is neither a failure nor a pass: the count stays as it was."""
    if any(str(r).startswith("MONITOR_ERROR") for r in v.reasons):
        return
    state = json.loads(config.STATE_FILE.read_text()) if config.STATE_FILE.exists() else {}
    s = state.setdefault(name, {"fails": 0, "down": False})
    msg = None
    if v.ok:
        if s["down"] and recovery:
            msg = f":white_check_mark: RESOLVED `{name}` is playing again"
        s.update(fails=0, down=False)
    else:
        s["fails"] += 1
        if s["fails"] >= max(1, after) and not s["down"]:
            s["down"] = True
            msg = (f":red_circle: DOWN `{name}`: {', '.join(v.reasons)}\n{summary(v)}\n"
                   f"Failed {s['fails']} checks in a row. Evidence: `{out}`")
    config.STATE_FILE.write_text(json.dumps(state, indent=1))
    if msg and alert:
        alerts.slack(msg, None if v.ok else out)


LOCK_STALE_S = 1800  # only for an old lock with no owner written in it


def lock_held(lock: Path | None = None) -> bool:
    """The lock is held by a check that still runs (D-73). The lock names its owner ('<pid> <start time>'): it is
    held exactly while that process runs, however long it takes, and free the moment it has ended (crash, kill).
    An old empty lock (written before D-73) counts as held for 30 min, as before."""
    lock = lock or config.LOCK_FILE
    try:
        owner, age = lock.read_text(encoding="utf-8").strip(), time.time() - lock.stat().st_mtime
    except FileNotFoundError:
        return False
    alive = procs.running(owner)
    return alive if alive is not None else age < LOCK_STALE_S


def acquire_lock() -> bool:
    """One check at a time (BR-002). A lock whose owner has ended is stale and is replaced; never one whose owner
    still runs."""
    config.RUNS.mkdir(exist_ok=True)
    if config.LOCK_FILE.exists() and not lock_held():
        config.LOCK_FILE.unlink(missing_ok=True)
    try:
        fd = os.open(config.LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(procs.me())
    return True
