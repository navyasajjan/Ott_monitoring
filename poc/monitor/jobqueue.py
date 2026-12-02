"""The job queue (backend B2) in Postgres: the dashboard adds jobs, worker.py takes them one at a time.
A restart of the API or the worker loses nothing: every job is a row."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from monitor import db

MAX_QUEUED = 20  # a pile of forgotten jobs would keep the platform busy for hours


class Refused(Exception):
    """The job can't be queued; the message says why in plain words."""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def add(kind: str, args: dict[str, Any], by: str) -> int:
    con = db.connect()
    with con.transaction():
        con.execute("SELECT pg_advisory_xact_lock(5253)")  # two clicks at once: the duplicate check sees both
        open_ = con.execute("SELECT kind, args FROM jobs WHERE state IN ('queued', 'running')").fetchall()
        if any(j["kind"] == kind and j["args"] == args for j in open_):
            raise Refused("the same run is already queued or running")
        if kind == "sweep" and any(j["kind"] == "sweep" for j in open_):
            raise Refused("a sweep batch is already queued or running: review it before the next one")
        if len(open_) >= MAX_QUEUED:
            raise Refused(f"{MAX_QUEUED} runs are already waiting")
        return con.execute("INSERT INTO jobs (kind, args, requested_by, created_at) VALUES (%s,%s,%s,%s) RETURNING id",
                           (kind, Jsonb(args), by, _now())).fetchone()["id"]


def claim() -> dict[str, Any] | None:
    """The oldest queued job, now marked running; None if there is none. Safe with several workers."""
    return db.connect().execute(
        "UPDATE jobs SET state='running', started_at=%s WHERE id = (SELECT id FROM jobs WHERE state='queued' "
        "ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *", (_now(),)).fetchone()


def finish(jid: int, state: str, exit_code: int | None = None, note: str | None = None) -> None:
    db.connect().execute("UPDATE jobs SET state=%s, exit_code=%s, note=%s, ended_at=%s WHERE id=%s",
                         (state, exit_code, note, _now(), jid))


def cancel(jid: int) -> dict[str, Any] | None:
    """Queued: cancelled now. Running: flagged (shown as Aborting); the worker ends its process tree, Chrome too,
    then marks it aborted. Only this job: schedules and other jobs carry on (D-72)."""
    con = db.connect()
    con.execute("UPDATE jobs SET state='cancelled', ended_at=%s, note='cancelled before it started' "
                "WHERE id=%s AND state='queued'", (_now(), jid))
    con.execute("UPDATE jobs SET cancel=true WHERE id=%s AND state='running'", (jid,))
    return get(jid)


def cancel_wanted(jid: int) -> bool:
    row = db.connect().execute("SELECT cancel FROM jobs WHERE id=%s", (jid,)).fetchone()
    return bool(row and row["cancel"])


def get(jid: int) -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM jobs WHERE id=%s", (jid,)).fetchone()


def running() -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM jobs WHERE state='running' ORDER BY id LIMIT 1").fetchone()


def recent(n: int = 50) -> list[dict[str, Any]]:
    """Newest first."""
    return db.connect().execute("SELECT * FROM jobs ORDER BY id DESC LIMIT %s", (n,)).fetchall()


INTERRUPTED = "interrupted: the worker stopped during the run (crash or restart)"


def lost() -> int:
    """At worker start: a job still 'running' was cut off by a stopped worker. Marked aborted with the reason, never
    re-run by itself (no automatic retry on a platform, BR-001); monitors.settle() then closes its runs. Returns how many."""
    return db.connect().execute("UPDATE jobs SET state='aborted', ended_at=%s, note=%s WHERE state='running'",
                                (_now(), INTERRUPTED)).rowcount


def beat() -> None:
    db.connect().execute("INSERT INTO worker (id, seen_at, pid) VALUES (1, now(), %s) "
                         "ON CONFLICT (id) DO UPDATE SET seen_at=now(), pid=EXCLUDED.pid", (os.getpid(),))


def worker_seen_s() -> float | None:
    """Seconds since the worker last checked in; None if it never ran."""
    row = db.connect().execute("SELECT EXTRACT(EPOCH FROM now() - seen_at) AS s FROM worker WHERE id=1").fetchone()
    return round(float(row["s"]), 1) if row else None
