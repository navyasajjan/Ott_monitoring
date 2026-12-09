"""Staging / production (D-128): each environment may have its own streams-at-once limit, production plays one at a
time until the platform team agrees to more (D-126), and every production alert says [PROD]."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from monitor import config, state
from monitor.cli.runmonitor import streams_allowed
from monitor.detection.rules import Verdict

AHA = {"id": "aha", "streams_at_once": 4}


def test_streams_allowed_per_environment() -> None:
    assert streams_allowed(AHA, {"environment": {"name": "staging"}}) == 4  # no own limit: the project's, as before
    assert streams_allowed(AHA, {}) == 4
    assert streams_allowed(AHA, {"environment": {"name": "production"}}) == 1  # D-126 default
    assert streams_allowed(AHA, {"environment": {"name": "production", "streams_at_once": 2}}) == 2
    assert streams_allowed(AHA, {"environment": {"name": "staging", "streams_at_once": 1}}) == 1


def test_only_production_keys_are_production() -> None:
    assert state.is_production("check:aha/production/m3/tv9/all")
    assert state.is_production("account:aha/production")
    assert not state.is_production("check:aha/staging/m3/tv9/all")
    assert not state.is_production("check:aha/default/cron/production")  # a target named production is not the env


def test_production_alerts_carry_prod(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(state.alerts, "slack", lambda msg, ev=None: sent.append(msg))
    bad = Verdict(False, ["NO_START"], {})
    for key in ("check:aha/production/m1/tv9/all", "check:aha/staging/m1/tv9/all"):
        state.update_state(key, bad, tmp_path, alert=True, after=1, label="tv9")
    assert sent[0].startswith(":red_circle: DOWN `[PROD] tv9`") and "[PROD]" not in sent[1]
    assert json.loads((tmp_path / "state.json").read_text())["check:aha/production/m1/tv9/all"]["down"]


pytest.importorskip("fastapi")


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    from fastapi.testclient import TestClient

    from api.app import app as dash_app
    from api.routes import accounts
    from monitor import db

    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [])
    monkeypatch.setattr(accounts, "all_runs", lambda: [])
    con = db.connect()
    con.execute("DELETE FROM environments WHERE project='aha' AND name = 'production'")
    con.execute("INSERT INTO environments (project, name, base_url, state) VALUES ('aha', 'production', 'https://p', 'blocked')")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})
    con.execute("DELETE FROM environments WHERE project='aha' AND name = 'production'")


def test_environment_streams_api_sets_clears_and_validates(client) -> None:
    def prod(d: dict) -> dict:
        return next(e for e in d["environments"] if e["name"] == "production")

    assert prod(client.get("/api/projects/aha/details").json())["streams_at_once"] is None
    r = client.put("/api/projects/aha/environments/production/streams", json={"streams_at_once": 2})
    assert r.status_code == 200 and prod(r.json())["streams_at_once"] == 2
    r = client.put("/api/projects/aha/environments/production/streams", json={"streams_at_once": None})
    assert prod(r.json())["streams_at_once"] is None
    assert client.put("/api/projects/aha/environments/production/streams", json={"streams_at_once": 5}).status_code == 422
    assert client.put("/api/projects/aha/environments/nope/streams", json={"streams_at_once": 1}).status_code == 404
