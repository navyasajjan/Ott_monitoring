"""D-119 Live Watcher: 1 s readings -> states -> events with start, end and length, per-minute numbers, alerts after
LIVE_ALERT_S, platform guard (written OK + a free stream), reconnect only where allowed; D-120 auto-clean and daily logs."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from monitor import cleanup, config, db, livewatch, logfile
from monitor.detection import rules
from monitor.livewatch import Tracker, state_of


def s(t: float, pf: int, ab: int = 100, **k) -> dict:
    return {"t": t, "pf": pf, "ab": ab, "h": 720, "seek_end": t + 8, **k}


def test_one_second_in_one_word() -> None:
    assert state_of(None, None) == "stopped" and state_of(s(1, 1), None) == "stopped"
    assert state_of(s(1, 1), s(2, 2, err="MEDIA_ERR_3")) == "error"
    assert state_of(s(1, 1), s(1, 1, paused=True)) == "paused"
    assert state_of(s(1, 10), s(1.0, 10)) == "buffering"  # clock still: waiting for data
    assert state_of(s(1, 10), s(2, 10)) == "frozen"  # clock moves, no new picture
    assert state_of(s(1, 10, 100), s(2, 30, 100)) == "no_audio"
    assert state_of(s(1, 10), s(2, 35, 200)) == "playing"


def feed(tr: Tracker, start: float, samples: list[dict | None]) -> list[dict]:
    out = []
    for k, x in enumerate(samples):
        out += tr.feed(start + k, x)
    return out


def test_buffering_is_an_event_with_start_end_and_length() -> None:
    tr = Tracker()
    play = [s(i, i * 25, i * 100) for i in range(5)]
    stuck = [s(4, 100, 400)] * 3  # 3 s with the clock still
    recs = feed(tr, 600, play + stuck + [s(5, 150, 600)])
    opened = [r for r in recs if r["type"] == "open"]
    closed = [r for r in recs if r["type"] == "close"]
    assert [r["kind"] for r in opened] == ["buffering"] and closed[0]["kind"] == "buffering"
    assert closed[0]["seconds"] == 3.0 and closed[0]["at"] == 605


def test_a_short_freeze_is_not_an_event_and_a_long_stop_alerts_once() -> None:
    tr = Tracker()
    recs = feed(tr, 0, [s(0, 0)] + [s(i, 0) for i in range(1, 3)] + [s(3, 75, 300)])  # 2 s frozen < FROZEN_S
    assert not [r for r in recs if r["type"] == "close"]
    tr = Tracker()
    recs = feed(tr, 0, [s(0, 0)] + [None] * (rules.LIVE_ALERT_S + 5))
    alerts = [r for r in recs if r["type"] == "alert"]
    assert len(alerts) == 1 and alerts[0]["kind"] == "stopped" and alerts[0]["seconds"] >= rules.LIVE_ALERT_S
    end = tr.finish(rules.LIVE_ALERT_S + 10)
    assert end[0]["type"] == "close" and end[0]["kind"] == "stopped" and end[0]["alerted"] is True


def test_quality_changes_and_minutes() -> None:
    tr = Tracker()
    blip = [{**s(50, 1250, 5000), "h": 1080}]  # 1 s of another quality: start-up ramp, not counted
    held = [{**s(i, i * 25, i * 100), "h": 480} for i in range(51, 65)]  # 480p for 14 s: counted
    recs = feed(tr, 0, [s(i, i * 25, i * 100) for i in range(50)] + blip + held)
    q = [r for r in recs if r["type"] == "event"]
    assert len(q) == 1 and q[0]["detail"] == {"from": 720, "to": 480}
    m = [r for r in recs if r["type"] == "minute"]
    assert m[0]["seconds"]["playing"] == 60 and m[0]["latency_avg"] == 8.0


def test_a_too_short_problem_is_dropped_not_left_open() -> None:
    """Tv9 2026-12-09: a 1 s "frozen" stayed open and the page said "Frozen picture since 13 min"."""
    tr = Tracker()
    recs = feed(tr, 0, [s(0, 0, 0), s(1, 25, 100), s(2, 25, 200), s(3, 75, 300)])  # frozen for 1 s
    assert [(r["type"], r["kind"]) for r in recs if r["type"] in ("open", "close", "drop")] == [("open", "frozen"), ("drop", "frozen")]


def test_the_log_says_what_is_checked() -> None:
    assert livewatch.status_line("playing", {"t": 100, "seek_end": 127, "be": 112, "h": 720}) ==         "checking: playing fine · 720p · 27 s behind live · 12 s buffered"
    assert livewatch.status_line("stopped", None) == "checking: no video"


def test_day_numbers() -> None:
    mins = [{"seconds": {"playing": 57, "buffering": 3}, "latency_avg": 8.0}, {"seconds": {"playing": 60}, "latency_avg": 10.0}]
    evs = [{"kind": "buffering", "seconds": 3.0}, {"kind": "quality", "seconds": None}]
    d = livewatch.summary(mins, evs)
    assert d["fine_pct"] == 97.5 and d["buffering_events"] == 1 and d["buffering_s"] == 3.0 and d["delay_avg_s"] == 9.0


def test_who_may_be_watched_and_reconnected() -> None:
    aha = {"name": "myplex-stag", "live": True, "kind": "page"}
    two = {"streams_at_once": 2}
    assert "written OK" in livewatch.why_not(aha, two)
    assert "1 stream at a time" in livewatch.why_not({**aha, "live_watch_ok": True}, {"streams_at_once": 1})
    assert livewatch.why_not({**aha, "live_watch_ok": True}, two) is None
    assert livewatch.why_not({"name": "lab", "live": True, "source": "lab"}, None) is None
    assert "not a live channel" in livewatch.why_not({"name": "vod", "source": "test"}, None)
    assert livewatch.may_reconnect({"source": "test"}) and not livewatch.may_reconnect(aha)
    assert livewatch.may_reconnect({**aha, "live_watch_reconnect_ok": True})


def test_events_and_minutes_are_saved(pg) -> None:
    wid = livewatch.start("test-streams", "lab")
    livewatch.save(wid, "lab", {"type": "open", "kind": "buffering", "at": 1796000000.0}, "x.png")
    livewatch.save(wid, "lab", {"type": "close", "kind": "buffering", "at": 1796000000.0, "end": 1796000004.0, "seconds": 4.0})
    livewatch.save(wid, "lab", {"type": "open", "kind": "frozen", "at": 1796000010.0})  # never closed: too short
    livewatch.save(wid, "lab", {"type": "minute", "minute": 29933333, "seconds": {"playing": 60}, "height": 720, "latency_avg": 8.0, "latency_max": 9.0})
    livewatch.drop_short(wid)
    ev = db.connect().execute("SELECT kind, seconds FROM live_watch_events WHERE watch_id=%s", (wid,)).fetchall()
    assert [(e["kind"], e["seconds"]) for e in ev] == [("buffering", 4.0)]
    livewatch.beat(wid, "playing")
    assert livewatch.active("test-streams") == 1
    livewatch.end(wid, "done")
    assert livewatch.active("test-streams") == 0


def test_a_running_watcher_takes_one_of_the_projects_streams(pg, monkeypatch) -> None:
    from psycopg.types.json import Jsonb

    from monitor import monitors
    from monitor.cli import runmonitor
    db.connect().execute("UPDATE projects SET streams_at_once=3 WHERE id='test-streams'")
    livewatch.beat(livewatch.start("test-streams", "x"), "playing")
    seen = {}
    monkeypatch.setattr(runmonitor, "lanes", lambda items, targets, allowed=1: seen.setdefault("allowed", allowed) and 1)
    async def fake(it, d, job_id, **k):
        return {"state": "PASSED"}
    monkeypatch.setattr(runmonitor, "run_item", fake)
    mid = db.connect().execute("INSERT INTO monitors (project, name, items, mode, state, created_at, updated_at) VALUES "
                               "('test-streams','m',%s,'once','running','t','t') RETURNING id",
                               (Jsonb([{"kind": "check", "target": "a", "tests": [], "on_fail": "continue"}]),)).fetchone()["id"]
    import asyncio
    asyncio.run(runmonitor.run(monitors.run_now(mid, "test")))
    assert seen["allowed"] == 2


def test_cleanup_keeps_the_small_files_and_only_run_folders(tmp_path: Path) -> None:
    old, new = time.time() - 40 * 86400, time.time()
    def run(name: str, ok: bool, when: float) -> Path:
        d = tmp_path / name
        (d / "pwvideo").mkdir(parents=True)
        (d / "pwvideo" / "v.webm").write_bytes(b"x" * 1000)
        for f in ("log.txt", "shot.png", "samples.json", "clip.webm"):
            (d / f).write_text("x")
        (d / "result.json").write_text(json.dumps({"ok": ok}))
        for f in d.rglob("*"):
            os.utime(f, (when, when))
        return d
    passed, failed, fresh = run("20261101-100000_a", True, old), run("20261101-110000_b", False, old), run("20261208-100000_c", True, new)
    other = tmp_path / "sweep"
    other.mkdir()
    (other / "results.jsonl").write_text("keep")
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "1.log").write_text("x")
    os.utime(tmp_path / "jobs" / "1.log", (old, old))
    dry = cleanup.run(dry=True, runs=tmp_path)
    assert dry["passed"] == 1 and (passed / "pwvideo").exists()  # dry run: nothing removed
    r = cleanup.run(runs=tmp_path)
    assert sorted(p.name for p in passed.iterdir()) == ["log.txt", "result.json", "shot.png"]
    assert sorted(p.name for p in failed.iterdir()) == ["log.txt", "result.json", "shot.png"]  # videos and samples gone
    assert (fresh / "pwvideo").exists() and (other / "results.jsonl").exists() and not (tmp_path / "jobs" / "1.log").exists()
    assert r["passed"] == 1 and r["failed"] == 1 and r["job_logs"] == 1


def test_daily_log_file(tmp_path: Path, monkeypatch) -> None:
    import io
    monkeypatch.setattr(config, "RUNS", tmp_path)
    screen = io.StringIO()
    d = logfile.Daily("worker", screen)
    d.write("worker ready\n")
    assert screen.getvalue() == "worker ready\n" and d.path().read_text(encoding="utf-8") == "worker ready\n"
    assert d.path().name == f"worker-{time.strftime('%Y-%m-%d')}.log"


# ---------------------------------------------------------------- D-121: the watch list

AHA = {"name": "myplex-stag", "project": "aha", "kind": "page", "live": True, "url": "https://x/live/tv9", "login_url": "https://x/",
       "live_watch_ok": True, "live_watch_reconnect_ok": True, "expected": {"title": "Tv9 Telugu"}, "title": "aha (staging)"}


def test_one_screen_always_stays_free() -> None:
    four = {"streams_at_once": 4}
    assert livewatch.why_not(AHA, four, 2) is None
    assert "all 3 watch screens are in use" in livewatch.why_not(AHA, four, 3)


def test_a_movie_can_be_watched_on_its_own_page(monkeypatch) -> None:
    from monitor import titles
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(AHA)])
    monkeypatch.setattr(titles, "find", lambda i: ({"id": i, "title": "100 Crores", "type": "movie", "path": "/movie/100-crores", "playable": True}, dict(AHA)) if i == "170493" else None)
    t = livewatch.target_for("aha", "title", "170493")
    assert t["url"] == "https://x/movie/100-crores" and t["key"] == "title-170493" and t["live"] is False and t["live_watch_ok"]
    assert livewatch.why_not(t, {"streams_at_once": 4}) is None and livewatch.shown(t) == "100 Crores"
    assert livewatch.target_for("aha", "title", "nope") is None and livewatch.target_for("other", "title", "170493") is None
    assert livewatch.shown(livewatch.target_for("aha", "target", "myplex-stag")) == "Tv9 Telugu"


def test_the_watch_list_refuses_doubles_and_a_fourth_screen(pg, monkeypatch) -> None:
    from monitor import titles
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(AHA)])
    monkeypatch.setattr(titles, "find", lambda i: ({"id": i, "title": f"M{i}", "type": "movie", "path": f"/movie/m{i}", "playable": True}, dict(AHA)))
    db.connect().execute("UPDATE projects SET streams_at_once=4 WHERE id='aha'")
    livewatch.add("aha", "target", "myplex-stag", "t")
    with pytest.raises(ValueError, match="already being watched"):
        livewatch.add("aha", "target", "myplex-stag", "t")
    livewatch.add("aha", "title", "1", "t")
    livewatch.add("aha", "title", "2", "t")
    with pytest.raises(ValueError, match="watch screens are in use"):
        livewatch.add("aha", "title", "3", "t")
    livewatch.remove(livewatch.plan("aha")[0]["id"])
    assert [r["title"] for r in livewatch.plan("aha")] == ["M1", "M2"] and livewatch.plan("aha", active=False)[0]["note"]


def test_the_manager_plays_each_listed_item_once_and_only_one_manager_runs(pg, monkeypatch) -> None:
    import asyncio

    import psycopg
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(AHA)])
    db.connect().execute("UPDATE projects SET streams_at_once=4 WHERE id='aha'")
    livewatch.add("aha", "target", "myplex-stag", "t")
    started: list[str] = []

    async def fake_run(t, p, hours=None):
        started.append(t["key"])
        await asyncio.sleep(3600)
    monkeypatch.setattr(livewatch, "run", fake_run)
    from monitor import pause
    monkeypatch.setattr(pause, "is_paused", lambda p: False)  # aha starts paused in tests (D-68); pausing: below
    monkeypatch.setattr(config, "PAUSE_FILE", config.RUNS / "no-such-PAUSE")

    async def go() -> None:
        try:
            await asyncio.wait_for(livewatch.manage(0.02), 0.3)
        except TimeoutError:
            pass
    asyncio.run(go())
    assert started == ["myplex-stag"]  # once, though the manager looked about 15 times
    hold = psycopg.connect(db.url(), autocommit=True)
    hold.execute("SELECT pg_advisory_lock(%s)", (livewatch.MANAGER_LOCK,))
    try:
        started.clear()
        asyncio.run(go())  # a second manager stops at once: nothing plays twice
        assert started == []
    finally:
        hold.close()


def test_the_dashboard_adds_and_stops(pg, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from api.app import app
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(AHA)])
    db.connect().execute("UPDATE projects SET streams_at_once=4, state='active' WHERE id='aha'")
    c = TestClient(app, headers={"X-Monitor-Request": "1"})
    r = c.post("/api/projects/aha/live-watch/list", json={"kind": "target", "ref": "myplex-stag"})
    assert r.status_code == 200 and r.json()["title"] == "Tv9 Telugu"
    assert c.post("/api/projects/aha/live-watch/list", json={"kind": "target", "ref": "myplex-stag"}).status_code == 409
    w = c.get("/api/projects/aha/live-watch").json()
    assert w["watch_screens"] == 3 and [x["title"] for x in w["list"]] == ["Tv9 Telugu"] and w["key"] == "myplex-stag"
    assert c.delete(f"/api/projects/aha/live-watch/list/{w['list'][0]['id']}").status_code == 200
    assert c.get("/api/projects/aha/live-watch").json()["list"] == []


def test_start_up_is_not_a_problem() -> None:
    """Tv9 2026-12-09: no <video> for 2 s after Play was a false "Stream stopped". Start-up counts as starting."""
    tr = Tracker()
    recs = feed(tr, 0, [None, None, s(0, 0, 0), s(1, 25, 100), s(2, 50, 200)])
    assert not [r for r in recs if r["type"] in ("open", "close")] and tr.state == "playing"
    tr = Tracker()
    recs = feed(tr, 0, [None] * (rules.LIVE_START_TIMEOUT_S + 2))  # never starts: a stop after the start-up time
    assert [r["kind"] for r in recs if r["type"] == "open"] == ["no_start"]  # never played: "didn't start", not "stopped"


def test_the_log_shows_only_this_items_lines(pg) -> None:
    """D-123: the log lines are in the database, per watched item, newest last."""
    from fastapi.testclient import TestClient

    from api.app import app
    livewatch.log_line(None, "myplex-stag", "open the page")
    livewatch.log_line(None, "title-1", "open the page")
    livewatch.log_line(None, "myplex-stag", "play button clicked")
    r = TestClient(app).get("/api/projects/aha/live-watch/log", params={"key": "myplex-stag"}).json()
    assert [ln[10:] for ln in r["lines"]] == ["open the page", "play button clicked"]


def test_a_watched_item_waits_for_its_from_and_leaves_at_its_until(pg, monkeypatch) -> None:
    import asyncio
    from datetime import datetime, timedelta, timezone

    from monitor import pause
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(AHA)])
    monkeypatch.setattr(pause, "is_paused", lambda p: False)
    monkeypatch.setattr(config, "PAUSE_FILE", config.RUNS / "no-such-PAUSE")
    db.connect().execute("UPDATE projects SET streams_at_once=4 WHERE id='aha'")
    now = datetime.now(timezone.utc)
    later = livewatch.add("aha", "target", "myplex-stag", "t", start_at=now + timedelta(hours=1))
    started: list[str] = []

    async def fake_run(t, p, hours=None):
        started.append(t["key"])
        await asyncio.sleep(3600)
    monkeypatch.setattr(livewatch, "run", fake_run)

    async def go() -> None:
        try:
            await asyncio.wait_for(livewatch.manage(0.02), 0.2)
        except TimeoutError:
            pass
    asyncio.run(go())
    assert started == []  # its From is in an hour
    db.connect().execute("UPDATE live_watch_plan SET start_at=%s, end_at=%s WHERE id=%s", (now - timedelta(hours=2), now - timedelta(minutes=1), later["id"]))
    asyncio.run(go())
    assert started == [] and livewatch.plan("aha") == [] and "until time" in livewatch.plan("aha", active=False)[0]["note"]


def test_a_movie_that_never_starts_is_didnt_start_not_paused() -> None:
    """Aadi Shambhala 2026-12-09: aha showed "Loading ..." over a paused <video> for 60 s: that is "didn't start"."""
    tr = Tracker()
    recs = feed(tr, 0, [s(0, 0, 0, paused=True)] * (rules.LIVE_START_TIMEOUT_S + 3))
    assert [r["kind"] for r in recs if r["type"] == "open"] == ["no_start"]
    assert livewatch.status_line("playing", {"t": 60, "seek_end": 660, "h": 720}, live=False) == "checking: playing fine · 720p · 10 min left"


def test_history_lists_each_session_with_its_numbers(pg, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from api.app import app
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(AHA)])
    db.connect().execute("UPDATE projects SET streams_at_once=4 WHERE id='aha'")
    livewatch.add("aha", "target", "myplex-stag", "t")
    wid = livewatch.start("aha", "myplex-stag")
    livewatch.save(wid, "myplex-stag", {"type": "open", "kind": "buffering", "at": time.time() - 5})
    livewatch.save(wid, "myplex-stag", {"type": "close", "kind": "buffering", "at": time.time() - 5, "end": time.time() - 2, "seconds": 3.0})
    livewatch.end(wid, "stopped from the watch list")
    r = TestClient(app).get("/api/projects/aha/live-watch/sessions").json()
    assert r[0]["title"] == "Tv9 Telugu" and r[0]["problems"] == {"buffering": 1} and r[0]["note"] == "stopped from the watch list" and not r[0]["alive"]


def test_live_run_incidents_are_problems_of_30_s_or_more(pg, monkeypatch) -> None:
    """D-124: Incidents and Reports count a Live Run stop / freeze / error / didn't start / buffering of LIVE_ALERT_S or more."""
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(AHA)])
    wid = livewatch.start("aha", "myplex-stag")
    t = time.time() - 600
    livewatch.save(wid, "myplex-stag", {"type": "open", "kind": "buffering", "at": t})
    livewatch.save(wid, "myplex-stag", {"type": "close", "kind": "buffering", "at": t, "end": t + 5, "seconds": 5.0})  # short: no incident
    livewatch.save(wid, "myplex-stag", {"type": "open", "kind": "stopped", "at": t + 100, "detail": {"why": "page shows: Error 500"}})
    livewatch.save(wid, "myplex-stag", {"type": "close", "kind": "stopped", "at": t + 100, "end": t + 160, "seconds": 60.0})
    livewatch.save(wid, "myplex-stag", {"type": "open", "kind": "frozen", "at": time.time() - 45})  # still going, 45 s so far
    now = datetime.now(timezone.utc)
    inc = livewatch.incidents("aha", now - timedelta(days=1), now)
    assert [(i["kind"], i["open"]) for i in inc] == [("frozen", True), ("stopped", False)]
    assert inc[1]["why"] == "page shows: Error 500" and inc[1]["seconds"] == 60.0 and inc[0]["seconds"] >= 45
    p = livewatch.period("aha", now - timedelta(days=1), now)
    assert p["incidents"] == 2 and p["incidents_open"] == 1 and p["buffering_events"] == 1


def test_a_runs_chrome_picture_is_served_while_fresh(tmp_path, monkeypatch) -> None:
    """Devices page: Chrome n's picture (saved every 5 s by the run's check) and what it plays; 404 once stale."""
    from fastapi.testclient import TestClient

    from api.app import app
    monkeypatch.setattr(config, "RUNS", tmp_path)
    (tmp_path / "devices").mkdir()
    (tmp_path / "devices" / "web-2.jpg").write_bytes(b"\xff\xd8jpeg")
    (tmp_path / "devices" / "web-2.txt").write_text("100 Crores", encoding="utf-8")
    c = TestClient(app)
    r = c.get("/api/devices/web/2/screen")
    assert r.status_code == 200 and r.headers["x-playing"] == "100 Crores" and r.headers["content-type"] == "image/jpeg"
    old = time.time() - 60
    os.utime(tmp_path / "devices" / "web-2.jpg", (old, old))
    assert c.get("/api/devices/web/2/screen").status_code == 404 and c.get("/api/devices/web/99/screen").status_code == 404


def test_devices_shows_the_projects_streams_at_once(pg, monkeypatch) -> None:
    """Project Settings > Streams at once 2 on aha: Devices shows 2 Chromes for aha (the test-streams project: the PC's limit)."""
    from fastapi.testclient import TestClient

    from api.app import app
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(AHA), {"name": "t1", "source": "test", "project": "test-streams"}])
    db.connect().execute("UPDATE projects SET streams_at_once=2 WHERE id='aha'")
    c = TestClient(app)
    assert c.get("/api/devices", params={"project": "aha"}).json()["web"]["chromes"] == 2
    assert c.get("/api/devices", params={"project": "test-streams"}).json()["web"]["chromes"] == 4
