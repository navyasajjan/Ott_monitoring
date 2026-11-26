"""Step 8: score repeated fault runs and a separate healthy set against the PRD-07 gates."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inject import score  # noqa: E402


def fault(name: str, caught: bool, detect_s: float = 30.0) -> dict:
    return {"case": name, "expect": "BLACK", "caught": caught, "detect_s": detect_s}


def healthy(name: str, ok: bool) -> dict:
    return {"case": name, "expect": None, "caught": ok, "detect_s": None}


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


def test_isolated_false_fails_do_not_alert() -> None:
    rows = [healthy("a", False), healthy("a", True), healthy("a", False)] + [healthy("b", True)] * 97
    h = score(rows)["healthy"]
    assert (h["false_fails"], h["false_alerts"]) == (2, 0)


def test_eval_alert_is_sent_before_the_run_folder_is_cleaned(monkeypatch, tmp_path) -> None:
    import asyncio
    import contextlib

    import check
    import inject
    import playwright.async_api

    sent: list[tuple[str, bool]] = []

    async def fake_check(pw, target, hook=None):
        out = tmp_path / f"run{len(sent)}"
        out.mkdir()
        return check.Verdict(False, ["BLACK"], {"black_s": 7.0}), out

    @contextlib.asynccontextmanager
    async def fake_pw():
        yield None

    monkeypatch.setattr(check, "RUNS", tmp_path)
    monkeypatch.setattr(check, "load_targets", lambda: [{"name": "control", "source": "test"}, {"name": "drm", "source": "test"}])
    monkeypatch.setattr(check, "check_once", fake_check)
    monkeypatch.setattr(check, "slack", lambda text, ev=None: sent.append((text, ev is not None and ev.exists())))
    monkeypatch.setattr(playwright.async_api, "async_playwright", fake_pw)
    monkeypatch.setattr(inject, "live_source", lambda variant="normal": contextlib.nullcontext())  # no real ffmpeg
    asyncio.run(inject.main(["black_stream"], None, alert=True, repeat=2))
    assert [ok for _, ok in sent] == [True, True]          # clip still there when Slack gets it
    asyncio.run(inject.main([], None, alert=True, healthy=1))
    assert any("`drm`" in text for text, _ in sent)         # healthy target named, not the control
