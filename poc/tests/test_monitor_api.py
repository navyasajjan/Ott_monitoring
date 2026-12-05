"""Plan v2 M3 (D-64): the monitor API behind the Overview. Safety is checked in the backend: targets of the project
only, runnable tests only, published flows of the project only, a batch of 1 to 200, never under the minimum interval,
nothing queued while paused, a run-once monitor cannot be started on a schedule, no second run while one waits."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, db, flowstore, worker  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402

TARGETS = [{"name": "live1", "live": True, "kind": "hls", "source": "test", "url": "https://x/a.m3u8"},
           {"name": "vod1", "kind": "hls", "source": "test", "url": "https://x/b.m3u8"},
           {"name": "chan", "kind": "page", "project": "aha", "url": "https://x/live"}]
CHECK = {"kind": "check", "target": "live1", "tests": ["black-screen"], "on_fail": "stop"}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "PAUSE_FILE", runs / "PAUSE")
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "import time; time.sleep(60)"])
    db.connect().execute("UPDATE projects SET min_interval_min=15, state='active' WHERE id IN ('aha', 'test-streams')")
    c = TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)
    yield c
    c.post("/api/run/stop")
    db.connect().execute("UPDATE projects SET state='active' WHERE id IN ('aha', 'test-streams')")  # projects are not truncated


def body(**kw) -> dict:
    return {"name": "Tv9 watch", "items": [CHECK], **kw}


def test_options_offer_only_this_projects_targets_and_runnable_tests(client: TestClient) -> None:
    o = client.get("/api/projects/test-streams/monitor-options").json()
    assert [t["id"] for t in o["targets"]] == ["live1", "vod1"] and o["targets"][0]["live"] is True
    assert o["min_interval_min"] == 15 and all(t["status"] in ("built", "shadow", "partial") for t in o["tests"])
    assert "url" not in o["targets"][0]
    assert client.get("/api/projects/nope/monitor-options").status_code == 404


def test_create_edit_list_archive(client: TestClient) -> None:
    m = client.post("/api/projects/test-streams/monitors", json=body(mode="scheduled", live_every_min=30)).json()
    assert m["state"] == "stopped" and m["items"] == [CHECK] and m["live_every_min"] == 30
    e = client.put(f"/api/monitors/{m['id']}", json=body(name="renamed", items=[{**CHECK, "target": "vod1"}])).json()
    assert e["name"] == "renamed" and e["items"][0]["target"] == "vod1" and e["mode"] == "once"
    assert [x["id"] for x in client.get("/api/projects/test-streams/monitors").json()] == [m["id"]]
    assert client.get("/api/projects/aha/monitors").json() == []
    a = client.post(f"/api/monitors/{m['id']}/archive", json={"archived": True}).json()
    assert a["archived"] is True and a["state"] == "stopped"


@pytest.mark.parametrize("bad,word", [
    ({"items": [{**CHECK, "target": "chan"}]}, "not a target of test-streams"),
    ({"items": [{**CHECK, "target": "../x"}]}, "not a target"),
    ({"items": [{**CHECK, "tests": []}]}, "at least one test"),
    ({"items": [{**CHECK, "tests": ["no-such-test"]}]}, "not runnable"),
    ({"items": [{"kind": "flow", "flow": 999}]}, "not a published flow"),
    ({"items": [{"kind": "sweep", "limit": 201}]}, "1 to 200"),
    ({"items": [{"kind": "sweep", "limit": 0}]}, "1 to 200"),
    ({"mode": "scheduled", "live_every_min": 5}, "under this project's minimum of 15"),
    ({"mode": "scheduled"}, "needs at least one interval"),
    ({"environment_id": 999}, "environment is not in this project"),
])
def test_unsafe_or_wrong_monitors_are_refused(client: TestClient, bad: dict, word: str) -> None:
    r = client.post("/api/projects/test-streams/monitors", json=body(**bad))
    assert r.status_code == 422 and word in r.json()["detail"]


def test_flow_of_another_project_is_refused(client: TestClient) -> None:
    fid = flowstore.create("aha", {"name": "f", "target": "chan", "steps": []})
    db.connect().execute("UPDATE flow_versions SET state='published' WHERE flow_id=%s", (fid,))
    r = client.post("/api/projects/test-streams/monitors", json=body(items=[{"kind": "flow", "flow": fid}]))
    assert r.status_code == 422 and "not a published flow of test-streams" in r.json()["detail"]


def test_run_once_queues_one_job_and_never_two(client: TestClient) -> None:
    mid = client.post("/api/projects/test-streams/monitors", json=body()).json()["id"]
    rid = client.post(f"/api/monitors/{mid}/run").json()["run"]
    run = client.get(f"/api/monitor-runs/{rid}").json()
    assert run["state"] == "queued" and run["definition"]["items"] == [CHECK] and run["job_id"]
    assert client.post(f"/api/monitors/{mid}/run").status_code == 409
    listed = client.get("/api/projects/test-streams/monitors").json()[0]
    assert listed["last"]["id"] == rid
    assert [r["id"] for r in client.get(f"/api/projects/test-streams/monitor-runs?monitor={mid}").json()] == [rid]
    assert client.get("/api/projects/aha/monitor-runs").json() == []


def test_run_refused_while_paused(client: TestClient) -> None:
    mid = client.post("/api/projects/test-streams/monitors", json=body()).json()["id"]
    config.PAUSE_FILE.write_text("x")
    r = client.post(f"/api/monitors/{mid}/run")
    assert r.status_code == 409 and "paused" in r.json()["detail"]


def test_start_pause_stop(client: TestClient) -> None:
    once = client.post("/api/projects/test-streams/monitors", json=body()).json()["id"]
    assert client.post(f"/api/monitors/{once}/state", json={"state": "running"}).status_code == 409
    mid = client.post("/api/projects/test-streams/monitors", json=body(mode="scheduled", live_every_min=15)).json()["id"]
    on = client.post(f"/api/monitors/{mid}/state", json={"state": "running"}).json()
    assert on["state"] == "running" and on["next_live_at"]
    assert client.post(f"/api/monitors/{mid}/state", json={"state": "paused"}).json()["state"] == "paused"
    off = client.post(f"/api/monitors/{mid}/state", json={"state": "stopped"}).json()
    assert off["state"] == "stopped" and off["next_live_at"] is None


def test_inactive_project_cannot_start(client: TestClient) -> None:
    db.connect().execute("UPDATE projects SET state='blocked' WHERE id='test-streams'")
    mid = client.post("/api/projects/test-streams/monitors", json=body(mode="scheduled", live_every_min=15)).json()["id"]
    assert client.post(f"/api/monitors/{mid}/state", json={"state": "running"}).status_code == 409
    assert client.post(f"/api/monitors/{mid}/run").status_code == 409


def test_old_package_and_pipeline_links_find_their_monitor(client: TestClient) -> None:
    mid = client.post("/api/projects/test-streams/monitors", json=body()).json()["id"]
    db.connect().execute("UPDATE monitors SET legacy='package:3' WHERE id=%s", (mid,))
    assert client.get("/api/monitors/legacy/package:3").json() == {"id": mid, "project": "test-streams"}
    assert client.get("/api/monitors/legacy/pipeline:9").status_code == 404
    assert client.get("/api/packages").status_code == 404 and client.get("/api/pipelines").status_code == 404  # removed (D-65)


def test_registry_lists_runnable_tests_and_detection_rules(client: TestClient) -> None:
    tests = client.get("/api/tests").json()
    assert {"built", "none"} <= {t["status"] for t in tests} and all(t["codes"] is not None for t in tests)
