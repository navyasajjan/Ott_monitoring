"""Plan v2 M6 (D-67): App Discovery is read-only (pages, elements, player facts, unverified marks) and only for
projects with a platform page; Project Settings changes only the minimum interval, never under the floor, audited."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db  # noqa: E402
from api.app import app as dash_app  # noqa: E402
from api.routes import project  # noqa: E402

TARGETS = [{"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live"},
           {"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8"}]


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)
    db.connect().execute("UPDATE projects SET min_interval_min=15")


def test_app_discovery_shows_the_map_with_unverified_marks(client: TestClient) -> None:
    m = client.get("/api/projects/aha/app-map").json()
    assert "movies" in m["pages"] and "content_card" in m["elements"] and "play_button" in m["facts"]
    assert "error_dialog" in m["unverified"] and "play_button" not in m["unverified"]
    assert client.get("/api/projects/test-streams/app-map").json()["pages"] == {}  # own player: nothing to map
    assert client.get("/api/projects/nope/app-map").status_code == 404


def test_unverified_reads_line_comments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "app_map.yaml"
    f.write_text("a: 'x'  # seen 2026-11-27\nb: 'y'  # Unverified\nnav:\n  c: /c   # unverified\n")
    monkeypatch.setattr(project.player_api, "APP_MAP", f)
    assert project.unverified() == {"b", "c"}


def test_minimum_interval_is_editable_with_a_floor_and_audited(client: TestClient) -> None:
    r = client.put("/api/projects/aha/settings", json={"min_interval_min": 20})
    assert r.status_code == 200 and r.json()["min_interval_min"] == 20
    assert client.put("/api/projects/aha/settings", json={"min_interval_min": project.MIN_FLOOR - 1}).status_code == 422
    row = json.loads((config.RUNS / "audit.jsonl").read_text().splitlines()[-1])
    assert row["action"] == "project-settings" and row["min_interval_min"] == 20 and row["was"] == 15


def test_streams_at_once_is_1_to_4_and_audited(client: TestClient) -> None:
    assert db.connect().execute("SELECT streams_at_once FROM projects WHERE id='aha'").fetchone()["streams_at_once"] == 1  # default
    r = client.put("/api/projects/aha/streams", json={"streams_at_once": 4})
    assert r.status_code == 200 and r.json()["streams_at_once"] == 4
    assert client.put("/api/projects/aha/streams", json={"streams_at_once": 5}).status_code == 422
    assert client.put("/api/projects/aha/streams", json={"streams_at_once": 0}).status_code == 422
    row = json.loads((config.RUNS / "audit.jsonl").read_text().splitlines()[-1])
    assert row["action"] == "project-streams" and row["streams_at_once"] == 4 and row["was"] == 1
