"""Dashboard API: reads runs/ correctly, never serves secrets, kill switch and labels work."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from dashboard import api  # noqa: E402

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
    monkeypatch.setattr(api, "RUNS", runs)
    monkeypatch.setattr(api.check, "load_targets", lambda: [{"name": "chan", "kind": "hls", "url": f"https://x/a.m3u8?token={SECRET}"}])
    return TestClient(api.app)


def test_empty_runs_folder_works(client: TestClient) -> None:
    o = client.get("/api/overview").json()
    assert o["runs"] == [] and o["incidents"] == [] and o["lab"] is None
    assert o["status"]["state"] == "idle"


def test_run_record_uses_check_summary(client: TestClient) -> None:
    make_run(api.RUNS, "20261123-100000_chan", False, ["FROZEN"], {"frozen_s": 6.2})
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
    assert api.result_word(ok, reasons, stats) == word


def test_incident_opens_after_two_fails_and_closes_on_pass(client: TestClient) -> None:
    make_run(api.RUNS, "20261123-100000_chan", False, ["BLACK"])
    assert client.get("/api/overview").json()["incidents"] == []  # one fail is not an incident
    make_run(api.RUNS, "20261123-101500_chan", False, ["BLACK"])
    inc = client.get("/api/overview").json()["incidents"]
    assert len(inc) == 1 and inc[0]["open"] and len(inc[0]["runs"]) == 2
    make_run(api.RUNS, "20261123-103000_chan", True, [])
    inc = client.get("/api/overview").json()["incidents"]
    assert not inc[0]["open"] and inc[0]["ended_at"] == "2026-11-23T10:30:00"


@pytest.mark.parametrize("path", [
    "/evidence/../.env", "/evidence/..%2F.env", "/evidence/20261123-100000_chan/..%2F..%2F.env",
    "/evidence/20261123-100000_chan/cookies.txt", "/evidence/20261123-100000_chan/state.json",
    "/evidence/state.json/x", "/evidence/..%2Fruns/state.json", "/api/runs/..%2F.env", "/.env", "/runs/state.json",
])
def test_no_path_reaches_secrets(client: TestClient, path: str) -> None:
    make_run(api.RUNS, "20261123-100000_chan", True, [])
    r = client.get(path)
    assert SECRET not in r.text
    # 404, or the app's own page for unknown non-API paths (hash routing): never the file itself
    assert r.status_code == 404 or (not r.url.path.startswith(("/api/", "/evidence/")) and '<div id="root">' in r.text)


def test_evidence_file_served(client: TestClient) -> None:
    make_run(api.RUNS, "20261123-100000_chan", True, [])
    assert client.get("/evidence/20261123-100000_chan/shot.png").content == b"png"


def test_no_response_contains_secrets(client: TestClient) -> None:
    run = make_run(api.RUNS, "20261123-100000_chan", True, [])
    for path in ("/api/overview", "/api/status", f"/api/runs/{run}"):
        assert SECRET not in client.get(path).text, path


def test_pause_and_resume_use_the_kill_switch(client: TestClient) -> None:
    assert client.post("/api/control/pause").json()["state"] == "paused"
    assert (api.RUNS / "PAUSE").exists()
    assert client.post("/api/control/resume").json()["state"] == "idle"
    assert not (api.RUNS / "PAUSE").exists()
    actions = [json.loads(x)["action"] for x in (api.RUNS / "audit.jsonl").read_text().splitlines()]
    assert actions == ["pause", "resume"]
    assert client.post("/api/control/delete-everything").status_code == 404


def test_label_saved_and_read_back(client: TestClient) -> None:
    run = make_run(api.RUNS, "20261123-100000_chan", False, ["BLACK"])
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
    run = make_run(api.RUNS, "20261123-100000_chan", False, ["BLACK"])
    (api.RUNS / "labels.jsonl").write_text('[1]\n{"run_id": 5}\nnot json\n{"run_id": "%s", "label": "real"}\n' % run)
    assert client.get("/api/overview").status_code == 200
    assert client.get(f"/api/runs/{run}").json()["label"] == "real"
