"""Phase 1 (D-51): test registry, test packages, package runs and their history."""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor import config, registry, store  # noqa: E402
from monitor.dashboard.app import app as dash_app  # noqa: E402
from monitor.dashboard.services import jobs  # noqa: E402

ENGINE = Path(config.ROOT / "monitor")
TARGETS = [{"name": "chan", "kind": "page", "url": "https://x/live"}, {"name": "test", "kind": "hls", "url": "https://x/a.m3u8"}]


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setattr(config, "RUNS", runs)
    monkeypatch.setattr(config, "load_targets", lambda: TARGETS)
    monkeypatch.setattr(jobs, "JOB", {})
    monkeypatch.setattr(jobs, "package_command", lambda names: [sys.executable, "-c", "import time; time.sleep(60)"])
    c = TestClient(dash_app)
    yield c
    c.post("/api/run/stop")


def make_run(name: str, reasons: list[str], checks: list[dict] | None = None) -> None:
    d = config.RUNS / name
    d.mkdir()
    (d / "result.json").write_text(json.dumps({"ok": not reasons, "reasons": reasons, "stats": {"checks": checks or []}}))


# ---------------------------------------------------------------- registry honesty

def test_every_claimed_code_exists_in_the_engine() -> None:
    src = "\n".join(p.read_text(encoding="utf-8") for p in ENGINE.rglob("*.py"))
    for t in registry.TESTS:
        for code in t["codes"]:
            assert re.search(rf"\b{code}\b", src), f"{t['name']}: {code} is not in the engine"


def test_no_test_is_built_without_a_code() -> None:
    for t in registry.TESTS:
        if t["status"] in ("built", "shadow", "partial"):
            assert t["codes"] or t["measure"], t["name"]
        else:
            assert not t["codes"], t["name"]


def test_test_result_from_a_run() -> None:
    freeze = registry.by_id()["freeze-detection"]
    assert registry.test_result(freeze, {"FROZEN", "BLACK"}) == "FAIL"
    assert registry.test_result(freeze, {"BLACK"}) == "CLEAR"
    assert registry.test_result(registry.by_id()["search"], set()) == "NOT_RUN"  # not built: never "passes"


def test_codes_read_from_reasons_and_shadow_checks() -> None:
    res = {"reasons": ["MONITOR_ERROR:Timeout", "BLACK"], "stats": {"checks": [{"code": "WRONG_CONTENT", "status": "FAIL"}, {"code": None}]}}
    assert registry.run_codes(res) == {"MONITOR_ERROR", "BLACK", "WRONG_CONTENT"}


# ---------------------------------------------------------------- packages

def test_default_packages_are_seeded_once(client: TestClient) -> None:
    first = client.get("/api/packages").json()
    assert {"Daily smoke"} <= {p["name"] for p in first}
    assert all(set(p["targets"]) <= {"chan", "test"} for p in first)  # only targets that exist
    assert len(client.get("/api/packages").json()) == len(first)


def test_create_edit_duplicate_archive(client: TestClient) -> None:
    p = client.post("/api/packages", json={"name": "Mine", "tests": ["freeze-detection", "black-screen"], "targets": ["test"]}).json()
    assert p["tests"] == ["freeze-detection", "black-screen"] and p["targets"] == ["test"]
    p2 = client.put(f"/api/packages/{p['id']}", json={"name": "Mine 2", "tests": ["black-screen"], "targets": ["chan", "test"]}).json()
    assert p2["name"] == "Mine 2" and p2["tests"] == ["black-screen"]
    copy = client.post(f"/api/packages/{p['id']}/duplicate").json()
    assert copy["id"] != p["id"] and copy["name"] == "Mine 2 (copy)" and copy["tests"] == ["black-screen"]
    client.post(f"/api/packages/{p['id']}/archive", json={"archived": True})
    assert next(x for x in client.get("/api/packages").json() if x["id"] == p["id"])["archived"]
    actions = [json.loads(x)["action"] for x in (config.RUNS / "audit.jsonl").read_text().splitlines()]
    assert actions == ["package-create", "package-edit", "package-duplicate", "package-archive"]


@pytest.mark.parametrize("body", [
    {"name": "", "tests": ["black-screen"], "targets": ["test"]},
    {"name": "x", "tests": ["no-such-test"], "targets": ["test"]},
    {"name": "x", "tests": ["search"], "targets": ["test"]},          # not built: can't be put in a package
    {"name": "x", "tests": ["black-screen"], "targets": ["evil; rm -rf /"]},
    {"name": "x", "tests": [], "targets": ["test"]},
])
def test_bad_packages_refused(client: TestClient, body: dict) -> None:
    assert client.post("/api/packages", json=body).status_code == 422


# ---------------------------------------------------------------- package runs

def test_package_command_is_the_terminal_command() -> None:
    assert jobs.package_command(["a", "b"])[1:] == ["check.py", "--target", "a", "--target", "b", "--no-alert"]


def test_run_package_uses_the_one_job_slot(client: TestClient) -> None:
    p = client.post("/api/packages", json={"name": "R", "tests": ["black-screen"], "targets": ["chan", "test"]}).json()
    r = client.post(f"/api/packages/{p['id']}/run", json={"targets": ["test"]})
    assert r.status_code == 200 and r.json()["job"]["kind"] == "package"
    assert client.post(f"/api/packages/{p['id']}/run", json={}).status_code == 409  # one at a time
    assert client.post("/api/run/start", json={"kind": "live"}).status_code == 409
    ex = client.get(f"/api/executions?package={p['id']}").json()
    assert len(ex) == 1 and ex[0]["targets"] == ["test"] and ex[0]["state"] == "running"


def test_run_refused_when_paused_or_target_not_in_package(client: TestClient) -> None:
    p = client.post("/api/packages", json={"name": "R", "tests": ["black-screen"], "targets": ["test"]}).json()
    assert client.post(f"/api/packages/{p['id']}/run", json={"targets": ["chan"]}).status_code == 422
    (config.RUNS / "PAUSE").touch()
    assert client.post(f"/api/packages/{p['id']}/run", json={}).status_code == 409


def test_execution_links_its_runs_and_test_results(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "package_command", lambda names: [sys.executable, "-c", "print('ok')"])
    p = client.post("/api/packages", json={"name": "R", "tests": ["black-screen", "freeze-detection"], "targets": ["chan", "test"]}).json()
    client.post(f"/api/packages/{p['id']}/run", json={})
    time.sleep(1.1)  # run folders are named by the second
    stamp = time.strftime("%Y%m%d-%H%M%S")
    make_run(f"{stamp}_chan", ["BLACK"])
    make_run(f"{stamp}_test", [])
    make_run(f"{stamp}_other", ["FROZEN"])  # not in this package: not part of the execution
    ex = client.get(f"/api/executions?package={p['id']}").json()[0]
    assert sorted(r["target"] for r in ex["runs"]) == ["chan", "test"]
    assert ex["tests"] == {"black-screen": {"FAIL": 1, "CLEAR": 1}, "freeze-detection": {"CLEAR": 2}}


def test_store_survives_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None) -> None:
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(config, "load_targets", lambda: TARGETS)
    pid = store.create("Keep", ["black-screen"], ["test"])
    assert store.get(pid)["name"] == "Keep"  # a new connection reads the same row


def test_package_targets_are_names_only(client: TestClient) -> None:
    rows = client.get("/api/package-targets").json()
    assert [r["id"] for r in rows] == ["chan", "test"] and "url" not in json.dumps(rows)
