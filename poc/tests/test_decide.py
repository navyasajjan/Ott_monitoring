"""Unit tests for check.decide(): the PASS/FAIL rules. No browser, no ffmpeg needed."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check import decide, longest  # noqa: E402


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


@pytest.mark.parametrize(("silence", "expect_audio", "ok"),
                         [(4.9, True, True), (5.0, True, False), (20, False, True), (None, True, True)])
def test_silence(silence: float | None, expect_audio: bool, ok: bool) -> None:
    assert decide(play(), 0, silence, expect_audio=expect_audio).ok is ok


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

    import check

    calls: list[str] = []

    async def failing_check(pw: Any, t: dict[str, Any]) -> tuple[check.Verdict, Path]:
        calls.append(t["name"])
        return check.Verdict(False, ["NO_START"]), Path(".")

    monkeypatch.setattr(check, "check_once", failing_check)
    v, _ = asyncio.run(check.check_target(None, target))  # type: ignore[arg-type]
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


def test_freezedetect_alone_is_suspect_not_fail() -> None:
    v = decide(with_pf(play()), 0, 0, freeze_s=8)    # static scoreboard: pixels still, frames presented
    assert v.ok, v.reasons
    assert v.stats["suspect"] == ["STATIC_SCENE"]


def test_freezedetect_with_flat_frames_is_frozen_without_suspect() -> None:
    v = decide(with_pf(play(), flat_from=10), 0, 0, freeze_s=8)
    assert v.reasons == ["FROZEN"]
    assert "suspect" not in v.stats


def test_longest_reads_freezedetect_log() -> None:
    log = ("[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 2.5\n"
           "[freezedetect @ 0x1] lavfi.freezedetect.freeze_duration: 6.25\n"
           "[freezedetect @ 0x1] lavfi.freezedetect.freeze_end: 8.75\n"
           "[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 20\n")
    assert longest(log, "freeze", total=22) == 6.25   # open period at the end is only 2 s
