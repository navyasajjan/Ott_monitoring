"""Check every target once, control stream first, one at a time."""

from __future__ import annotations

from typing import Any, Callable

from monitor import config, pause, state
from monitor.checks import account
from monitor.config import state_path
from monitor.detection.rules import Verdict
from monitor.devices import device_of
from monitor.evidence import scrub
from monitor.playback import browser



def result_line(v: Verdict) -> str:
    """One readable line for the run log: PASS / FAIL with why, first picture, stalls (not the raw numbers)."""
    from monitor.detection.rules import summary

    st = v.stats or {}
    start = st.get("start_s")
    bits = ["PASS" if v.ok else f"FAIL: {summary(v)}" if not any(r.startswith("MONITOR_ERROR") for r in v.reasons)
            else f"COULD NOT RUN: {v.reasons[0].partition(':')[2]}"]
    bits.append(f"first picture {start:.1f} s" if isinstance(start, (int, float)) else "no picture")
    stall = st.get("stall_total_s")
    if isinstance(stall, (int, float)):
        bits.append("no stalls" if not stall else f"stalled {stall:.1f} s")
    return " · ".join(bits)

def cron_keys(t: dict[str, Any]) -> tuple[str, str]:
    """check.py / cron (no monitor): the target's count and its account's, apart from every monitor's (D-89)."""
    p, env = config.project_of(t), t.get("env") or "default"
    return f"check:{p}/{env}/cron/{t['name']}", f"account:{p}/{env}"


async def main(names: list[str] | None, alert: bool, want: set[str] | None = None, window_s: int | None = None,
               results: list[dict[str, Any]] | None = None, session: str | None = None, after: int = 2, recovery: bool = True,
               keys: Callable[[dict[str, Any]], tuple[str, str]] | None = None) -> int:
    """Check targets one by one. Returns the number of failing targets. A monitor (D-62) passes the result codes
    of its selected tests (`want`), its playback length and a list that receives one row per checked target."""
    from playwright.async_api import async_playwright

    # an "every target" run (cron, check.py alone) stays web only: Android targets run when named (D-127)
    targets = [t for t in config.load_targets()
               if (t["name"] in names if names else device_of(t) == "web")]
    paused = pause.paused_projects()
    if held := [t["name"] for t in targets if pause.is_paused(config.project_of(t), paused, ask=False)]:
        print(f"skipped, project paused or not active (D-68, D-89): {', '.join(held)}" if paused is not None
              else f"skipped, pause state unknown (database not reachable): {', '.join(held)}")
        targets = [t for t in targets if t["name"] not in held]
    failed = 0
    async with async_playwright() as pw, browser.reuse():  # one Chrome, a fresh context per target (D-78)
        for t in targets:
            print(f"{t['name']} ...")
            if window_s:
                t = {**t, "window_s": window_s}
            if session and config.needs_login(t):  # the monitor's test account (D-69): its session, not the target's
                t = {**t, "state": session}
            try:
                if device_of(t) == "android":  # D-127; every other target plays in Chrome exactly as before
                    from monitor.devices import android

                    v, out = await android.check_target(t, want)
                else:
                    v, out = await browser.check_target(pw, t, want)
            except Exception as e:  # monitor-side crash: report, never count as a channel failure
                print(f"  MONITOR_ERROR {type(e).__name__}: {scrub(str(e))}")
                err = scrub(str(e).splitlines()[0])[:200] if str(e) else ""  # no query strings in the DB (Safety 8)
                v = Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"], {"error": err})
                out = getattr(e, "run_folder", config.RUNS)  # check_once's own folder: its log and result.json
            print(f"  {result_line(v)} · folder {getattr(out, 'name', out)}")  # plain words; every number is in result.json
            if results is not None:
                results.append({"target": t["name"], "ok": v.ok, "reasons": v.reasons, "out": str(out),
                                "error": v.stats.get("error", "")})
            if "SESSION_EXPIRED" in v.reasons:  # BR-003: one account incident, channels BLOCKED, not DOWN
                print("  login expired: skipping channel checks (re-run --login)")
                if life := account.record_expiry(state_path(t), config.RUNS / "session_lifetimes.jsonl"):
                    print(f"  session lifetime: {life['status']} {life['reason']}")  # TC-A3, shadow
                acc = (keys or cron_keys)(t)[1]
                state.update_state(acc, v, out, alert, after, recovery, label=f"login for {config.project_of(t)}",
                                   legacy="account")
                failed += 1
                break
            key, acc = (keys or cron_keys)(t)
            state.update_state(key, v, out, alert, after, recovery, label=t["name"], legacy=t["name"])
            if v.ok:  # a real pass proves the login works: its incident resolves and can alert again
                state.update_state(acc, v, out, alert, after, recovery, label=f"login for {config.project_of(t)}",
                                   legacy="account")
            failed += not v.ok
            if t.get("control") and not v.ok:
                print("  control stream failing: monitor problem, skipping channel checks")
                break
    return failed
