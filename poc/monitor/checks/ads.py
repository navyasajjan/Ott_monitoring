"""Ads during playback (pre-roll, mid-roll, a pod of several ads in a row). Shadow mode (BR-1503).

Observe: check.SAMPLE_JS marks each 1 s reading "ad": True while any app_map `ad_playing` selector is visible.
While an ad (and AD_GRACE_S after it) has the screen, check.decide() pauses the film rules (start, stall, frozen,
audio), check._watch() keeps watching past the window until the film is back, and black/silence are judged only
after the last ad. Decide: ads_result() (pure) judges the ads themselves.

Not covered yet: ads stitched into a live stream with no on-screen sign (no signal to read; needs the aha
ad look), an ad that starts during the pause/seek check, and ad errors that leave no trace on screen.
"""

from __future__ import annotations

from typing import Any

from monitor.playback.player_api import result

AD_GAP_S = 3           # ads closer than this are one break (a pod: "3 ads in a row" with a short load between)
AD_GRACE_S = 3         # after a break the player may take this long to switch back to the film
AD_BREAK_MAX_S = 120   # a break longer than this is stuck (a pod of 3 x 30 s ads fits)
CONTENT_RESUME_S = 15  # the film must move within this after the break
RESUME_TOL_S = 5       # mid-roll: the film comes back within +-5 s of where it stopped
MOVED_S = 0.5          # film time "moved" between readings


def breaks(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ad breaks: {"start", "end" (ts of the first / last ad reading), "ads" (separate ads in the break)}."""
    out: list[dict[str, Any]] = []
    last_i = -2
    for i, s in enumerate(samples):
        if not s.get("ad"):
            continue
        if out and s["ts"] - out[-1]["end"] <= AD_GAP_S:
            out[-1]["ads"] += i != last_i + 1  # a non-ad reading in between: the next ad of the pod
            out[-1]["end"] = s["ts"]
        else:
            out.append({"start": s["ts"], "end": s["ts"], "ads": 1})
        last_i = i
    return out


def in_ad(ts: float, brks: list[dict[str, Any]]) -> bool:
    """True during a break or its grace time: the film rules wait."""
    return any(b["start"] <= ts <= b["end"] + AD_GRACE_S for b in brks)


def watch_until(samples: list[dict[str, Any]], window_s: int) -> int:
    """How many 1 s readings to take: the normal window, or until CONTENT_RESUME_S after the last ad,
    capped so a stuck ad ends the watch (and is reported as AD_STUCK)."""
    last = max((i for i, s in enumerate(samples) if s.get("ad")), default=None)
    if last is None:
        return window_s
    return min(max(window_s, last + 1 + AD_GAP_S + CONTENT_RESUME_S),
               window_s + AD_BREAK_MAX_S + CONTENT_RESUME_S)


def _back(samples: list[dict[str, Any]], b: dict[str, Any]) -> tuple[str | None, str]:
    """Did the film come back after break b, at the right point? (code or None, reason)."""
    films = [s for s in samples if "t" in s and s.get("t") is not None]
    in_break = [s for s in films if b["start"] <= s["ts"] <= b["end"]]
    before = [s for s in films if s["ts"] < b["start"] and not s.get("ad")]
    after = [s for s in films if b["end"] < s["ts"] <= b["end"] + CONTENT_RESUME_S and not s.get("ad")]
    t_end = in_break[-1]["t"] if in_break else (before[-1]["t"] if before else 0.0)
    prev, moving = t_end, None
    for s in after:
        if abs(s["t"] - prev) > MOVED_S:
            moving = s
            break
        prev = s["t"]
    if moving is None:
        if not films or films[-1]["ts"] < b["end"] + CONTENT_RESUME_S:
            return "", "the watch ended before the film was due back"
        return "CONTENT_NOT_RESUMED", f"film did not play within {CONTENT_RESUME_S} s after the ad break"
    midroll = bool(before) and before[-1]["t"] > RESUME_TOL_S
    same_video = bool(in_break) and in_break[-1]["t"] - in_break[0]["t"] > 1  # ad inside the film stream
    drift = moving["ts"] - b["end"] + RESUME_TOL_S
    if midroll and moving["t"] < t_end - RESUME_TOL_S:
        return "CONTENT_WRONG_POSITION", f"film came back at {moving['t']:.0f} s, it stopped at {t_end:.0f} s"
    if midroll and not same_video and moving["t"] > t_end + drift:
        return "CONTENT_WRONG_POSITION", f"film skipped to {moving['t']:.0f} s, it stopped at {t_end:.0f} s"
    return None, ""


def ads_result(samples: list[dict[str, Any]], ad_free: bool = False) -> dict[str, Any] | None:
    """One result for the ads in a run (pure); None when no ad was seen. First problem wins:
    AD_STUCK, CONTENT_NOT_RESUMED, CONTENT_WRONG_POSITION, ADS_ON_AD_FREE_PLAN (target `ad_free: true`)."""
    brks = breaks(samples)
    if not brks:
        return None
    lengths = [round(b["end"] - b["start"], 1) for b in brks]
    readings = {"breaks": len(brks), "ads": sum(b["ads"] for b in brks), "lengths_s": lengths,
                "first_ad_s": brks[0]["start"],
                "first_film_s": next((s["ts"] for s in samples if not s.get("ad") and (s.get("t") or 0) > 0), None)}
    if max(lengths) > AD_BREAK_MAX_S:
        return result("ads", "FAIL", "AD_STUCK", f"ad break ran {max(lengths):.0f} s (limit {AD_BREAK_MAX_S} s)",
                      readings)
    open_end = samples[-1].get("ad")  # still in an ad when the watch ended
    for b in brks[:-1] if open_end else brks:
        code, why = _back(samples, b)
        if code:
            return result("ads", "FAIL", code, why, readings)
        if code == "":
            return result("ads", "INCONCLUSIVE", None, why, readings)
    if ad_free:
        return result("ads", "FAIL", "ADS_ON_AD_FREE_PLAN", f"{readings['ads']} ad(s) shown on an ad-free plan",
                      readings)
    if open_end:
        return result("ads", "INCONCLUSIVE", None, "an ad was still playing when the watch ended", readings)
    return result("ads", "PASS", None, f"{len(brks)} ad break(s), {readings['ads']} ad(s); the film came back",
                  readings)
