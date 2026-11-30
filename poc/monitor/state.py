"""Run state: DOWN / RESOLVED alerts after 2 failures in a row, and the one-check-at-a-time lock."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from monitor import alerts, config
from monitor.detection.rules import Verdict, summary


def update_state(name: str, v: Verdict, out: Path, alert: bool) -> None:
    """Fail twice in a row -> DOWN alert. First PASS after DOWN -> RESOLVED alert."""
    state = json.loads(config.STATE_FILE.read_text()) if config.STATE_FILE.exists() else {}
    s = state.setdefault(name, {"fails": 0, "down": False})
    msg = None
    if v.ok:
        if s["down"]:
            msg = f":white_check_mark: RESOLVED `{name}` is playing again"
        s.update(fails=0, down=False)
    else:
        s["fails"] += 1
        if s["fails"] >= 2 and not s["down"]:
            s["down"] = True
            msg = (f":red_circle: DOWN `{name}`: {', '.join(v.reasons)}\n{summary(v)}\n"
                   f"Failed 2 checks in a row. Evidence: `{out}`")
    config.STATE_FILE.write_text(json.dumps(state, indent=1))
    if msg and alert:
        alerts.slack(msg, None if v.ok else out)


def acquire_lock() -> bool:
    """One check at a time (BR-002). A lock older than 30 min is stale and is replaced."""
    config.RUNS.mkdir(exist_ok=True)
    if config.LOCK_FILE.exists() and time.time() - config.LOCK_FILE.stat().st_mtime > 1800:
        config.LOCK_FILE.unlink()
    try:
        os.close(os.open(config.LOCK_FILE, os.O_CREAT | os.O_EXCL))
        return True
    except FileExistsError:
        return False
