"""Tests use their own Postgres database, monitor_test, on the server named by DATABASE_URL (D-52); the
monitor's real database is never touched. Every table is emptied before each test. Tests that need the
database ask for the `pg` fixture and are skipped, with the reason, when Postgres is not running."""

from __future__ import annotations

import os
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from monitor import config, db

TEST_DB = "monitor_test"


def _test_url() -> str | None:
    try:
        real = db.url()
    except psycopg.OperationalError:
        return None
    parts = urlsplit(real)
    try:
        with psycopg.connect(real, autocommit=True, connect_timeout=3) as con:
            if not con.execute("SELECT 1 FROM pg_database WHERE datname=%s", (TEST_DB,)).fetchone():
                con.execute(f"CREATE DATABASE {TEST_DB}")
    except psycopg.Error:  # down, or no right to create the test database: database tests are skipped
        return None
    return urlunsplit(parts._replace(path="/" + TEST_DB))


URL = _test_url()
# Postgres down or not set up: point at a closed port so nothing can reach the real database by mistake.
os.environ["DATABASE_URL"] = URL or "postgresql://nobody@127.0.0.1:1/none"


@pytest.fixture(autouse=True)
def _own_kill_switch(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never read the real runs/PAUSE: a pause the user sets must not change test results."""
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "own-PAUSE")


@pytest.fixture(autouse=True)
def _fresh_streams() -> None:
    """Dashboard test streams are cached for 5 s (D-93): each test reads its own database state."""
    from monitor import streams

    streams.forget()


@pytest.fixture(autouse=True)
def _empty_tables() -> None:
    if URL:
        db.connect().execute("TRUNCATE incident_events, test_streams, packages, executions, runs, jobs, worker, flows, flow_versions, flow_runs, step_results, exec_logs, pipelines, pipeline_runs, monitor_runs, monitors, test_accounts, environments RESTART IDENTITY CASCADE")


@pytest.fixture()
def pg() -> None:
    if not URL:
        pytest.skip("Postgres not running (start Docker Desktop, then `docker compose up -d` in poc/)")
