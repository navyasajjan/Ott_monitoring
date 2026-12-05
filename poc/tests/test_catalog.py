"""D-70: Test Cases / Test Flows cards and journeys from real run data only. A test's result in a run is the monitor
run's own per-test record when a monitor chose the tests (a test it did not choose did not run), else the run's codes;
no run means no numbers; lab fault runs never count; a flow's numbers come from its flow runs and step results."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from psycopg.types.json import Jsonb

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, flowstore  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402
from monitor.dashboard.routes import catalog  # noqa: E402
from monitor.flow.validate import validate  # noqa: E402

TARGETS = [{"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8"},
           {"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live"}]
FLOW = {"schema_version": 1, "name": "f", "objective": "plays", "target": "test",
        "steps": [{"id": "s1", "action": "open_app"}, {"id": "s2", "action": "start_playback"}, {"id": "s3", "action": "watch_playback"}]}


def run(rid: str, reasons: list[str], source: str = "test", target: str = "test") -> dict[str, Any]:
    steps = [{"n": 4, "id": "s4", "action": "watch_playback", "start_s": 1.0, "end_s": 26.0, "status": "PASSED"}]
    return {"id": rid, "target": target, "source": source, "started_at": f"2026-12-02T{rid[-4:-2]}:{rid[-2:]}:00", "reasons": reasons,
            "stats": {"checks": [], "steps": steps}, "duration_s": 25.0, "summary": "s", "lines": ["l1"], "files": []}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    fake = [run("r-1003", []), run("r-1002", ["BLACK"]), run("r-1001", []), run("r-0900", ["BLACK"], source="fault"),
            run("r-0800", ["BLACK"], target="chan")]
    monkeypatch.setattr(catalog, "all_runs", lambda: fake)
    return TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)


def card(c: TestClient, tid: str, kind: str = "tests") -> dict:
    return next(x for x in c.get("/api/projects/test-streams/cards").json()[kind] if x["id"] == tid)


def test_test_card_numbers_come_from_this_projects_runs(client: TestClient) -> None:
    b = card(client, "black-screen")
    assert b["runs"] == 3 and b["pass_rate"] == 66.7 and b["last_result"] == "CLEAR"  # fault and aha runs not counted
    assert [r["result"] for r in b["recent"]] == ["CLEAR", "FAIL", "CLEAR"] and b["steps"] == 6 and b["last_duration_s"] == 25.0


def test_a_test_a_monitor_did_not_choose_did_not_run(client: TestClient) -> None:
    con = db.connect()
    mid = con.execute("INSERT INTO monitors (project, name, items, created_at, updated_at) VALUES ('test-streams','m','[]','t','t') "
                      "RETURNING id").fetchone()["id"]
    con.execute("INSERT INTO monitor_runs (monitor_id, definition, state, results, created_at) VALUES (%s,'{}','passed',%s,'t')",
                (mid, Jsonb({"items": [{"run_id": "r-1003", "tests": {"freeze-detection": "CLEAR"}}]})))
    assert card(client, "black-screen")["runs"] == 2  # r-1003 chose only freeze-detection
    assert card(client, "freeze-detection")["runs"] == 3


def test_no_runs_means_no_numbers(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(catalog, "all_runs", lambda: [])
    b = card(client, "black-screen")
    assert b["pass_rate"] is None and b["last_result"] is None and b["recent"] == []


def test_test_journey_shows_the_judging_step_and_evidence(client: TestClient) -> None:
    j = client.get("/api/projects/test-streams/journey/test/black-screen").json()
    watch = next(s for s in j["steps"] if s["action"] == "watch_playback")
    assert watch["judges"] and watch["status"] == "PASSED" and watch["duration_s"] == 25.0 and watch["expected"]
    assert j["last"]["run"] == "r-1003" and j["last"]["log"] == [] and len(j["history"]) == 3
    (config.RUNS / "r-1003").mkdir()
    (config.RUNS / "r-1003" / "log.txt").write_text("open app\nplaying\n")
    j = client.get("/api/projects/test-streams/journey/test/black-screen").json()
    assert j["last"]["log"] == ["open app", "playing"] and [f["name"] for f in j["last"]["files"]] == ["log.txt"]
    assert j["config"]["editable"] is False and "BLACK" in j["config"]["result_codes"]
    assert client.get("/api/projects/test-streams/journey/test/no-such").status_code == 404


def test_flow_card_and_journey_from_flow_runs(client: TestClient) -> None:
    fid = flowstore.create("test-streams", FLOW)
    flowstore.set_checked(fid, 1, validate(FLOW)[0], [])
    flowstore.publish(fid, 1)
    clean = validate(FLOW)[0]
    rid = flowstore.add_run(fid, 1, False, clean, {"target": {}})
    flowstore.start_run(rid)
    flowstore.finish_run(rid, "failed", None, ["STEP_FAILED:s3"],
                         [{"n": 1, "id": "s1", "action": "open_app", "status": "PASSED", "start_s": 0, "end_s": 0.5},
                          {"n": 3, "id": "s3", "action": "watch_playback", "status": "FAILED", "start_s": 1, "end_s": 4,
                           "expected": "plays 25 s", "actual": "stalled", "error": "BUFFERING"}], ["open app"])
    f = card(client, fid, "flows")
    assert f["runs"] == 1 and f["pass_rate"] == 0.0 and f["last_result"] == "FAILED" and f["stages"][0] == "open_app"
    j = client.get(f"/api/journey/flow/{fid}").json()
    s3 = j["steps"][2]
    assert (s3["status"], s3["expected"], s3["actual"], s3["error"], s3["duration_s"]) == ("FAILED", "plays 25 s", "stalled", "BUFFERING", 3.0)
    assert j["steps"][1]["status"] is None and j["config"]["editable"] is True


def test_duplicate_a_built_in_test_as_an_editable_valid_flow(client: TestClient) -> None:
    f = client.post("/api/projects/test-streams/tests/black-screen/duplicate").json()
    d = flowstore.version(f["id"])["definition"]
    assert d["name"] == "Black screen (copy)" and d["target"] == "test"
    assert [s["action"] for s in d["steps"]][:2] == ["open_app", "start_playback"] and "shadow_checks" not in str(d["steps"])
    assert validate(d)[1] == []
