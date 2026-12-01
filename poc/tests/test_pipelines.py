"""P3 automated pipelines: validation (cycles, unknown items, no retry), run order, blocking after a failure,
and the API path to a queued pipeline job with pinned flow versions."""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, flowstore, jobqueue, pipeline, worker  # noqa: E402
from monitor.cli import pipeline as pipeline_cli  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402
from monitor.flow.validate import validate  # noqa: E402

FLOWS, PKGS = {1: "Launch", 2: "Movies"}, {7: "Smoke"}


def stage(sid: str, *after: str, items: list[dict] | None = None, on_fail: str = "stop") -> dict[str, Any]:
    return {"id": sid, "name": sid.title(), "items": items or [{"kind": "flow", "id": 1}], "after": list(after), "on_fail": on_fail}


EXAMPLE = {"name": "App health", "stages": [stage("launch"), stage("auth", "launch"),
                                             stage("movies", "auth", items=[{"kind": "flow", "id": 2}]),
                                             stage("live", "auth", items=[{"kind": "package", "id": 7}], on_fail="continue"),
                                             stage("report", "movies", "live")]}


def msgs(issues: list[dict]) -> str:
    return " | ".join(i["message"] for i in issues)


def test_example_pipeline_is_valid_and_ordered() -> None:
    assert pipeline.validate(EXAMPLE, FLOWS, PKGS) == []
    assert [s["id"] for s in pipeline.order(EXAMPLE["stages"])] == ["launch", "auth", "movies", "live", "report"]
    assert pipeline.depth(EXAMPLE["stages"]) == {"launch": 0, "auth": 1, "movies": 2, "live": 2, "report": 3}


@pytest.mark.parametrize("change, expect", [
    (lambda d: d["stages"][0].update(after=["report"]), "in a circle"),
    (lambda d: d["stages"][1].update(after=["nope"]), "not a stage"),
    (lambda d: d["stages"][1].update(after=["auth"]), "cannot wait for itself"),
    (lambda d: d["stages"][2].update(items=[{"kind": "flow", "id": 99}]), "not a published flow"),
    (lambda d: d["stages"][3].update(items=[{"kind": "package", "id": 99}]), "not a runnable package"),
    (lambda d: d["stages"][3].update(items=[{"kind": "script", "id": 1}]), "unknown item kind"),
    (lambda d: d["stages"][3].update(items=[]), "at least one flow or package"),
    (lambda d: d["stages"][0].update(retry=2), "no automatic retry"),
    (lambda d: d["stages"][4].update(id="auth"), "same id"),
    (lambda d: d.update(stages=[]), "at least one stage"),
])
def test_bad_pipelines_are_refused(change, expect: str) -> None:
    d = copy.deepcopy(EXAMPLE)
    change(d)
    assert expect in msgs(pipeline.validate(d, FLOWS, PKGS))


def test_a_stopped_failure_blocks_what_waits_for_it() -> None:
    on_fail = {s["id"]: s["on_fail"] for s in EXAMPLE["stages"]}
    by = {s["id"]: s for s in EXAMPLE["stages"]}
    assert pipeline.blocked_by(by["movies"], {"auth": "FAILED"}, on_fail) == "auth failed"
    assert pipeline.blocked_by(by["report"], {"movies": "PASSED", "live": "FAILED"}, on_fail) is None  # live carries on
    assert pipeline.blocked_by(by["report"], {"movies": "BLOCKED", "live": "PASSED"}, on_fail) == "movies did not run"


# ---------------------------------------------------------------- API + runner (needs Postgres)

TARGETS = [{"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8", "window_s": 25, "live": False, "expect_audio": True}]
FLOW = {"name": "Plays", "target": "test", "steps": [{"id": "open", "action": "open_app"}, {"id": "watch", "action": "watch_playback"}]}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None) -> TestClient:
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda: copy.deepcopy(TARGETS))
    return TestClient(dash_app)


def published_flow() -> int:
    fid = flowstore.create("test-streams", FLOW)
    flowstore.set_checked(fid, 1, validate(FLOW)[0], [])
    flowstore.publish(fid, 1)
    return fid


def test_run_pins_versions_and_queues_one_job(client: TestClient) -> None:
    fid = published_flow()
    d = {"name": "P", "stages": [stage("a", items=[{"kind": "flow", "id": fid}]), stage("b", "a", items=[{"kind": "flow", "id": fid}])]}
    p = client.post("/api/projects/test-streams/pipelines", json={"definition": d}).json()
    assert p["issues"] == [] and p["depth"] == {"a": 0, "b": 1}
    r = client.post(f"/api/pipelines/{p['id']}/run").json()
    job = jobqueue.recent()[0]
    assert job["kind"] == "pipeline" and worker.command(job["kind"], job["args"])[0][1:] == ["pipeline.py", "--run", str(r["pipeline_run"])]
    run = client.get(f"/api/pipeline-runs/{r['pipeline_run']}").json()
    assert run["definition"]["stages"][0]["items"][0]["version"] == 1 and run["state"] == "queued"


def test_invalid_or_blocked_pipelines_never_queue(client: TestClient) -> None:
    bad = client.post("/api/projects/test-streams/pipelines", json={"definition": {"name": "X", "stages": [stage("a", items=[{"kind": "flow", "id": 42}])]}}).json()
    assert bad["issues"] and client.post(f"/api/pipelines/{bad['id']}/run").status_code == 422
    pid = flowstore.create_pipeline("manorama", {"name": "M", "stages": []})
    assert client.post(f"/api/pipelines/{pid}/run").status_code == 409
    assert jobqueue.recent() == []


def test_runner_blocks_after_a_stopped_failure(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fid = published_flow()
    results = iter(["failed", "passed"])

    async def fake_flow(f: int, ver: int, job_id: int | None) -> dict[str, Any]:
        return {"kind": "flow", "id": f, "version": ver, "name": "Plays", "result": next(results)}
    monkeypatch.setattr(pipeline_cli, "_flow", fake_flow)
    d = {"name": "P", "stages": [stage("a", items=[{"kind": "flow", "id": fid, "version": 1}]),
                                 stage("b", "a", items=[{"kind": "flow", "id": fid, "version": 1}]),
                                 stage("c", items=[{"kind": "flow", "id": fid, "version": 1}])]}
    pid = flowstore.create_pipeline("test-streams", d)
    rid = flowstore.add_pipeline_run(pid, d)
    assert asyncio.run(pipeline_cli.run(rid)) is False
    r = flowstore.pipeline_run(rid)
    assert r["state"] == "failed"
    assert {k: v["state"] for k, v in r["stages"].items()} == {"a": "FAILED", "b": "BLOCKED", "c": "PASSED"}
    assert r["stages"]["b"]["note"] == "a failed"
