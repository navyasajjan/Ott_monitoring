"""TC-B1 missing vs unavailable, TC-B2 the app's own error (checks/availability.py, pure). Patterns come
from app_map.yaml; the 'not released' text is the real aha staging dialog (K-Ramp, 2026-11-24)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.checks.availability import app_error_result, availability_result  # noqa: E402
from monitor.playback.player_api import load_app_map  # noqa: E402

APP = load_app_map()
NOT_RELEASED = "This movie not released yet, please stay tuned for the updates\nOK"


def status(r: dict) -> tuple:
    return r["status"], r["code"]


def test_not_released_is_not_available() -> None:
    assert status(availability_result(False, "", NOT_RELEASED, APP)) == ("NOT_AVAILABLE", "not_released")
    assert status(availability_result(False, "Coming Soon", "", APP)) == ("NOT_AVAILABLE", "not_released")


def test_geo_message_is_not_available() -> None:
    assert status(availability_result(False, "", "This title is not available in your region", APP)) \
        == ("NOT_AVAILABLE", "geo")


def test_play_button_passes() -> None:
    assert status(availability_result(True, "Start Watching", "", APP)) == ("PASS", None)


def test_no_play_button_and_no_message_fails() -> None:
    assert status(availability_result(False, "Aadi Shambhala\nShow More", "", APP)) == ("FAIL", "PLAY_MISSING")


def test_unknown_message_is_inconclusive() -> None:
    assert availability_result(False, "", "Something new happened", APP)["status"] == "INCONCLUSIVE"


def test_app_error_with_code() -> None:
    r = app_error_result("Playback failed. Error code: DRM-403\nRetry", APP)
    assert status(r) == ("FAIL", "APP_ERROR:DRM-403") and r["reason"] == "Playback failed. Error code: DRM-403 Retry"


def test_app_error_without_code_and_known_notices() -> None:
    assert status(app_error_result("Something went wrong", APP)) == ("FAIL", "APP_ERROR")
    assert status(app_error_result(NOT_RELEASED, APP)) == ("NOT_AVAILABLE", "not_released")
    assert status(app_error_result("", APP)) == ("PASS", None)
