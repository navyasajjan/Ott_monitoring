"""D-117: Get latest reads the platform's title lists like its web app (menu -> pages -> rows -> 50 titles a request),
never more than MAX_REQUESTS, never loads a list that looks cut short, and runs as a queued job."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import catalogue_fetch, config, db, jobqueue, pause, worker  # noqa: E402
from monitor.cli import catalogue as cli  # noqa: E402
from api.app import app as dash_app  # noqa: E402

API = {"menu_group": "nav", "pages": ["home", "movies"], "page_size": 2}


def item(i: int, kind: str = "movie", access: str | None = None) -> dict[str, Any]:
    return {"_id": i, "generalInfo": {"type": kind, "title": f"T{i}", "code": f"t{i}-mv", "accessControl": access}}


ANSWERS: dict[str, dict[str, Any]] = {
    "_info?group=nav&version=1": {"results": [{"name": "pHome", "actionUrl": "home"}, {"name": "pSearch", "actionUrl": "search"},
                                              {"name": "pMovies", "actionUrl": "movies"}]},
    "_info?group=pHome&version=1": {"results": [{"name": "live"}, {"name": "allMovies"}]},
    "_info?group=pMovies&version=1": {"results": [{"name": "allMovies"}]},
    "live?startIndex=1&count=2&fields=generalInfo": {"results": [item(9, "live")]},  # short page, no totalhits: done
    "allMovies?startIndex=1&count=2&fields=generalInfo": {"results": [item(1, access="Guest"), item(2)], "totalhits": 5},
    "allMovies?startIndex=3&count=2&fields=generalInfo": {"results": [item(3)], "totalhits": 5},  # filtered page: go on
    "allMovies?startIndex=5&count=2&fields=generalInfo": {"results": [item(5), {"_id": 6, "generalInfo": {}}], "totalhits": 5},
}


def test_walks_menu_pages_rows_and_pages_of_titles() -> None:
    asked: list[str] = []

    async def get(path: str) -> dict[str, Any]:
        asked.append(path)
        return ANSWERS[path]
    items, rows = asyncio.run(catalogue_fetch.walk(get, API))
    assert not any("pSearch" in a for a in asked)  # only the listed pages
    assert rows == 3 and [i["id"] for i in items] == ["9", "1", "2", "3", "5"]  # each title once; no type: skipped
    one = items[1]
    assert one == {"id": "1", "title": "T1", "type": "movie", "code": "t1-mv", "path": "/movie/t1-mv", "access": "Guest",
                   "row": "allMovies", "section": "/home"}  # first page it was seen on
    assert items[0]["type"] == "live" and items[0]["path"] == "/live/t9-mv"


def test_a_list_under_half_is_never_loaded() -> None:
    assert cli.too_short(1000, 2320) and not cli.too_short(1200, 2320) and not cli.too_short(5, 0)


def test_the_request_cap_stops_everything(monkeypatch) -> None:
    monkeypatch.setattr(catalogue_fetch, "MAX_REQUESTS", 3)
    made = {"n": 0}

    async def get(path: str) -> dict[str, Any]:  # the same counting fetch() does
        made["n"] += 1
        if made["n"] > catalogue_fetch.MAX_REQUESTS:
            raise catalogue_fetch.TooManyRequests("cap")
        return ANSWERS[path]
    with pytest.raises(catalogue_fetch.TooManyRequests):
        asyncio.run(catalogue_fetch.walk(get, API))


def test_worker_runs_the_get_latest_command_only_for_a_plain_project_id() -> None:
    assert worker.command("catalogue", {"project": "aha"})[0][-3:] == ["monitor.cli.catalogue", "--project", "aha"]
    with pytest.raises(ValueError):
        worker.command("catalogue", {"project": "aha; rm -rf /"})
    assert worker.job_project({"kind": "catalogue", "args": {"project": "aha"}}) == "aha"


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "PAUSE")
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [{"name": "myplex-stag", "kind": "page", "project": "aha",
                                                                 "url": "https://x/live", "catalog": "runs/cat.json"}])
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "pass"])
    monkeypatch.setattr(pause, "paused_projects", lambda: set())
    db.connect().execute("UPDATE projects SET state='active' WHERE id IN ('aha', 'test-streams')")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})


def test_get_latest_is_queued_once_and_only_for_a_catalogue_project(client: TestClient) -> None:
    r = client.post("/api/projects/aha/catalogue/refresh")
    assert r.status_code == 200 and jobqueue.get(r.json()["job"])["kind"] == "catalogue"
    assert client.post("/api/projects/aha/catalogue/refresh").status_code == 409  # already waiting
    assert client.post("/api/projects/test-streams/catalogue/refresh").status_code == 409  # no catalogue
