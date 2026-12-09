"""Detection rules: thresholds, decide() (PASS/FAIL from samples + ffmpeg numbers), stall notes,
the plain-English summary. Pure: no browser, no files."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from monitor.checks import ads


# Thresholds (PRD-02). Change them only together with tests/test_decide.py.
START_TIMEOUT_S = 15
LIVE_START_TIMEOUT_S = 30  # live TV (D-105): Tv9 usually shows its first picture in 11-13 s, once in ~24 s

PLAY_WAIT_S = 20  # aha play button: 16 of 210 sweep titles timed out at 10 s (P0-2, PRD-15)

STALL_MAX_S = 3

STALL_MAX_RATIO = 0.05  # of the mid-playback time only

STARTUP_STALL_S = 5  # a stall that begins this soon after the first frame is a start-up stall (D-85): it fails when
                     # one, or all of them together, last longer than STALL_MAX_S; it is not counted in the 5 % ratio

MOVING_S = 0.05  # currentTime must advance more than this between 1 s samples to count as playing

LOW_BUFFER_S = 0.5  # stall note: less buffered ahead than this = the player is waiting for data

FROZEN_S = 4

LIVE_FLAT_S = 20

BLACK_S = 4

SILENCE_S = 5

SILENCE_RATIO = 0.8  # silence must cover most of the window: a pause in a film is not an outage (BR-301)
LIVE_ALERT_S = 30  # Live Watcher (D-119): a stop, error or frozen picture lasting this long alerts (and buffering this long)


@dataclass
class Verdict:
    """Outcome of one check."""

    ok: bool
    reasons: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def frame_count(s: dict[str, Any]) -> int | None:
    """rVFC presented frames if the browser supports it, else decoded totalVideoFrames."""
    return s["pf"] if s.get("pf") is not None else s.get("frames")


def stall_notes(samples: list[dict[str, Any]], segs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One note per stall (video time stuck after it had started, not paused): where the video was, how
    far it was buffered, and the segment request the player was waiting for (asked at / done at / bytes),
    so a network stall can be told apart from a player or our-side stall (P0-1). Pure function.

    segs: media segment requests in order, {"file", "start", "end", "bytes"}, times in seconds like ts.
    """
    notes: list[dict[str, Any]] = []
    stalled = False
    for prev, s in zip(samples, samples[1:]):
        flat = ((prev.get("t") or 0) > 0 and s.get("t") is not None and not s.get("paused")
                and not s.get("ended") and 0 <= s["t"] - prev["t"] <= MOVING_S)  # a jump back (seek, live edge) is no stall
        if flat and not stalled:
            ts = s["ts"]
            loading = [r for r in segs if r["start"] <= ts and (r["end"] is None or r["end"] > ts)]
            seg = loading[-1] if loading else None  # newest open; a later request is not what it waited for
            ahead = round(s["be"] - s["t"], 2) if s.get("be") is not None else None
            if ahead is not None and ahead >= LOW_BUFFER_S:
                cause = "player or our side (video buffered but not playing)"
            elif loading:
                cause = "network (buffer empty, segment still downloading)"
            else:
                cause = ("player or source (buffer empty, no segment request in flight: the player did not ask, "
                         "or a live playlist had nothing new)")
            notes.append({"ts": ts, "t": round(s["t"], 2), "buffered_end": s.get("be"), "ahead_s": ahead,
                          "segment": dict(seg) if seg else None, "cause": cause})
        stalled = flat
    return notes


def stall_line(n: dict[str, Any]) -> str:
    """A stall note in plain words, for log.txt."""
    seg = n["segment"]
    asked = (f"segment {seg['file']} asked at {seg['start']:.1f} s, "
             + (f"done at {seg['end']:.1f} s" if seg["end"] is not None else "never finished")
             + (f", {seg['bytes'] // 1000} KB" if seg.get("bytes") else "")) if seg else "no segment request"
    buffered = f"buffered to {n['buffered_end']:.1f} s" if n["buffered_end"] is not None else "buffer unknown"
    return f"stall at {n['ts']:.1f} s: video at {n['t']:.1f} s, {buffered}; {asked} -> {n['cause']}"


def decide(
    samples: list[dict[str, Any]],
    black_s: float,
    silence_s: float | None,
    *,
    live: bool = False,
    expect_audio: bool = True,
    skip_s: float = 0,
    freeze_s: float = 0,
    auth_errors: int = 0,
    dark_s: float = 0,
) -> Verdict:
    """Turn 1 s player samples and ffmpeg detector output into PASS/FAIL.

    Each sample is the SAMPLE_JS result plus "ts" (seconds since load), or
    {"ts": ...} alone when no <video> exists yet. FROZEN uses the rVFC presented-frame
    count ("pf"), falling back to totalVideoFrames ("frames"). A still picture
    (freeze_s, from frame differences) alone only marks stats["suspect"] = ["STATIC_SCENE"], never FAIL (BR-204). black_s is
    black AND motionless; dark_s (black pixels but moving) alone only marks "DARK_SCENE" (D-19).
    auth_errors (401/403 on media or licence) means the login expired: SESSION_EXPIRED and
    stats["blocked"], never a channel failure (PRD BR-003). Samples with "ad": True are an ad on screen:
    it counts as started, and the film rules wait during it and ads.AD_GRACE_S after (checks/ads.py judges
    the ad). Pure function: unit tested.
    """
    reasons: list[str] = []
    errs = [s["err"] for s in samples if s.get("err")]
    brks = ads.breaks(samples)
    started = next((s["ts"] for s in samples if (s.get("t") or 0) > 0 or s.get("ad")), None)
    if any((frame_count(s) or 0) > 0 for s in samples):  # D-105: the first shown frame, not the clock (a live player
        started = next((s["ts"] for s in samples if s.get("ad") or ((s.get("t") or 0) > 0 and (frame_count(s) or 0) > 0)), None)
    limit = LIVE_START_TIMEOUT_S if live else START_TIMEOUT_S  # jumps its clock to the live edge before any picture)
    stats: dict[str, Any] = {"start_s": started, "start_limit_s": limit, "black_s": black_s, "dark_s": dark_s, "silence_s": silence_s,
                             "still_s": freeze_s}

    if auth_errors:  # stalls / errors that follow are symptoms of the expired session
        stats["blocked"] = True
        return Verdict(False, ["SESSION_EXPIRED"], stats)

    if errs:
        reasons.append(f"PLAYER_ERROR:{errs[0]}")
    if started is None or started > limit:
        reasons.append("NO_START")
        return Verdict(False, reasons, stats)

    watched = [s for s in samples if s["ts"] >= started + skip_s and "t" in s]
    stall_max = stall_total = frozen_max = flat_max = 0.0
    startup_total = startup_max = mid_total = 0.0
    if watched:
        prev = watched[0]
        last_move = last_frame = last_edge = prev["ts"]
        for s in watched[1:]:
            if ads.in_ad(s["ts"], brks):  # the ad has the screen: film clocks restart after it
                last_move = last_frame = last_edge = s["ts"]
                prev = s
                continue
            dt = s["ts"] - prev["ts"]
            moving = s["t"] - prev["t"] > MOVING_S
            if moving or s["paused"] or s["ended"]:
                last_move = s["ts"]
            else:
                stall_total += dt
                if last_move - started <= STARTUP_STALL_S:  # when this stall began, not when it was seen
                    startup_total += dt
                    startup_max = max(startup_max, s["ts"] - last_move)
                else:
                    mid_total += dt
            fc, prev_fc = frame_count(s), frame_count(prev)
            if fc is None or fc != prev_fc or not moving:
                last_frame = s["ts"]  # frames only "freeze" while time still advances
            if s["seek_end"] is None or s["seek_end"] != prev["seek_end"]:
                last_edge = s["ts"]
            stall_max = max(stall_max, s["ts"] - last_move)
            frozen_max = max(frozen_max, s["ts"] - last_frame)
            flat_max = max(flat_max, s["ts"] - last_edge)
            prev = s
        mid_span = watched[-1]["ts"] - max(watched[0]["ts"], started + STARTUP_STALL_S)
        stats.update(stall_max_s=stall_max, stall_total_s=stall_total, frozen_s=frozen_max,
                     startup_stall_s=round(startup_total, 2), mid_stall_s=round(mid_total, 2))
        if live:
            stats["live_flat_s"] = round(flat_max, 1)
        startup_bad = startup_max > STALL_MAX_S or startup_total > STALL_MAX_S
        mid_bad = stall_max > STALL_MAX_S or (mid_span > 0 and mid_total / mid_span > STALL_MAX_RATIO and mid_total > 1)
        if startup_bad or mid_bad:
            reasons.append("BUFFERING")
            stats["stall_at_startup"] = startup_bad and not (mid_total and mid_bad)
        if frozen_max >= FROZEN_S:
            reasons.append("FROZEN")
        if live and flat_max >= LIVE_FLAT_S:
            reasons.append("LIVE_STALLED")
        if live and watched[-1]["ended"]:
            reasons.append("LIVE_ENDED")

    if black_s >= BLACK_S:
        reasons.append("BLACK")
    audio = [s["ab"] for s in watched if s.get("ab") is not None and not ads.in_ad(s["ts"], brks)]
    if audio:
        stats["audio_bytes"] = audio[-1]
    # nothing decoded for the whole (long enough) window: no audio track
    no_audio_track = len(audio) >= SILENCE_S and max(audio) == 0
    span = watched[-1]["ts"] - watched[0]["ts"] if watched else 0.0
    silent = silence_s is not None and silence_s >= max(SILENCE_S, SILENCE_RATIO * span)
    if expect_audio and (no_audio_track or silent):
        reasons.append("AUDIO_SILENT")
    # Hard negatives (step 6): look like faults to one detector, but the picture is alive. PASS runs only.
    suspects = [name for name, secs, limit in (("STATIC_SCENE", freeze_s, FROZEN_S), ("DARK_SCENE", dark_s, BLACK_S),
                                               ("SILENT_SCENE", silence_s or 0, SILENCE_S)) if secs >= limit]
    if suspects and not reasons:
        stats["suspect"] = suspects
    return Verdict(not reasons, reasons, stats)


def summary(v: Verdict) -> str:
    """One plain-English line per failure reason with its key number and limit (step 7, no AI)."""
    st = v.stats
    lines = {
        "NO_START": lambda: (f"First picture at {st['start_s']:.1f} s (limit {st.get('start_limit_s', START_TIMEOUT_S)} s)" if st.get("start_s")
                             else f"No picture within {st.get('start_limit_s', START_TIMEOUT_S)} s"),
        "BUFFERING": lambda: (f"Stalled at start-up: {st.get('startup_stall_s', 0):.1f} s in the first {STARTUP_STALL_S} s "
                              f"after the first frame (limit {STALL_MAX_S} s)" if st.get("stall_at_startup") else
                              f"Stalled {st.get('stall_max_s', 0):.1f} s at once (limit {STALL_MAX_S} s), "
                              f"{st.get('stall_total_s', 0):.1f} s in total"),
        "FROZEN": lambda: f"No new frames for {st.get('frozen_s', 0):.1f} s while time ran (limit {FROZEN_S} s)",
        "LIVE_STALLED": lambda: f"Live edge did not move for {st.get('live_flat_s', 0):.1f} s (limit {LIVE_FLAT_S} s)",
        "LIVE_ENDED": lambda: "Live stream ended",
        "BLACK": lambda: f"Black and not moving for {st.get('black_s', 0):.1f} s (limit {BLACK_S} s)",
        "AUDIO_SILENT": lambda: ("No audio decoded: the stream has no audio track" if st.get("audio_bytes") == 0
                                 else f"Silent for {st.get('silence_s') or 0:.1f} s of the window"),
        "SESSION_EXPIRED": lambda: "Media requests refused (401/403): the login may have expired (re-run check.py --login) or this stream is blocked",
    }
    out = []
    for r in v.reasons:
        name, _, detail = r.partition(":")
        if name == "PLAYER_ERROR":
            out.append(f"Player error: {detail}")
        elif name == "MONITOR_ERROR":
            out.append(f"Monitor error ({detail}), not a channel problem")
        else:
            out.append(lines[name]() if name in lines else r)
    text = "; ".join(out)
    if st.get("net_errors"):
        text += f". First network error: {st['net_errors'][0]}"
    return text
