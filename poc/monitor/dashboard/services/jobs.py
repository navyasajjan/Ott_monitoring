"""The one run started from the dashboard (D-48): the same check.py / sweep.py commands as the terminal."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

from monitor import config, sweep


JOB: dict[str, Any] = {}


def _command(kind: str, limit: int) -> list[str]:
    """The exact terminal commands (README), so the checking rules are check.py's and sweep.py's own."""
    if kind == "live":
        return [sys.executable, "check.py", "--target", sweep.TARGET, "--no-alert"]
    return [sys.executable, "sweep.py", "--limit", str(limit)]


def package_command(names: list[str]) -> list[str]:
    """A package run is check.py on the package's targets, one at a time, no Slack (D-51)."""
    return [sys.executable, "check.py", *[x for n in names for x in ("--target", n)], "--no-alert"]


def job_info() -> dict[str, Any] | None:
    if not JOB:
        return None
    proc: subprocess.Popen[bytes] = JOB["proc"]
    code = proc.poll()
    lines = JOB["log"].read_text(encoding="utf-8", errors="replace").splitlines() if JOB["log"].exists() else []
    done = None
    if JOB["kind"] == "sweep":  # items written by this batch (sweep.py writes one line per item)
        rows = sweep.load_done(config.RUNS / "sweep" / "results.jsonl").values()
        done = sum(str(r.get("at", "")) >= JOB["started_at"] for r in rows)
    return {"kind": JOB["kind"], "limit": JOB["limit"], "execution": JOB.get("execution"), "started_at": JOB["started_at"], "running": code is None,
            "exit": code, "stopped": JOB.get("stopped", False), "done": done, "log": lines[-20:]}
