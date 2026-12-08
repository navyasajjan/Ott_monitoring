"""Dashboard API: reads runs/ correctly, never serves secrets, kill switch and labels work."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, sweep, worker  # noqa: E402
from api.app import app as dash_app  # noqa: E402
from api.services import readers  # noqa: E402

SECRET = "sk-TOP-SECRET-123"


def make_run(runs: Path, name: str, ok: bool, reasons: list[str], stats: dict | None = None) -> str:
    d = runs / name
    d.mkdir(parents=True)
    (d / "result.json").write_text(json.dumps({"ok": ok, "reasons": reasons, "stats": stats or {"start_s": 2.0}}))
    (d / "samples.json").write_text(json.dumps([{"t": 0, "ts": 0.3, "frames": 0}, {"t": 1, "ts": 25.4, "frames": 30}]))
    (d / "shot.png").write_bytes(b"png")
    (d / "cookies.txt").write_text(SECRET)  # not an evidence file: must never be served
    return name


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "state.json").write_text(SECRET)
    (tmp_path / ".env").write_text(f"SLACK_TOKEN={SECRET}")
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda: [{"name": "chan", "kind": "page", "url": f"https://x/live?token={SECRET}"}, {"name": "test", "kind": "hls", "url": "https://x/a.m3u8"}])
    return TestClient(dash_app, headers={"X-Monitor-Request": "1"})  # the dashboard UI sends it (D-84)


def test_sweep_results(client: TestClient) -> None:
    assert client.get("/api/sweep").json() == {"total": 0, "checked": 0, "counts": {}, "items": [], "window_s": 20}
    runs = config.RUNS
    (runs / "catalog-myplex.json").write_text(json.dumps(
        [{"id": "1", "type": "movie"}, {"id": "2", "type": "trailer"}, {"id": "3", "type": "tvSeries"}]))
    (runs / "sweep").mkdir()
    (runs / "sweep" / "results.jsonl").write_text(
        '{"id": "1", "type": "movie", "result": "FAIL", "reason": "frozen", "at": "2026-11-24T10:00:00"}\n'
        'broken line\n'
        '{"id": "2", "type": "trailer", "result": "NOT_AVAILABLE", "reason": "not released yet", "at": "2026-11-24T10:01:00"}\n')
    s = client.get("/api/sweep").json()
    assert s["total"] == 2 and s["checked"] == 2  # tvSeries is not swept
    assert s["counts"] == {"movie": {"FAIL": 1}, "trailer": {"NOT_AVAILABLE": 1}}
    assert [i["id"] for i in s["items"]] == ["2", "1"]  # newest first


def test_empty_runs_folder_works(client: TestClient) -> None:
    o = client.get("/api/overview").json()
    assert o["runs"] == [] and o["incidents"] == [] and "lab" not in o
    assert o["status"]["state"] == "idle"


def test_run_record_uses_check_summary(client: TestClient) -> None:
    make_run(config.RUNS, "20261123-100000_chan", False, ["FROZEN"], {"frozen_s": 6.2})
    r = client.get("/api/runs/20261123-100000_chan").json()
    assert r["result"] == "FAIL" and r["target"] == "chan"
    assert r["lines"] == ["No new frames for 6.2 s while time ran (limit 4 s)"]
    assert r["duration_s"] == 25.4 and "cookies.txt" not in r["files"]


@pytest.mark.parametrize(("ok", "reasons", "stats", "word"), [
    (True, [], {}, "PASS"),
    (True, [], {"suspect": ["STATIC_SCENE"]}, "WARN"),
    (False, ["BLACK"], {}, "FAIL"),
    (False, ["SESSION_EXPIRED", "NO_START"], {}, "BLOCKED"),
    (False, ["MONITOR_ERROR:TimeoutError"], {}, "MONITOR_ERROR"),
])
def test_result_word(ok: bool, reasons: list[str], stats: dict, word: str) -> None:
    assert readers.result_word(ok, reasons, stats) == word


def test_incident_opens_after_two_fails_and_closes_on_pass(client: TestClient) -> None:
    make_run(config.RUNS, "20261123-100000_chan", False, ["BLACK"])
    assert client.get("/api/overview").json()["incidents"] == []  # one fail is not an incident
    make_run(config.RUNS, "20261123-101500_chan", False, ["BLACK"])
    inc = client.get("/api/overview").json()["incidents"]
    assert len(inc) == 1 and inc[0]["open"] and len(inc[0]["runs"]) == 2
    make_run(config.RUNS, "20261123-103000_chan", True, [])
    inc = client.get("/api/overview").json()["incidents"]
    assert not inc[0]["open"] and inc[0]["ended_at"] == "2026-11-23T10:30:00"


@pytest.mark.parametrize("path", [
    "/evidence/../.env", "/evidence/..%2F.env", "/evidence/20261123-100000_chan/..%2F..%2F.env",
    "/evidence/20261123-100000_chan/cookies.txt", "/evidence/20261123-100000_chan/state.json",
    "/evidence/state.json/x", "/evidence/..%2Fruns/state.json", "/api/runs/..%2F.env", "/.env", "/runs/state.json",
])
def test_no_path_reaches_secrets(client: TestClient, path: str) -> None:
    make_run(config.RUNS, "20261123-100000_chan", True, [])
    r = client.get(path)
    assert SECRET not in r.text
    # 404, or the app's own page for unknown non-API paths (hash routing): never the file itself
    assert r.status_code == 404 or (not r.url.path.startswith(("/api/", "/evidence/")) and '<div id="root">' in r.text)


def test_evidence_file_served(client: TestClient) -> None:
    make_run(config.RUNS, "20261123-100000_chan", True, [])
    assert client.get("/evidence/20261123-100000_chan/shot.png").content == b"png"


def test_no_response_contains_secrets(client: TestClient) -> None:
    run = make_run(config.RUNS, "20261123-100000_chan", True, [])
    for path in ("/api/overview", "/api/status", f"/api/runs/{run}"):
        assert SECRET not in client.get(path).text, path


def test_pause_and_resume_use_the_kill_switch(client: TestClient) -> None:
    assert client.post("/api/control/pause").json()["state"] == "paused"
    assert (config.RUNS / "PAUSE").exists()
    assert client.post("/api/control/resume").json()["state"] == "idle"
    assert not (config.RUNS / "PAUSE").exists()
    actions = [json.loads(x)["action"] for x in (config.RUNS / "audit.jsonl").read_text().splitlines()]
    assert actions == ["pause", "resume"]
    assert client.post("/api/control/delete-everything").status_code == 404


def test_label_saved_and_read_back(client: TestClient) -> None:
    run = make_run(config.RUNS, "20261123-100000_chan", False, ["BLACK"])
    assert client.post(f"/api/runs/{run}/label", json={"label": "false"}).status_code == 200
    assert client.get(f"/api/runs/{run}").json()["label"] == "false"
    assert client.post(f"/api/runs/{run}/label", json={"label": "drop table"}).status_code == 400
    assert client.post("/api/runs/..%2Fx/label", json={"label": "real"}).status_code in (404, 405)


def test_basic_auth_when_configured(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DASHBOARD_USER", "ops")
    monkeypatch.setenv("DASHBOARD_PASSWORD", "pw")
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", auth=("ops", "pw")).status_code == 200


def test_bad_label_lines_are_skipped(client: TestClient) -> None:
    run = make_run(config.RUNS, "20261123-100000_chan", False, ["BLACK"])
    (config.RUNS / "labels.jsonl").write_text('[1]\n{"run_id": 5}\nnot json\n{"run_id": "%s", "label": "real"}\n' % run)
    assert client.get("/api/overview").status_code == 200
    assert client.get(f"/api/runs/{run}").json()["label"] == "real"


def sweep_row(runs: Path, item: str, title: str, result: str) -> None:
    (runs / "sweep").mkdir(exist_ok=True)
    with (runs / "sweep" / "results.jsonl").open("a") as f:
        f.write(json.dumps({"id": item, "title": title, "type": "movie", "result": result, "at": "2026-11-24T10:00:00"}) + "\n")


def test_every_run_is_shown_with_its_source_and_title(client: TestClient) -> None:
    runs = config.RUNS
    make_run(runs, "20261123-100000_test", True, [])                 # public test stream
    make_run(runs, "20261123-100100_lab-live", False, ["BLACK"])     # fault lab (local live lab)
    fault = make_run(runs, "20261123-100150_test", False, ["NO_START"])  # browser-side fault on a test stream
    (runs / fault / "fault.json").write_text(json.dumps({"case": "block_playlist", "expect": "NO_START"}))
    make_run(runs, "20261123-100200_chan", True, [])                 # platform page
    make_run(runs, "20261124-100300_sweep-178520", True, [])         # catalogue sweep, played
    make_run(runs, "20261124-100400_sweep-170025", False, ["NO_START"])  # catalogue sweep, not released
    sweep_row(runs, "178520", "#Viral Prapancham", "PASS")
    sweep_row(runs, "170025", "#MENTOO", "NOT_AVAILABLE")
    o = client.get("/api/overview").json()
    assert [t["id"] for t in o["targets"]] == ["chan"]  # target tiles: platform only
    got = {r["id"][16:] if r["source"] != "fault" else r["title"]: (r["source"], r["title"], r["result"]) for r in o["runs"]}
    assert got["sweep-178520"] == ("sweep", "#Viral Prapancham", "PASS")
    assert got["sweep-170025"] == ("sweep", "#MENTOO", "NOT_AVAILABLE")  # grey, not FAIL
    assert got["chan"] == ("platform", "chan", "PASS")
    assert got["test"] == ("test", "test", "PASS")
    assert got["Fault: block playlist"] == ("fault", "Fault: block playlist", "FAIL")
    assert got["Fault: live lab"][0] == "fault"
    old_lab = next(r for r in o["runs"] if r["target"] == "lab-live")
    assert old_lab["summary"].startswith("Fault test (case not recorded)")  # no marker: never claim "expected PASS"
    marked = next(r for r in o["runs"] if r["title"] == "Fault: block playlist")
    assert marked["summary"].startswith("Fault test, expected NO_START")
    assert len(o["runs"]) == 6


def test_test_and_fault_runs_never_count(client: TestClient) -> None:
    from datetime import datetime
    runs, day = config.RUNS, datetime.now().strftime("%Y%m%d")
    for i in range(3):  # failing 3 times in a row would be an incident for a counted source
        make_run(runs, f"{day}-00{i}000_test", False, ["BLACK"])
        make_run(runs, f"{day}-00{i}100_lab-live", False, ["MONITOR_ERROR:Timeout"])
    o = client.get("/api/overview").json()
    assert o["incidents"] == [] and o["health"]["runs_today"] == 0 and o["health"]["monitor_errors"] == 0
    for i in range(2):  # sweep runs do count; NOT_AVAILABLE is never a failure
        make_run(runs, f"{day}-00{i}200_sweep-9{i}", False, ["NO_START"])
        sweep_row(runs, f"9{i}", f"Unreleased {i}", "NOT_AVAILABLE")
    o = client.get("/api/overview").json()
    assert o["incidents"] == [] and o["health"]["runs_today"] == 2


def test_login_expired_runs_are_not_a_channel_incident(client: TestClient) -> None:
    for i in range(3):  # BR-003: an expired login is one account problem, not "chan is down"
        make_run(config.RUNS, f"20261124-10{i}000_chan", False, ["SESSION_EXPIRED"])
    o = client.get("/api/overview").json()
    assert [r["result"] for r in o["runs"]] == ["BLOCKED"] * 3 and o["incidents"] == []


def test_live_now_shows_any_source(client: TestClient) -> None:
    runs = config.RUNS
    (runs / ".lock").touch()
    (runs / "catalog-myplex.json").write_text(json.dumps([{"id": "178520", "title": "#Viral Prapancham", "type": "movie"}]))
    (runs / "20261124-120000_sweep-178520").mkdir()  # in progress: no result.json yet
    cur = client.get("/api/status").json()["current"]
    assert cur["source"] == "sweep" and cur["title"] == "#Viral Prapancham"
    (runs / "20261124-120100_lab-live").mkdir()
    assert client.get("/api/status").json()["current"]["source"] == "fault"


def test_run_page_shows_the_check_log(client: TestClient) -> None:
    runs = config.RUNS
    new = make_run(runs, "20261124-100000_chan", True, [])
    (runs / new / "log.txt").write_text("10:00:00  open https://x/live\n10:00:30  verdict: PASS\n", encoding="utf-8")
    old = make_run(runs, "20261124-090000_chan", True, [])
    r = client.get(f"/api/runs/{new}").json()
    assert r["log"] == ["10:00:00  open https://x/live", "10:00:30  verdict: PASS"] and "log.txt" in r["files"]
    o = client.get(f"/api/runs/{old}").json()["log"]  # older run: rebuilt from samples.json
    assert o[0].startswith("(older run") and "video at 1.0 s" in o[2]


def test_sweep_refused_stream_shows_as_fail_not_blocked(client: TestClient) -> None:
    runs = config.RUNS
    (runs / "sweep").mkdir()
    old = make_run(runs, "20261124-090000_sweep-7", False, ["SESSION_EXPIRED"], {"blocked": True})  # logged out, not recorded
    rid = make_run(runs, "20261124-100000_sweep-7", False, ["SESSION_EXPIRED"], {"blocked": True})
    err = make_run(runs, "20261124-110000_sweep-8", False, ["SESSION_EXPIRED"], {"blocked": True})
    (runs / "sweep" / "results.jsonl").write_text(
        json.dumps({"id": "7", "title": "2K", "result": "FAIL", "reason": "stream refused (403 on playlist)", "run": rid}) + "\n"
        + json.dumps({"id": "8", "title": "X", "result": "ERROR", "reason": "can't tell", "run": err}) + "\n")
    o = client.get("/api/overview").json()
    by = {r["id"]: r for r in o["runs"]}
    assert by[rid]["result"] == "FAIL" and by[rid]["summary"] == "Stream refused (403 on playlist)" and by[rid]["title"] == "2K"
    assert by[old]["result"] == "BLOCKED"  # a newer run's row never relabels an older run
    assert by[err]["result"] == "MONITOR_ERROR"  # the UI has no "ERROR" badge; it would crash on it
    assert all(err not in i.get("runs", []) for i in o["incidents"])


# ---------------------------------------------------------------- queue / stop runs from the dashboard (D-48, B2)

SLEEPER = [sys.executable, "-c", "import time; print('item 1 PASS', flush=True); time.sleep(60)"]


@pytest.fixture()
def runner(client: TestClient, monkeypatch: pytest.MonkeyPatch, pg: None):
    monkeypatch.setattr(worker, "command", lambda kind, args: SLEEPER)
    monkeypatch.setattr(sweep, "TARGET", "chan")  # the catalogue target here: project "chan" (no project: line)
    yield client
    client.post("/api/run/stop")


def wait_for(pred, secs: float = 10) -> bool:
    end = time.time() + secs
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.1)
    return False


def work() -> threading.Thread:
    """One worker step in the background, as worker.py would do it."""
    t = threading.Thread(target=worker.run_next, daemon=True)
    t.start()
    return t


def test_commands_are_the_same_as_the_terminal() -> None:
    (live,), (sw,) = worker.command("live", {"project": "aha"}), worker.command("sweep", {"limit": 37, "project": "aha"})
    assert live[1:] == ["-m", "monitor.cli.check", "--target", sweep.TARGET, "--no-alert"]
    assert sw[1:] == ["-m", "monitor.cli.sweep", "--limit", "37"]


def test_start_shows_progress_and_stop_ends_it(runner: TestClient) -> None:
    r = runner.post("/api/run/start", json={"kind": "sweep", "limit": 5, "project": "chan"})
    assert r.status_code == 200 and r.json()["job"]["state"] == "queued" and r.json()["job"]["kind"] == "sweep"
    assert runner.post("/api/run/start", json={"kind": "sweep", "limit": 9, "project": "chan"}).status_code == 409  # one sweep batch at a time
    t = work()
    assert wait_for(lambda: "item 1 PASS" in runner.get("/api/status").json()["job"]["log"])
    (config.RUNS / ".lock").touch()  # what the real check.py/sweep.py hold while running
    assert runner.post("/api/run/stop").json()["job"]["stopping"]
    t.join(20)
    job = runner.get("/api/status").json()["job"]
    assert job["state"] == "aborted" and job["stopped"] and not (config.RUNS / ".lock").exists()
    actions = [json.loads(x)["action"] for x in (config.RUNS / "audit.jsonl").read_text().splitlines()]
    assert actions == ["run-queue", "run-stop"]


def test_start_refused_while_paused_but_queued_while_another_check_runs(runner: TestClient) -> None:
    (config.RUNS / "PAUSE").touch()
    assert runner.post("/api/run/start", json={"kind": "live", "project": "chan"}).status_code == 409
    (config.RUNS / "PAUSE").unlink()
    (config.RUNS / ".lock").touch()  # a cron or terminal run holds the lock
    assert runner.post("/api/run/start", json={"kind": "live", "project": "chan"}).json()["job"]["state"] == "queued"
    assert not worker.run_next()  # waits for the lock
    assert runner.get("/api/status").json()["job"]["state"] == "queued"


def test_bad_start_requests(runner: TestClient) -> None:
    for body in ({"kind": "sweep", "limit": 0}, {"kind": "sweep", "limit": 201}, {"kind": "rm -rf"}):
        assert runner.post("/api/run/start", json=body).status_code == 422
    assert runner.post("/api/run/stop").json()["job"] is None  # nothing to stop is fine


def test_finished_run_reports_exit_code(runner: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "command", lambda kind, args: [sys.executable, "-c", "print('done 3 of 3')"])
    runner.post("/api/run/start", json={"kind": "sweep", "limit": 3, "project": "chan"})
    assert worker.run_next()
    job = runner.get("/api/status").json()["job"]
    assert job["state"] == "done" and job["exit"] == 0 and job["log"][-1] == "done 3 of 3"


def test_status_works_without_the_database(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
    monkeypatch.setattr(sweep, "TARGET", "chan")
    assert client.get("/api/status").json()["job"] is None
    assert client.post("/api/run/start", json={"kind": "live", "project": "chan"}).status_code == 503
