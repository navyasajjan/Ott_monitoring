"""The test registry (Phase 1, D-51): every test the dashboard offers, with its honest status and the
result codes the engine uses for it. A test is not separate code: one playback produces every code at
once, and a test's result for a run is read from that run's codes.

status: built (alerts), shadow (checked, no alert yet), partial (some cases), none (not built), blocked (not allowed / not possible).
"""

from __future__ import annotations

import re
from typing import Any

RUNNABLE = ("built", "shadow", "partial")


def _t(name: str, category: str, status: str, codes: str = "", note: str = "", measure: str = "") -> dict[str, Any]:
    return {"id": re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"), "name": name, "category": category,
            "status": status, "codes": codes.split() if codes else [], "measure": measure, "note": note}


TESTS: list[dict[str, Any]] = [
    _t("Login availability", "Authentication", "none", note="Login is done by a person (OTP)"),
    _t("OTP authentication", "Authentication", "blocked", note="Rule 7: a person types the OTP; never automated"),
    _t("Session persistence", "Authentication", "built", "SESSION_EXPIRED SESSION_LIFETIME_DROP"),
    _t("Subscription entitlement", "Authentication", "built", "PLAN_EXPIRING ACCOUNT_EXPIRED"),
    _t("Premium content access", "Authentication", "built", "ENTITLEMENT_BROKEN"),
    _t("VOD playback", "Playback", "built", "NO_START PLAYER_ERROR"),
    _t("Startup time", "Playback", "built", "NO_START", measure="start_s", note="Time to first frame on every run"),
    _t("Buffering detection", "Playback", "built", "BUFFERING"),
    _t("Freeze detection", "Playback", "built", "FROZEN"),
    _t("Unexpected termination", "Playback", "partial", "LIVE_ENDED PLAYER_ERROR"),
    _t("Pause and resume", "Playback", "built", "PAUSE_BROKEN RESUME_BROKEN"),
    _t("Seek validation", "Playback", "built", "SEEK_BROKEN"),
    _t("Missing audio", "Audio & Video", "built", "AUDIO_SILENT"),
    _t("Black screen", "Audio & Video", "built", "BLACK"),
    _t("Audio language switching", "Audio & Video", "none"),
    _t("Video resolution", "Audio & Video", "none"),
    _t("AV synchronization", "Audio & Video", "none"),
    _t("Unexpected silence", "Audio & Video", "built", "AUDIO_SILENT"),
    _t("Incorrect content playback", "Content Validation", "built", "WRONG_CONTENT"),
    _t("Missing content", "Content Validation", "built", "NOT_AVAILABLE PLAY_MISSING"),
    _t("Subtitle availability", "Content Validation", "built", "SUBS_NOT_REQUESTED SUBS_NOT_LOADING SUBS_EMPTY", note="Not yet proven on aha"),
    _t("Subtitle switching", "Content Validation", "partial", "SUBS_WRONG_LANG SUBS_STUCK_ON SUBS_MENU_MISMATCH"),
    _t("Subtitle rendering", "Content Validation", "built", "SUBS_NOT_RENDERED SUBS_OUT_OF_SYNC SUBS_FROZEN SUBS_BAD_TIMING", note="Not yet proven on aha"),
    _t("Content metadata", "Content Validation", "partial", "DURATION_MISMATCH"),
    _t("Channel availability", "Live TV & Sports", "built", "NO_START NOT_AVAILABLE"),
    _t("Stream continuity", "Live TV & Sports", "built", "LIVE_STALLED"),
    _t("Live edge latency", "Live TV & Sports", "built", "LIVE_NOT_LIVE"),
    _t("Channel switching", "Live TV & Sports", "none"),
    _t("Event availability", "Live TV & Sports", "none"),
    _t("Pre-roll detection", "Advertisements", "shadow", "AD_STUCK", note="Ad breaks are counted; no alert yet"),
    _t("Mid-roll detection", "Advertisements", "shadow", "AD_STUCK", note="Ad breaks are counted; no alert yet"),
    _t("Content resumption", "Advertisements", "shadow", "CONTENT_NOT_RESUMED CONTENT_WRONG_POSITION"),
    _t("Ad failure", "Advertisements", "shadow", "AD_STUCK"),
    _t("Ad-free entitlement", "Advertisements", "shadow", "ADS_ON_AD_FREE_PLAN"),
    _t("API availability", "API & DRM", "none"),
    _t("API latency", "API & DRM", "none"),
    _t("Manifest availability", "API & DRM", "partial", "NO_START", note="Seen as NO_START"),
    _t("Segment download", "API & DRM", "partial", "BUFFERING", note="Seen as BUFFERING"),
    _t("Widevine errors", "API & DRM", "partial", "PLAYER_ERROR", note="DRM system recorded per run"),
    _t("PlayReady errors", "API & DRM", "blocked", note="Chrome has no PlayReady"),
    _t("Network timeout", "API & DRM", "partial", "NO_START BUFFERING"),
    _t("Homepage availability", "UI & Navigation", "none"),
    _t("Banner visibility", "UI & Navigation", "none"),
    _t("Banner redirection", "UI & Navigation", "none"),
    _t("Search", "UI & Navigation", "none"),
    _t("Category browsing", "UI & Navigation", "partial", "NOT_AVAILABLE", note="The catalogue sweep reads categories"),
    _t("Content details", "UI & Navigation", "partial", "APP_ERROR NOT_AVAILABLE", note="Availability check reads the details page"),
]

# Ready-made packages: (name, test ids or a category, preferred targets: platform first, else test streams)
DEFAULTS: list[tuple[str, list[str]]] = [
    ("Daily smoke", ["vod-playback", "startup-time", "buffering-detection", "freeze-detection", "missing-audio",
                     "black-screen", "channel-availability", "stream-continuity", "live-edge-latency", "session-persistence"]),
    ("Playback", ["Playback"]), ("Audio & video", ["Audio & Video"]), ("Live TV", ["Live TV & Sports"]),
    ("Content", ["Content Validation"]), ("Ads (shadow)", ["Advertisements"]), ("Account", ["Authentication"]),
]


def by_id() -> dict[str, dict[str, Any]]:
    return {t["id"]: t for t in TESTS}


def expand(items: list[str]) -> list[str]:
    """Test ids and category names -> runnable test ids, in registry order."""
    return [t["id"] for t in TESTS if t["status"] in RUNNABLE and (t["id"] in items or t["category"] in items)]


def codes_for(ids: list[str]) -> set[str]:
    """The result codes the selected tests own (D-62): what a monitor's check runs and fails on."""
    return {c for t in TESTS if t["id"] in ids and t["status"] in RUNNABLE for c in t["codes"]}


def results_for(ids: list[str], codes: set[str]) -> dict[str, str]:
    """Each selected test's own result for one run: FAIL / CLEAR (no problem found) / NOT_RUN (not built)."""
    tests = by_id()
    return {i: test_result(tests[i], codes) for i in ids if i in tests}


def run_codes(result: dict[str, Any]) -> set[str]:
    """Every code a run raised: its verdict reasons ('MONITOR_ERROR:Timeout' -> MONITOR_ERROR) and shadow check codes."""
    codes = {str(r).split(":")[0] for r in result.get("reasons", [])}
    checks = (result.get("stats") or {}).get("checks") or []
    return codes | {c["code"] for c in checks if isinstance(c, dict) and c.get("code")}


def test_result(test: dict[str, Any], codes: set[str]) -> str:
    """FAIL if the run raised one of the test's codes, CLEAR if not. Never PASS: a missing code is not proof."""
    if test["status"] not in RUNNABLE:
        return "NOT_RUN"
    return "FAIL" if codes & set(test["codes"]) else "CLEAR"
