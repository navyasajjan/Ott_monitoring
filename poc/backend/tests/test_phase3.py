"""Dashboard Phase 3 (docs/dashboard-phase3-plan.md): manual Retry (D-90), schedule list."""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from psycopg.types.json import Jsonb

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, jobqueue, monitors, worker  # noqa: E402
from api.app import app as dash_app  # noqa: E402

TARGETS = [{"name": "live1", "live": True, "kind": "hls", "source": "test", "url": "https://x/a.m3u8"},
           {"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live"}]
CHECK = {"kind": "check", "target": "live1", "tests": ["black-screen"], "on_fail": "continue"}
REAL_LOAD = config.load_targets  # before any fixture replaces it
AHA = {"kind": "check", "target": "chan", "tests": ["black-screen"], "on_fail": "continue"}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "pass"])
    db.connect().execute("UPDATE projects SET state='active', paused=false, min_interval_min=15 WHERE id IN ('aha', 'test-streams')")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})


def finished(project: str, items: list[dict[str, Any]], states: list[str]) -> int:
    """A monitor run that already played: its items ended in `states`; its job is done."""
    mid = db.connect().execute("INSERT INTO monitors (project, name, items, mode, created_at, updated_at) "
                               "VALUES (%s,'m',%s,'once','t','t') RETURNING id", (project, Jsonb(items))).fetchone()["id"]
    rid = monitors.run_now(mid, "t")
    jobqueue.finish(monitors.run(rid)["job_id"], 0) if hasattr(jobqueue, "finish") else \
        db.connect().execute("UPDATE jobs SET state='done'")
    rows = [{"n": n, "kind": it["kind"], "item": it, "state": s} for n, (it, s) in enumerate(zip(items, states), 1)]
    monitors.update_run(rid, state="failed", ended_at="t", results={"items": rows})
    return rid


def retry(client: TestClient, rid: int, n: int, **body: Any):
    return client.post(f"/api/monitor-runs/{rid}/items/{n}/retry", json=body)


def test_retry_queues_exactly_that_one_item_with_the_runs_own_settings(client: TestClient) -> None:
    rid = finished("test-streams", [CHECK, {**CHECK, "tests": ["freeze-detection"]}], ["PASSED", "FAILED"])
    r = retry(client, rid, 2)
    assert r.status_code == 200, r.text
    new = monitors.run(r.json()["run"])
    assert new["state"] == "queued" and new["monitor_id"] == monitors.run(rid)["monitor_id"]
    assert new["definition"]["items"] == [{**CHECK, "tests": ["freeze-detection"]}]
    assert new["definition"]["retry_of"] == {"run": rid, "item": 2}
    assert [j["state"] for j in jobqueue.recent()].count("queued") == 1


def test_retry_refuses_passed_items_running_runs_sweeps_and_missing_items(client: TestClient) -> None:
    rid = finished("test-streams", [CHECK, {"kind": "sweep", "limit": 5}], ["PASSED", "FAILED"])
    assert retry(client, rid, 1).status_code == 409  # passed
    assert "never retried" in retry(client, rid, 2).json()["detail"]  # catalogue batch (Safety 5)
    assert retry(client, rid, 9).status_code == 404
    monitors.update_run(rid, state="running")
    assert retry(client, rid, 1).status_code == 409


def test_retry_refused_while_the_same_item_waits_and_on_a_paused_project(client: TestClient) -> None:
    rid = finished("test-streams", [CHECK], ["ERROR"])
    assert retry(client, rid, 1).status_code == 200
    assert "already waiting" in retry(client, rid, 1).json()["detail"]  # a double click queues one retry
    rid2 = finished("test-streams", [CHECK], ["FAILED"])
    db.connect().execute("UPDATE projects SET paused=true WHERE id='test-streams'")
    assert retry(client, rid2, 1).status_code == 409


def test_retry_on_a_platform_needs_the_persons_confirm(client: TestClient) -> None:
    rid = finished("aha", [AHA], ["FAILED"])
    r = retry(client, rid, 1)
    assert r.status_code == 428 and "aha" in r.json()["detail"] and not [j for j in jobqueue.recent() if j["state"] == "queued"]
    assert retry(client, rid, 1, confirm=True).status_code == 200


def test_retry_refused_on_a_not_active_project_and_under_the_kill_switch(client: TestClient) -> None:
    rid = finished("aha", [AHA], ["FAILED"])
    db.connect().execute("UPDATE projects SET state='blocked' WHERE id='aha'")
    assert retry(client, rid, 1, confirm=True).status_code == 409
    db.connect().execute("UPDATE projects SET state='active' WHERE id='aha'")
    (config.RUNS / "PAUSE").write_text("x")  # the kill switch as the dashboard reads it
    assert retry(client, rid, 1, confirm=True).status_code == 409


# ---- schedule list -------------------------------------------------------------------------------------------------

def scheduled(project: str, name: str, mode: str = "scheduled", state: str = "running", **cols: Any) -> int:
    cols = {"live_every_min": None, "vod_every_min": None, "schedule": None, **cols}
    return db.connect().execute(
        "INSERT INTO monitors (project, name, items, mode, state, live_every_min, vod_every_min, schedule, created_at, updated_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'t','t') RETURNING id",
        (project, name, Jsonb([CHECK]), mode, state, cols["live_every_min"], cols["vod_every_min"],
         Jsonb(cols["schedule"]) if cols["schedule"] else None)).fetchone()["id"]


def test_schedule_list_shows_every_project_and_matches_the_preview(client: TestClient) -> None:
    daily = {"type": "daily", "tz": "UTC", "times": ["06:00", "18:00"]}
    a = scheduled("test-streams", "clock", schedule=daily)
    monitors.reslot(a)
    b = scheduled("aha", "every 30", live_every_min=30)
    monitors.reslot(b)
    scheduled("test-streams", "paused one", state="paused", live_every_min=30)
    scheduled("test-streams", "one-off", mode="once")
    rows = {r["name"]: r for r in client.get("/api/schedules").json()}
    assert set(rows) == {"clock", "every 30", "paused one"}  # run-once monitors have no schedule
    assert rows["clock"]["next"] == [t.isoformat() for t in monitors.preview(daily, 15)]
    t = [datetime.fromisoformat(x) for x in rows["every 30"]["next"]]
    assert len(t) == 3 and t[1] - t[0] == t[2] - t[1] == timedelta(minutes=30)
    assert rows["paused one"]["next"] == [] and rows["every 30"]["project"] == "aha"


def test_schedule_list_shows_nothing_due_on_a_held_project_and_pause_works_from_it(client: TestClient) -> None:
    a = scheduled("test-streams", "s", live_every_min=30)
    monitors.reslot(a)
    db.connect().execute("UPDATE projects SET paused=true WHERE id='test-streams'")
    row = client.get("/api/schedules").json()[0]
    assert row["project_held"] and row["next"] == []
    db.connect().execute("UPDATE projects SET paused=false WHERE id='test-streams'")
    assert client.post(f"/api/monitors/{a}/state", json={"state": "paused"}).status_code == 200
    assert client.get("/api/schedules").json()[0]["state"] == "paused"


def test_upcoming_never_shows_a_slot_in_the_past(client: TestClient) -> None:
    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    m = {"state": "running", "mode": "scheduled", "project": "test-streams", "schedule": None, "live_every_min": 20, "items": [CHECK],
         "vod_every_min": None, "next_live_at": now - timedelta(minutes=5), "next_vod_at": None}
    assert monitors.upcoming(m, now=now)[0] == now


# ---- incidents: acknowledge, resolve, false alarm, notes (D-92) ----------------------------------------------------

def failed_run(name: str, ok: bool = False) -> str:
    d = config.RUNS / name
    d.mkdir()
    (d / "result.json").write_text(json.dumps({"ok": ok, "reasons": [] if ok else ["BLACK"], "stats": {"start_s": 2.0}}))
    (d / "samples.json").write_text("[]")
    return name


def incident(client: TestClient) -> dict[str, Any]:
    return client.get("/api/overview").json()["incidents"][0]


def act(client: TestClient, key: str, action: str, note: str | None = None):
    return client.post(f"/api/incidents/{key}/action", json={"action": action, "note": note})


def test_acknowledge_then_resolve_by_hand_and_a_new_failure_opens_it_again(client: TestClient) -> None:
    failed_run("20261201-100000_chan")
    failed_run("20261201-101500_chan")
    i = incident(client)
    assert i["key"] == "chan@20261201-100000_chan" and i["status"] == "open"
    assert act(client, i["key"], "acknowledge", "looking at the CDN").json()["status"] == "acknowledged"
    i = incident(client)
    assert i["acknowledged"]["at"] and i["history"][0]["note"] == "looking at the CDN"
    assert act(client, i["key"], "resolve").json()["status"] == "resolved_by_hand"
    failed_run("20991231-235900_chan")  # a run that fails after the hand resolve: open again, same incident
    assert incident(client)["status"] == "acknowledged"
    failed_run("21000101-000000_chan", ok=True)
    assert incident(client)["status"] == "resolved"  # the pass closes it, as before


def test_false_alarm_labels_every_run_of_the_incident(client: TestClient) -> None:
    runs = [failed_run(f"20261207-10{m}00_chan") for m in ("00", "15", "30")]
    key = incident(client)["key"]
    assert act(client, key, "false_alarm", "staging was down for a deploy").json()["false_alarm"] is True
    labels = [json.loads(line) for line in (config.RUNS / "labels.jsonl").read_text().splitlines()]
    assert {(r["run_id"], r["label"]) for r in labels} == {(r, "false") for r in runs}
    assert act(client, key, "real").json()["false_alarm"] is False  # changed mind: the newest wins


def test_incident_actions_refuse_unknown_incidents_empty_notes_and_bad_actions(client: TestClient) -> None:
    failed_run("20261207-100000_chan")
    failed_run("20261207-101500_chan")
    key = incident(client)["key"]
    assert act(client, "chan@nope", "acknowledge").status_code == 404
    assert act(client, key, "note", "   ").status_code == 422
    assert act(client, key, "delete").status_code == 422
    assert act(client, key, "note", "x" * 1001).status_code == 422
    assert client.post(f"/api/incidents/{key}/action", json={"action": "note", "note": "hi"},
                       headers={"X-Monitor-Request": ""}).status_code == 403  # no CSRF header (D-84)


def test_an_operator_acts_only_on_incidents_of_its_own_projects(client: TestClient) -> None:
    from api import security

    failed_run("20261207-100000_chan")  # chan belongs to aha
    op, ui = security.User("op", "operator", frozenset({"test-streams"})), {"x-monitor-request": "1"}
    path = "/api/incidents/chan@20261207-100000_chan/action"
    assert security.refuse("POST", path, ui, op) == (403, "op may not change project aha")
    assert security.refuse("POST", path, ui, security.User("o2", "operator", frozenset({"aha"}))) is None


# ---- test streams in PostgreSQL (D-93) -----------------------------------------------------------------------------

GOOD = {"name": "bbb-hls", "kind": "hls", "url": "https://streams.example.org/bbb/master.m3u8", "live": False}


@pytest.fixture()
def yaml_targets(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """The real load_targets over a small targets.yaml, with the stream probe answering like a real manifest."""
    from monitor import streams

    monkeypatch.setattr(config, "load_targets", REAL_LOAD)  # targets.yaml + the database, not the client's fake list
    (tmp_path / "config").mkdir()
    y = tmp_path / "config" / "targets.yaml"
    y.write_text("defaults:\n  window_s: 25\n  expect_audio: true\ntargets:\n  - name: control\n    source: test\n    kind: hls\n    url: https://x/a.m3u8\n"
                 "  # - name: old-live\n", encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    (tmp_path / "config" / "app_map.yaml").write_text("{}\n")
    monkeypatch.setattr(REAL_LOAD, "__defaults__", (y,))
    monkeypatch.setattr(streams, "probe", lambda kind, url: None)
    return streams


def add(client: TestClient, project: str = "test-streams", **body: Any):
    return client.post(f"/api/projects/{project}/streams", json={**GOOD, **body})


def test_an_added_stream_becomes_a_test_target_and_disable_takes_it_out(client: TestClient, yaml_targets: Any) -> None:
    r = add(client)
    assert r.status_code == 200, r.text
    t = next(t for t in config.load_targets() if t["name"] == "bbb-hls")
    assert t["source"] == "test" and config.project_of(t) == "test-streams" and t["url"] == GOOD["url"]
    assert t["window_s"] == 25 and t["expect_audio"] is True  # targets.yaml's defaults apply, as to its own targets
    assert [s["name"] for s in r.json()["added"]] == ["bbb-hls"] and [s["name"] for s in r.json()["yaml"]] == ["control"]
    assert client.post("/api/projects/test-streams/streams/bbb-hls/state", json={"enabled": False}).status_code == 200
    assert "bbb-hls" not in [t["name"] for t in config.load_targets()]


@pytest.mark.parametrize("body, why", [
    ({"url": "https://streams.example.org/bbb/master.m3u8?token=abc"}, "query string"),
    ({"url": "http://streams.example.org/bbb/master.m3u8"}, "https://"),
    ({"url": "https://u:p@streams.example.org/bbb/master.m3u8"}, "user name"),
    ({"url": "https://streams.example.org/bbb/manifest.mpd"}, "end with .m3u8"),
    ({"name": "control"}, "already a target"),
    ({"name": "old-live"}, "already a target"),  # commented out in targets.yaml: may come back
    ({"name": "aha"}, "already a target"),
    ({"name": "Bad Name"}, "small letters"),
])
def test_a_stream_is_refused_before_anything_is_fetched(client: TestClient, yaml_targets: Any, body: dict, why: str) -> None:
    r = add(client, **body)
    assert r.status_code == 422 and why in r.json()["detail"] and yaml_targets.rows() == []


def test_streams_go_only_to_test_streams_and_a_duplicate_is_refused(client: TestClient, yaml_targets: Any) -> None:
    assert add(client, "aha").status_code == 409
    assert add(client).status_code == 200
    assert "already a target" in add(client).json()["detail"]
    client.post("/api/projects/test-streams/streams/bbb-hls/state", json={"enabled": False})
    assert "already a target" in add(client).json()["detail"]  # disabled is still taken


def test_the_probe_refuses_private_hosts_redirects_and_non_manifests_and_connects_to_the_checked_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    from monitor import streams

    assert "public" in streams.probe("hls", "https://127.0.0.1/a.m3u8")
    assert "public" in streams.probe("hls", "https://10.1.2.3/a.m3u8")
    monkeypatch.setattr(streams, "_public_ip", lambda host: "93.184.216.34")
    used: list[tuple[str, str]] = []

    def fake(status: int, body: bytes):
        class Pinned:
            def __init__(self, host: str, ip: str) -> None:
                used.append((host, ip))
            def request(self, *a: Any, **k: Any) -> None: ...
            def getresponse(self):
                return type("R", (), {"status": status, "read": lambda self, n: body[:n]})()
            def close(self) -> None: ...
        return Pinned

    for status, body, want in ((200, b"#EXTM3U\n#EXT-X-VERSION:3", None), (200, b"<html>login</html>", "not with an HLS"),
                               (302, b"", "redirect"), (404, b"", "answered 404")):
        monkeypatch.setattr(streams, "_Pinned", fake(status, body))
        got = streams.probe("hls", "https://x.example/a.m3u8")
        assert got is None if want is None else want in got
    assert used[0] == ("x.example", "93.184.216.34")  # the address that was checked, no second lookup


@pytest.mark.parametrize("name, url, why", [
    ("title-kgf", "https://streams.example.org/a.m3u8", "may not start with"),
    ("lab-x", "https://streams.example.org/a.m3u8", "may not start with"),
    ("ok-name", "https://falcon-stagweb.myplex.com/live/a.m3u8", "platform"),
    ("ok-name", "https://cdn.aha.video/a.m3u8", "platform"),
    ("ok-name", "https://manoramamax-vod.akamaized.net/a.m3u8", "platform"),
])
def test_reserved_names_and_platform_hosts_are_refused(name: str, url: str, why: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from monitor import streams

    monkeypatch.setattr(config, "load_targets", REAL_LOAD)  # the real targets.yaml: myplex is a platform target
    assert why in streams.check(name, "hls", url, set())
    assert streams.check("ok-name", "hls", "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8", set()) is None


def test_targets_yaml_alone_still_loads_while_the_database_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    import psycopg

    from monitor import streams

    monkeypatch.setattr(streams, "as_targets", lambda: (_ for _ in ()).throw(psycopg.OperationalError("down")))
    assert config.load_targets()  # the real targets.yaml, no dashboard streams


# ---- reports and CSV (D-94) ----------------------------------------------------------------------------------------

def run_dir(name: str, ok: bool, reasons: list[str], stats: dict | None = None, fault: bool = False) -> None:
    d = config.RUNS / name
    d.mkdir()
    (d / "result.json").write_text(json.dumps({"ok": ok, "reasons": reasons, "stats": stats or {"start_s": 2.0}}))
    (d / "samples.json").write_text("[]")
    if fault:
        (d / "fault.json").write_text("{}")


@pytest.fixture()
def report_runs(client: TestClient) -> TestClient:
    """aha's chan on 2 days: a 2-fail incident closed by a pass, a monitor error and a test-stream run (not counted)."""
    run_dir("20261205-100000_chan", True, [])
    run_dir("20261206-100000_chan", False, ["BLACK"])
    run_dir("20261206-101500_chan", False, ["BUFFERING:stall"])
    run_dir("20261206-103000_chan", True, [])
    run_dir("20261206-104500_chan", False, ["MONITOR_ERROR:crash"])
    run_dir("20261206-110000_live1", False, ["=HYPERLINK(\"http://evil\")"])  # a test stream; a formula-like reason
    return client


def test_daily_report_counts_like_the_overview(report_runs: TestClient) -> None:
    r = report_runs.get("/api/projects/aha/report?period=day&end=2026-12-06").json()
    assert (r["from"], r["to"]) == ("2026-12-06", "2026-12-06")
    assert (r["checks"], r["passed"], r["failed"], r["pass_pct"]) == (3, 1, 2, 33.3)  # the monitor error is not a check
    assert r["failures_by_reason"] == {"BLACK": 1, "BUFFERING": 1} and r["monitor_errors"] == 1
    assert r["incidents"]["opened"] == r["incidents"]["closed"] == 1 and r["incidents"]["mean_recover_min"] == 30.0
    assert r["not_counted"] == 0  # live1 belongs to test-streams, not aha
    t = report_runs.get("/api/projects/test-streams/report?period=day&end=2026-12-06").json()
    assert t["checks"] == 0 and t["not_counted"] == 1


def test_weekly_report_has_one_row_per_day(report_runs: TestClient) -> None:
    r = report_runs.get("/api/projects/aha/report?period=week&end=2026-12-06").json()
    assert r["from"] == "2026-11-30" and len(r["days"]) == 7
    assert [d["checks"] for d in r["days"][-2:]] == [1, 3] and r["checks"] == 4


def test_runs_csv_has_no_urls_and_no_live_formulas(report_runs: TestClient) -> None:
    r = report_runs.get("/api/projects/test-streams/export/runs.csv?start=2026-12-06&end=2026-12-06")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:3] == ["run", "started_at", "target"] and len(rows) == 2
    assert rows[1][7].startswith("'=")  # opens as text in a spreadsheet, never as a formula
    assert "https://" not in r.text  # target names only (Safety 8)
    a = report_runs.get("/api/projects/aha/export/runs.csv?start=2026-12-05&end=2026-12-06")
    assert len(list(csv.reader(io.StringIO(a.text)))) == 1 + 5


def test_monitor_runs_csv_marks_retries_and_ranges_are_checked(client: TestClient) -> None:
    rid = finished("test-streams", [CHECK], ["FAILED"])
    new = retry(client, rid, 1).json()["run"]
    day = monitors.run(rid)["created_at"][:10]
    r = client.get(f"/api/projects/test-streams/export/monitor-runs.csv?start={day}&end={day}")
    rows = {row[0]: row for row in csv.reader(io.StringIO(r.text))}
    assert rows[str(new)][-1] == f"{rid}/1" and rows[str(rid)][2] == "failed"
    assert client.get("/api/projects/test-streams/export/runs.csv?start=2026-12-06&end=2026-12-01").status_code == 422
    assert client.get("/api/projects/test-streams/export/runs.csv?start=2026-01-01&end=2026-12-01").status_code == 422
    assert client.get("/api/projects/nope/report").status_code == 404



# ---- review fixes before push (2026-12-07) -------------------------------------------------------------------------

def test_upcoming_leaves_out_a_group_with_no_items(client: TestClient) -> None:
    a = scheduled("test-streams", "live only", live_every_min=30, vod_every_min=20)  # its one item is Live TV
    monitors.reslot(a)
    t = [datetime.fromisoformat(x) for x in client.get("/api/schedules").json()[0]["next"]]
    assert [round((x - t[0]).total_seconds() / 60) for x in t] == [0, 30, 60]  # no 20-min VOD slots that never run


def test_retry_on_a_project_without_targets_asks_first(client: TestClient) -> None:
    db.connect().execute("UPDATE projects SET state='active', paused=false WHERE id='manorama'")
    rid = finished("manorama", [{"kind": "flow", "flow": 1, "on_fail": "continue"}], ["FAILED"])
    assert retry(client, rid, 1).status_code == 428


def test_runs_of_a_disabled_or_removed_test_stream_stay_in_test_streams(report_runs: TestClient) -> None:
    run_dir("20261206-120000_gone-stream", True, [])  # not in targets any more
    assert report_runs.get("/api/projects/test-streams/report?end=2026-12-06").json()["not_counted"] == 2


def test_catalogue_incidents_belong_to_the_catalogue_project(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from monitor import sweep
    from api import security

    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS] + [{"name": sweep.TARGET, "kind": "page", "project": "aha"}])
    op, ui = security.User("op", "operator", frozenset({"aha"})), {"x-monitor-request": "1"}
    assert security.refuse("POST", "/api/incidents/sweep-170624@20261206-100000_sweep-170624/action", ui, op) is None


def test_a_false_alarm_with_the_database_down_writes_no_labels(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import psycopg

    from monitor import incidents as incidents_db

    failed_run("20261207-100000_chan")
    failed_run("20261207-101500_chan")
    key = incident(client)["key"]
    monkeypatch.setattr(incidents_db, "add", lambda *a: (_ for _ in ()).throw(psycopg.OperationalError("down")))
    assert act(client, key, "false_alarm").status_code == 503
    assert not (config.RUNS / "labels.jsonl").exists()


def test_a_dashboard_stream_whose_host_turned_private_is_not_played(monkeypatch: pytest.MonkeyPatch) -> None:
    from monitor import streams
    from monitor.cli import runmonitor

    monkeypatch.setattr(streams, "_public_ip", lambda host: None)
    t = {"name": "bbb", "source": "test", "kind": "hls", "url": "https://x.example/a.m3u8", "added": "dashboard"}
    assert "not a public internet address" in runmonitor.where(t, {})


# ---------------------------------------------------------------- Retry all (D-114)

def retry_all(client: TestClient, rid: int, **body: Any):
    return client.post(f"/api/monitor-runs/{rid}/retry", json=body)


def test_retry_all_queues_one_run_with_every_failed_item_in_order(client: TestClient) -> None:
    items = [CHECK, {**CHECK, "tests": ["freeze-detection"]}, {"kind": "sweep", "limit": 5}, {**CHECK, "tests": ["startup-time"]}]
    rid = finished("test-streams", items, ["FAILED", "PASSED", "FAILED", "ERROR"])
    r = retry_all(client, rid)
    assert r.status_code == 200, r.text
    new = monitors.run(r.json()["run"])
    assert new["definition"]["items"] == [CHECK, {**CHECK, "tests": ["startup-time"]}]  # passed item and catalogue batch left out
    assert new["definition"]["retry_of"] == {"run": rid, "items": [1, 4]}
    assert [j["state"] for j in jobqueue.recent()].count("queued") == 1  # one run, not one per item
    assert "already waiting" in retry_all(client, rid).json()["detail"]  # a double click queues one retry


def test_retry_all_refuses_when_nothing_failed_and_while_running(client: TestClient) -> None:
    rid = finished("test-streams", [CHECK, {"kind": "sweep", "limit": 5}], ["PASSED", "FAILED"])
    assert "nothing to retry" in retry_all(client, rid).json()["detail"]
    rid2 = finished("test-streams", [CHECK], ["FAILED"])
    monitors.update_run(rid2, state="running")
    assert retry_all(client, rid2).status_code == 409
    assert retry_all(client, 999999).status_code == 404


def test_retry_all_on_a_platform_needs_the_persons_confirm_and_an_active_project(client: TestClient) -> None:
    rid = finished("aha", [AHA, AHA], ["FAILED", "ERROR"])
    r = retry_all(client, rid)
    assert r.status_code == 428 and "2 items" in r.json()["detail"] and not [j for j in jobqueue.recent() if j["state"] == "queued"]
    db.connect().execute("UPDATE projects SET paused=true WHERE id='aha'")
    assert retry_all(client, rid, confirm=True).status_code == 409
    db.connect().execute("UPDATE projects SET paused=false WHERE id='aha'")
    assert retry_all(client, rid, confirm=True).status_code == 200


def test_an_incident_shows_the_title_name_not_its_id() -> None:
    """Incidents page: "100 Crores", not "title-170493" (the run's title); the id stays in target."""
    from api.services.readers import incidents
    runs = [{"id": f"2026120{d}-100000_title-170493", "target": "title-170493", "title": "100 Crores", "source": "platform",
             "result": "NO_START", "ok": False, "summary": "No picture within 15 s", "started_at": f"2026-12-0{d}T10:00:00"}
            for d in (1, 2)]
    (inc,) = incidents(runs)
    assert inc["target"] == "title-170493" and inc["title"] == "100 Crores"
