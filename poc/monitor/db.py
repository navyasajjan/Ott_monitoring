"""Postgres connection (D-52) and schema migrations: numbered SQL files in poc/migrations/, applied once each,
in order, recorded in schema_migrations. The URL comes from DATABASE_URL (environment, else poc/.env);
only that one key is read from .env."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from monitor import config

MIGRATIONS = config.ROOT / "migrations"

_ready: set[str] = set()  # URLs already migrated by this process

_local = threading.local()  # one connection per thread: opening one costs ~25 ms, a dashboard poll needs several


def url() -> str:
    if u := os.getenv("DATABASE_URL"):
        return u
    from dotenv import dotenv_values

    u = dotenv_values(config.ROOT / ".env").get("DATABASE_URL")
    if not u:
        raise psycopg.OperationalError("DATABASE_URL is not set (poc/.env, see .env.example)")  # same as "database down" for callers
    return u


def connect() -> psycopg.Connection:
    """This thread's connection (autocommit, dict rows), opened again if it was closed or broke; don't close it.
    Several statements that must hold together go in `with con.transaction():`. The schema is brought up to
    date on the first connection."""
    u = url()
    con = getattr(_local, "con", None)
    if con is None or con.closed or con.broken or getattr(_local, "url", None) != u:
        con = psycopg.connect(u, row_factory=dict_row, connect_timeout=3, autocommit=True)
        _local.con, _local.url = con, u
    if u not in _ready:
        migrate(con)
        _ready.add(u)
    return con


def migrate(con: psycopg.Connection, folder: Path = MIGRATIONS) -> list[str]:
    """Apply every migrations/NNN_*.sql not applied yet, each in its own transaction. Returns the names applied."""
    with con.transaction():
        con.execute("SELECT pg_advisory_xact_lock(5252)")  # API and worker starting together apply each file once
        con.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
        done = {r["name"] for r in con.execute("SELECT name FROM schema_migrations")}
        applied = []
        for f in sorted(folder.glob("[0-9][0-9][0-9]_*.sql")):
            if f.name not in done:
                con.execute(f.read_text(encoding="utf-8"))  # type: ignore[arg-type]  # our own files, not user input
                con.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
                applied.append(f.name)
    return applied
