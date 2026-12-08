"""TC-A1 session, TC-A3 session lifetime, TC-A4 plan and entitlement (checks/account.py, pure + files)."""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.checks.account import (  # noqa: E402
    blocked_results, entitlement_result, lifetime_result, mark_login, plan_result, record_expiry, session_result,
)
from monitor.playback.player_api import load_app_map  # noqa: E402

APP = load_app_map()
T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


def status(r: dict) -> tuple:
    return r["status"], r["code"]


def test_session_result() -> None:
    assert status(session_result(True)) == ("PASS", None)
    assert status(session_result(False)) == ("FAIL", "SESSION_EXPIRED")
    assert session_result(None)["status"] == "INCONCLUSIVE"


def test_lifetime_needs_three_earlier_logins() -> None:
    assert lifetime_result([168, 170], 10)["status"] == "INCONCLUSIVE"


def test_lifetime_drop_warns() -> None:
    assert status(lifetime_result([168, 170, 160], 1)) == ("WARN", "SESSION_LIFETIME_DROP")
    assert status(lifetime_result([168, 170, 160], 120)) == ("PASS", None)


def test_record_expiry_once_per_login(tmp_path: Path) -> None:
    state, hist = tmp_path / "state.json", tmp_path / "life.jsonl"
    assert record_expiry(state, hist) is None                     # login start unknown
    for start in (T0, T0 + timedelta(days=8), T0 + timedelta(days=16)):
        mark_login(state, start)
        record_expiry(state, hist, start + timedelta(days=7))
    mark_login(state, T0 + timedelta(days=24))
    r = record_expiry(state, hist, T0 + timedelta(days=24, hours=1))
    assert status(r) == ("WARN", "SESSION_LIFETIME_DROP") and r["readings"]["hours"] == 1.0
    record_expiry(state, hist, T0 + timedelta(days=25))          # found expired again: not counted twice
    assert len(hist.read_text().splitlines()) == 4


def test_plan_line_and_expiry() -> None:
    today = date(2026, 11, 27)
    assert status(plan_result("Active plan: GOLD Annual Plan", APP, today)) == ("PASS", None)
    r = plan_result("Active plan: GOLD Annual Plan\nValid till 30 Nov 2026", APP, today)
    assert status(r) == ("WARN", "PLAN_EXPIRING") and r["readings"]["ends"] == "2026-11-30"
    assert status(plan_result("Active plan: GOLD\nExpires on 01/11/2026", APP, today)) == ("BLOCKED", "ACCOUNT_EXPIRED")
    assert plan_result("Profiles", APP, today)["status"] == "INCONCLUSIVE"


def test_entitlement() -> None:
    premium = {"title": "Premium film"}
    assert entitlement_result(None, None, None, APP)["status"] == "BLOCKED"
    assert status(entitlement_result(premium, "Subscribe to watch", None, APP)) == ("FAIL", "ENTITLEMENT_BROKEN")
    assert status(entitlement_result(premium, "Start Watching", False, APP)) == ("FAIL", "ENTITLEMENT_BROKEN")
    assert status(entitlement_result(premium, "Start Watching", True, APP)) == ("PASS", None)
    assert entitlement_result(premium, None, None, APP)["status"] == "INCONCLUSIVE"


def test_blocked_tests_are_never_fail() -> None:
    assert {r["status"] for r in blocked_results()} == {"BLOCKED"}
