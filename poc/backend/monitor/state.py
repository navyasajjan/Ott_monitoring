"""Run state: DOWN / RESOLVED alerts after 2 failures in a row, and the one-check-at-a-time lock."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from monitor import alerts, config, procs
from monitor.detection.rules import Verdict, summary


MONITOR_KEY = "_monitor"  # state.json entry for our own browser's errors, apart from every target


def _save(state: dict) -> None:
    """Write whole or not at all: a crash mid-write must not leave a broken state.json that stops every later alert."""
    tmp = config.STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    os.replace(tmp, config.STATE_FILE)


PROD_TAG = "[PROD]"


def is_production(key: str) -> bool:
    """A failure count of the production environment: keys are <kind>:<project>/<environment>/... (D-89), so its alerts
    carry [PROD] and can never be taken for staging (D-128)."""
    return bool(re.match(r"^[\w-]+:[^/]+/production(/|$)", key))


def update_state(name: str, v: Verdict, out: Path, alert: bool, after: int = 2, recovery: bool = True, *,
                 label: str | None = None, legacy: str | None = None) -> None:
    """Fail `after` times in a row (a monitor's "alert after N", default 2, BR-001) -> DOWN alert. First PASS after
    DOWN -> RESOLVED alert, unless the monitor turned recovery messages off. A monitor error (our browser crashed,
    not the stream) is neither a failure nor a pass for the target: its count stays as it was. Monitor errors have
    their own count (MONITOR_KEY): `after` in a row -> one maintainer alert (BR-004), reset by any real result.
    name: the count's key (D-89: project / environment / monitor / test / target); label: what the message names;
    legacy: the key this count had before D-89, carried over once so a target DOWN today still gets its RESOLVED."""
    if not alert:  # a run that may not alert (--no-alert, Slack off) never moves the count: it would set DOWN silently
        return       # and the next alerting failure would stay quiet (review 2026-12-05). Incidents come from runs.
    state = json.loads(config.STATE_FILE.read_text()) if config.STATE_FILE.exists() else {}
    if legacy and name not in state and legacy in state:
        state[name] = state.pop(legacy)
    label = f"{PROD_TAG} {label or name}" if is_production(name) else label or name
    mon = state.setdefault(MONITOR_KEY, {"fails": 0, "down": False})
    msg = None
    if any(str(r).startswith("MONITOR_ERROR") for r in v.reasons):
        mon["fails"] += 1
        if mon["fails"] >= max(1, after) and not mon["down"]:
            mon["down"] = True
            msg = (f":warning: MONITOR ERROR: our browser failed {mon['fails']} checks in a row, last on `{label}` "
                   f"({', '.join(v.reasons)}). Not a stream problem; nothing is alerted as DOWN. Evidence: `{out}`")
        _save(state)
        if msg:
            alerts.slack(msg, out)
        return
    mon.update(fails=0, down=False)  # a real result: the monitor works again
    s = state.setdefault(name, {"fails": 0, "down": False})
    if v.ok:
        if s["down"] and recovery:
            msg = f":white_check_mark: RESOLVED `{label}` is playing again"
        s.update(fails=0, down=False)
    else:
        s["fails"] += 1
        if s["fails"] >= max(1, after) and not s["down"]:
            s["down"] = True
            msg = (f":red_circle: DOWN `{label}`: {', '.join(v.reasons)}\n{summary(v)}\n"
                   f"Failed {s['fails']} checks in a row. Evidence: `{out}`")
    _save(state)
    if msg:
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
