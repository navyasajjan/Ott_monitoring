"""Step 8: score repeated fault runs and a separate healthy set against the PRD-07 gates."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor import alerts  # noqa: E402
from monitor import config  # noqa: E402
from monitor.detection import rules  # noqa: E402
from monitor.faults import runner as faults_runner  # noqa: E402
from monitor.faults import streams  # noqa: E402
from monitor.playback import browser  # noqa: E402
from monitor.faults.cases import caught  # noqa: E402
from monitor.faults.scoring import score  # noqa: E402


def fault(name: str, caught: bool, detect_s: float = 30.0) -> dict:
    return {"case": name, "expect": "BLACK", "caught": caught, "detect_s": detect_s}


def healthy(name: str, ok: bool, lab: bool = True) -> dict:
    return {"case": name, "expect": None, "caught": ok, "detect_s": None, "lab": lab}


def test_catch_rate_and_p95_detection_per_fault() -> None:
    rows = [fault("black_stream", True, d) for d in range(21, 40)] + [fault("black_stream", False, 0)]
    s = score(rows)["faults"]["black_stream"]
    assert (s["runs"], s["caught"], s["rate"]) == (20, 19, 0.95)
    assert s["p95_detect_s"] == 39            # nearest rank over the 19 caught runs (21..39)
    assert s["gate"] is True                  # PRD-07: recall >= 0.90


def test_fault_below_90_percent_fails_the_gate() -> None:
    rows = [fault("x", True)] * 8 + [fault("x", False)] * 2 + [fault("x", True)] * 0
    assert score(rows)["faults"]["x"]["gate"] is False   # 8 / 10 = 0.80


def test_false_fails_per_100_and_false_alerts_need_two_in_a_row() -> None:
    rows = [healthy("a", True)] * 50 + [healthy("b", True)] * 48 + [healthy("a", False), healthy("a", False)]
    h = score(rows)["healthy"]
    assert (h["checks"], h["false_fails"], h["per_100"]) == (100, 2, 2.0)
    assert h["false_alerts"] == 1             # case a failed twice in a row -> 1 DOWN alert
    assert h["gate"] is False                 # PRD-07: <= 1 false FAIL per 100 checks


def test_public_streams_are_scored_apart_from_the_lab() -> None:
    """P0-1: an Apple CDN stall must not count against the lab gate, but is still reported."""
    rows = [healthy("live_none", True)] * 100 + [healthy("target:apple", False, lab=False)] * 2
    s = score(rows)
    assert (s["healthy"]["checks"], s["healthy"]["false_fails"], s["healthy"]["gate"]) == (100, 0, True)
    assert (s["real_world"]["checks"], s["real_world"]["false_fails"], s["real_world"]["false_alerts"]) == (2, 2, 1)


def test_no_clean_lab_runs_means_not_measured_not_failed() -> None:
    """inject.py --repeat 20 alone: the gate is None (not measured), never a false "failed"."""
    s = score([fault("black_stream", True)] * 20 + [healthy("none", True, lab=False)] * 20)
    assert (s["healthy"]["checks"], s["healthy"]["gate"]) == (0, None)
    assert s["real_world"]["gate"] is True


def test_isolated_false_fails_do_not_alert() -> None:
    rows = [healthy("a", False), healthy("a", True), healthy("a", False)] + [healthy("b", True)] * 97
    h = score(rows)["healthy"]
    assert (h["false_fails"], h["false_alerts"]) == (2, 0)


def test_eval_alert_is_sent_before_the_run_folder_is_cleaned(monkeypatch, tmp_path) -> None:
    import asyncio
    import contextlib

    from monitor import alerts
    from monitor import config
    from monitor.detection import rules
    from monitor.faults import runner as faults_runner
    from monitor.faults import streams
    from monitor.playback import browser
    from monitor import alerts
    from monitor import config
    from monitor.detection import rules
    from monitor.faults import runner as faults_runner
    from monitor.faults import streams
    from monitor.playback import browser
    import playwright.async_api

    sent: list[tuple[str, bool]] = []

    async def fake_check(pw, target, hook=None):
        out = tmp_path / f"run{len(sent)}"
        out.mkdir()
        return rules.Verdict(False, ["BLACK"], {"black_s": 7.0}), out

    @contextlib.asynccontextmanager
    async def fake_pw():
        yield None

    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(config, "load_targets", lambda: [{"name": "control", "source": "test"}, {"name": "drm", "source": "test"}])
    monkeypatch.setattr(browser, "check_once", fake_check)
    monkeypatch.setattr(alerts, "slack", lambda text, ev=None: sent.append((text, ev is not None and ev.exists())))
    monkeypatch.setattr(playwright.async_api, "async_playwright", fake_pw)
    monkeypatch.setattr(streams, "live_source", lambda variant="normal": contextlib.nullcontext())  # no real ffmpeg
    asyncio.run(faults_runner.main(["black_stream"], None, alert=True, repeat=2))
    assert [ok for _, ok in sent] == [True, True]          # clip still there when Slack gets it
    asyncio.run(faults_runner.main([], None, alert=True, real=1))
    assert any("`drm`" in text for text, _ in sent)         # real-world target named, not the control


def test_caught_reads_shadow_checks() -> None:
    """PRD-15: subtitle faults are reported by shadow checks, not by the verdict."""
    sub = {"check_type": "subs_load", "status": "FAIL", "code": "SUBS_EMPTY"}
    ok = {"check_type": "subs_load", "status": "PASS", "code": None}
    assert caught(rules.Verdict(True, [], {"checks": [sub]}), "SUBS_EMPTY")
    assert caught(rules.Verdict(False, ["BLACK"]), "BLACK")
    assert not caught(rules.Verdict(True, [], {"checks": [ok]}), "SUBS_EMPTY")
    assert caught(rules.Verdict(True, [], {"checks": [ok]}), None)          # clean: PASS, no shadow FAIL
    assert not caught(rules.Verdict(True, [], {"checks": [sub]}), None)     # clean run with a shadow FAIL
