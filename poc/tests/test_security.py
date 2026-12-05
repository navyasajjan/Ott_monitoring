"""D-84: no request from another site, no unknown user and no user outside its project can Run, Resume, Retry or
Abort. Checked from the outside, as an attacker's page or a wrong user would send it."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest
from psycopg.types.json import Jsonb

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, jobqueue, monitors, worker  # noqa: E402
from monitor.dashboard import security  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402

TARGETS = [{"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live", "live": True},
           {"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8"}]
UI = {"X-Monitor-Request": "1"}


def basic(user: str, pw: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode(), **UI}


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "pass"])
    monkeypatch.delenv("DASHBOARD_USER", raising=False)
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    users = tmp_path / "users.json"
    monkeypatch.setattr(security, "USERS_FILE", users)
    db.connect().execute("UPDATE projects SET state='active', paused=false, min_interval_min=15")
    yield users
    db.connect().execute("UPDATE projects SET paused=(id='aha'), state=CASE WHEN id='manorama' THEN 'blocked' ELSE 'active' END")


def mon(project: str, target: str) -> int:
    items = [{"kind": "check", "target": target, "tests": ["black-screen"], "on_fail": "continue"}]
    return db.connect().execute(
        "INSERT INTO monitors (project, name, items, mode, state, created_at, updated_at) "
        "VALUES (%s,'m',%s,'once','running','t','t') RETURNING id", (project, Jsonb(items))).fetchone()["id"]


def queued() -> int:
    return db.connect().execute("SELECT count(*) AS n FROM jobs").fetchone()["n"]


def test_a_change_without_the_dashboard_header_is_refused(env: Path) -> None:
    c = TestClient(dash_app)  # a plain HTML form or <img> on another site cannot add a custom header
    for path in ("/api/control/pause", f"/api/monitors/{mon('test-streams', 'test')}/run"):
        r = c.post(path)
        assert r.status_code == 403 and "X-Monitor-Request" in r.json()["detail"]
    assert queued() == 0 and not (config.RUNS / "PAUSE").exists()


def test_a_change_from_another_origin_is_refused(env: Path) -> None:
    c = TestClient(dash_app)
    mid = mon("test-streams", "test")
    for h in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
        assert c.post(f"/api/monitors/{mid}/run", headers={**UI, **h}).status_code == 403
    assert queued() == 0
    assert c.post(f"/api/monitors/{mid}/run", headers={**UI, "Origin": "http://testserver"}).status_code == 200
    assert queued() == 1


def test_reads_need_no_header(env: Path) -> None:
    assert TestClient(dash_app).get("/api/status").status_code == 200


def test_no_users_means_this_machine_only(env: Path) -> None:
    far = TestClient(dash_app, client=("10.1.2.3", 5000))
    assert far.get("/api/status").status_code == 401
    assert TestClient(dash_app, client=("127.0.0.1", 5000)).get("/api/status").status_code == 200


def test_users_need_the_right_password(env: Path) -> None:
    env.write_text(json.dumps([{"user": "ops", "password": security.hash_password("pw1"), "role": "admin", "projects": "*"}]))
    c = TestClient(dash_app, client=("10.1.2.3", 5000))
    assert c.get("/api/status").status_code == 401
    assert c.get("/api/status", headers=basic("ops", "nope")).status_code == 401
    assert c.get("/api/status", headers=basic("ghost", "pw1")).status_code == 401
    assert c.get("/api/status", headers=basic("ops", "pw1")).status_code == 200


def test_a_viewer_can_look_but_not_run_resume_or_abort(env: Path) -> None:
    env.write_text(json.dumps([{"user": "v", "password": security.hash_password("pw"), "role": "viewer"}]))
    c = TestClient(dash_app)
    mid = mon("test-streams", "test")
    h = basic("v", "pw")
    assert c.get("/api/status", headers=h).status_code == 200
    assert c.post(f"/api/monitors/{mid}/run", headers=h).status_code == 403
    assert c.post("/api/projects/test-streams/pause", headers=h, json={"paused": False, "confirm": "test-streams", "reason": "x"}).status_code == 403
    jid = jobqueue.add("monitor", {"monitor_run": 1}, "me")
    assert c.post(f"/api/jobs/{jid}/cancel", headers=h).status_code == 403
    assert jobqueue.get(jid)["state"] == "queued" and queued() == 1


def test_an_operator_changes_only_its_own_projects(env: Path) -> None:
    env.write_text(json.dumps([{"user": "op", "password": security.hash_password("pw"), "role": "operator", "projects": ["test-streams"]}]))
    c = TestClient(dash_app)
    h = basic("op", "pw")
    mine, theirs = mon("test-streams", "test"), mon("aha", "chan")
    assert c.post(f"/api/monitors/{theirs}/run", headers=h).status_code == 403
    assert c.post("/api/projects/aha/pause", headers=h, json={"paused": False, "confirm": "aha", "reason": "x"}).status_code == 403
    assert c.post("/api/control/resume", headers=h).status_code == 403  # the kill switch is admin-only
    assert queued() == 0
    assert c.post(f"/api/monitors/{mine}/run", headers=h).status_code == 200
    rid = monitors.runs(mine)[0]["id"]
    other_job = monitors.run_now(theirs, "me", queue=True)
    assert c.post(f"/api/jobs/{monitors.run(other_job)['job_id']}/cancel", headers=h).status_code == 403  # Abort elsewhere
    assert c.post(f"/api/jobs/{monitors.run(rid)['job_id']}/cancel", headers=h).status_code == 200


def test_an_unknown_write_path_is_admin_only() -> None:
    op, ui = security.User("op", "operator", frozenset({"test-streams"})), {"x-monitor-request": "1"}
    assert security.refuse("POST", "/api/something-new", ui, op) == (403, "op may not change this (admin only)")
    assert security.refuse("POST", "/api/something-new", ui, security.User("a", "admin", None)) is None

