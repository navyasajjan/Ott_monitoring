"""Queue, stop and cancel runs from the dashboard (D-48, backend B2). The worker runs them one at a time."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from monitor import config, jobqueue, monitors, pause, sweep
from monitor.dashboard.services.readers import audit, status


router = APIRouter()


class Start(BaseModel):
    kind: Literal["live", "sweep"]
    limit: int = Field(200, ge=1, le=200)  # one batch at most, then a human review (CLAUDE.md Safety 5)


@router.post("/api/run/start")
def api_run_start(body: Start, request: Request) -> dict[str, Any]:
    """Queue one run. It waits while another one runs; refused while paused."""
    t = next((t for t in config.load_targets() if t["name"] == sweep.TARGET), {"name": sweep.TARGET})
    enqueue(body.kind, {"limit": body.limit} if body.kind == "sweep" else {}, request, project=config.project_of(t))
    return status()


def refuse_if_paused(project: str) -> None:
    """The kill switch stops everything; a paused project (or an unknown pause state) stops its own runs (D-68)."""
    if status()["state"] == "paused":
        raise HTTPException(409, "monitor is paused: no new run")
    paused = pause.paused_projects()
    if paused is None:  # fail closed: an unknown pause state never lets a run start
        raise HTTPException(503, "Database not running: pause state unknown, nothing is queued")
    if project in paused:
        raise HTTPException(409, f"project {project} is paused: resume it in Project Settings first")


def enqueue(kind: str, args: dict[str, Any], request: Request, *, project: str, **extra: Any) -> int:
    """The one way a dashboard run starts (Run panel and flow trials). Returns the job id."""
    refuse_if_paused(project)
    who = request.client.host if request.client else "?"
    try:
        jid = jobqueue.add(kind, args, who)
    except jobqueue.Refused as e:
        raise HTTPException(409, str(e)) from None
    audit("run-queue", request, job=jid, kind=kind, **args, **extra)
    return jid


@router.post("/api/run/stop")
def api_run_stop(request: Request) -> dict[str, Any]:
    """Stop the running dashboard job: the worker ends the whole process tree (Chrome too) and frees the lock."""
    if job := jobqueue.running():
        jobqueue.cancel(job["id"])
        audit("run-stop", request, job=job["id"], kind=job["kind"])
    return status()


@router.post("/api/jobs/{jid}/cancel")
def api_job_cancel(jid: int, request: Request) -> dict[str, Any]:
    """Cancel a waiting run, or abort a running one (Aborting until the worker has ended it). Only this run: its
    schedule and every other run carry on (D-72). Its monitor or flow run is closed at once when it never started."""
    job = jobqueue.cancel(jid)
    if not job:
        raise HTTPException(404, "no such job")
    monitors.settle()
    audit("job-abort" if job["state"] == "running" else "job-cancel", request, job=jid, kind=job["kind"])
    return status()


@router.get("/api/jobs")
def api_jobs() -> list[dict[str, Any]]:
    return jobqueue.recent()

