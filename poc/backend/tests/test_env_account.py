"""D-69: a monitor's environment and test account change what actually runs. The API refuses targets outside the
environment, a blocked environment and an account of another environment; each run keeps a snapshot of both; at run
time a target of another environment is not run, the account's session file is the one the check uses, and a missing
session is reported instead of running with another login."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, monitors, runner  # noqa: E402
from monitor.cli import runmonitor  # noqa: E402
from api.app import app as dash_app  # noqa: E402
from monitor.detection.rules import Verdict  # noqa: E402

TARGETS = [{"name": "chan", "kind": "page", "project": "aha", "env": "staging", "url": "https://x/live", "state": "secrets/default.json"},
           {"name": "prod", "kind": "page", "project": "aha", "env": "production", "url": "https://y/live"},
           {"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8"}]


@pytest.fixture()
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(runmonitor.pause, "paused_projects", lambda: set())
    monkeypatch.setattr("api.routes.jobs.pause.paused_projects", lambda: set())
    con = db.connect()
    # test database (monitor_test) only: this file tests environment and account, pausing is test_project_pause.py
    con.execute("UPDATE projects SET state='active', min_interval_min=15, paused=false WHERE id IN ('aha', 'test-streams')")
    stag = con.execute("INSERT INTO environments (project, name, state) VALUES ('aha','staging','active') RETURNING id").fetchone()["id"]
    prod = con.execute("INSERT INTO environments (project, name, state) VALUES ('aha','production','blocked') RETURNING id").fetchone()["id"]
    acc = con.execute("INSERT INTO test_accounts (project, environment_id, label, session_file, created_at) "
                      "VALUES ('aha', %s, 'qa-1', 'secrets/qa-1.json', 't') RETURNING id", (stag,)).fetchone()["id"]
    other = con.execute("INSERT INTO test_accounts (project, environment_id, label, session_file, created_at) "
                        "VALUES ('aha', %s, 'prod-1', 'secrets/prod-1.json', 't') RETURNING id", (prod,)).fetchone()["id"]
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"}), {"stag": stag, "prod": prod, "acc": acc, "other": other}, tmp_path  # the UI sends the header (D-84)


def body(**kw: Any) -> dict:
    return {"name": "m", "items": [{"kind": "check", "target": "chan", "tests": ["black-screen"]}], **kw}


def test_api_refuses_wrong_environment_or_account(setup) -> None:
    c, ids, _ = setup
    url = "/api/projects/aha/monitors"
    r = c.post(url, json=body(environment_id=ids["stag"], items=[{"kind": "check", "target": "prod", "tests": ["black-screen"]}]))
    assert r.status_code == 422 and "not in environment staging: ['prod']" in r.json()["detail"]
    assert "is blocked" in c.post(url, json=body(environment_id=ids["prod"])).json()["detail"]
    r = c.post(url, json=body(environment_id=ids["stag"], account_id=ids["other"]))
    assert r.status_code == 422 and "another environment" in r.json()["detail"]
    assert c.post(url, json=body(environment_id=ids["stag"], account_id=ids["acc"])).status_code == 200
    opts = c.get("/api/projects/aha/monitor-options").json()
    assert {t["id"]: t["env"] for t in opts["targets"]} == {"chan": "staging", "prod": "production"}


def test_run_keeps_a_snapshot_of_environment_and_account(setup) -> None:
    c, ids, _ = setup
    mid = c.post("/api/projects/aha/monitors", json=body(environment_id=ids["stag"], account_id=ids["acc"])).json()["id"]
    d = monitors.run(monitors.run_now(mid, "me"))["definition"]
    assert d["environment"] == {"name": "staging", "state": "active", "streams_at_once": None}  # its own limit (D-128): none
    assert d["account"] == {"label": "qa-1", "session_file": "secrets/qa-1.json"}


def _go(monkeypatch: pytest.MonkeyPatch, d: dict, target: str) -> tuple[dict, list[dict]]:
    used: list[dict] = []

    async def fake(pw, t, want):  # noqa: ANN001
        used.append(t)
        return Verdict(True, []), config.RUNS

    monkeypatch.setattr(runner.browser, "check_target", fake)
    it = {"kind": "check", "target": target, "tests": ["black-screen"], "on_fail": "continue"}
    return asyncio.run(runmonitor.run_item(it, d, None)), used


def test_the_account_session_is_the_one_the_check_uses(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, root = setup
    (root / "secrets").mkdir()
    (root / "secrets" / "qa-1.json").write_text("{}")
    d = {"environment": {"name": "staging", "state": "active"}, "account": {"label": "qa-1", "session_file": "secrets/qa-1.json"}}
    res, used = _go(monkeypatch, d, "chan")
    assert used[0]["state"] == "secrets/qa-1.json" and res["state"] == "PASSED"
    res, used = _go(monkeypatch, {}, "chan")  # no account chosen: the target's own session
    assert used[0]["state"] == "secrets/default.json"


@pytest.mark.parametrize("d,word", [
    ({"environment": {"name": "staging", "state": "active"}}, "in environment production, not staging"),
    ({"environment": {"name": "production", "state": "blocked"}}, "environment production is blocked"),
    ({"account": {"label": "qa-2", "session_file": "secrets/missing.json"}}, "qa-2 is not logged in"),
    ({"account": {"label": "bad", "session_file": "../outside.json"}}, "no usable session file"),
])
def test_wrong_environment_or_missing_login_is_not_run(setup, monkeypatch: pytest.MonkeyPatch, d: dict, word: str) -> None:
    res, used = _go(monkeypatch, d, "prod")
    assert used == [] and res["state"] == "ERROR" and word in res["note"]


def test_safe_session_names() -> None:
    assert monitors.safe_session("secrets/state-myplex.json")
    assert not any(monitors.safe_session(x) for x in ("../x.json", "secrets/../x", "/etc/passwd", "x.json", None, "secrets/"))
