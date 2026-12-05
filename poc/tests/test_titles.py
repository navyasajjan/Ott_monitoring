"""D-75: catalogue titles in monitors. The catalogue (playable or not, series / season groups, discovery time,
reload), Live TV / VOD test applicability (NOT_APPLICABLE, never FAIL), the API rules (stable ids, unknown or
unplayable ids refused, duplicates checked once, the per-monitor limit), the runner (every cycle checks every title
again, even ones a sweep already passed; an expired login blocks the rest) and the scheduler (a live channel follows
the Live TV interval) and interrupted runs. Playback is faked: nothing here opens a browser or calls a platform."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from psycopg.types.json import Jsonb

from monitor import config, db, monitors, registry, sweep, titles
from monitor.cli import runmonitor
from monitor.detection.rules import Verdict

CAT = [
    {"id": 1, "title": "Tv9 Telugu", "type": "live", "code": "tv9-telugu", "path": "/live/tv9-telugu"},
    {"id": 2, "title": "Some Film", "type": "movie", "code": "some-film", "path": "/movie/some-film"},
    {"id": 10, "title": "#BFF", "type": "tvSeries", "code": "bff-ws-te-2022", "path": "/tvSeries/bff-ws-te-2022"},
    {"id": 11, "title": "#BFF S01", "type": "tvSeason", "code": "bff-ws-s01-te-2022", "path": "/tvSeason/bff-ws-s01-te-2022"},
    {"id": 12, "title": "#BFF Episode 1", "type": "tvEpisode", "code": "bff-ws-episode1-ep1-te-2022", "path": "/tvEpisode/a"},
    {"id": 13, "title": "#BFF Episode 2", "type": "tvEpisode", "code": "bff-ws-episode2-ep2-te-2022", "path": "/tvEpisode/b"},
    {"id": 20, "title": "Chef", "type": "tvSeries", "code": "chef-ws-te-2021", "path": "/tvSeries/chef"},
    {"id": 21, "title": "Chef S1", "type": "tvSeason", "code": "chef-ws-s01-te-2021", "path": "/tvSeason/chef-1"},
    {"id": 22, "title": "Chef S2", "type": "tvSeason", "code": "chef-ws-s2-te-2023", "path": "/tvSeason/chef-2"},
    {"id": 23, "title": "Chef S2 E1", "type": "tvEpisode", "code": "chef-ws-s02-ep1-te-2023", "path": "/tvEpisode/c"},
    {"id": 30, "title": "News TE", "type": "tvSeries", "code": "news-ws-te-2023", "path": "/tvSeries/news-te"},
    {"id": 31, "title": "News TA", "type": "tvSeries", "code": "news-ws-ta-2023", "path": "/tvSeries/news-ta"},
    {"id": 32, "title": "News TA E1", "type": "tvEpisode", "code": "news-ws-ep1-ta-2023", "path": "/tvEpisode/d"},
    {"id": 33, "title": "Loose episode", "type": "tvEpisode", "code": "loose-s01-ep1-te-2022", "path": "/tvEpisode/e"},
    {"id": 40, "title": "Action", "type": "promotion", "code": "action", "path": "/promotion/action"},
    {"id": 50, "title": "Known parent", "type": "tvEpisode", "code": "zzz", "path": "/tvEpisode/f", "series": 20, "season": 21},
]
BASE = {"name": "plat", "project": "test-streams", "kind": "page", "live": True, "window_s": 60, "login_url": "https://x/",
        "url": "https://x/live/tv9-telugu", "state": "secrets/state-plat.json", "catalog": "runs/catalog.json"}
LIVE_ONLY, VOD_ONLY, BOTH = "stream-continuity", "vod-playback", "black-screen"


@pytest.fixture(autouse=True)
def cat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "runs").mkdir()
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "state-plat.json").write_text("{}")
    f = tmp_path / "runs" / "catalog.json"
    f.write_text(json.dumps(CAT))
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "runs" / "PAUSE")
    monkeypatch.setattr(config, "LOCK_FILE", tmp_path / "runs" / "lock")
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "runs" / "state.json")
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(BASE)])
    titles._cache.clear()
    return f


def rows() -> dict[str, dict[str, Any]]:
    return titles.by_id("test-streams")


# --- catalogue ---------------------------------------------------------------------------------------------------

def test_playable_titles_and_groups_that_are_never_played_themselves() -> None:
    r = rows()
    assert all(r[i]["playable"] for i in ("1", "2", "12", "33"))
    assert not r["10"]["playable"] and "group" in r["10"]["why"]  # a series: pick its episodes
    assert not r["40"]["playable"] and "collection" in r["40"]["why"]
    assert titles.load("other-project")["items"] == []


def test_series_and_season_episodes_from_code_names_marked_inferred() -> None:
    r, g = rows(), titles.members(titles.load("test-streams")["items"])
    assert g["10"] == ["12", "13"] and g["11"] == ["12", "13"]  # one-season show: episodes without sNN go to its season
    assert r["12"]["inferred"] and r["12"]["series"] == "10"
    assert r["23"]["series"] == "20" and r["23"]["season"] == "22"  # s02 -> the s2 season of that show
    assert g["21"] == ["50"]  # no code-name episode of season 1; only the one discovery linked itself
    assert r["32"]["series"] == "31"  # two shows named "news": the language token decides
    assert r["33"]["series"] is None  # no -ws- in its code: selectable alone, never guessed
    assert r["50"]["series"] == "20" and r["50"]["season"] == "21" and not r["50"]["inferred"]  # discovery's own link wins


def test_reload_picks_up_a_new_catalogue_and_its_discovery_time(cat: Path) -> None:
    first = titles.load("test-streams")
    assert first["discovered_at"] and len(first["items"]) == len(CAT)
    cat.write_text(json.dumps(CAT[:2]))
    os.utime(cat, (1_900_000_000, 1_900_000_000))  # a newer file: read again, no restart
    again = titles.load("test-streams")
    assert len(again["items"]) == 2 and again["discovered_at"] != first["discovered_at"]


# --- tests that do not apply ---------------------------------------------------------------------------------------

def test_a_test_for_the_other_kind_of_stream_is_not_applicable_never_failed() -> None:
    codes = {"LIVE_STALLED", "NO_START"}
    on_movie = registry.results_for([LIVE_ONLY, VOD_ONLY, BOTH], codes, live=False)
    assert on_movie == {LIVE_ONLY: "NOT_APPLICABLE", VOD_ONLY: "FAIL", BOTH: "CLEAR"}
    assert registry.results_for([VOD_ONLY], codes, live=True) == {VOD_ONLY: "NOT_APPLICABLE"}
    assert "LIVE_STALLED" not in registry.codes_for([LIVE_ONLY, BOTH], live=False)
    assert registry.results_for([LIVE_ONLY], codes) == {LIVE_ONLY: "FAIL"}  # live not known: as before


# --- API ---------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(pg: None, monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from monitor import worker
    from monitor.dashboard.app import app

    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "import time; time.sleep(60)"])
    db.connect().execute("UPDATE projects SET min_interval_min=15, state='active', paused=false WHERE id='test-streams'")
    return TestClient(app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)


def t(i: Any, tests: list[str] | None = None) -> dict[str, Any]:
    return {"kind": "title", "id": str(i), "tests": [BOTH] if tests is None else tests, "on_fail": "continue"}


def test_content_lists_every_title_with_groups_and_discovery_time(client) -> None:
    c = client.get("/api/projects/test-streams/content").json()
    assert len(c["items"]) == len(CAT) and c["discovered_at"] and c["groups"]["10"] == ["12", "13"]
    assert {"path", "code"}.isdisjoint(c["items"][0])  # ids and names only
    o = client.get("/api/projects/test-streams/monitor-options").json()["titles"]
    assert o["max"] == titles.MAX_TITLES and o["vod_s"] == sweep.WINDOW_S and o["live_s"] == 60


def test_selection_is_saved_by_stable_id_and_duplicates_are_checked_once(client) -> None:
    m = client.post("/api/projects/test-streams/monitors", json={"name": "w", "items": [t(1), t(12), t(12)]}).json()
    assert [i["id"] for i in m["items"]] == ["1", "12"] and m["items"][0] == t(1)
    again = client.get("/api/projects/test-streams/monitors").json()[0]
    assert again["items"] == m["items"]


@pytest.mark.parametrize("item,why", [(t(999), "not a title"), (t(10), "group"), (t(40), "collection"),
                                      (t(2, [LIVE_ONLY]), "none of the chosen tests apply"), (t(2, []), "at least one test")])
def test_bad_titles_are_refused_in_plain_words(client, item, why) -> None:
    r = client.post("/api/projects/test-streams/monitors", json={"name": "w", "items": [item]})
    assert r.status_code == 422 and why in r.json()["detail"]


def test_the_title_limit_is_a_setting(client, monkeypatch) -> None:
    monkeypatch.setattr(titles, "MAX_TITLES", 2)
    r = client.post("/api/projects/test-streams/monitors", json={"name": "w", "items": [t(1), t(2), t(12)]})
    assert r.status_code == 422 and "at most 2" in r.json()["detail"]
    assert client.post("/api/projects/test-streams/monitors", json={"name": "w", "items": [t(1), t(2)]}).status_code == 200


def test_reload_names_saved_titles_that_left_the_catalogue(client, cat: Path) -> None:
    m = client.post("/api/projects/test-streams/monitors", json={"name": "w", "items": [t(1), t(12)]}).json()
    cat.write_text(json.dumps(CAT[:2]))
    r = client.post("/api/projects/test-streams/content/reload").json()
    assert r["count"] == 2 and r["missing"] == [{"monitor": m["id"], "name": "w", "ids": ["12"]}]


# --- runner ------------------------------------------------------------------------------------------------------

def fake_player(monkeypatch, verdicts: dict[str, Verdict], played: list[str]) -> None:
    async def check_item(pw, base, item, want, live, window_s, prefix="sweep"):
        played.append(item["id"])
        out = config.RUNS / f"20261203-120000_{prefix}-{item['id']}-{len(played)}"
        out.mkdir()
        v = verdicts.get(item["id"], Verdict(True, [], {"start_s": 2.0}))
        (out / "result.json").write_text(json.dumps({"reasons": v.reasons, "stats": v.stats}))
        return v, out, False

    class PW:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
    monkeypatch.setattr(sweep, "check_item", check_item)
    monkeypatch.setitem(sys.modules, "playwright.async_api", type(sys)("fake"))
    sys.modules["playwright.async_api"].async_playwright = PW  # type: ignore[attr-defined]


def mk(items: list[dict[str, Any]], mode: str = "once") -> int:
    con = db.connect()
    con.execute("UPDATE projects SET min_interval_min=15, state='active', paused=false WHERE id='test-streams'")
    return con.execute("INSERT INTO monitors (project, name, items, live_every_min, vod_every_min, mode, state, created_at, updated_at) "
                       "VALUES ('test-streams','m',%s,15,60,%s,'running','t','t') RETURNING id", (Jsonb(items), mode)).fetchone()["id"]


def run_once(mid: int) -> dict[str, Any]:
    rid = monitors.run_now(mid, "test")
    asyncio.run(runmonitor.run(rid))
    return monitors.run(rid)


def test_every_cycle_checks_every_title_again_even_after_a_sweep_passed_it(pg, monkeypatch) -> None:
    played: list[str] = []
    fake_player(monkeypatch, {}, played)
    (config.RUNS / "sweep").mkdir()
    (config.RUNS / "sweep" / "results.jsonl").write_text(json.dumps({"id": "2", "result": "PASS"}) + "\n")
    mid = mk([t(1), t(2)])
    first, second = run_once(mid), run_once(mid)
    assert played == ["1", "2", "1", "2"]  # never skipped as "already checked"
    assert first["state"] == second["state"] == "passed"
    assert [i["title"] for i in second["results"]["items"]] == ["Tv9 Telugu", "Some Film"]


def test_each_title_keeps_its_own_tests_evidence_and_history(pg, monkeypatch, client) -> None:
    played: list[str] = []
    fake_player(monkeypatch, {"2": Verdict(False, ["NO_START"], {})}, played)
    mid = mk([t(1, [LIVE_ONLY, VOD_ONLY]), t(2, [LIVE_ONLY, VOD_ONLY])])
    r = run_once(mid)
    live, movie = r["results"]["items"]
    assert live["state"] == "PASSED" and live["tests"] == {LIVE_ONLY: "CLEAR", VOD_ONLY: "NOT_APPLICABLE"}
    assert movie["state"] == "FAILED" and movie["tests"] == {LIVE_ONLY: "NOT_APPLICABLE", VOD_ONLY: "FAIL"}
    assert movie["run_id"].startswith("20261203-120000_title-2") and movie["note"] == "won't start"
    run_once(mid)
    h = {x["id"]: x["history"] for x in client.get(f"/api/monitors/{mid}/titles").json()}
    assert [x["state"] for x in h["2"]] == ["FAILED", "FAILED"] and [x["state"] for x in h["1"]] == ["PASSED", "PASSED"]


def test_an_expired_login_blocks_the_rest_of_the_titles(pg, monkeypatch) -> None:
    played: list[str] = []
    fake_player(monkeypatch, {"1": Verdict(False, ["SESSION_EXPIRED"], {})}, played)
    r = run_once(mk([t(1), t(2), t(12)]))
    assert played == ["1"] and [i["state"] for i in r["results"]["items"]] == ["FAILED", "BLOCKED", "BLOCKED"]
    assert "login expired" in r["results"]["items"][1]["note"]


def test_a_title_gone_from_the_catalogue_is_an_error_not_a_fault(pg, monkeypatch, cat: Path) -> None:
    played: list[str] = []
    fake_player(monkeypatch, {}, played)
    mid = mk([t(12), t(2)])
    cat.write_text(json.dumps(CAT[:2]))
    titles._cache.clear()
    r = run_once(mid)
    assert played == ["2"] and r["results"]["items"][0]["state"] == "ERROR" and "no longer in the catalogue" in r["results"]["items"][0]["note"]


def test_a_live_channel_title_follows_the_live_tv_interval(pg) -> None:
    from datetime import datetime, timezone
    mid = mk([t(1), t(2)], mode="scheduled")
    monitors.tick(datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc))
    groups = {r["definition"]["group"]: [i["id"] for i in r["definition"]["items"]] for r in monitors.runs(mid)}
    assert groups == {"live": ["1"], "vod": ["2"]}


def test_an_interrupted_title_run_keeps_finished_titles(pg) -> None:
    from monitor import jobqueue
    mid = mk([t(1), t(2), t(12)])
    rid = monitors.run_now(mid, "me")
    job = jobqueue.claim()
    monitors.update_run(rid, state="running", results={"items": [
        {"n": 1, "kind": "title", "item": t(1), "state": "PASSED", "run_id": "r1"},
        {"n": 2, "kind": "title", "item": t(2), "state": "RUNNING"}, {"n": 3, "kind": "title", "item": t(12), "state": "QUEUED"}]})
    assert jobqueue.lost() == 1  # the worker died mid-run
    monitors.settle()
    r = monitors.run(rid)
    assert r["state"] == "aborted" and [i["state"] for i in r["results"]["items"]] == ["PASSED", "ABORTED", "CANCELLED"]
    assert not jobqueue.claim()  # never re-run by itself (BR-001)
    assert job
