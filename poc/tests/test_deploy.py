"""D-99: health checks for Docker (dashboard /healthz, worker --health) and the deployment files' safety facts."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from monitor import config, jobqueue, worker
from monitor.dashboard.app import app

POC = Path(__file__).resolve().parents[1]


def test_healthz_needs_no_login_and_tells_only_db_and_worker(pg: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DASHBOARD_USER", "admin")  # with users set, every other page asks for a login
    monkeypatch.setenv("DASHBOARD_PASSWORD", "pw")
    c = TestClient(app)
    assert c.get("/api/status").status_code == 401
    assert c.get("/healthz").json() == {"ok": True, "db": True, "worker_ok": False}  # no worker has checked in
    jobqueue.beat()
    assert c.get("/healthz").json()["worker_ok"] is True
    assert c.post("/healthz").status_code == 401  # only GET skips the login


def test_healthz_is_503_while_the_database_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    def down() -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(jobqueue, "worker_seen_s", down)
    r = TestClient(app).get("/healthz")
    assert r.status_code == 503 and r.json() == {"ok": False, "db": False}


def test_worker_health_follows_its_heartbeat(pg: None, monkeypatch: pytest.MonkeyPatch) -> None:
    assert worker.health() == 1  # never checked in
    jobqueue.beat()
    assert worker.health() == 0
    monkeypatch.setattr(jobqueue, "worker_seen_s", lambda: 600.0)  # stuck for 10 minutes
    assert worker.health() == 1
    monkeypatch.setattr(sys, "argv", ["worker.py", "--health"])
    with pytest.raises(SystemExit) as e:
        worker.main()  # answers and exits: never takes the worker lock or starts the scheduler
    assert e.value.code == 1


def test_compose_starts_only_postgres_by_default_and_keeps_data_on_disk() -> None:
    c = yaml.safe_load((POC / "docker-compose.yml").read_text(encoding="utf-8"))
    s = c["services"]
    assert "profiles" not in s["db"] and s["dashboard"]["profiles"] == s["worker"]["profiles"] == ["deploy"]
    for name in ("dashboard", "worker"):
        assert {"./runs:/app/runs", "./secrets:/app/secrets"} <= set(s[name]["volumes"])
        assert s[name]["restart"] == "unless-stopped" and s[name]["healthcheck"]["test"]
    assert "pgdata:/var/lib/postgresql/data" in s["db"]["volumes"]
    assert all(p.startswith("127.0.0.1:") for svc in s.values() for p in svc.get("ports", []))  # nothing open to the network


def test_the_image_never_gets_logins_or_evidence() -> None:
    ignored = (POC / ".dockerignore").read_text(encoding="utf-8").split()
    assert {".env", "secrets/", "runs/"} <= set(ignored)
    assert config.ROOT == POC


def test_a_job_whose_end_was_lost_to_a_database_blip_is_closed_when_it_returns(pg: None, monkeypatch: pytest.MonkeyPatch,
                                                                               tmp_path: Path) -> None:
    import psycopg

    monkeypatch.setattr(config, "RUNS", tmp_path)
    jid = jobqueue.add("live", {}, "me")

    def blip(job: dict) -> bool:
        raise psycopg.OperationalError("server closed the connection")

    monkeypatch.setattr(worker, "_run", blip)
    real_finish = jobqueue.finish
    monkeypatch.setattr(jobqueue, "finish", lambda *a, **k: blip({}))  # the database is away when the job ends
    with pytest.raises(psycopg.OperationalError):
        worker.run_next()
    assert jobqueue.get(jid)["state"] == "running"
    monkeypatch.setattr(jobqueue, "finish", real_finish)  # back
    worker.finish_unfinished()
    j = jobqueue.get(jid)
    assert j["state"] == "aborted" and j["note"] == worker.UNFINISHED and not worker._unfinished
    worker.finish_unfinished()  # nothing left to do: never touches it again (no re-run, BR-001)
    assert jobqueue.get(jid)["state"] == "aborted"
