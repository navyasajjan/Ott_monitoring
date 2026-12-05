"""Dashboard audit 2026-12-04, Phase 1 (D-77): every run is bound to its own project, at the API, the worker and run
time; a crash of our own browser is never a pass and never a stream failure; an unsuccessful item keeps its reason,
its failed step and its evidence link."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
from pathlib import Path
from typing import Any

import playwright.async_api
import pytest
from psycopg.types.json import Jsonb

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, jobqueue, monitors, registry, runner, state, sweep, worker  # noqa: E402
from monitor.cli import runmonitor  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402
from monitor.dashboard.routes import catalog  # noqa: E402
from monitor.detection.rules import Verdict  # noqa: E402
from monitor.playback import browser  # noqa: E402

TARGETS = [{"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live", "live": True},
           {"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8", "window_s": 25}]


@pytest.fixture()
def targets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(sweep, "TARGET", "chan")  # the catalogue target belongs to aha


@pytest.fixture()
def client(targets: None, monkeypatch: pytest.MonkeyPatch, pg: None):
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "pass"])
    db.connect().execute("UPDATE projects SET state='active', paused=false, min_interval_min=15 WHERE id IN ('aha', 'test-streams')")
    yield TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)


# ---- 1. cross-project execution -------------------------------------------------------------------------------

@pytest.mark.parametrize("body", [{"kind": "live", "project": "test-streams"}, {"kind": "sweep", "limit": 5, "project": "test-streams"},
                                  {"kind": "live", "project": "nope"}])
def test_live_and_sweep_refused_from_another_project(client: TestClient, body: dict[str, Any]) -> None:
    r = client.post("/api/run/start", json=body)
    assert r.status_code == 409 and "chan" in r.json()["detail"] and "aha" in r.json()["detail"]
    assert jobqueue.recent() == []  # nothing queued


def test_live_and_sweep_need_the_project_named(client: TestClient) -> None:
    assert client.post("/api/run/start", json={"kind": "live"}).status_code == 422
    assert jobqueue.recent() == []


def test_live_queued_from_its_own_project_carries_it(client: TestClient) -> None:
    r = client.post("/api/run/start", json={"kind": "live", "project": "aha"})
    assert r.status_code == 200 and jobqueue.recent()[0]["args"] == {"project": "aha"}


def test_projects_say_which_one_owns_the_catalogue(client: TestClient) -> None:
    own = {p["id"]: p["catalogue"] for p in client.get("/api/projects").json()}
    assert own["aha"] is True and own["test-streams"] is False


@pytest.mark.parametrize("args", [{}, {"project": "test-streams"}])
def test_worker_refuses_a_live_or_sweep_job_of_another_project(targets: None, args: dict[str, Any]) -> None:
    for kind in ("live", "sweep"):
        with pytest.raises(ValueError, match="not a target of project"):
            worker.command(kind, {**args, "limit": 5})
    assert worker.command("live", {"project": "aha"})[0][1:3] == ["check.py", "--target"]


def test_worker_never_runs_a_job_queued_without_its_project(targets: None, pg: None) -> None:
    jid = jobqueue.add("live", {}, "direct-db")  # a job written straight into the queue, not through the API
    assert worker.run_next()
    job = jobqueue.get(jid)
    assert job["state"] == "failed" and "not a target of project" in job["note"]


def test_monitor_api_refuses_a_sweep_item_outside_the_catalogue_project(client: TestClient) -> None:
    r = client.post("/api/projects/test-streams/monitors", json={"name": "x", "items": [{"kind": "sweep", "limit": 5}]})
    assert r.status_code == 422 and "not a target of test-streams" in json.dumps(r.json())
    r = client.post("/api/projects/test-streams/monitors", json={"name": "x", "items": [{"kind": "check", "target": "chan", "tests": ["black-screen"]}]})
    assert r.status_code == 422 and "chan is not a target of test-streams" in json.dumps(r.json())


def _monitor_run(project: str, items: list[dict[str, Any]]) -> int:
    con = db.connect()
    mid = con.execute("INSERT INTO monitors (project, name, items, mode, state, created_at, updated_at) "
                      "VALUES (%s,'m',%s,'once','running','t','t') RETURNING id", (project, Jsonb(items))).fetchone()["id"]
    return monitors.run_now(mid, "test")


def test_run_time_refuses_items_of_another_project_saved_straight_into_the_database(client: TestClient, monkeypatch) -> None:
    played: list[str] = []

    async def no_play(*a: Any, **k: Any) -> int:
        played.append("played")
        return 0
    monkeypatch.setattr(runner, "main", no_play)
    monkeypatch.setattr(sweep, "main", no_play)
    rid = _monitor_run("test-streams", [{"kind": "check", "target": "chan", "tests": ["black-screen"], "on_fail": "continue"},
                                        {"kind": "sweep", "limit": 5, "on_fail": "continue"}])
    asyncio.run(runmonitor.run(rid))
    items = monitors.run(rid)["results"]["items"]
    assert played == [] and [i["state"] for i in items] == ["ERROR", "ERROR"]
    assert "chan is not a target of project test-streams" in items[0]["note"] and "catalogue sweep" in items[1]["note"]


# ---- 2 + 3. crashes: never a pass, never a stream failure, reason and evidence kept --------------------------

@pytest.fixture()
def crashing(targets: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """check_once's real crash path: _watch has run three steps, then our browser closes."""
    async def watch(pw, target, fault, out, say, shadow, steps, *a):
        steps.append({"n": 4, "action": "watch_playback", "status": "FAILED", "error": "TargetClosedError: browser has been closed"})
        raise RuntimeError("Target page, context or browser has been closed")

    @contextlib.asynccontextmanager
    async def fake_pw() -> Any:
        yield None
    monkeypatch.setattr(browser, "_watch", watch)
    monkeypatch.setattr(playwright.async_api, "async_playwright", fake_pw)
    monkeypatch.setattr(config, "STATE_FILE", config.RUNS / "state.json")


def test_a_crashed_check_keeps_its_folder_reason_and_failed_step(crashing: None) -> None:
    rows: list[dict[str, Any]] = []
    asyncio.run(runner.main(["test"], False, None, None, rows))
    r = runmonitor.check_result(["black-screen", "freeze-detection"], rows[0], False)
    folder = config.RUNS / r["run_id"]
    assert r["state"] == "ERROR" and folder.is_dir() and (folder / "log.txt").exists() and (folder / "result.json").exists()
    assert r["tests"] == {"black-screen": "ERROR", "freeze-detection": "ERROR"}  # never CLEAR: the stream was not judged
    assert "watch_playback" in r["note"] and "browser has been closed" in r["note"] and "not the stream" in r["note"]


def test_a_crash_message_never_keeps_a_query_string(crashing: None, monkeypatch, capsys) -> None:
    async def watch(*a: Any) -> None:
        raise TimeoutError("Timeout 30000ms exceeded navigating to https://cdn.example/play.m3u8?token=SECRET123")
    monkeypatch.setattr(browser, "_watch", watch)
    rows: list[dict[str, Any]] = []
    asyncio.run(runner.main(["test"], False, None, None, rows))
    assert "SECRET123" not in json.dumps(rows) + capsys.readouterr().out  # review 2026-12-04 (Safety 8)
    assert "https://cdn.example/play.m3u8" in rows[0]["error"]
    from monitor.flow import engine
    assert "SECRET123" not in engine._short("goto https://x/a?token=SECRET123 failed")


def test_a_failed_live_view_link_never_stops_the_check(crashing: None) -> None:
    def broken(out: Path) -> None:
        raise OSError("database is down")
    with pytest.raises(RuntimeError) as e:  # the fixture's own browser crash, not the link
        asyncio.run(browser.check_once(None, {"name": "test", "kind": "hls", "window_s": 5}, on_start=broken))  # type: ignore[arg-type]
    log = (e.value.run_folder / "log.txt").read_text(encoding="utf-8")  # type: ignore[attr-defined]
    assert "could not link this run folder" in log and "Target page" in log


def test_monitor_errors_never_raise_a_down_alert(crashing: None, monkeypatch) -> None:
    sent: list[str] = []
    monkeypatch.setattr(state.alerts, "slack", lambda text, evidence=None: sent.append(text))
    for _ in range(3):
        asyncio.run(runner.main(["test"], True, None, None, []))
    f = config.STATE_FILE
    assert "test" not in json.loads(f.read_text())  # not counted as the stream's fail
    # review 2026-12-04: but the maintainer hears of it once (BR-004), never as DOWN
    assert len(sent) == 1 and sent[0].startswith(":warning: MONITOR ERROR") and "DOWN `test`" not in sent[0]


def test_a_monitor_error_between_failures_does_not_reset_the_count(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")
    sent: list[str] = []
    monkeypatch.setattr(state.alerts, "slack", lambda text, evidence=None: sent.append(text))
    state.update_state("ch", Verdict(False, ["BLACK"]), tmp_path, True)
    state.update_state("ch", Verdict(False, ["MONITOR_ERROR:TargetClosedError"]), tmp_path, True)
    assert sent == []
    state.update_state("ch", Verdict(False, ["BLACK"]), tmp_path, True)
    assert len(sent) == 1 and "DOWN `ch`" in sent[0]


def test_a_real_stream_failure_names_its_reason(tmp_path: Path) -> None:
    (tmp_path / "result.json").write_text(json.dumps({"ok": False, "reasons": ["BLACK"], "stats": {
        "black_s": 7.2, "steps": [{"n": 4, "action": "watch_playback", "status": "FAILED"}]}}), encoding="utf-8")
    r = runmonitor.check_result(["black-screen"], {"ok": False, "reasons": ["BLACK"], "out": str(tmp_path)})
    assert r["state"] == "FAILED" and r["tests"] == {"black-screen": "FAIL"} and r["run_id"] == tmp_path.name
    assert r["note"].startswith("Failed at step watch_playback: Black and not moving for 7.2 s")


def test_test_cases_page_shows_could_not_run_and_keeps_it_out_of_the_pass_rate() -> None:
    t = registry.by_id()["black-screen"]
    assert registry.test_result(t, {"MONITOR_ERROR"}) == "ERROR"
    run = {"id": "r1", "reasons": ["MONITOR_ERROR:TargetClosedError"], "stats": {}}
    assert catalog._result(t, run, {}) == "ERROR"
    assert catalog._rate(["CLEAR", "ERROR", "FAIL"], "CLEAR") == 50.0 and catalog._rate(["ERROR"], "CLEAR") is None


@pytest.mark.parametrize("states,final", [(["PASSED", "ERROR"], "error"), (["FAILED", "ERROR"], "failed"),
                                          (["PASSED", "PASSED"], "passed"), (["ERROR", "BLOCKED"], "error")])
def test_a_run_where_only_our_side_broke_could_not_run(states: list[str], final: str) -> None:
    assert runmonitor.final_state([{"state": s} for s in states]) == final
