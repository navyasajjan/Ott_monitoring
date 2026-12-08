"""Per-project pause (D-68). The global kill switch (runs/PAUSE) stays above it and stops everything.

paused_projects() is asked by the scheduler, the worker, the API, the monitor runner and the terminal commands.
If the database is configured but cannot be reached, the answer is unknown (None) and every project counts as
paused: an unknown pause state must never let a platform run start. Without a database (the old cron setup)
there is no project pause: only the kill switch applies, as before."""

from __future__ import annotations

from psycopg import Error as DbError
from psycopg import OperationalError

from monitor import db


def paused_projects() -> set[str] | None:
    """Ids of projects that may not run: paused, or not active (no platform OK yet, Safety 3; D-89: a sweep or
    Check live TV only asked about pause). None if the database is configured but not reachable."""
    try:
        db.url()
    except OperationalError:  # no database configured: no project pause (kill switch only)
        return set()
    try:
        return {r["id"] for r in db.connect().execute("SELECT id FROM projects WHERE paused OR state <> 'active'").fetchall()}
    except DbError:
        return None


def is_paused(project: str, paused: set[str] | None = None, *, ask: bool = True) -> bool:
    """True if this project may not run now (paused, or the pause state is unknown)."""
    p = paused_projects() if ask else paused
    return p is None or project in p
