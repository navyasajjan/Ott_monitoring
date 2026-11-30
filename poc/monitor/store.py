"""Packages and package runs (Phase 1, D-51), in runs/monitor.db (SQLite, standard library, git-ignored).
Run evidence stays in the run folders; an execution only records what was asked and when."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

from monitor import config, registry

SCHEMA = """
CREATE TABLE IF NOT EXISTS packages (id INTEGER PRIMARY KEY, name TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
    tests TEXT NOT NULL, targets TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS executions (id INTEGER PRIMARY KEY, package_id INTEGER NOT NULL REFERENCES packages(id),
    started_at TEXT NOT NULL, tests TEXT NOT NULL, targets TEXT NOT NULL);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _db() -> sqlite3.Connection:
    config.RUNS.mkdir(exist_ok=True)
    con = sqlite3.connect(config.RUNS / "monitor.db")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM packages LIMIT 1").fetchone():
        _seed(con)
    return con


def _seed(con: sqlite3.Connection) -> None:
    """Ready-made packages, once: aha if it is a target, else the public test streams (no platform load)."""
    targets = config.load_targets()
    platform = [t["name"] for t in targets if t.get("kind") == "page"]
    streams = [t["name"] for t in targets if t.get("source") == "test" and not t.get("control")] or [t["name"] for t in targets[:1]]
    for name, items in registry.DEFAULTS:
        con.execute("INSERT INTO packages (name, tests, targets, created_at, updated_at) VALUES (?,?,?,?,?)",
                    (name, json.dumps(registry.expand(items)), json.dumps(platform or streams), _now(), _now()))
    con.commit()


def _row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["tests"], d["targets"] = json.loads(d["tests"]), json.loads(d["targets"])
    if "archived" in d:
        d["archived"] = bool(d["archived"])
    return d


def all_packages() -> list[dict[str, Any]]:
    with closing(_db()) as con:
        return [_row(r) for r in con.execute("SELECT * FROM packages ORDER BY archived, id")]


def get(pid: int) -> dict[str, Any] | None:
    with closing(_db()) as con:
        r = con.execute("SELECT * FROM packages WHERE id=?", (pid,)).fetchone()
        return _row(r) if r else None


def create(name: str, tests: list[str], targets: list[str]) -> int:
    with closing(_db()) as con, con:
        return int(con.execute("INSERT INTO packages (name, tests, targets, created_at, updated_at) VALUES (?,?,?,?,?)",
                               (name, json.dumps(tests), json.dumps(targets), _now(), _now())).lastrowid)


def update(pid: int, **fields: Any) -> None:
    cols = {k: json.dumps(v) if k in ("tests", "targets") else int(v) if k == "archived" else v for k, v in fields.items()}
    with closing(_db()) as con, con:
        con.execute(f"UPDATE packages SET {', '.join(f'{k}=?' for k in cols)}, updated_at=? WHERE id=?",  # keys are ours, not the caller's
                    (*cols.values(), _now(), pid))


def add_execution(pid: int, tests: list[str], targets: list[str], started_at: str) -> int:
    with closing(_db()) as con, con:
        return int(con.execute("INSERT INTO executions (package_id, started_at, tests, targets) VALUES (?,?,?,?)",
                               (pid, started_at, json.dumps(tests), json.dumps(targets))).lastrowid)


def executions(pid: int | None = None) -> list[dict[str, Any]]:
    """Newest first."""
    with closing(_db()) as con:
        q = "SELECT * FROM executions" + (" WHERE package_id=?" if pid is not None else "") + " ORDER BY id DESC"
        return [_row(r) for r in con.execute(q, (pid,) if pid is not None else ())]
