"""Ads during playback (checks/ads.py, pure). Samples are 1 s readings like browser.SAMPLE_JS, with "ad": True
while an ad is on screen. Ads in these tests behave like Google IMA / video.js ads: the film's <video> pauses
during the ad, then plays on from where it stopped."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.checks import ads  # noqa: E402


def film(ts: float, t: float, paused: bool = False) -> dict[str, Any]:
    return {"ts": ts, "t": t, "paused": paused, "ended": False, "seek_end": None, "frames": int(t * 25), "ad": False}


def ad(ts: float, t: float = 0.0) -> dict[str, Any]:
    return {**film(ts, t, paused=True), "ad": True}


def run(plan: list[tuple[str, int]], t_film: float = 0.0, start: int = 1) -> list[dict[str, Any]]:
    """Build samples from a plan like [("ad", 6), ("gap", 1), ("film", 20)]. "gap" = between two ads (film
    still paused), "film" = film playing, "stopped" = film paused with no ad (film did not come back),
    "restart" = film plays again from 0."""
    out = [{"ts": float(i)} for i in range(start)]
    ts, t = float(start), t_film
    for kind, n in plan:
        for _ in range(n):
            if kind == "ad":
                out.append(ad(ts, t))
            elif kind in ("gap", "stopped"):
                out.append(film(ts, t, paused=True))
            else:
                if kind == "restart":
                    t, kind = 0.0, "film"
                t += 1
                out.append(film(ts, t))
            ts += 1
    return out


def status(r: dict[str, Any] | None) -> tuple[str, str | None] | None:
    return (r["status"], r["code"]) if r else None


# --------------------------------------------------------------------------- breaks

def test_three_ads_in_a_row_are_one_break() -> None:
    s = run([("ad", 6), ("gap", 1), ("ad", 6), ("gap", 2), ("ad", 6), ("film", 20)])
    b = ads.breaks(s)
    assert len(b) == 1
    assert b[0]["ads"] == 3
    assert b[0]["start"] == 1 and b[0]["end"] == 21


def test_ads_far_apart_are_two_breaks() -> None:
    s = run([("ad", 5), ("film", 20), ("ad", 5), ("film", 20)])
    assert [x["ads"] for x in ads.breaks(s)] == [1, 1]


def test_no_ads_no_breaks() -> None:
    assert ads.breaks(run([("film", 25)])) == []


def test_in_ad_covers_the_grace_after_a_break() -> None:
    b = [{"start": 5.0, "end": 10.0, "ads": 1}]
    assert ads.in_ad(5.0, b) and ads.in_ad(10.0 + ads.AD_GRACE_S, b)
    assert not ads.in_ad(4.0, b) and not ads.in_ad(10.0 + ads.AD_GRACE_S + 1, b)


# --------------------------------------------------------------------------- how long to watch

def test_no_ad_watches_the_normal_window() -> None:
    assert ads.watch_until(run([("film", 10)]), 25) == 25


def test_an_ad_extends_the_window_past_its_end() -> None:
    s = run([("ad", 20)])  # last ad sample is index 20
    assert ads.watch_until(s, 25) == 21 + ads.AD_GAP_S + ads.CONTENT_RESUME_S


def test_a_stuck_ad_stops_at_the_cap() -> None:
    s = run([("ad", 400)])
    assert ads.watch_until(s, 25) == 25 + ads.AD_BREAK_MAX_S + ads.CONTENT_RESUME_S


# --------------------------------------------------------------------------- results

def test_no_ad_gives_no_result() -> None:
    assert ads.ads_result(run([("film", 25)])) is None


def test_preroll_pod_then_film_passes_with_facts() -> None:
    s = run([("ad", 6), ("gap", 1), ("ad", 6), ("gap", 1), ("ad", 6), ("film", 20)])
    r = ads.ads_result(s)
    assert status(r) == ("PASS", None)
    assert r["readings"]["breaks"] == 1 and r["readings"]["ads"] == 3
    assert r["readings"]["first_ad_s"] == 1 and r["readings"]["first_film_s"] == 21


def test_midroll_resumes_where_it_stopped() -> None:
    s = run([("film", 8), ("ad", 10), ("film", 20)])
    assert status(ads.ads_result(s)) == ("PASS", None)


def test_ad_stuck() -> None:
    s = run([("ad", ads.AD_BREAK_MAX_S + 5)])
    r = ads.ads_result(s)
    assert status(r) == ("FAIL", "AD_STUCK")


def test_a_too_long_break_that_ends_is_still_stuck() -> None:
    s = run([("ad", ads.AD_BREAK_MAX_S + 5), ("film", 20)])
    assert status(ads.ads_result(s)) == ("FAIL", "AD_STUCK")


def test_ad_still_playing_at_the_end_but_short_is_inconclusive() -> None:
    assert status(ads.ads_result(run([("film", 5), ("ad", 10)]))) == ("INCONCLUSIVE", None)


def test_film_does_not_come_back_after_the_ad() -> None:
    s = run([("ad", 6), ("stopped", ads.CONTENT_RESUME_S + 3)])
    assert status(ads.ads_result(s)) == ("FAIL", "CONTENT_NOT_RESUMED")


def test_film_does_not_come_back_after_a_midroll() -> None:
    s = run([("film", 8), ("ad", 6), ("stopped", ads.CONTENT_RESUME_S + 3)])
    assert status(ads.ads_result(s)) == ("FAIL", "CONTENT_NOT_RESUMED")


def test_film_restarts_from_zero_after_a_midroll() -> None:
    s = run([("film", 30), ("ad", 6), ("restart", 20)])
    assert status(ads.ads_result(s)) == ("FAIL", "CONTENT_WRONG_POSITION")


def test_film_skips_ahead_after_a_midroll() -> None:
    s = run([("film", 8), ("ad", 6)]) + [film(15.0 + i, 300.0 + i) for i in range(20)]
    assert status(ads.ads_result(s)) == ("FAIL", "CONTENT_WRONG_POSITION")


def test_ad_inside_the_film_stream_moves_film_time_and_is_not_a_skip() -> None:
    # server-side ad in the same <video>: film time runs through the ad, so it lands later - not a fault
    s = run([("film", 8)]) + [{**film(9.0 + i, 9.0 + i), "ad": True} for i in range(10)] \
        + [film(19.0 + i, 19.0 + i) for i in range(20)]
    assert status(ads.ads_result(s)) == ("PASS", None)


def test_ads_on_an_ad_free_plan() -> None:
    s = run([("ad", 6), ("film", 20)])
    assert status(ads.ads_result(s, ad_free=True)) == ("FAIL", "ADS_ON_AD_FREE_PLAN")
    assert ads.ads_result(run([("film", 25)]), ad_free=True) is None  # no ad: nothing to say


def test_stuck_wins_over_other_faults() -> None:
    s = run([("ad", ads.AD_BREAK_MAX_S + 5)])
    assert status(ads.ads_result(s, ad_free=True)) == ("FAIL", "AD_STUCK")


def test_ad_server_requests_are_spotted_and_lookalikes_are_not() -> None:
    from monitor.playback.browser import AD_URL
    for url in ("https://cdn.example.com/ads/preroll.mp4", "https://x.example.com/ad.js",
                "https://pubads.g.doubleclick.net/gampad/ads", "https://imasdk.googleapis.com/js/sdkloader/ima3.js"):
        assert AD_URL.search(url), url
    for url in ("https://cdn.example.com/uploads/poster.jpg", "https://x.example.com/thread-1/seg.ts",
                "https://x.example.com/downloads/a.m4s"):
        assert not AD_URL.search(url), url
