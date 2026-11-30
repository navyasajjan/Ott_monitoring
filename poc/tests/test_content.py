"""TC-D1 right title, TC-D2 right length (checks/content.py, pure). Texts are the real ones from the aha
staging player, 2026-11-27 (Aadi Shambhala: title bar says 2h 24m, the staging sample stream is 15 min)."""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.checks.content import duration_result, parse_length, title_result  # noqa: E402


def status(r: dict) -> tuple:
    return r["status"], r["code"]


def test_title_match_ignores_case_and_punctuation() -> None:
    assert status(title_result(["AADI SHAMBHALA"], "Aadi Shambhala")) == ("PASS", None)
    assert status(title_result(["#MayaLO"], "MayaLO")) == ("PASS", None)


def test_wrong_title_needs_two_reads() -> None:
    assert status(title_result(["Bheemla Nayak"], "Aadi Shambhala"))[0] == "INCONCLUSIVE"
    assert status(title_result(["Bheemla Nayak", "Bheemla Nayak"], "Aadi Shambhala")) == ("FAIL", "WRONG_CONTENT")


def test_no_title_or_no_expected_is_never_fail() -> None:
    assert status(title_result([None, None], "Aadi Shambhala"))[0] == "INCONCLUSIVE"
    assert status(title_result(["Aadi Shambhala"], None))[0] == "INCONCLUSIVE"


def test_parse_length_from_app_text() -> None:
    assert parse_length("Action, Horror Thriller • HD • 2h 24m") == 8640
    assert parse_length("38m") == 2280
    assert parse_length("Drama • 1h") == 3600
    assert parse_length("News • Live") is None
    assert parse_length(None) is None


def test_vod_length_within_tolerance_passes() -> None:
    assert status(duration_result(8640 + 100, 8640)) == ("PASS", None)        # inside 2 min
    assert status(duration_result(8640 + 250, 8640)) == ("PASS", None)        # inside 3 % (259 s)


def test_vod_length_mismatch_and_trailer() -> None:
    r = duration_result(900.08, 8640)                                         # aha staging sample stream
    assert status(r) == ("FAIL", "DURATION_MISMATCH") and "likely a trailer" not in r["reason"]
    r = duration_result(150, 8640)
    assert status(r) == ("FAIL", "DURATION_MISMATCH") and "likely a trailer" in r["reason"]


def test_no_expected_length_records_baseline() -> None:
    r = duration_result(900.08, None)
    assert r["status"] == "INCONCLUSIVE" and r["readings"]["duration_s"] == 900.1


def test_live_length_rules() -> None:
    assert status(duration_result(math.inf, None, live=True)) == ("PASS", None)
    assert status(duration_result(60, None, live=True, edge_moved=True)) == ("PASS", None)   # aha live: 60 s window
    assert status(duration_result(60, None, live=True)) == ("WARN", "LIVE_NOT_LIVE")
