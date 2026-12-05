"""D-76: search monitors. The matching rules (never the first result just because it is first; hints narrow only where
the cards show them), the API (typed names saved with their hints, duplicates once, unknown language / non-platform
target / tests that do not apply refused), the runner (every cycle searches again from the home page, each failure
stage is its own result with tests NOT_RUN, an expired login blocks the rest) and the scheduler. Playback is faked:
nothing here opens a browser or calls a platform. The browser path itself is proven by scratch/fake-site runs."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from psycopg.types.json import Jsonb

from monitor import config, db, monitors, search
from monitor.cli import runmonitor
from monitor.detection.rules import Verdict
from monitor.playback import browser

APP = browser.APP["search"]
BASE = {"name": "plat", "project": "test-streams", "kind": "page", "live": True, "window_s": 60, "login_url": "https://x/",
        "url": "https://x/live/tv9-telugu", "state": "secrets/state-plat.json", "expect_audio": True}
LAB = {"name": "lab", "project": "test-streams", "kind": "hls", "url": "https://y/a.m3u8", "window_s": 25}
LIVE_ONLY, VOD_ONLY, BOTH = "stream-continuity", "vod-playback", "black-screen"


def card(title: str, extra: str = "", href: str = "") -> dict[str, Any]:
    return {"i": 0, "title": title, "text": f"{title} {extra}", "href": href or f"/x/{title} {extra}"}


def e(name: str, **k: Any) -> dict[str, Any]:
    return {"name": name, **k}


# --- matching ----------------------------------------------------------------------------------------------------

def test_an_unrelated_first_result_is_never_picked() -> None:
    r = search.pick(e("Kotha Lokah"), [card("Kotha Bangaru Lokam"), card("Lokah Chapter 1")], APP)
    assert r["status"] == "NOT_FOUND" and r["card"] is None and "2 results" in r["why"]
    r = search.pick(e("Lokah"), [card("Lokah Chapter 1")], APP)
    assert r["status"] == "NOT_FOUND" and "close: Lokah Chapter 1" in r["why"]  # named, never picked
    assert search.pick(e("Chef"), [card("Chef Mantra"), card("Chef")], APP)["card"]["title"] == "Chef"  # the exact one, not the first


def test_no_results_is_not_found() -> None:
    assert search.pick(e("zzqxw"), [], APP)["status"] == "NOT_FOUND"


def test_two_titles_with_the_same_name_are_ambiguous_until_a_hint_separates_them() -> None:
    cards = [card("News", "Telugu"), card("News", "Tamil")]
    r = search.pick(e("News"), cards, APP)
    assert r["status"] == "AMBIGUOUS" and "2 results" in r["why"]
    assert search.pick(e("News", language="ta"), cards, APP)["card"]["text"].endswith("Tamil")
    assert search.pick(e("News", language="Hindi"), cards, APP)["status"] == "NOT_FOUND"  # listed, never in Hindi


def test_a_hint_the_cards_do_not_show_cannot_split_them() -> None:
    r = search.pick(e("News", language="te"), [card("News", href="/a"), card("News", href="/b")], APP)
    assert r["status"] == "AMBIGUOUS" and "language not shown" in r["why"]


def test_the_same_card_twice_is_one_result() -> None:
    assert search.pick(e("Chef"), [card("Chef", href="/s/chef"), card("Chef", href="/s/chef")], APP)["status"] == "FOUND"


def test_an_episode_by_number_and_season() -> None:
    cards = [card("Chef Mantra Project K Episode 1", "Season 1"), card("Chef Mantra Project K Episode 2", "Season 1"),
             card("Chef Mantra Project K", "Season 2 Episode 1")]
    assert search.pick(e("Chef Mantra Project K", episode=2), cards, APP)["card"]["title"].endswith("Episode 2")
    r = search.pick(e("Chef Mantra Project K", episode=1), cards, APP)
    assert r["status"] == "AMBIGUOUS"  # episode 1 of two seasons
    assert search.pick(e("Chef Mantra Project K", episode=1, season=2), cards, APP)["card"]["title"] == "Chef Mantra Project K"
    assert search.pick(e("Chef Mantra Project K", episode=9), cards, APP)["status"] == "NOT_FOUND"


def test_type_hint_prefers_the_card_that_shows_it() -> None:
    cards = [card("Tv9 Telugu", "Live"), card("Tv9 Telugu", "Episode 3")]
    assert search.pick(e("Tv9 Telugu", type="live"), cards, APP)["card"]["text"].endswith("Live")
    assert search.pick(e("Tv9 Telugu", type="movie"), cards, APP)["status"] == "NOT_FOUND"


def test_language_and_live_words_in_a_title_still_match() -> None:
    assert search.pick(e("Tv9"), [card("Tv9 (Telugu) LIVE")], APP)["status"] == "FOUND"
    assert search.season_of("S02E05") == 2 and search.episode_of("S02E05") == 5 and search.episode_of("Ep. 7") == 7


def test_the_entry_key_is_stable_and_hints_make_it_different() -> None:
    assert search.key(e("Tv9  Telugu")) == search.key(e("tv9 telugu", type="any"))
    assert search.key(e("News", language="telugu")) != search.key(e("News", language="tamil"))


def test_the_check_opens_the_home_page_never_a_content_url() -> None:
    t = search.target_for(BASE, e("Some Film"), False, 20)
    assert t["url"] == "https://x/home" and t["search"]["name"] == "Some Film" and t["name"].startswith("search-some-film-")
    assert t["expected"] == {} and not t["live"]


# --- API ---------------------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "runs").mkdir()
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "state-plat.json").write_text("{}")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "runs" / "PAUSE")
    monkeypatch.setattr(config, "LOCK_FILE", tmp_path / "runs" / "lock")
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "runs" / "state.json")
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(BASE), dict(LAB)])


@pytest.fixture()
def client(pg: None, monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from monitor import worker
    from monitor.dashboard.app import app

    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "import time; time.sleep(60)"])
    db.connect().execute("UPDATE projects SET min_interval_min=15, state='active', paused=false WHERE id='test-streams'")
    return TestClient(app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)


def s(name: str, tests: list[str] | None = None, **k: Any) -> dict[str, Any]:
    return {"kind": "search", "target": "plat", "name": name, "tests": [BOTH] if tests is None else tests, "on_fail": "continue", **k}


def test_typed_names_are_saved_with_their_hints_and_duplicates_once(client) -> None:
    m = client.post("/api/projects/test-streams/monitors", json={"name": "w", "items": [
        s("Tv9 Telugu", type="live"), s(" News ", language="TE"), s("news", language="telugu"), s("Chef", type="episode", season=1, episode=2)]}).json()
    assert [i["name"] for i in m["items"]] == ["Tv9 Telugu", "News", "Chef"]
    assert m["items"][1]["language"] == "telugu" and m["items"][2]["episode"] == 2 and m["items"][0]["type"] == "live"
    o = client.get("/api/projects/test-streams/monitor-options").json()["search"]
    assert [t["id"] for t in o["targets"]] == ["plat"] and "telugu" in o["languages"] and o["stages"]["AMBIGUOUS"]


@pytest.mark.parametrize("item,why", [(s(""), "name is empty"), (s("X", target="lab"), "not a platform target"),
                                      (s("X", language="klingon"), "unknown language"), (s("X", []), "at least one test"),
                                      (s("X", [VOD_ONLY], type="live"), "none of the chosen tests apply")])
def test_bad_entries_are_refused_in_plain_words(client, item, why) -> None:
    r = client.post("/api/projects/test-streams/monitors", json={"name": "w", "items": [item]})
    assert r.status_code == 422 and why in r.json()["detail"]


# --- runner ------------------------------------------------------------------------------------------------------

def fake_browser(monkeypatch, verdicts: dict[str, Verdict], seen: list[dict[str, Any]]) -> None:
    async def check_once(pw, target, fault=None, flow=None, lines=None, want=None):
        seen.append(target)
        out = config.RUNS / f"20261203-120000_{target['name']}-{len(seen)}"
        out.mkdir()
        v = verdicts.get(target["search"]["name"], Verdict(True, [], {"start_s": 2.0}))
        v = Verdict(v.ok, list(v.reasons), {**v.stats, "search": {"picked": target["search"]["name"], "method": "search"}})
        (out / "result.json").write_text(json.dumps({"reasons": v.reasons, "stats": v.stats}))
        return v, out

    class PW:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
    monkeypatch.setattr(browser, "check_once", check_once)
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


def test_every_cycle_searches_for_the_same_names_again(pg, monkeypatch) -> None:
    seen: list[dict[str, Any]] = []
    fake_browser(monkeypatch, {}, seen)
    mid = mk([s("Tv9 Telugu", type="live"), s("Some Film")])
    first, second = run_once(mid), run_once(mid)
    assert [t["search"]["name"] for t in seen] == ["Tv9 Telugu", "Some Film"] * 2
    assert all(t["url"] == "https://x/home" for t in seen)  # always the viewer's journey, never a content URL
    assert seen[0]["live"] and seen[0]["window_s"] == 60 and not seen[1]["live"]
    assert first["state"] == second["state"] == "passed"
    assert second["results"]["items"][1]["found"] == "Some Film" and second["results"]["items"][1]["method"] == "search"


@pytest.mark.parametrize("code", ["SEARCH_FAILED", "NOT_FOUND", "AMBIGUOUS", "CONTENT_UNAVAILABLE", "NOT_ENTITLED", "NAVIGATION_FAILED"])
def test_each_stage_before_playback_is_its_own_failure_and_tests_are_not_run(pg, monkeypatch, code) -> None:
    seen: list[dict[str, Any]] = []
    fake_browser(monkeypatch, {"Gone": Verdict(False, [code], {"journey": "why it stopped"})}, seen)
    a, b = run_once(mk([s("Gone", [VOD_ONLY, BOTH]), s("Some Film")]))["results"]["items"]
    assert a["state"] == "FAILED" and a["stage"] == code and a["note"] == f"{search.STAGES[code]}: why it stopped"
    assert a["tests"] == {VOD_ONLY: "NOT_RUN", BOTH: "NOT_RUN"}
    assert b["state"] == "PASSED"  # carries on with the next entry


def test_a_playback_failure_is_told_apart_from_a_search_failure(pg, monkeypatch, client) -> None:
    seen: list[dict[str, Any]] = []
    fake_browser(monkeypatch, {"Some Film": Verdict(False, ["NO_START"], {})}, seen)
    mid = mk([s("Some Film", [VOD_ONLY, LIVE_ONLY], type="movie")])
    item = run_once(mid)["results"]["items"][0]
    assert item["state"] == "FAILED" and item["stage"] == "PLAYBACK" and "won't start" in item["note"]
    assert item["tests"] == {VOD_ONLY: "FAIL", LIVE_ONLY: "NOT_APPLICABLE"}
    run_once(mid)
    h = client.get(f"/api/monitors/{mid}/titles").json()
    assert h[0]["title"] == "Some Film" and [x["stage"] for x in h[0]["history"]] == ["PLAYBACK", "PLAYBACK"]


def test_an_expired_login_blocks_the_rest(pg, monkeypatch) -> None:
    seen: list[dict[str, Any]] = []
    fake_browser(monkeypatch, {"A": Verdict(False, ["SESSION_EXPIRED"], {"journey": "logged out"})}, seen)
    r = run_once(mk([s("A"), s("B")]))
    assert len(seen) == 1 and [i["state"] for i in r["results"]["items"]] == ["FAILED", "BLOCKED"]
    assert r["results"]["items"][0]["stage"] == "SESSION_EXPIRED"


def test_a_monitor_crash_is_an_error_not_a_content_failure(pg, monkeypatch) -> None:
    seen: list[dict[str, Any]] = []
    fake_browser(monkeypatch, {"A": Verdict(False, ["MONITOR_ERROR:TimeoutError"], {})}, seen)
    assert run_once(mk([s("A")]))["results"]["items"][0]["state"] == "ERROR"


def test_a_live_entry_follows_the_live_tv_interval(pg) -> None:
    from datetime import datetime, timezone

    mid = mk([s("Tv9 Telugu", type="live"), s("Some Film")], mode="scheduled")
    monitors.tick(datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc))
    groups = {r["definition"]["group"]: [i["name"] for i in r["definition"]["items"]] for r in monitors.runs(mid)}
    assert groups == {"live": ["Tv9 Telugu"], "vod": ["Some Film"]}
