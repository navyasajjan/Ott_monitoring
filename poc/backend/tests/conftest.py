"""Each test run uses its own Postgres database, monitor_test_<process id>, on the server named by DATABASE_URL
(D-52, D-98): made at the start, dropped at the end, so two test runs (or a sandbox dashboard) never share one; the
monitor's real database is never touched. Every table is emptied before each test. Tests that need the
database ask for the `pg` fixture and are skipped, with the reason, when Postgres is not running."""

from __future__ import annotations

import atexit
import contextlib
import ipaddress
import os
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from monitor import config, db

TEST_DB = f"monitor_test_{os.getpid()}"
_REAL: list[str] = []  # the server's own URL, to drop the test database at the end


def _test_url() -> str | None:
    try:
        real = db.url()
    except psycopg.OperationalError:
        return None
    parts = urlsplit(real)
    assert parts.path.lstrip("/") != TEST_DB
    try:
        with psycopg.connect(real, autocommit=True, connect_timeout=3) as con:
            con.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")  # a crashed run that had this process id
            con.execute(f"CREATE DATABASE {TEST_DB}")
    except psycopg.Error:  # down, or no right to create the test database: database tests are skipped
        return None
    _REAL.append(real)
    return urlunsplit(parts._replace(path="/" + TEST_DB))


@atexit.register
def _drop_test_db() -> None:
    for real in _REAL:
        with contextlib.suppress(psycopg.Error), psycopg.connect(real, autocommit=True, connect_timeout=3) as con:
            con.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


URL = _test_url()
# Postgres down or not set up: point at a closed port so nothing can reach the real database by mistake.
os.environ["DATABASE_URL"] = URL or "postgresql://nobody@127.0.0.1:1/none"


@pytest.fixture(autouse=True)
def _own_kill_switch(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never read the real runs/PAUSE: a pause the user sets must not change test results."""
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "own-PAUSE")
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "own-state.json")  # nor the real alert counters


@pytest.fixture(autouse=True)
def _fresh_streams(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dashboard test streams are cached for 5 s (D-93): each test reads its own database state."""
    from monitor import streams

    streams.forget()
    # no real DNS in tests: every host is public unless a test says otherwise (D-97 checks hosts before each play)
    real = streams._public_ip

    def public_ip(host: str) -> str | None:
        try:
            ipaddress.ip_address(host)
            return real(host)  # an address literal: checked for real, no DNS needed
        except ValueError:
            return "93.184.216.34"

    monkeypatch.setattr(streams, "_public_ip", public_ip)


@pytest.fixture(autouse=True)
def _empty_tables() -> None:
    if URL:
        db.connect().execute("TRUNCATE ft_results, ft_pages, ft_tests, ft_runs, incident_events, test_streams, live_watch_log, live_watch_plan, live_watch_minutes, live_watch_events, live_watch, catalogue_items, catalogue_refreshes, packages, executions, runs, jobs, worker, flows, flow_versions, flow_runs, step_results, exec_logs, pipelines, pipeline_runs, monitor_runs, monitors, test_accounts, environments RESTART IDENTITY CASCADE")
        db.connect().execute("UPDATE projects SET streams_at_once=1")  # a project setting a test changed (D-109)


@pytest.fixture()
def pg() -> None:
    if not URL:
        pytest.skip("Postgres not running (start Docker Desktop, then `docker compose up -d` in poc/)")
