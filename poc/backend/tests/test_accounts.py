"""Plan v2 M5 (D-66): Logins & Test Accounts. Only targets that need a login are listed, with whether a session is
saved (file name and time only, never its contents); Log in queues `check.py --login NAME` for the worker, refused
for a target that needs no login, another project's target, a blocked project, or while paused."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, jobqueue, pause, worker  # noqa: E402
from api.app import app as dash_app  # noqa: E402

TARGETS = [{"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live", "state": "secrets/state-x.json"},
           {"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8"}]


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "PAUSE_FILE", runs / "PAUSE")
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "pass"])
    monkeypatch.setattr(pause, "paused_projects", lambda: set())  # aha starts paused (D-68); pausing: test_project_pause.py
    db.connect().execute("UPDATE projects SET state='active' WHERE id IN ('aha', 'test-streams')")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)
    db.connect().execute("UPDATE projects SET state='active' WHERE id IN ('aha', 'test-streams')")


def test_lists_only_login_targets_with_session_state(client: TestClient, tmp_path: Path) -> None:
    acc = client.get("/api/projects/aha/accounts").json()
    assert acc == [{"target": "chan", "title": "chan", "account": "chan", "logged_in": False, "expired_at": None, "saved_at": None}]
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "state-x.json").write_text('{"cookies": ["never shown"]}')
    acc = client.get("/api/projects/aha/accounts").json()[0]
    assert acc["logged_in"] is True and acc["saved_at"] and "never shown" not in str(acc)
    assert client.get("/api/projects/test-streams/accounts").json() == []  # public streams need no login


def test_log_in_queues_the_login_command(client: TestClient) -> None:
    client.post("/api/projects/aha/accounts/chan/login")
    job = jobqueue.recent()[0]
    assert job["kind"] == "login" and job["args"] == {"target": "chan"}


@pytest.mark.parametrize("project,target", [("aha", "test"), ("test-streams", "chan"), ("aha", "evil")])
def test_log_in_refused_for_wrong_targets(client: TestClient, project: str, target: str) -> None:
    assert client.post(f"/api/projects/{project}/accounts/{target}/login").status_code == 422


def test_log_in_refused_when_blocked_or_paused(client: TestClient) -> None:
    config.PAUSE_FILE.write_text("x")
    assert client.post("/api/projects/aha/accounts/chan/login").status_code == 409
    config.PAUSE_FILE.unlink()
    db.connect().execute("UPDATE projects SET state='blocked' WHERE id='aha'")
    assert client.post("/api/projects/aha/accounts/chan/login").status_code == 409


def test_worker_login_command_only_for_known_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    assert worker.command("login", {"target": "chan"}) == [[sys.executable, "-m", "monitor.cli.check", "--login", "chan"]]
    with pytest.raises(ValueError):
        worker.command("login", {"target": "evil"})


def test_a_login_is_expired_when_a_later_check_found_the_site_logged_out(tmp_path, monkeypatch) -> None:
    """The Logins page says Expired (not Saved) after a check made after the login hit the logged-out page (D-115)."""
    import json as _j
    import os as _os
    from api.routes import accounts

    runs = tmp_path / "runs"
    monkeypatch.setattr(config, "RUNS", runs)
    state = tmp_path / "state.json"
    state.write_text("{}")
    _os.utime(state, (1796000000, 1796000000))  # saved 2026-11-29
    def run(name, res):
        (runs / name).mkdir(parents=True)
        (runs / name / "result.json").write_text(_j.dumps(res))
    run("20261120-100000_myplex-stag", {"ok": False, "stats": {"logged_out": True}})  # before the login: ignored
    assert accounts.expired_at(state, "myplex-stag") is None
    run("20261208-182102_title-170493", {"ok": False, "reasons": ["SESSION_EXPIRED"], "stats": {"logged_out": True}})
    assert accounts.expired_at(state, "myplex-stag") == "2026-12-08T18:21:02"
    assert accounts.expired_at(state, "other-target") is None  # titles share only the catalogue target's login
    run("20261208-190000_myplex-stag", {"ok": True, "stats": {"start_s": 3.0}})  # played later: the login works
    assert accounts.expired_at(state, "myplex-stag") is None
