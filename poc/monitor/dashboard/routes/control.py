"""Kill switch: Pause / Resume through runs/PAUSE."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from monitor import config
from monitor.dashboard.services.readers import audit, status


router = APIRouter()


@router.post("/api/control/{action}")
def api_control(action: str, request: Request) -> dict[str, Any]:
    """Kill switch: the same runs/PAUSE file cron and check.py already obey. A run in progress finishes."""
    if action not in ("pause", "resume"):
        raise HTTPException(404)
    config.RUNS.mkdir(exist_ok=True)
    if action == "pause":
        (config.RUNS / "PAUSE").touch()
    else:
        (config.RUNS / "PAUSE").unlink(missing_ok=True)
    audit(action, request)
    return status()
