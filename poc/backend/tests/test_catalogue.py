"""D-103: the catalogue in the database: first load from the file (nothing new), later loads mark new and removed
titles (removed kept), search / filters / pages, shows open into seasons and episodes. Nothing calls the platform."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import catalogue, config, db  # noqa: E402
from api.app import app  # noqa: E402

T0 = datetime(2026, 11, 23, tzinfo=timezone.utc)
RAW = [
    {"id": "1", "title": "Tv9 Telugu", "type": "live", "code": "tv9", "path": "/live/tv9", "access": None, "section": "/home"},
    {"id": "2", "title": "Viral Prapancham", "type": "movie", "code": "viral", "path": "/movie/viral?x=1", "access": "Guest", "section": "/home"},
    {"id": "3", "title": "Kudi Edamaithe", "type": "tvSeries", "code": "kudi-ws-te-2021", "path": "/s/kudi", "access": None, "section": "/home"},
    {"id": "4", "title": "Kudi S1", "type": "tvSeason", "code": "kudi-ws-s01-te-2021", "path": "/s/kudi/1", "access": None, "section": "/home"},
    {"id": "5", "title": "Kudi Ep1", "type": "tvEpisode", "code": "kudi-ws-s01-ep1-te-2021", "path": "/e/1", "access": None, "section": "/home"},
    {"id": "6", "title": "Laggam Trailer", "type": "trailer", "code": "laggam", "path": "/t/laggam", "access": None, "section": "/home"},
]


def test_first_load_marks_nothing_new_and_later_loads_mark_new_and_removed(pg) -> None:
    first = catalogue.apply("aha", RAW, T0, "file", "test")
    assert (first["total"], first["added"], first["removed"]) == (6, 6, 0)
    assert catalogue.listing("aha", new=True)["total"] == 0
    later = [x for x in RAW if x["id"] != "6"] + [{"id": "7", "title": "New Film", "type": "movie", "path": "/m/new"}]
    r = catalogue.apply("aha", later, T0 + timedelta(days=1), "platform", "test")
    assert (r["total"], r["added"], r["removed"]) == (6, 1, 1)
    assert [i["title"] for i in catalogue.listing("aha", new=True)["items"]] == ["New Film"]
    gone = catalogue.listing("aha", removed=True)["items"]
    assert [i["title"] for i in gone] == ["Laggam Trailer"] and gone[0]["removed_at"] is not None  # kept, not deleted
    catalogue.apply("aha", RAW, T0 + timedelta(days=2), "platform", "test")  # it came back
    assert [i["title"] for i in catalogue.listing("aha", removed=True)["items"]] == ["New Film"]  # trailer back; new film gone
    assert db.connect().execute("SELECT path FROM catalogue_items WHERE id='2'").fetchone()["path"] == "/movie/viral"  # Safety 8


def test_tabs_search_access_pages_and_shows_open_into_seasons_and_episodes(pg, monkeypatch) -> None:
    catalogue.apply("aha", RAW, T0, "file", "test")
    c = catalogue.listing("aha", tab="movie")
    assert [i["title"] for i in c["items"]] == ["Viral Prapancham"] and c["counts"] == {"live": 1, "movie": 1, "shows": 1, "trailer": 1, "short": 0, "other": 0}
    assert catalogue.listing("aha", q="kudi")["total"] == 3
    assert catalogue.listing("aha", access="Guest")["total"] == 1 and catalogue.listing("aha", access="free")["total"] == 5
    show = catalogue.listing("aha", tab="shows")["items"][0]
    assert show["children"] == 2  # its season and its episode
    assert [i["title"] for i in catalogue.listing("aha", parent="3")["items"]] == ["Kudi S1"]
    assert [i["title"] for i in catalogue.listing("aha", parent="4")["items"]] == ["Kudi Ep1"]
    monkeypatch.setattr(catalogue, "PAGE", 2)
    assert len(catalogue.listing("aha", page=1)["items"]) == 2 and catalogue.listing("aha", page=2)["items"] != []


def test_the_page_loads_the_file_once_by_itself(pg, tmp_path: Path, monkeypatch) -> None:
    f = tmp_path / "catalog.json"
    f.write_text(json.dumps(RAW), encoding="utf-8")
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [{"name": "myplex-stag", "project": "aha", "kind": "page",
                                                                    "catalog": str(f)}])
    monkeypatch.setattr(config, "ROOT", Path("/"))
    db.connect().execute("UPDATE projects SET state='active' WHERE id='aha'")
    client = TestClient(app)
    r = client.get("/api/projects/aha/catalogue?tab=live").json()
    assert r["has_catalogue"] and r["last_refresh"]["source"] == "file" and r["counts"]["movie"] == 1
    client.get("/api/projects/aha/catalogue")
    assert db.connect().execute("SELECT count(*) AS n FROM catalogue_refreshes").fetchone()["n"] == 1  # once, not per view
    assert client.get("/api/projects/test-streams/catalogue").json() == {"has_catalogue": False}
    assert client.get("/api/projects/aha/catalogue", params={"q": "x" * 101}).status_code == 422
