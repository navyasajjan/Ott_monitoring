"""P1 flow engine: steps run in order, a failure blocks the rest (never "failed"), nothing is retried,
and check.py's built-in Play target flow is made of registered actions."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from monitor.flow import engine
from monitor.playback import browser


@pytest.fixture()
def acts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(engine, "ACTIONS", {})

    @engine.action("ok")
    async def ok(ctx: Any, params: dict[str, Any]) -> None:
        calls.append(f"ok{params.get('n', '')}")

    @engine.action("boom")
    async def boom(ctx: Any, params: dict[str, Any]) -> None:
        calls.append("boom")
        raise TimeoutError("no play button")
    return calls


def run(steps: list[dict[str, Any]]) -> tuple[BaseException | None, list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    t = iter(range(100))
    err = asyncio.run(engine.run_steps(None, steps, records, lambda: float(next(t))))
    return err, records


def test_steps_run_in_order(acts: list[str]) -> None:
    err, recs = run([{"action": "ok", "params": {"n": 1}}, {"action": "ok", "params": {"n": 2}}])
    assert err is None and acts == ["ok1", "ok2"]
    assert [(r["n"], r["id"], r["status"]) for r in recs] == [(1, "s1", "PASSED"), (2, "s2", "PASSED")]
    assert recs[0]["start_s"] < recs[0]["end_s"] <= recs[1]["start_s"]


def test_a_failed_step_blocks_the_rest_and_is_handed_back_once(acts: list[str]) -> None:
    err, recs = run([{"action": "ok"}, {"id": "play", "action": "boom"}, {"action": "ok"}])
    assert isinstance(err, TimeoutError) and acts == ["ok", "boom"]  # tried once: no retry
    assert [r["status"] for r in recs] == ["PASSED", "FAILED", "BLOCKED"]
    assert recs[1]["id"] == "play" and recs[1]["error"] == "TimeoutError: no play button"
    assert "start_s" not in recs[2]  # a blocked step never started


def test_unknown_action_fails_its_step(acts: list[str]) -> None:
    err, recs = run([{"action": "rm -rf"}])
    assert isinstance(err, KeyError) and recs[0]["status"] == "FAILED"


def test_an_action_id_is_registered_once(acts: list[str]) -> None:
    with pytest.raises(ValueError):
        engine.action("ok")(lambda ctx, p: None)  # type: ignore[arg-type,return-value]


def test_play_target_flow_is_registered_actions_in_the_old_order() -> None:
    assert [s["action"] for s in browser.PLAY_TARGET] == [
        "open_app", "dismiss_popups", "start_playback", "watch_playback", "shadow_checks", "screenshot"]
    assert all(s["action"] in engine.ACTIONS for s in browser.PLAY_TARGET)


@pytest.fixture()
def more(acts: list[str]) -> list[str]:
    @engine.action("check")
    async def check(ctx: Any, params: dict[str, Any]) -> dict[str, str]:
        if params.get("bad"):
            raise engine.StepFailed("3 cards shown", "at least 5", "3")
        return {"expected": "at least 5", "actual": "7"}

    @engine.action("unsure")
    async def unsure(ctx: Any, params: dict[str, Any]) -> None:
        raise engine.NotTested("no subtitle track")

    @engine.action("slow")
    async def slow(ctx: Any, params: dict[str, Any]) -> None:
        await asyncio.sleep(5)
    return acts


def test_assertions_record_expected_and_actual(more: list[str]) -> None:
    err, recs = run([{"id": "a", "action": "check"}, {"id": "b", "action": "check", "params": {"bad": True}}])
    assert (recs[0]["expected"], recs[0]["actual"]) == ("at least 5", "7")
    assert recs[1]["status"] == "FAILED" and (recs[1]["expected"], recs[1]["actual"]) == ("at least 5", "3")
    assert isinstance(err, engine.StepFailed)


def test_when_skips_and_continue_goes_on(more: list[str]) -> None:
    err, recs = run([{"id": "a", "action": "check", "params": {"bad": True}, "on_fail": "continue"},
                     {"id": "b", "action": "ok", "when": "a.passed"},
                     {"id": "c", "action": "ok", "when": "a.failed"},
                     {"id": "d", "action": "unsure"},
                     {"id": "e", "action": "ok"}])
    assert [r["status"] for r in recs] == ["FAILED", "SKIPPED", "PASSED", "NOT_TESTED", "PASSED"]
    assert err is not None  # the flow still failed


def test_a_step_time_limit(more: list[str]) -> None:
    err, recs = run([{"id": "a", "action": "slow", "timeout_s": 1}, {"id": "b", "action": "ok"}])
    assert recs[0]["status"] == "FAILED" and recs[0]["actual"] == "timed out" and recs[1]["status"] == "BLOCKED"


def test_failure_evidence_hook_is_called(more: list[str]) -> None:
    class Ctx:
        step_id = ""

        async def on_step_failed(self, sid: str) -> list[str]:
            return [f"fail-{sid}.png"]
    recs: list[dict[str, Any]] = []
    asyncio.run(engine.run_steps(Ctx(), [{"id": "x", "action": "boom"}], recs, lambda: 0.0))
    assert recs[0]["evidence"] == ["fail-x.png"]
