"""Check every target once, control stream first, one at a time."""

from __future__ import annotations

from typing import Any, Callable

from monitor import config, pause, state
from monitor.checks import account
from monitor.config import state_path
from monitor.detection.rules import Verdict
from monitor.evidence import scrub
from monitor.playback import browser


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

    targets = [t for t in config.load_targets() if not names or t["name"] in names]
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
                v, out = await browser.check_target(pw, t, want)
            except Exception as e:  # monitor-side crash: report, never count as a channel failure
                print(f"  MONITOR_ERROR {type(e).__name__}: {scrub(str(e))}")
                err = scrub(str(e).splitlines()[0])[:200] if str(e) else ""  # no query strings in the DB (Safety 8)
                v = Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"], {"error": err})
                out = getattr(e, "run_folder", config.RUNS)  # check_once's own folder: its log and result.json
            print(f"  {'PASS' if v.ok else 'FAIL'} {v.reasons} {v.stats}  -> {out}")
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
