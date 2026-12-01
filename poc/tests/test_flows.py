"""P1: test definitions, the validator, the Action Library and the flow lifecycle
(create -> validate -> trial run -> publish -> package run), without a browser."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, flowstore, jobqueue, worker  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402
from monitor.flow.engine import SPECS  # noqa: E402
from monitor.flow.validate import validate  # noqa: E402

TARGETS = [{"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8?token=abc", "window_s": 25,
            "live": False, "expect_audio": True},
           {"name": "chan", "kind": "page", "project": "aha", "url": "https://site.example/live/x", "window_s": 25,
            "live": True, "expect_audio": True, "state": "secrets/none.json", "auth": "none"}]

GOOD = {"name": "Stream plays", "objective": "The test stream starts and plays", "target": "test",
        "steps": [{"id": "open", "action": "open_app"},
                  {"id": "watch", "action": "watch_playback", "params": {"window_s": 10}},
                  {"id": "shot", "action": "screenshot"}]}

PAGE = {"name": "Movies page", "target": "chan",
        "steps": [{"id": "open", "action": "open_app"},
                  {"id": "go", "action": "navigate", "params": {"to": "movies"}},
                  {"id": "cards", "action": "assert_visible", "params": {"element": "content_card", "min": 3}},
                  {"id": "err", "action": "assert_no_app_error", "when": "cards.passed", "on_fail": "continue"}]}


@pytest.fixture(autouse=True)
def targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "load_targets", lambda: copy.deepcopy(TARGETS))


def msgs(issues: list[dict]) -> str:
    return " | ".join(f"{i['step']}:{i['field']}:{i['message']}" for i in issues)


# ---------------------------------------------------------------- validator

def test_good_flows_are_valid_and_get_their_defaults() -> None:
    clean, issues = validate(GOOD)
    assert issues == [], msgs(issues)
    watch = clean["steps"][1]
    assert watch["params"]["window_s"] == 10 and "BLACK" in watch["params"]["fail_on"]  # default: every problem fails it
    clean, issues = validate(PAGE)
    assert issues == [], msgs(issues)
    assert clean["steps"][2]["params"] == {"element": "content_card", "min": 3, "timeout_s": 15}


@pytest.mark.parametrize("change, expect", [
    (lambda d: d["steps"].append({"id": "x", "action": "rm_rf"}), "unknown action"),
    (lambda d: d["steps"].append({"id": "x", "action": "shadow_checks"}), "unknown action"),  # internal, not offered
    (lambda d: d["steps"].insert(0, {"id": "w0", "action": "watch_playback"}), "open the app first"),
    (lambda d: d["steps"].append({"id": "nav", "action": "navigate", "params": {"to": "movies"}}), "not supported on test"),
    (lambda d: d["steps"].append({"id": "w2", "action": "watch_playback"}), "one playback per flow"),
    (lambda d: d["steps"][1].update(retry=2), "no automatic retry"),
    (lambda d: d["steps"][1].update(when="shot.passed"), "must be an earlier step"),
    (lambda d: d["steps"][2].update(id="open"), "same id as step 1"),
    (lambda d: d["steps"][1]["params"].update(window_s=9999), "less than or equal to 300"),
    (lambda d: d["steps"][1]["params"].update(fail_on=["MADE_UP"]), "params.fail_on"),
    (lambda d: d.update(target="nope"), "not in targets.yaml"),
])
def test_bad_flows_are_refused_with_a_reason(change, expect: str) -> None:
    d = copy.deepcopy(GOOD)
    change(d)
    _, issues = validate(d)
    assert expect in msgs(issues), msgs(issues)


@pytest.mark.parametrize("change, expect", [
    (lambda d: d["steps"][2]["params"].update(element="sign_out_button"), "not in the app map"),
    (lambda d: d["steps"][1]["params"].update(to="admin"), "not in the app map"),
    (lambda d: d["steps"].append({"id": "t", "action": "fill_text", "params": {"element": "search_box", "text": "my password"}}),
     "never type login"),
    (lambda d: d["steps"][2].pop("params"), "params.element"),
])
def test_page_flows_only_use_mapped_names_and_safe_text(change, expect: str) -> None:
    d = copy.deepcopy(PAGE)
    change(d)
    _, issues = validate(d)
    assert expect in msgs(issues), msgs(issues)


def test_publishing_needs_a_checking_step() -> None:
    d = {"name": "Only clicks", "target": "test", "steps": [{"id": "open", "action": "open_app"}, {"id": "s", "action": "screenshot"}]}
    assert validate(d)[1] == []
    assert "checking step" in msgs(validate(d, publish=True)[1])


def test_every_offered_action_describes_itself() -> None:
    public = [s for s in SPECS.values() if s["public"]]
    assert len(public) >= 15
    for s in public:
        assert s["title"] and s["group"] and s["note"], s["id"]
        assert set(s["kinds"]) <= {"page", "hls", "dash"}


def test_log_lines_get_a_category() -> None:
    assert flowstore.category("HTTP 403 on licence: https://x/l") == "DRM"
    assert flowstore.category("HTTP 404 on playlist: https://x/a.m3u8") == "Network"
    assert flowstore.category("  3.8 s  video at 2.0 s, frames shown 48, ready 4") == "Player"
    assert flowstore.category("go to movies (/movies)") == "Navigation"
    assert flowstore.category("monitor error: TimeoutError: boom") == "Errors"
    assert flowstore.category("something else") == "Execution"
    assert flowstore.category("check apple (hls), flow of 4 steps") == "Execution"
    assert flowstore.category("check controls: PASS - pause and resume work") == "Assertions"


# ---------------------------------------------------------------- API lifecycle (needs Postgres)

@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None) -> TestClient:
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    return TestClient(dash_app)


def test_flow_lifecycle_create_validate_trial_publish(client: TestClient) -> None:
    f = client.post("/api/projects/test-streams/flows", json={"definition": GOOD}).json()
    fid = f["id"]
    assert f["versions"][0]["state"] == "draft"
    assert client.post(f"/api/flows/{fid}/trial").status_code == 409  # validate first
    v = client.post(f"/api/flows/{fid}/validate").json()
    assert v["issues"] == [] and v["flow"]["versions"][0]["state"] == "validated"
    assert client.post(f"/api/flows/{fid}/publish").status_code == 409  # a trial run first
    t = client.post(f"/api/flows/{fid}/trial").json()
    job = jobqueue.recent()[0]
    assert job["kind"] == "flow" and job["args"] == {"flow_runs": [t["flow_run"]]}
    (cmd,) = worker.command(job["kind"], job["args"])
    assert cmd[1:] == ["flow.py", "--run", str(t["flow_run"])]
    run = flowstore.run(t["flow_run"])
    assert run["trial"] and run["snapshot"]["target"]["url"] == "https://x/a.m3u8"  # stored without the query string
    flowstore.finish_run(t["flow_run"], "failed", "20261201-120000_test", ["STEP_FAILED:watch"],
                         [{"n": 1, "id": "open", "action": "open_app", "status": "PASSED"},
                          {"n": 2, "id": "watch", "action": "watch_playback", "status": "FAILED", "expected": "no BUFFERING",
                           "actual": "Stalled 7 s", "error": "playback problem: BUFFERING"},
                          {"n": 3, "id": "shot", "action": "screenshot", "status": "BLOCKED"}],
                         ["12:00:00  open local test player", "12:00:05  HTTP 404 on segment: https://x/1.ts"])
    d = client.get(f"/api/flow-runs/{t['flow_run']}").json()
    assert [s["status"] for s in d["steps"]] == ["PASSED", "FAILED", "BLOCKED"] and d["steps"][1]["actual"] == "Stalled 7 s"
    assert [x["category"] for x in client.get(f"/api/flow-runs/{t['flow_run']}/logs").json()] == ["Navigation", "Network"]
    assert len(client.get(f"/api/flow-runs/{t['flow_run']}/logs", params={"category": "Network"}).json()) == 1
    assert "segment" in client.get(f"/api/flow-runs/{t['flow_run']}/logs.txt").text
    p = client.post(f"/api/flows/{fid}/publish").json()  # a reviewed trial, even a failed one, allows publishing
    assert p["versions"][0]["state"] == "published"
    # saving after publishing starts version 2; version 1 stays as it was
    d2 = {**GOOD, "objective": "changed"}
    s = client.put(f"/api/flows/{fid}", json={"definition": d2}).json()
    assert [(x["version"], x["state"]) for x in s["versions"]] == [(2, "draft"), (1, "published")]
    assert flowstore.published(fid)["definition"]["objective"] == GOOD["objective"]


def test_flow_target_must_belong_to_the_project(client: TestClient) -> None:
    assert client.post("/api/projects/aha/flows", json={"definition": GOOD}).status_code == 422
    assert client.post("/api/projects/nope/flows", json={"definition": GOOD}).status_code == 404


def test_blocked_project_never_runs(client: TestClient) -> None:
    d = {**GOOD}
    fid = flowstore.create("manorama", d)  # e.g. made before the project was blocked
    flowstore.set_checked(fid, 1, validate(d)[0], [])
    r = client.post(f"/api/flows/{fid}/trial")
    assert r.status_code == 409 and "blocked" in r.json()["detail"]


def test_paused_monitor_refuses_trial(client: TestClient) -> None:
    fid = client.post("/api/projects/test-streams/flows", json={"definition": GOOD}).json()["id"]
    client.post(f"/api/flows/{fid}/validate")
    (config.RUNS / "PAUSE").touch()
    assert client.post(f"/api/flows/{fid}/trial").status_code == 409
    assert flowstore.runs(fid) == [] or all(r["job_id"] is None for r in flowstore.runs(fid))


def test_published_flow_in_a_package_runs_after_the_checks(client: TestClient) -> None:
    fid = flowstore.create("test-streams", GOOD)
    flowstore.set_checked(fid, 1, validate(GOOD)[0], [])
    flowstore.publish(fid, 1)
    draft = flowstore.create("test-streams", GOOD)  # never published: not allowed in a package
    bad = client.post("/api/packages", json={"name": "P", "tests": [f"flow:{draft}"]})
    assert bad.status_code == 422
    assert client.post("/api/packages", json={"name": "P", "tests": ["black-screen"]}).status_code == 422  # checks need targets
    p = client.post("/api/packages", json={"name": "P", "tests": ["black-screen", f"flow:{fid}"], "targets": ["test"]}).json()
    client.post(f"/api/packages/{p['id']}/run", json={})
    job = jobqueue.recent()[0]
    check, flows = worker.command(job["kind"], job["args"])
    assert check[1] == "check.py" and flows[1] == "flow.py"
    fr = flowstore.runs(fid)[0]
    assert not fr["trial"] and fr["job_id"] == job["id"]
    flowstore.finish_run(fr["id"], "passed", None, [], [], [])
    ex = client.get(f"/api/executions?package={p['id']}").json()[0]
    assert ex["tests"][f"flow:{fid}"] == {"PASS": 1} and ex["flows"][0]["state"] == "passed"
    flow_only = client.post("/api/packages", json={"name": "F", "tests": [f"flow:{fid}"]}).json()
    client.post(f"/api/packages/{flow_only['id']}/run", json={})
    (only,) = worker.command("package", jobqueue.recent()[0]["args"])
    assert only[1] == "flow.py"


def test_projects_and_actions_for_the_builder(client: TestClient) -> None:
    ps = {p["id"]: p for p in client.get("/api/projects").json()}
    assert ps["aha"]["state"] == "active" and ps["manorama"]["state"] == "blocked"
    assert ps["test-streams"]["targets"] == ["test"] and ps["aha"]["targets"] == ["chan"]
    acts = {a["id"]: a for a in client.get("/api/actions").json()}
    assert "shadow_checks" not in acts and acts["navigate"]["params"]["properties"]["to"]["ref"] == "nav"
    m = client.get("/api/app-map", params={"target": "chan"}).json()
    assert "movies" in m["nav"] and "content_card" in m["elements"]
    assert client.get("/api/app-map", params={"target": "test"}).json()["elements"] == {}
    assert "url" not in json.dumps(m)


def test_flow_screenshots_are_served_and_nothing_else(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs = tmp_path / "runs"
    d = runs / "20261201-120000_test"
    d.mkdir(parents=True)
    for n in ("shot-watch.png", "fail-cards.png", "state.json", "shot-X.png"):
        (d / n).write_bytes(b"x")
    monkeypatch.setattr(config, "RUNS", runs)
    c = TestClient(dash_app)
    assert c.get("/evidence/20261201-120000_test/shot-watch.png").status_code == 200
    assert c.get("/evidence/20261201-120000_test/fail-cards.png").status_code == 200
    for bad in ("state.json", "shot-X.png", "shot-a.png.json", "..%2Fsecrets"):
        assert c.get(f"/evidence/20261201-120000_test/{bad}").status_code == 404, bad
