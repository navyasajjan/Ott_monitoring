"""D-87: a failing test flow alerts by the monitor's rules (after N failures in a row, recovery message), with its own
count per project, environment, flow and target; our own crash is a monitor error, never a DOWN."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from monitor import alerts, config, flowstore
from monitor.cli import runmonitor

TARGET = {"name": "test", "kind": "hls", "source": "test", "url": "https://x/a.m3u8"}


@pytest.fixture()
def sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(TARGET)])
    monkeypatch.setattr(flowstore, "published", lambda fid: {"version": 1, "definition": {"target": "test"}})
    monkeypatch.setattr(flowstore, "run", lambda rid: {"run_id": f"r{rid}", "reasons": []})
    out: list[str] = []
    monkeypatch.setattr(alerts, "slack", lambda msg, ev=None: out.append(msg))
    return out


def flow_result(monkeypatch: pytest.MonkeyPatch, result: str) -> None:
    async def fake(fid: int, ver: int, job: Any, session: Any = None) -> dict[str, Any]:
        return {"kind": "flow", "id": fid, "name": "Home rail", "flow_run": 9, "result": result, "note": "step 2 open_page: 500"}
    monkeypatch.setattr(runmonitor, "run_flow", fake)


def run(env: str = "public", slack: bool = True, after: int = 2) -> dict[str, Any]:
    d = {"project": "test-streams", "environment": {"name": env, "state": "active"},
         "alerts": {"slack": slack, "after": after, "recovery": True}}
    return asyncio.run(runmonitor.run_item({"kind": "flow", "flow": 4}, d, None))


def test_a_flow_failing_twice_in_a_row_alerts_once(sent: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    flow_result(monkeypatch, "failed")
    assert run()["state"] == "FAILED" and sent == []
    run()
    run()
    assert len(sent) == 1 and "DOWN `flow Home rail on test`" in sent[0]
    flow_result(monkeypatch, "passed")
    run()
    assert len(sent) == 2 and "RESOLVED" in sent[1]


def test_each_project_environment_flow_and_target_has_its_own_count(sent: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    key = runmonitor.flow_key
    d = {"project": "aha", "environment": {"name": "staging"}}
    assert key(d, 4, "chan") == "flow:aha/staging/m-/4/chan"
    assert len({key(d, 4, "chan"), key({**d, "environment": {"name": "production"}}, 4, "chan"),
                key({**d, "project": "manorama"}, 4, "chan"), key(d, 5, "chan"), key(d, 4, "other"),
                key({**d, "monitor": 9}, 4, "chan")}) == 6
    flow_result(monkeypatch, "failed")
    run()
    assert set(json.loads(config.STATE_FILE.read_text())) == {"_monitor", "flow:test-streams/public/m-/4/test"}  # never the check's "test"


def test_our_crash_in_a_flow_is_a_monitor_error_not_down(sent: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    flow_result(monkeypatch, "error")
    run(after=1)
    assert len(sent) == 1 and "MONITOR ERROR" in sent[0] and "DOWN" not in sent[0].split("MONITOR ERROR")[0]


def test_alerts_off_sends_and_counts_nothing(sent: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    flow_result(monkeypatch, "failed")
    run(slack=False, after=1)
    assert sent == [] and not config.STATE_FILE.exists()
