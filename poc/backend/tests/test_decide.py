"""Unit tests for rules.decide(): the PASS/FAIL rules. No browser, no ffmpeg needed."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.detection.media import crop_area, intervals, longest, longest_overlap  # noqa: E402
from monitor.detection.rules import decide, stall_line, stall_notes, summary  # noqa: E402


def play(n: int = 25, start: int = 2, **overrides: Any) -> list[dict[str, Any]]:
    """Healthy 1 s samples: nothing until `start`, then time and frames advance."""
    out: list[dict[str, Any]] = []
    for i in range(n):
        if i < start:
            out.append({"ts": float(i)})
            continue
        k = i - start + 1
        s = {"ts": float(i), "t": float(k), "paused": False, "ended": False, "rs": 4, "err": None,
             "seek_end": None, "frames": k * 25, "h": 720}
        s.update(overrides)
        out.append(s)
    return out


def test_healthy_passes() -> None:
    v = decide(play(), black_s=0, silence_s=0)
    assert v.ok, v.reasons
    assert v.stats["start_s"] == 2


def test_never_starts() -> None:
    v = decide([{"ts": float(i)} for i in range(25)], 0, 0)
    assert v.reasons == ["NO_START"]


def test_starts_too_late() -> None:
    assert "NO_START" in decide(play(start=17), 0, 0).reasons


def test_player_error() -> None:
    s = [{"ts": float(i), "err": "manifestLoadError"} for i in range(25)]
    assert decide(s, 0, 0).reasons == ["PLAYER_ERROR:manifestLoadError", "NO_START"]


def stall(samples: list[dict[str, Any]], frm: int, to: int) -> list[dict[str, Any]]:
    """Freeze currentTime and frames between sample indexes [frm, to)."""
    t, f = samples[frm - 1]["t"], samples[frm - 1]["frames"]
    for s in samples[frm:to]:
        s.update(t=t, frames=f, rs=2)
    for i, s in enumerate(samples[to:]):
        s.update(t=t + i + 1, frames=f + (i + 1) * 25)
    return samples


def test_long_stall_is_buffering() -> None:
    assert "BUFFERING" in decide(stall(play(), 10, 15), 0, 0).reasons


def test_one_second_hiccup_passes() -> None:
    assert decide(stall(play(), 10, 11), 0, 0).ok


def test_paused_is_not_a_stall() -> None:
    s = play()
    for x in s[10:16]:
        x.update(t=9.0, paused=True)
    assert decide(s, 0, 0).ok


def test_frozen_picture_time_advancing() -> None:
    s = play()
    for x in s[8:]:
        x["frames"] = 200
    assert "FROZEN" in decide(s, 0, 0).reasons


def test_no_frame_counter_skips_frozen_rule() -> None:
    assert decide(play(frames=None), 0, 0).ok


def test_live_edge_flat_is_live_stalled() -> None:
    v = decide(play(seek_end=100.0), 0, 0, live=True)
    assert "LIVE_STALLED" in v.reasons


def test_live_edge_moving_passes() -> None:
    s = play()
    for x in s[2:]:
        x["seek_end"] = 100 + x["ts"]
    assert decide(s, 0, 0, live=True).ok


def test_vod_ignores_live_rules() -> None:
    assert decide(play(seek_end=100.0), 0, 0, live=False).ok


@pytest.mark.parametrize(("black", "ok"), [(3.9, True), (4.0, False)])
def test_black_threshold(black: float, ok: bool) -> None:
    assert decide(play(), black, 0).ok is ok


@pytest.mark.parametrize(("silence", "expect_audio", "ok"),   # 22 s window: limit 0.8 x 22 = 17.6 s
                         [(17.5, True, True), (17.6, True, False), (20, False, True), (None, True, True)])
def test_silence(silence: float | None, expect_audio: bool, ok: bool) -> None:
    assert decide(play(), 0, silence, expect_audio=expect_audio).ok is ok


@pytest.mark.parametrize(("silence", "ok"), [(4.9, True), (5.0, False)])
def test_silence_floor_in_a_short_window(silence: float, ok: bool) -> None:
    assert decide(play(n=8), 0, silence).ok is ok   # 5 s window: the 5 s SILENCE_S floor applies


def test_skip_s_ignores_intro_stall() -> None:
    s = stall(play(), 3, 8)  # 5 s stall right after start, during a pre-roll
    assert not decide(s, 0, 0).ok
    assert decide(s, 0, 0, skip_s=6).ok


def test_longest_parses_closed_and_open_periods() -> None:
    log = ("[blackdetect] black_start:1 black_end:3 black_duration:2\n"
           "[silencedetect] silence_start: 2.5\n[silencedetect] silence_end: 4 | silence_duration: 1.5\n"
           "[silencedetect] silence_start: 10\n")
    assert longest(log, "black", 25) == 2
    assert longest(log, "silence", 25) == 15  # open period runs to clip end


# --- BR-001 / D-12: retry once only for public test streams, never platform pages ---

@pytest.mark.parametrize("target, retries", [
    ({"name": "lab", "kind": "hls"}, True),
    ({"name": "drm-lab", "kind": "dash"}, True),
    ({"name": "platform", "kind": "page"}, False),
    ({"name": "unknown"}, False),          # no kind: treat as platform (safe default)
])
def test_retry_only_for_test_streams(monkeypatch: pytest.MonkeyPatch, target: dict[str, Any], retries: bool) -> None:
    import asyncio

    from monitor.detection import rules
    from monitor.playback import browser

    calls: list[str] = []

    async def failing_check(pw: Any, t: dict[str, Any], want: Any = None) -> tuple[rules.Verdict, Path]:
        calls.append(t["name"])
        return rules.Verdict(False, ["NO_START"]), Path(".")

    monkeypatch.setattr(browser, "check_once", failing_check)
    v, _ = asyncio.run(browser.check_target(None, target))  # type: ignore[arg-type]
    assert not v.ok
    assert len(calls) == (2 if retries else 1)


# --- BR-204: requestVideoFrameCallback presented frames ("pf") are the primary FROZEN signal ---

def with_pf(samples: list[dict[str, Any]], flat_from: float | None = None) -> list[dict[str, Any]]:
    """Add an rVFC presented-frame counter that advances, or stays flat from `flat_from` on."""
    for s in samples:
        if "t" in s:
            s["pf"] = int(min(s["ts"], flat_from) * 25) if flat_from is not None else int(s["ts"] * 25)
    return samples


def test_rvfc_flat_is_frozen_even_if_decoder_count_moves() -> None:
    v = decide(with_pf(play(), flat_from=10), 0, 0)  # totalVideoFrames keeps moving, nothing presented
    assert v.reasons == ["FROZEN"]


def test_rvfc_moving_beats_flat_decoder_count() -> None:
    v = decide(with_pf(play(frames=500)), 0, 0)      # totalVideoFrames flat, frames still presented
    assert v.ok, v.reasons


def test_still_picture_alone_is_suspect_not_fail() -> None:
    v = decide(with_pf(play()), 0, 0, freeze_s=8)    # static scoreboard: pixels still, frames presented
    assert v.ok, v.reasons
    assert v.stats["suspect"] == ["STATIC_SCENE"]


def test_still_picture_with_flat_frames_is_frozen_without_suspect() -> None:
    v = decide(with_pf(play(), flat_from=10), 0, 0, freeze_s=8)
    assert v.reasons == ["FROZEN"]
    assert "suspect" not in v.stats



# --- no audio track: Chrome's decoded audio byte count ("ab") stays 0 the whole window ---

def test_no_audio_decoded_is_audio_silent() -> None:
    v = decide(play(ab=0), 0, None)                  # Windows: no silencedetect, still caught
    assert v.reasons == ["AUDIO_SILENT"]
    assert v.stats["audio_bytes"] == 0


def test_audio_bytes_moving_or_unknown_passes() -> None:
    assert decide(play(ab=5000), 0, None).ok
    assert decide(play(), 0, None).ok                # browser without the counter: rule skipped


def test_no_audio_ignored_when_target_expects_none() -> None:
    assert decide(play(ab=0), 0, None, expect_audio=False).ok


# --- session expired: 401/403 on media or licence means the account, not the channel ---

def test_auth_errors_are_session_expired_not_a_channel_failure() -> None:
    v = decide(play(t=1.0), 0, 0, auth_errors=2)     # player also stalls, but that is a symptom
    assert v.reasons == ["SESSION_EXPIRED"]
    assert v.stats["blocked"] is True


# --- black detection must not be skipped when the <video> is hidden or 0x0 ---

def test_crop_area_falls_back_to_full_page_for_tiny_video() -> None:
    page = {"x": 0, "y": 0, "w": 1280, "h": 720}
    assert crop_area({"x": 0, "y": 0, "w": 0, "h": 0}, 1280, 720) == page
    assert crop_area({"x": 10, "y": 20, "w": 641, "h": 361}, 1280, 720) == {"x": 10, "y": 20, "w": 640, "h": 360}


def test_session_expired_alerts_the_account_and_skips_channels(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import contextlib

    from monitor import config
    from monitor import runner
    from monitor import state
    from monitor.detection import rules
    from monitor.playback import browser
    import playwright.async_api

    checked: list[str] = []
    recorded: list[str] = []

    async def fake_target(pw: Any, t: dict[str, Any], want: Any = None) -> tuple[rules.Verdict, Path]:
        checked.append(t["name"])
        return rules.Verdict(False, ["SESSION_EXPIRED"], {"blocked": True}), Path(".")

    @contextlib.asynccontextmanager
    async def fake_pw() -> Any:
        yield None

    monkeypatch.setattr(config, "load_targets", lambda: [{"name": "ch1"}, {"name": "ch2"}])
    monkeypatch.setattr(browser, "check_target", fake_target)
    monkeypatch.setattr(state, "update_state", lambda name, *a, **k: recorded.append(name))
    monkeypatch.setattr(playwright.async_api, "async_playwright", fake_pw)
    asyncio.run(runner.main(None, alert=False))
    assert checked == ["ch1"]          # ch2 skipped: no false channel alerts
    assert recorded == ["account:ch1/default"]  # one account incident, the channel is not marked down


def test_no_audio_needs_enough_window_to_judge() -> None:
    v = decide(play(n=17, start=14, ab=0), 0, None)  # starts in time, but only 3 s left to judge
    assert "AUDIO_SILENT" not in v.reasons


@pytest.mark.parametrize("target, counts", [
    ({"kind": "hls"}, False),                         # public test stream: no login, a 403 is not auth
    ({"kind": "dash"}, False),
    ({"kind": "page"}, True),                         # platform page: login by default (BR-1108)
    ({"kind": "hls", "auth": "required"}, True),      # lab stream that simulates a login
    ({"kind": "page", "auth": "none"}, False),        # free platform content
])
def test_auth_errors_only_count_for_targets_with_a_login(target: dict[str, Any], counts: bool) -> None:
    from monitor.config import needs_login

    assert needs_login(target) is counts


# --- step 6 hard negatives: BLACK = black AND motionless; black but moving = dark scene ---

LOG = ("[blackdetect@pic @ 0x1] black_start:0 black_end:12.5 black_duration:12.5\n"
       "[blackdetect@still @ 0x2] black_start:6 black_end:9 black_duration:3\n"
       "[blackdetect@still @ 0x2] black_start:20 black_end:30 black_duration:10\n")


def test_intervals_reads_one_named_detector() -> None:
    assert intervals(LOG, "pic") == [(0.0, 12.5)]
    assert intervals(LOG, "still") == [(6.0, 9.0), (20.0, 30.0)]


def test_intervals_reads_ffmpeg_6_lines_without_the_name() -> None:
    # Docker's ffmpeg 6.1 printed this for a black_stream fault and the check said "black 0.0 s" (2026-12-04)
    old = "[blackdetect @ 0x57505c61f1c0] black_start:0.836654 black_end:22.4367 black_duration:21.6\n"
    assert intervals(old, "pic") == intervals(old, "still") == [(0.836654, 22.4367)]


def test_longest_overlap_of_black_and_motionless() -> None:
    assert longest_overlap(intervals(LOG, "pic"), intervals(LOG, "still")) == 3.0
    assert longest_overlap([(0, 5)], [(5, 9)]) == 0.0


def test_dark_but_moving_is_a_dark_scene_not_black() -> None:
    v = decide(play(), black_s=0, silence_s=0, dark_s=12)   # starfield: black pixels, stars moving
    assert v.ok, v.reasons
    assert v.stats["suspect"] == ["DARK_SCENE"]


def test_black_and_motionless_is_black() -> None:
    v = decide(play(), black_s=12, silence_s=0, dark_s=12)
    assert v.reasons == ["BLACK"]
    assert "suspect" not in v.stats


# --- intentional silence (BR-301): a pause in a film is not an audio outage ---

def test_silence_over_the_whole_window_is_audio_silent() -> None:
    v = decide(play(), 0, silence_s=22)              # mute fault: silent from first frame to the end
    assert v.reasons == ["AUDIO_SILENT"]


def test_short_silence_is_a_silent_scene_not_a_failure() -> None:
    v = decide(play(), 0, silence_s=8)               # 8 s pause in a 22 s window
    assert v.ok, v.reasons
    assert v.stats["suspect"] == ["SILENT_SCENE"]


def test_longest_overlap_is_never_negative() -> None:
    assert longest_overlap([(0, 2)], [(5, 9)]) == 0.0      # periods far apart


def test_silent_scene_uses_the_silence_limit() -> None:
    assert "suspect" not in decide(play(), 0, silence_s=4.5).stats   # under SILENCE_S (5 s): nothing to flag


# --------------------------------------------------------------------------- stall notes (P0-1)


def stalled_at_10(buffered_end: float) -> list[dict[str, Any]]:
    """Plays from ts 2, then video time sticks at 9 from ts 10 (first flat reading at ts 11), like the Apple CDN stalls."""
    out = play(n=15)
    for s in out[10:]:
        s["t"] = 9.0
    for s in out:
        if "t" in s:
            s["be"] = buffered_end
    return out


def test_stall_with_empty_buffer_and_segment_loading_is_network() -> None:
    segs = [{"file": "seg1.ts", "start": 2.0, "end": 2.5, "bytes": 500_000},
            {"file": "seg2.ts", "start": 9.0, "end": 13.4, "bytes": 480_000}]
    notes = stall_notes(stalled_at_10(buffered_end=9.0), segs)
    assert len(notes) == 1                                  # one note per stall, not one per flat second
    n = notes[0]
    assert (n["ts"], n["t"], n["ahead_s"]) == (11.0, 9.0, 0.0)  # first flat reading
    assert n["segment"]["file"] == "seg2.ts" and n["cause"].startswith("network")
    assert stall_line(n) == ("stall at 11.0 s: video at 9.0 s, buffered to 9.0 s; segment seg2.ts asked at 9.0 s, "
                             "done at 13.4 s, 480 KB -> network (buffer empty, segment still downloading)")


def test_stall_with_video_buffered_is_player_side() -> None:
    notes = stall_notes(stalled_at_10(buffered_end=20.0), [])
    assert notes[0]["ahead_s"] == 11.0 and notes[0]["cause"].startswith("player or our side (video buffered")


def test_stall_with_empty_buffer_and_no_request_is_player_side() -> None:
    segs = [{"file": "seg1.ts", "start": 2.0, "end": 2.5, "bytes": 500_000}]   # finished long before the stall
    n = stall_notes(stalled_at_10(buffered_end=9.0), segs)[0]
    assert n["segment"] is None and "no segment request in flight" in n["cause"]
    assert "no segment request" in stall_line(n)


def test_no_stall_notes_for_waiting_to_start_or_pause() -> None:
    assert stall_notes(play(), []) == []                    # t = 0 before start is the start wait, not a stall
    assert stall_notes(play(paused=True), []) == []


# --------------------------------------------------------------------------- ads (checks/ads.py)
# During an ad (sample "ad": True) and AD_GRACE_S after it, the film rules wait; ads.ads_result judges the ad.

def with_ad(samples: list[dict[str, Any]], frm: int, to: int, **film: Any) -> list[dict[str, Any]]:
    """Mark samples [frm, to) as an ad; film fields (t, paused, ...) set from `film`."""
    for s in samples[frm:to]:
        s.update(ad=True, **film)
    return samples


def test_preroll_ads_longer_than_the_start_limit_are_not_no_start() -> None:
    # three ads (20 s) before the film: the film's own time stays 0 until 22 s
    s = [{"ts": 0.0}, {"ts": 1.0}] + [{"ts": float(i), "t": 0.0, "paused": True, "ended": False, "rs": 4,
                                       "err": None, "seek_end": None, "frames": 0, "h": 720, "ad": True}
                                      for i in range(2, 22)]
    s += [{"ts": float(i), "t": float(i - 21), "paused": False, "ended": False, "rs": 4, "err": None,
           "seek_end": None, "frames": (i - 21) * 25, "h": 720} for i in range(22, 45)]
    v = decide(s, 0, 0)
    assert v.ok, v.reasons
    assert v.stats["start_s"] == 2  # the viewer saw something (the ad) at 2 s


def test_film_time_flat_during_an_ad_is_not_buffering_or_frozen() -> None:
    s = play(40)
    t = s[9]["t"]
    with_ad(s, 10, 20, t=t, frames=s[9]["frames"])  # not paused, just not moving: the ad has the screen
    for i, x in enumerate(s[20:]):
        x.update(t=t + i + 1, frames=s[9]["frames"] + (i + 1) * 25)
    v = decide(s, 0, 0)
    assert v.ok, v.reasons


def test_a_stall_inside_the_grace_after_an_ad_is_ignored_but_a_later_one_is_caught() -> None:
    s = play(40)
    with_ad(s, 10, 15, paused=True)
    assert decide(stall(s, 15, 15 + 3), 0, 0).ok  # 3 s flat right after the ad: player switching back
    s2 = with_ad(play(40), 10, 15, paused=True)
    assert "BUFFERING" in decide(stall(s2, 25, 31), 0, 0).reasons  # well after the ad: a real stall


def test_an_ad_filling_the_window_is_not_audio_silent() -> None:
    s = [{"ts": 0.0}] + [{"ts": float(i), "t": 0.0, "paused": True, "ended": False, "rs": 4, "err": None,
                          "seek_end": None, "frames": 0, "h": 720, "ab": 0, "ad": True} for i in range(1, 25)]
    v = decide(s, 0, 0)
    assert v.ok, v.reasons  # the ad itself is judged by ads.ads_result (AD_STUCK), not by the film rules


# Start-up stalls vs mid-playback buffering (D-85). Started at ts 2: the start-up window is ts 2-7 (STARTUP_STALL_S).
def test_a_short_stall_just_after_start_on_a_short_window_passes() -> None:
    """Docker false alarm (2026-12-04): one ~1-2 s stall at start-up on an 8 s window was 25 % > 5 %."""
    v = decide(stall(play(n=11), 4, 6), 0, 0)
    assert v.ok, v.reasons
    assert v.stats["startup_stall_s"] == 2 and v.stats["mid_stall_s"] == 0


def test_a_long_stall_at_start_up_is_still_buffering() -> None:
    v = decide(stall(play(), 4, 9), 0, 0)
    assert "BUFFERING" in v.reasons and v.stats["startup_stall_s"] == 5


def test_repeated_short_stalls_at_start_up_add_up() -> None:
    v = decide(stall(stall(play(), 3, 5), 6, 8), 0, 0)
    assert "BUFFERING" in v.reasons and v.stats["startup_stall_s"] == 4


def test_repeated_short_stalls_mid_playback_are_still_buffering() -> None:
    v = decide(stall(stall(stall(play(), 10, 11), 14, 15), 18, 19), 0, 0)
    assert "BUFFERING" in v.reasons and v.stats["mid_stall_s"] == 3


def test_a_two_second_stall_mid_playback_is_still_buffering() -> None:
    assert "BUFFERING" in decide(stall(play(), 10, 12), 0, 0).reasons


def test_buffering_summary_says_when_it_stalled() -> None:
    from monitor.detection.rules import summary
    assert "at start-up" in summary(decide(stall(play(), 4, 9), 0, 0))
    assert "at start-up" not in summary(decide(stall(play(), 10, 15), 0, 0))


def test_a_jump_back_in_video_time_is_not_a_stall_note() -> None:
    s = play(n=8)
    s[5].update(t=s[4]["t"] - 3)  # live player jumps back to the edge
    for x in s[6:]:
        x["t"] = s[5]["t"] + (x["ts"] - 5)
    assert stall_notes(s, []) == []


def test_a_stall_with_no_request_in_flight_names_no_later_segment() -> None:
    s = stall(play(n=8), 4, 6)
    later = {"file": "seg9.ts", "start": 6.5, "end": 6.8, "bytes": 1}
    n = stall_notes(s, [later])
    assert n and n[0]["segment"] is None and "no segment request in flight" in n[0]["cause"]


def test_startup_split_blames_the_slow_part() -> None:
    """D-89: a slow first frame is cut into page, DRM (CDM + licence + keys), licence round trip and player."""
    from monitor.playback.browser import startup_split
    tl = {"page_s": 0.3, "asked_s": 0.6, "challenge_s": 0.9, "licence_given_s": 1.4, "keys_loaded_s": 8.4}
    s = startup_split(tl, 13.5)
    assert (s["drm_s"], s["licence_s"], s["player_s"], s["first_frame_s"]) == (7.8, 0.5, 5.1, 13.5)
    assert startup_split({"page_s": 0.4}, 2.4)["player_s"] == 2.0 and "drm_s" not in startup_split({"page_s": 0.4}, 2.4)
    assert "player_s" not in startup_split({"page_s": 0.4}, None)  # never started: no player time to blame


def live_late_picture(picture_at: float = 25.62, end: float = 31) -> list[dict[str, Any]]:
    """runs/20261208-172428_myplex-stag (Tv9 live): the clock jumps to the live edge (48) at 11.37 s while no picture is
    shown (0 frames, readyState 0-1); the first frames come at 25.62 s, then it plays smoothly."""
    out: list[dict[str, Any]] = [{"ts": 6.16}, {"ts": 7.23}]
    ts = 8.28
    while ts < picture_at - 0.5:
        out.append({"ts": round(ts, 2), "t": 48.0 if ts >= 11.37 else 0.0, "paused": False, "ended": False,
                    "rs": 1 if ts >= 15 else 0, "err": None, "seek_end": 42.0, "frames": 0, "pf": 0, "h": 0})
        ts += 1.02
    k = 0
    ts = picture_at
    while ts <= end:
        out.append({"ts": round(ts, 2), "t": 48.6 + k, "paused": False, "ended": False, "rs": 4, "err": None,
                    "seek_end": 60.0 + k, "frames": 20 + 25 * k, "pf": 16 + 25 * k, "h": 720})
        k += 1
        ts += 1.01
    return out


def test_live_starts_at_the_first_shown_frame_not_when_the_clock_jumps_to_the_edge() -> None:
    """Was FAIL BUFFERING 'stalled 13.2 s at start-up, first frame 11.4 s': the wait for the picture is no stall."""
    v = decide(live_late_picture(), 0, 0, live=True, expect_audio=False)
    assert v.ok, v.reasons
    assert v.stats["start_s"] == 25.62 and v.stats["startup_stall_s"] == 0


def test_the_same_late_picture_on_video_on_demand_is_a_slow_start() -> None:
    v = decide(live_late_picture(), 0, 0, live=False, expect_audio=False)
    assert v.reasons == ["NO_START"]
    assert summary(v) == "First picture at 25.6 s (limit 15 s)"


def test_live_over_its_own_start_limit_is_no_start() -> None:
    v = decide(live_late_picture(picture_at=31.5, end=36), 0, 0, live=True, expect_audio=False)
    assert v.reasons == ["NO_START"] and summary(v) == "First picture at 31.5 s (limit 30 s)"
    assert summary(decide([{"ts": float(i)} for i in range(20)], 0, 0, live=True)) == "No picture within 30 s"


def test_without_frame_counts_the_clock_still_marks_the_start() -> None:
    """A browser that reports no frames at all (frames 0 throughout): fall back to currentTime > 0 (before D-105)."""
    v = decide(play(frames=0, pf=None), 0, 0)
    assert v.stats["start_s"] == 2


def test_live_watcher_alert_threshold_is_30_s() -> None:
    """D-119: a Live Watcher problem (stopped, error, frozen, buffering) alerts once it lasts LIVE_ALERT_S."""
    from monitor.detection import rules as r
    from monitor.livewatch import Tracker
    assert r.LIVE_ALERT_S == 30
    tr = Tracker()
    recs = [x for k in range(40) for x in tr.feed(k, None if k else {"t": 0, "pf": 0})]
    assert [x["seconds"] for x in recs if x["type"] == "alert"] == [30.0]
