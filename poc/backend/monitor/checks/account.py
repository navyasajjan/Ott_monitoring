"""A · Account & access (PRD-15 TC-A1 session expiry, TC-A3 session lifetime, TC-A4 subscription).

A1 observe = session_state(): opens My Aha once with the saved login (also used by sweep.py, D-32).
A3: check.py --login writes `logged_in_at` next to the state file; the first time the login is found
expired, the lifetime is added to runs/session_lifetimes.jsonl and judged against the history.
A4: the plan line on My Aha; a premium title is BLOCKED until Tech Ops names one (P0-5).
TC-A2 logout, TC-A5 paywall and TC-A6 OTP login are BLOCKED (need a monitoring / free account, P0-6/7).
"""

from __future__ import annotations

import json
import os
import re
import statistics
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from monitor.playback.player_api import result

LIFETIME_MIN_POINTS = 3     # TC-A3: fewer earlier lifetimes = no baseline yet
LIFETIME_DROP_RATIO = 0.5   # TC-A3: WARN when a login lasted under half the median
PLAN_WARN_DAYS = 7          # TC-A4: WARN PLAN_EXPIRING when the plan ends within 7 days
DATE_FORMATS = ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d")


async def session_state(pw: Any, base: dict[str, Any], state: Path, app: dict[str, Any]) -> bool | None:
    """Observe (TC-A1): is the saved login still good? True: My Aha shows the logged-in text. False: a clear
    logged-out sign (login page or the logged-out picker). None: neither within 15 s, so we can't tell."""
    browser = await pw.chromium.launch(channel=os.getenv("CHROME_CHANNEL", "chrome"), headless=True)
    try:
        ctx = await browser.new_context(storage_state=str(state))
        page = await ctx.new_page()
        try:
            await page.goto(urljoin(base["login_url"], "/my-aha"), wait_until="domcontentloaded")
        except Exception:
            return None
        logged_in, logged_out = page.get_by_text(app["logged_in"]), page.get_by_text(app["logged_out"])
        try:
            await logged_in.or_(logged_out).first.wait_for(timeout=15_000)
        except Exception:  # slow page or unknown layout: only a login-page redirect counts as logged out
            return False if "login" in page.url.lower() else None
        return await logged_in.count() > 0
    finally:
        await browser.close()


def session_result(state: bool | None) -> dict[str, Any]:
    """TC-A1 (pure). Logged out -> FAIL SESSION_EXPIRED (content checks pause, BR-003); can't tell -> INCONCLUSIVE."""
    if state is None:
        return result("session", "INCONCLUSIVE", None, "My Aha showed neither the logged-in nor the logged-out sign",
                      {"logged_in": None})
    if state:
        return result("session", "PASS", None, "logged in", {"logged_in": True})
    return result("session", "FAIL", "SESSION_EXPIRED", "saved login no longer works: re-run --login",
                  {"logged_in": False})


def meta_path(state: Path) -> Path:
    """`logged_in_at` lives next to the state file (no secret in it)."""
    return state.with_name(state.stem + ".meta.json")


def mark_login(state: Path, now: datetime | None = None) -> None:
    """Called after a successful --login: remember when this login started (TC-A3)."""
    meta_path(state).write_text(json.dumps({"logged_in_at": (now or datetime.now(timezone.utc)).isoformat()}),
                                encoding="utf-8")


def record_expiry(state: Path, history: Path, now: datetime | None = None) -> dict[str, Any] | None:
    """The login was just found expired: add its lifetime (hours) to `history` once, return the TC-A3 result.
    None if the login start isn't known (logged in before this was built)."""
    meta = meta_path(state)
    if not meta.exists():
        return None
    started = json.loads(meta.read_text(encoding="utf-8"))["logged_in_at"]
    rows = [json.loads(x) for x in history.read_text(encoding="utf-8").splitlines() if x.strip()] \
        if history.exists() else []
    past = [r["hours"] for r in rows if r["logged_in_at"] != started]
    mine = next((r for r in rows if r["logged_in_at"] == started), None)
    if mine is None:
        hours = round(((now or datetime.now(timezone.utc)) - datetime.fromisoformat(started)).total_seconds() / 3600, 2)
        mine = {"logged_in_at": started, "hours": hours}
        with history.open("a", encoding="utf-8") as f:
            f.write(json.dumps(mine) + "\n")
    return lifetime_result(past, mine["hours"])


def lifetime_result(past_hours: list[float], hours: float) -> dict[str, Any]:
    """TC-A3 (pure). WARN SESSION_LIFETIME_DROP when this login lasted under half the median of earlier ones.
    Fewer than 3 earlier lifetimes -> INCONCLUSIVE (no baseline yet)."""
    readings = {"hours": hours, "earlier": past_hours[-20:]}
    if len(past_hours) < LIFETIME_MIN_POINTS:
        return result("session_lifetime", "INCONCLUSIVE", None,
                      f"login lasted {hours:.1f} h; {len(past_hours)} earlier logins, need {LIFETIME_MIN_POINTS}",
                      readings)
    median = statistics.median(past_hours)
    if hours < LIFETIME_DROP_RATIO * median:
        return result("session_lifetime", "WARN", "SESSION_LIFETIME_DROP",
                      f"login lasted {hours:.1f} h, usual {median:.1f} h", readings)
    return result("session_lifetime", "PASS", None, f"login lasted {hours:.1f} h (usual {median:.1f} h)", readings)


def parse_date(text: str) -> date | None:
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def plan_result(page_text: str, app: dict[str, Any], today: date) -> dict[str, Any]:
    """TC-A4 part 1 (pure): the plan line on My Aha. Plan shown -> PASS; ends within 7 days -> WARN
    PLAN_EXPIRING (so the monitor's own account doesn't lapse); no plan line -> INCONCLUSIVE."""
    m = re.search(re.escape(app["logged_in"]) + r"\s*(.+)", page_text)
    if not m:
        return result("plan", "INCONCLUSIVE", None, "no plan line on My Aha", {"plan": None})
    readings: dict[str, Any] = {"plan": m.group(1).strip()[:80], "ends": None}
    e = re.search(app["plan_expiry"], page_text, re.I)
    ends = parse_date(e.group(1)) if e else None
    if ends is None:
        return result("plan", "PASS", None, f"plan: {readings['plan']} (end date not shown)", readings)
    readings["ends"] = ends.isoformat()
    left = (ends - today).days
    if left < 0:
        return result("plan", "BLOCKED", "ACCOUNT_EXPIRED", f"the monitor's plan ended on {ends}", readings)
    if left < PLAN_WARN_DAYS:
        return result("plan", "WARN", "PLAN_EXPIRING", f"the monitor's plan ends in {left} days ({ends})", readings)
    return result("plan", "PASS", None, f"plan: {readings['plan']}, ends {ends}", readings)


def entitlement_result(premium: dict[str, Any] | None, button_text: str | None, started: bool | None,
                       app: dict[str, Any]) -> dict[str, Any]:
    """TC-A4 part 2 (pure). Premium title shows Play and playback starts -> PASS; shows Subscribe/Upgrade
    or won't start while the plan is active -> FAIL ENTITLEMENT_BROKEN. No premium title configured ->
    BLOCKED (P0-5). Neither button found -> INCONCLUSIVE (selector, BR-1504)."""
    readings = {"title": premium and premium.get("title"), "button": button_text, "started": started}
    if not premium:
        return result("entitlement", "BLOCKED", None, "no premium title configured (P0-5, Tech Ops)", readings)
    if button_text and re.search(app["subscribe_button"], button_text, re.I):
        return result("entitlement", "FAIL", "ENTITLEMENT_BROKEN",
                      f"premium title shows '{button_text}' for a paying account", readings)
    if not button_text:
        return result("entitlement", "INCONCLUSIVE", None, "neither a Play nor a Subscribe button found", readings)
    if started:
        return result("entitlement", "PASS", None, "premium title plays", readings)
    if started is False:
        return result("entitlement", "FAIL", "ENTITLEMENT_BROKEN", "premium title shows Play but won't start",
                      readings)
    return result("entitlement", "INCONCLUSIVE", None, "Play shown, playback not tried", readings)


BLOCKED_TESTS = {  # TC-A2, A5, A6: shown on the dashboard as BLOCKED with their reason, never FAIL
    "logout": "needs a monitoring account with a fixed OTP (P0-7)",
    "paywall": "needs a free (unsubscribed) account (P0-6)",
    "login_otp": "needs a monitoring account with a fixed OTP (P0-7)",
}


def blocked_results() -> list[dict[str, Any]]:
    return [result(name, "BLOCKED", None, why, {}) for name, why in BLOCKED_TESTS.items()]
