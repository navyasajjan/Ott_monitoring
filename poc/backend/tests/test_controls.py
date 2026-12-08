"""TC-C3 pause / resume / seek (checks/controls.py, pure). Readings look like the aha staging look of
2026-11-27 (15 min sample stream, seek to 50 % = 450 s)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.checks.controls import controls_result  # noqa: E402

GOOD = {"paused": True, "moved_while_paused": 0.0, "moved_after_play": 2.9,
        "seek_target": 450.04, "landed": 450.3, "moved_after_seek": 6.8, "frames_after_seek": 170}


def status(r: dict) -> tuple:
    return r["status"], r["code"]


def test_all_controls_work() -> None:
    assert status(controls_result(GOOD, live=False)) == ("PASS", None)


def test_pause_broken() -> None:
    assert status(controls_result({**GOOD, "paused": False}, False)) == ("FAIL", "PAUSE_BROKEN")
    assert status(controls_result({**GOOD, "moved_while_paused": 3.0}, False)) == ("FAIL", "PAUSE_BROKEN")


def test_resume_broken() -> None:
    assert status(controls_result({**GOOD, "moved_after_play": 0.0}, False)) == ("FAIL", "RESUME_BROKEN")


def test_seek_lands_wrong_or_stalls() -> None:
    assert status(controls_result({**GOOD, "landed": 0.0}, False)) == ("FAIL", "SEEK_BROKEN")
    assert status(controls_result({**GOOD, "moved_after_seek": 0.0}, False)) == ("FAIL", "SEEK_BROKEN")


def test_live_skips_seek() -> None:
    live = {k: GOOD[k] for k in ("paused", "moved_while_paused", "moved_after_play")}
    assert status(controls_result(live, live=True)) == ("PASS", None)


def test_no_video_is_inconclusive() -> None:
    assert controls_result(None, False)["status"] == "INCONCLUSIVE"
