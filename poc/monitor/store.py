"""Packages and package runs (Phase 1, D-51), in Postgres (D-52, monitor.db). The first use copies the
packages and executions of the old SQLite file runs/monitor.db once; the file is left in place.
Run evidence stays in the run folders; an execution only records what was asked and when."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from monitor import config, db, registry


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _db() -> psycopg.Connection:
    con = db.connect()
    if not con.execute("SELECT 1 FROM packages LIMIT 1").fetchone():
        with con.transaction():
            con.execute("LOCK TABLE packages IN EXCLUSIVE MODE")  # two processes starting together seed once
            if not con.execute("SELECT 1 FROM packages LIMIT 1").fetchone():
                _import_sqlite(con) or _seed(con)
    return con


def _import_sqlite(con: psycopg.Connection) -> bool:
    """Copy packages and executions from the D-51 SQLite file, ids kept. False if there is nothing to copy."""
    old = config.RUNS / "monitor.db"
    if not old.exists():
        return False
    with closing(sqlite3.connect(old)) as lite:
        lite.row_factory = sqlite3.Row
        try:
            packages = [dict(r) for r in lite.execute("SELECT * FROM packages ORDER BY id")]
            execs = [dict(r) for r in lite.execute("SELECT * FROM executions ORDER BY id")]
        except sqlite3.DatabaseError:
            return False
    if not packages:
        return False
    for r in packages:
        con.execute("INSERT INTO packages (id, name, archived, tests, targets, created_at, updated_at) VALUES (%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s)",
                    (r["id"], r["name"], bool(r["archived"]), r["tests"], r["targets"], r["created_at"], r["updated_at"]))
    for r in execs:
        con.execute("INSERT INTO executions (id, package_id, started_at, tests, targets) VALUES (%s,%s,%s,%s::jsonb,%s::jsonb)",
                    (r["id"], r["package_id"], r["started_at"], r["tests"], r["targets"]))
    for t in ("packages", "executions"):  # new rows continue after the copied ids
        con.execute(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), (SELECT COALESCE(MAX(id), 0) + 1 FROM {t}), false)")
    return True


def _seed(con: psycopg.Connection) -> None:
    """Ready-made packages, once: aha if it is a target, else the public test streams (no platform load)."""
    targets = config.load_targets()
    platform = [t["name"] for t in targets if t.get("kind") == "page"]
    streams = [t["name"] for t in targets if t.get("source") == "test" and not t.get("control")] or [t["name"] for t in targets[:1]]
    for name, items in registry.DEFAULTS:
        con.execute("INSERT INTO packages (name, tests, targets, created_at, updated_at) VALUES (%s,%s,%s,%s,%s)",
                    (name, Jsonb(registry.expand(items)), Jsonb(platform or streams), _now(), _now()))


def all_packages() -> list[dict[str, Any]]:
    return _db().execute("SELECT * FROM packages ORDER BY archived, id").fetchall()


def get(pid: int) -> dict[str, Any] | None:
    return _db().execute("SELECT * FROM packages WHERE id=%s", (pid,)).fetchone()


def create(name: str, tests: list[str], targets: list[str]) -> int:
    return _db().execute("INSERT INTO packages (name, tests, targets, created_at, updated_at) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                         (name, Jsonb(tests), Jsonb(targets), _now(), _now())).fetchone()["id"]


def update(pid: int, **fields: Any) -> None:
    cols = {k: Jsonb(v) if k in ("tests", "targets") else bool(v) if k == "archived" else v for k, v in fields.items()}
    _db().execute(f"UPDATE packages SET {', '.join(f'{k}=%s' for k in cols)}, updated_at=%s WHERE id=%s",  # keys are ours, not the caller's
                  (*cols.values(), _now(), pid))


def add_execution(pid: int, tests: list[str], targets: list[str], job_id: int) -> int:
    """started_at = when it was asked for; its runs are found by the job's own start and end (B2)."""
    return _db().execute("INSERT INTO executions (package_id, started_at, tests, targets, job_id) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                         (pid, _now(), Jsonb(tests), Jsonb(targets), job_id)).fetchone()["id"]


def executions(pid: int | None = None) -> list[dict[str, Any]]:
    """Newest first."""
    q = ("SELECT e.*, j.state AS job_state, j.started_at AS job_started, j.ended_at AS job_ended FROM executions e "
         "LEFT JOIN jobs j ON j.id = e.job_id" + (" WHERE e.package_id=%s" if pid is not None else "") + " ORDER BY e.id DESC")
    return _db().execute(q, (pid,) if pid is not None else ()).fetchall()
