"""Start / stop one run from the dashboard (D-48)."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from monitor import config
from monitor.dashboard.services import jobs
from monitor.dashboard.services.readers import audit, status


router = APIRouter()


class Start(BaseModel):
    kind: Literal["live", "sweep"]
    limit: int = Field(200, ge=1, le=200)  # one batch at most, then a human review (CLAUDE.md Safety 5)


@router.post("/api/run/start")
def api_run_start(body: Start, request: Request) -> dict[str, Any]:
    """Start one run in the background. Refused while paused, while this or any other check runs (BR-002)."""
    launch(jobs._command(body.kind, body.limit), body.kind, body.limit, request)
    return status()


def launch(cmd: list[str], kind: str, limit: int, request: Request, **extra: Any) -> str:
    """The one dashboard job slot, shared by the Run panel and package runs. Returns the start time."""
    if jobs.JOB and jobs.JOB["proc"].poll() is None:
        raise HTTPException(409, "a run started from the dashboard is still going")
    st = status()
    if st["state"] != "idle":
        raise HTTPException(409, f"monitor is {st['state']}: no new run")
    config.RUNS.mkdir(exist_ok=True)
    log = config.RUNS / "dashboard-run.log"
    with log.open("wb") as out:  # the child keeps its own copy of the handle
        proc = subprocess.Popen(cmd, cwd=config.ROOT, stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONUNBUFFERED": "1"},
                                start_new_session=os.name != "nt")
    started = datetime.now().isoformat(timespec="seconds")
    jobs.JOB.clear()
    jobs.JOB.update(proc=proc, kind=kind, limit=limit, log=log, started_at=started, **extra)
    audit("run-start", request, kind=kind, limit=limit, **extra)
    return started


@router.post("/api/run/stop")
def api_run_stop(request: Request) -> dict[str, Any]:
    """Stop the dashboard's run now: the whole process tree (Chrome too), then free the lock it held."""
    if jobs.JOB and jobs.JOB["proc"].poll() is None:
        proc = jobs.JOB["proc"]
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
        else:
            os.killpg(proc.pid, 15)
        proc.wait(timeout=15)
        (config.RUNS / ".lock").unlink(missing_ok=True)  # killed before its own finally: could not remove it
        jobs.JOB["stopped"] = True
        audit("run-stop", request, kind=jobs.JOB["kind"])
    return status()
