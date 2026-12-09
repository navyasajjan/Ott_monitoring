"""Plan v2 M2 (D-62): the scheduler (Live TV and VOD intervals, minimum gap, no catch-up, pause / stop, sweep by
hand only), the monitor runner (items in order, stop / carry on, kill switch) and test selection controlling what
the check engine runs."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from psycopg.types.json import Jsonb

from monitor import config, db, jobqueue, monitors, registry, worker
from monitor.cli import runmonitor
from monitor.playback import browser

TARGETS = [{"name": "live1", "live": True, "kind": "hls"}, {"name": "vod1", "live": False, "kind": "hls"}]
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _targets(monkeypatch) -> None:
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])


def mk(pg_items: list[dict[str, Any]] | None = None, project: str = "test-streams", mode: str = "scheduled",
       state: str = "running", live: int | None = 15, vod: int | None = 60, floor: int = 15) -> int:
    con = db.connect()
    con.execute("UPDATE projects SET min_interval_min=15")
    con.execute("UPDATE projects SET min_interval_min=%s WHERE id=%s", (floor, project))
    items = pg_items or [{"kind": "check", "target": "live1", "tests": ["freeze-detection"], "on_fail": "continue"},
                         {"kind": "check", "target": "vod1", "tests": ["black-screen"], "on_fail": "continue"}]
    return con.execute("INSERT INTO monitors (project, name, items, live_every_min, vod_every_min, mode, state, created_at, updated_at) "
                       "VALUES (%s,'m',%s,%s,%s,%s,%s,'t','t') RETURNING id", (project, Jsonb(items), live, vod, mode, state)).fetchone()["id"]


def runs_of(mid: int) -> list[dict[str, Any]]:
    return db.connect().execute("SELECT r.*, j.kind FROM monitor_runs r JOIN jobs j ON j.id = r.job_id WHERE monitor_id=%s ORDER BY r.id", (mid,)).fetchall()


def test_live_and_vod_are_queued_separately_with_their_own_interval(pg) -> None:
    mid = mk()
    made = monitors.tick(NOW)
    rs = runs_of(mid)
    assert len(made) == 2 and [r["definition"]["group"] for r in rs] == ["live", "vod"] and {r["kind"] for r in rs} == {"monitor"}
    assert [i["target"] for i in rs[0]["definition"]["items"]] == ["live1"]
    m = monitors.get(mid)
    assert m["next_live_at"] == NOW + timedelta(minutes=15) and m["next_vod_at"] == NOW + timedelta(minutes=60)
    assert monitors.tick(NOW + timedelta(minutes=20)) == []  # live is due, but its run is still waiting: never two


def test_interval_never_under_the_project_minimum_and_continuous_uses_it(pg) -> None:
    mid = mk(live=5, floor=15)
    monitors.tick(NOW)
    assert monitors.get(mid)["next_live_at"] == NOW + timedelta(minutes=15)
    cid = mk(mode="continuous", live=None, vod=None, floor=20)
    monitors.tick(NOW)
    assert monitors.get(cid)["next_vod_at"] == NOW + timedelta(minutes=20)


def test_a_missed_slot_runs_once_and_is_not_caught_up(pg) -> None:
    mid = mk(vod=None)
    db.connect().execute("UPDATE monitors SET next_live_at=%s WHERE id=%s", (NOW - timedelta(hours=3), mid))
    assert len(monitors.tick(NOW)) == 1
    assert monitors.get(mid)["next_live_at"] == NOW + timedelta(minutes=15)


@pytest.mark.parametrize("state,project,mode", [("paused", "test-streams", "scheduled"), ("stopped", "test-streams", "scheduled"),
                                                ("running", "manorama", "scheduled"), ("running", "test-streams", "once")])
def test_nothing_is_scheduled_when_paused_stopped_blocked_or_run_once(pg, state, project, mode) -> None:
    mk(state=state, project=project, mode=mode)
    assert monitors.tick(NOW) == []


def test_sweep_runs_only_by_hand(pg) -> None:
    mid = mk([{"kind": "sweep", "limit": 20, "on_fail": "stop"}])
    assert monitors.tick(NOW) == []
    rid = monitors.run_now(mid, "test")
    assert monitors.run(rid)["definition"]["items"][0]["kind"] == "sweep"
    with pytest.raises(jobqueue.Refused):
        monitors.run_now(mid, "test")  # one waiting run per monitor


def test_run_now_refused_on_a_blocked_project(pg) -> None:
    with pytest.raises(jobqueue.Refused, match="not active"):
        monitors.run_now(mk(project="manorama"), "test")


def test_pause_cancels_waiting_runs_and_resume_restarts(pg) -> None:
    mid = mk()
    monitors.tick(NOW)
    monitors.set_state(mid, "paused")
    assert {r["state"] for r in runs_of(mid)} == {"cancelled"}
    assert {jobqueue.get(r["job_id"])["state"] for r in runs_of(mid)} == {"cancelled"}
    monitors.set_state(mid, "stopped")
    assert monitors.get(mid)["next_live_at"] is None
    monitors.set_state(mid, "running")
    assert monitors.get(mid)["state"] == "running" and monitors.get(mid)["next_live_at"] is not None


def _run(monkeypatch, items: list[dict[str, Any]], outcome: dict[str, str]) -> dict[str, Any]:
    mid = mk(items, mode="once")
    rid = monitors.run_now(mid, "test")

    async def fake(it: dict[str, Any], d: dict[str, Any], job_id: int | None) -> dict[str, Any]:
        return {"state": outcome[it["target"]]}
    monkeypatch.setattr(runmonitor, "run_item", fake)
    asyncio.run(runmonitor.run(rid))
    return monitors.run(rid)


def test_a_failed_stop_item_blocks_the_rest_and_continue_carries_on(pg, monkeypatch) -> None:
    items = [{"kind": "check", "target": "a", "tests": [], "on_fail": "continue"},
             {"kind": "check", "target": "b", "tests": [], "on_fail": "stop"},
             {"kind": "check", "target": "c", "tests": [], "on_fail": "stop"}]
    r = _run(monkeypatch, items, {"a": "FAILED", "b": "FAILED", "c": "PASSED"})
    assert [i["state"] for i in r["results"]["items"]] == ["FAILED", "FAILED", "BLOCKED"] and r["state"] == "failed"
    assert "item 2 failed" in r["results"]["items"][2]["note"]


def test_failed_channels_do_not_stop_the_run_and_each_keeps_its_time(pg, monkeypatch, capsys) -> None:
    items = [{"kind": "check", "target": t, "tests": [], "on_fail": "continue"} for t in ("a", "b", "c")]
    r = _run(monkeypatch, items, {"a": "FAILED", "b": "ERROR", "c": "PASSED"})
    rows = r["results"]["items"]
    assert [i["state"] for i in rows] == ["FAILED", "ERROR", "PASSED"] and r["state"] == "failed"
    assert all(isinstance(i["took_s"], float) and i["took_s"] >= 0 for i in rows)
    assert "FAILED · took" in capsys.readouterr().out


def test_a_check_item_keeps_the_time_to_first_frame(tmp_path) -> None:
    (tmp_path / "result.json").write_text(json.dumps({"ok": False, "reasons": ["NO_START"], "stats": {"start_s": 17.4}}),
                                          encoding="utf-8")
    r = runmonitor.check_result([], {"ok": False, "reasons": ["NO_START"], "out": str(tmp_path)})
    assert r["start_s"] == 17.4


def test_kill_switch_cancels_the_rest(pg, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "PAUSE")
    (tmp_path / "PAUSE").touch()
    r = _run(monkeypatch, [{"kind": "check", "target": "a", "tests": [], "on_fail": "stop"}], {"a": "PASSED"})
    assert r["results"]["items"][0]["state"] == "CANCELLED" and r["state"] == "cancelled"


def test_each_selected_test_gets_its_own_result_from_the_run_folder(tmp_path) -> None:
    (tmp_path / "result.json").write_text(json.dumps({"ok": False, "reasons": ["FROZEN:9"], "stats": {
        "checks": [{"code": "WRONG_CONTENT"}], "not_selected": ["BUFFERING:4"]}}), encoding="utf-8")
    r = runmonitor.check_result(["freeze-detection", "black-screen", "incorrect-content-playback", "channel-switching"],
                                {"ok": False, "reasons": ["FROZEN:9"], "out": str(tmp_path)})
    assert r["state"] == "FAILED" and r["run_id"] == tmp_path.name and r["not_selected"] == ["BUFFERING:4"]
    assert r["tests"] == {"freeze-detection": "FAIL", "black-screen": "CLEAR", "incorrect-content-playback": "FAIL",
                          "channel-switching": "NOT_RUN"}
    assert runmonitor.check_result(["black-screen"], None)["state"] == "ERROR"


def test_selection_keeps_only_selected_problems_but_never_hides_an_expired_login() -> None:
    assert browser.split_reasons(["FROZEN:9", "BUFFERING:3"], {"FROZEN"}) == (["FROZEN:9"], ["BUFFERING:3"])
    assert browser.split_reasons(["SESSION_EXPIRED"], {"BLACK"}) == (["SESSION_EXPIRED"], [])
    assert registry.codes_for(["freeze-detection", "channel-switching"]) == {"FROZEN"}  # a not-built test adds nothing


def test_selection_decides_which_optional_checks_run(monkeypatch) -> None:
    ran: list[str] = []

    async def read_content(page, app):
        ran.append("read")
        return {"title": "x", "meta": "", "duration": 100}

    async def read_page(page, app):
        ran.append("app_error")
        return {"dialog": None}

    async def run_subtitles(page, app, langs):
        ran.append("subtitles")
        return []

    async def run_controls(page, live, container):
        ran.append("controls")
        return {}

    monkeypatch.setattr(browser.content, "read_content", read_content)
    monkeypatch.setattr(browser.content, "title_result", lambda *a: ran.append("title") or {"code": None})
    monkeypatch.setattr(browser.content, "duration_result", lambda *a, **k: ran.append("duration") or {"code": None})
    monkeypatch.setattr(browser.availability, "read_page", read_page)
    monkeypatch.setattr(browser.availability, "app_error_result", lambda *a: {"code": None})
    monkeypatch.setattr(browser.subtitles, "run_subtitles", run_subtitles)
    monkeypatch.setattr(browser.controls, "run_controls", run_controls)
    monkeypatch.setattr(browser.controls, "controls_result", lambda *a: {"code": None})
    target = {"live": False, "subtitles": ["en"], "controls": True}

    asyncio.run(browser.extra_checks(None, target, [], [], registry.codes_for(["subtitle-availability"])))
    assert ran == ["read", "subtitles"]
    ran.clear()
    asyncio.run(browser.extra_checks(None, target, [], [], None))  # no selection: every check, as before
    assert ran == ["read", "title", "duration", "app_error", "subtitles", "controls"]


def test_worker_runs_a_monitor_job_with_runmonitor() -> None:
    assert worker.command("monitor", {"monitor_run": 7})[0][-3:] == ["monitor.cli.runmonitor", "--run", "7"]


def test_a_sweep_item_plays_only_its_chosen_types(monkeypatch) -> None:
    from monitor import sweep
    seen: list[tuple[str, ...]] = []

    async def fake(limit: int, types: tuple[str, ...], again: bool = False) -> int:
        seen.append(types)
        return 0
    monkeypatch.setattr(sweep, "main", fake)
    monkeypatch.setattr(runmonitor, "where", lambda *a: None)
    for it, want in (({"kind": "sweep", "limit": 5, "types": ["movie", "microDrama"]}, ("movie", "microDrama")),
                     ({"kind": "sweep", "limit": 5}, sweep.TYPES)):  # saved before types existed: the four types
        assert asyncio.run(runmonitor.run_item(it, {}, None))["state"] == "PASSED"
        assert seen.pop() == want


def test_sweep_types_are_kept_and_only_known_ones_pass() -> None:
    import pydantic
    from api.routes.monitors import Item
    assert Item(kind="sweep", limit=5, types=["story", "trailer"]).clean()["types"] == ["story", "trailer"]
    with pytest.raises(pydantic.ValidationError):
        Item(kind="sweep", limit=5, types=["promotion"])  # collection pages, not videos (D-102)


def test_a_sweep_item_can_check_titles_again(monkeypatch) -> None:
    from monitor import sweep
    seen: list[bool] = []

    async def fake(limit: int, types: tuple[str, ...], again: bool = False) -> int:
        seen.append(again)
        return 0
    monkeypatch.setattr(sweep, "main", fake)
    monkeypatch.setattr(runmonitor, "where", lambda *a: None)
    asyncio.run(runmonitor.run_item({"kind": "sweep", "limit": 5, "types": ["movie"], "again": True}, {}, None))
    asyncio.run(runmonitor.run_item({"kind": "sweep", "limit": 5}, {}, None))
    assert seen == [True, False]
    from api.routes.monitors import Item
    assert Item(kind="sweep", limit=5, again=True).clean()["again"] is True


def test_a_schedule_runs_only_inside_its_from_until_window(pg) -> None:
    """D-122: nothing is queued before From; at Until the schedule stops itself; the preview shows only window slots."""
    mid = mk(vod=None)
    db.connect().execute("UPDATE monitors SET active_from=%s, active_until=%s WHERE id=%s",
                         (NOW + timedelta(hours=1), NOW + timedelta(hours=3), mid))
    assert monitors.tick(NOW) == []  # before From
    assert len(monitors.tick(NOW + timedelta(hours=1))) == 1  # From reached: the first run
    ups = monitors.upcoming(monitors.get(mid), 20, NOW + timedelta(hours=1, minutes=1))
    assert ups and all(u < NOW + timedelta(hours=3) for u in ups)
    assert monitors.tick(NOW + timedelta(hours=3)) == [] and monitors.get(mid)["state"] == "stopped"  # Until: stops itself


def test_until_must_be_after_from() -> None:
    import pydantic
    from api.routes.monitors import Monitor
    with pytest.raises(pydantic.ValidationError, match="Until must be after From"):
        Monitor(name="x", items=[{"kind": "check", "target": "live1", "tests": []}], mode="scheduled",
                active_from=NOW, active_until=NOW - timedelta(minutes=1))
