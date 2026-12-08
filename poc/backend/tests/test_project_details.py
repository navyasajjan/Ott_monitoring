"""Project details (D-109): environments with their test accounts and last run, the last run of each target. A new
environment is always added as blocked (CLAUDE.md Safety 3: a platform OK in writing first); an account's email is
kept in secrets/accounts.json, never in Postgres, and the API only ever shows it masked."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db  # noqa: E402
from api.app import app as dash_app  # noqa: E402
from api.routes import accounts  # noqa: E402

TARGETS = [{"name": "chan", "kind": "page", "project": "aha", "env": "staging", "title": "Chan TV", "url": "https://x/live",
            "state": "secrets/state-x.json"},
           {"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8"}]
RUNS = [{"id": "r2", "target": "chan", "started_at": "2026-12-08T17:24:28", "result": "FAIL", "summary": "Stalled", "source": "platform"},
        {"id": "r1", "target": "chan", "started_at": "2026-12-08T16:46:42", "result": "PASS", "summary": "Played fine", "source": "platform"},
        {"id": "r0", "target": "test", "started_at": "2026-12-08T16:00:00", "result": "PASS", "summary": "ok", "source": "test"}]
EMAIL = "prod.tester@example.com"


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(accounts, "all_runs", lambda: [dict(r) for r in RUNS])
    con = db.connect()
    con.execute("DELETE FROM test_accounts WHERE project='aha'")
    con.execute("DELETE FROM environments WHERE project='aha' AND name <> 'staging'")
    con.execute("INSERT INTO environments (project, name, base_url, state) VALUES ('aha', 'staging', 'https://x', 'active') "
                "ON CONFLICT (project, name) DO NOTHING")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})
    con.execute("DELETE FROM test_accounts WHERE project='aha'")
    con.execute("DELETE FROM environments WHERE project='aha' AND name <> 'staging'")


def test_details_show_targets_with_their_last_run(client: TestClient) -> None:
    d = client.get("/api/projects/aha/details").json()
    assert d["project"]["id"] == "aha"
    [t] = d["targets"]  # only this project's targets
    assert t["name"] == "chan" and t["title"] == "Chan TV" and t["env"] == "staging" and t["runs"] == 2
    assert t["last_run"] == {"id": "r2", "started_at": "2026-12-08T17:24:28", "result": "FAIL", "summary": "Stalled"}
    staging = next(e for e in d["environments"] if e["name"] == "staging")
    assert staging["last_run"]["id"] == "r2" and staging["state"] == "active"


def test_new_environment_is_always_blocked(client: TestClient) -> None:
    r = client.post("/api/projects/aha/environments", json={"name": "production", "base_url": "https://www.aha.video"})
    assert r.status_code == 200
    prod = next(e for e in client.get("/api/projects/aha/details").json()["environments"] if e["name"] == "production")
    assert prod["state"] == "blocked" and prod["base_url"] == "https://www.aha.video" and prod["last_run"] is None
    assert client.post("/api/projects/aha/environments", json={"name": "production", "base_url": "https://www.aha.video"}).status_code == 409


@pytest.mark.parametrize("body", [{"name": "Prod!", "base_url": "https://a.b"}, {"name": "prod", "base_url": "http://a.b"},
                                  {"name": "prod", "base_url": "https://a.b/path?token=1"}, {"name": "prod", "base_url": "https://u:p@a.b"}])
def test_environment_refuses_bad_values(client: TestClient, body: dict[str, str]) -> None:
    assert client.post("/api/projects/aha/environments", json=body).status_code == 422


def test_account_email_stays_in_secrets_and_is_masked(client: TestClient, tmp_path: Path) -> None:
    client.post("/api/projects/aha/environments", json={"name": "production", "base_url": "https://www.aha.video"})
    r = client.post("/api/projects/aha/test-accounts", json={"environment": "production", "label": "Prod tester", "email": EMAIL})
    assert r.status_code == 200
    body = client.get("/api/projects/aha/details").text
    assert EMAIL not in body and "pr***@ex***" in body
    assert EMAIL not in json.dumps(db.connect().execute("SELECT * FROM test_accounts").fetchall(), default=str)
    stored = json.loads((tmp_path / "secrets" / "accounts.json").read_text(encoding="utf-8"))
    assert EMAIL in stored.values()
    prod = next(e for e in client.get("/api/projects/aha/details").json()["environments"] if e["name"] == "production")
    [acc] = prod["accounts"]
    assert acc["label"] == "Prod tester" and acc["logged_in"] is False and acc["can_log_in"] is False  # blocked: no login


@pytest.mark.parametrize("body,code", [({"environment": "nope", "label": "a", "email": EMAIL}, 404),
                                       ({"environment": "staging", "label": "a", "email": "not-an-email"}, 422),
                                       ({"environment": "staging", "label": "", "email": EMAIL}, 422)])
def test_account_refuses_bad_values(client: TestClient, body: dict[str, str], code: int) -> None:
    assert client.post("/api/projects/aha/test-accounts", json=body).status_code == code


def test_unknown_project_is_404(client: TestClient) -> None:
    assert client.get("/api/projects/nope/details").status_code == 404
    assert client.post("/api/projects/nope/environments", json={"name": "prod", "base_url": "https://a.b"}).status_code == 404


def test_catalogue_runs_are_their_own_row_not_the_channels(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from monitor import sweep
    monkeypatch.setattr(sweep, "TARGET", "chan")
    monkeypatch.setattr(accounts, "all_runs", lambda: [dict(r) for r in RUNS] + [
        {"id": "m1", "target": "title-178520", "started_at": "2026-12-08T17:57:29", "result": "PASS", "summary": "Played fine", "source": "platform"}])
    d = client.get("/api/projects/aha/details").json()
    chan, cat = d["targets"]
    assert chan["last_run"]["id"] == "r2" and chan["runs"] == 2  # the movie is not the channel's last run
    assert cat["name"] == "catalogue" and cat["last_run"]["id"] == "m1" and cat["runs"] == 1
    assert next(e for e in d["environments"] if e["name"] == "staging")["last_run"]["id"] == "m1"
