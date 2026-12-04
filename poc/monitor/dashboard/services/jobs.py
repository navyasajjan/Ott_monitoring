"""What the dashboard shows about queued and running jobs (backend B2). The worker runs them (monitor/worker.py)."""

from __future__ import annotations

from typing import Any

from psycopg import Error as DbError

from monitor import config, jobqueue, sweep, worker

WORKER_LATE_S = 30  # no check-in for this long: the worker is shown as not running


def services() -> dict[str, Any]:
    """Database up, and the worker checked in within WORKER_LATE_S (None when the database is down: unknown). Shown
    on every page, even with an empty queue."""
    try:
        seen = jobqueue.worker_seen_s()
    except DbError:
        return {"db": False, "worker": None, "worker_seen_s": None}
    return {"db": True, "worker": seen is not None and seen < WORKER_LATE_S, "worker_seen_s": seen}


def limit(job: dict[str, Any]) -> int:
    a = job["args"]
    return int(a.get("limit", 1))


def job_info() -> dict[str, Any] | None:
    """The running job, else the last one that started, else the next queued one; None if none or no database."""
    try:
        rows = jobqueue.recent()
        seen = jobqueue.worker_seen_s()
    except DbError:
        return None
    queued = sorted((j for j in rows if j["state"] == "queued"), key=lambda j: j["id"])
    job = next((j for j in rows if j["state"] == "running"), None) or next((j for j in rows if j["started_at"]), None) \
        or (queued[0] if queued else None)
    if not job:
        return None
    log = worker.log_path(job["id"])
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
    done = None
    if job["kind"] == "sweep" and job["started_at"]:  # items written by this batch (sweep.py writes one line per item)
        rows_done = sweep.load_done(config.RUNS / "sweep" / "results.jsonl").values()
        done = sum(str(r.get("at", "")) >= job["started_at"] for r in rows_done)
    return {"id": job["id"], "kind": job["kind"], "limit": limit(job),
            "state": job["state"], "started_at": job["started_at"], "running": job["state"] == "running",
            "exit": job["exit_code"], "stopped": job["state"] in ("cancelled", "aborted"), "stopping": job["cancel"],
            "note": job["note"], "done": done, "log": lines[-20:],
            "queued": [{"id": j["id"], "kind": j["kind"], "limit": limit(j), "created_at": j["created_at"]} for j in queued],
            "worker_running": seen is not None and seen < WORKER_LATE_S}
