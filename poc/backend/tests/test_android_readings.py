"""Android readings (D-127): dumpsys text -> the web sample shape decide() reads. Texts are real Android 17 output."""

from monitor.devices import device_of
from monitor.devices import readings as r
from monitor.detection.rules import decide

import pytest

SESSION = """MEDIA SESSION SERVICE (dumpsys media_session)
  HeadsetMediaButton com.android.server.telecom/HeadsetMediaButton/1 (userId=0)
    package=com.android.server.telecom
    state=null
  Sessions Stack - have 1 sessions:
    YouTube playerlib com.google.android.youtube/YouTube playerlib/3 (userId=0)
      package=com.google.android.youtube
      active=false
      state=PlaybackState {state=STOPPED(1), position=0, buffered position=0, speed=1.0, updated=57602519, actions=8192, custom actions=[], active item id=-1, error=null}
    demo androidx.media3.demo.main/demo/4 (userId=0)
      package=androidx.media3.demo.main
      state=PlaybackState {state=PLAYING(3), position=12000, buffered position=30000, speed=1.0, updated=100000, actions=0, custom actions=[], active item id=-1, error=null}
"""


def test_session_state_reads_the_apps_own_session():
    st = r.session_state(SESSION, "androidx.media3.demo.main")
    assert st == {"state": 3, "position_ms": 12000, "buffered_ms": 30000, "speed": 1.0, "updated_ms": 100000, "error": None}
    assert r.session_state(SESSION, "com.google.android.youtube")["state"] == r.STOPPED
    assert r.session_state(SESSION, "com.example.none") is None


def test_session_state_reads_old_number_only_format_and_errors():
    old = "  package=a.b\n  state=PlaybackState {state=7, position=5, buffered position=0, speed=0.0, updated=9, actions=0, error=Source error}\n"
    assert r.session_state(old, "a.b") == {"state": 7, "position_ms": 5, "buffered_ms": 0, "speed": 0.0, "updated_ms": 9,
                                           "error": "Source error"}


def test_position_moves_on_only_while_playing():
    st = {"state": r.PLAYING, "position_ms": 12000, "speed": 1.0, "updated_ms": 100000}
    assert r.position_s(st, 102500) == 14.5
    assert r.position_s({**st, "state": r.PAUSED}, 102500) == 12.0
    assert r.position_s({**st, "state": r.BUFFERING}, 102500) == 12.0


def test_frame_times_skips_header_and_unpresented_frames():
    text = "16666666\n1 1000 2\n3 0 4\n5 9223372036854775807 6\n7 2000 8\n\n"
    assert r.frame_times(text) == [1000, 2000]


def test_frame_counter_counts_each_frame_once_across_overlapping_reads():
    c = r.FrameCounter()
    assert c.add([10, 20, 30]) == 3
    assert c.add([20, 30, 40, 50]) == 5  # 20 and 30 were already counted
    assert c.add([40, 50]) == 5  # frozen: nothing new


def test_video_layer_new_and_old_list_formats():
    # real Android 17 lines (2026-12-09): the frames are on the (BLAST) child, named with its #id
    p = "androidx.media3.demo.main/androidx.media3.demo.main.PlayerActivity"
    new = (f"RequestedLayerState{{Background for db39b6b SurfaceView[{p}]#423 parentId=421 relativeParentId=417\n"
           f"RequestedLayerState{{db39b6b SurfaceView[{p}]#421 parentId=420 relativeParentId=417 z=-2}}\n"
           f"RequestedLayerState{{Bounds for - {p}#420 parentId=417}}\n"
           f"RequestedLayerState{{db39b6b SurfaceView[{p}](BLAST)#422 parentId=421}}\n")
    assert r.video_layer(new, "androidx.media3.demo.main") == f"db39b6b SurfaceView[{p}](BLAST)#422"
    assert r.video_layer("SurfaceView - a.b/a.b.Main#0\nStatusBar#0\n", "a.b") == "SurfaceView - a.b/a.b.Main#0"
    assert r.video_layer("StatusBar#0\n", "a.b") is None


def test_sample_shape_matches_the_web():
    st = {"state": r.PLAYING, "position_ms": 3000, "speed": 1.0, "updated_ms": 1000, "error": None}
    s = r.sample(5.0, st, 2000, 24, played=True)
    assert (s["t"], s["paused"], s["ended"], s["rs"], s["err"], s["pf"]) == (4.0, False, False, 4, None, 24)
    assert r.sample(1.0, None, 0, None, played=False) == {"ts": 1.0}
    stopped = r.sample(9.0, {**st, "state": r.STOPPED}, 2000, 24, played=True)
    assert stopped["ended"] and not stopped["paused"]
    err = r.sample(9.0, {**st, "state": r.ERROR, "error": "Source error"}, 2000, 24, played=True)
    assert err["err"] == "PLAYER_ERROR_Source error"


def _run(frames_per_s: int, seconds: int = 20, freeze_from: int | None = None) -> list[dict]:
    out, total = [], 0
    for i in range(seconds):
        frozen = freeze_from is not None and i >= freeze_from
        total += 0 if frozen else frames_per_s
        st = {"state": r.PLAYING, "position_ms": i * 1000, "speed": 1.0, "updated_ms": i * 1000, "error": None}
        out.append(r.sample(float(i + 1), st, i * 1000, total, played=True))
    return out


def test_decide_passes_a_healthy_android_run_and_catches_a_frozen_one():
    assert decide(_run(24), 0.0, None, expect_audio=False).ok
    v = decide(_run(24, freeze_from=8), 0.0, None, expect_audio=False)
    assert "FROZEN" in v.reasons


def test_device_of_defaults_to_web_and_refuses_unknown():
    assert device_of({"name": "x"}) == "web"
    assert device_of({"name": "x", "device": "android"}) == "android"
    with pytest.raises(ValueError):
        device_of({"name": "x", "device": "tv"})


def test_frame_clock_for_apps_without_a_media_session():
    c = r.FrameCounter()
    assert c.clock_s is None and r.sample(1.0, None, 0, None, False, c.clock_s) == {"ts": 1.0}
    c.add([1_000_000_000, 1_500_000_000, 2_000_000_000])
    s = r.sample(2.0, None, 0, c.total, False, c.clock_s)
    assert (s["t"], s["pf"], s["clock"], s["paused"]) == (1.0, 3, "frames", False)
    c.add([2_000_000_000])  # no new frame: the clock stays, so decide() sees a stall
    assert c.clock_s == 1.0


def test_live_position_unknown_uses_the_frame_clock():
    # real Media3 live session (2026-12-09): position -1, speed 0 while PLAYING
    st = {"state": r.PLAYING, "position_ms": -1, "buffered_ms": -1, "speed": 0.0, "updated_ms": 100666242, "error": None}
    s = r.sample(5.0, st, 100667030, 120, played=True, frame_clock=4.8)
    assert (s["t"], s["clock"], s["paused"], s["rs"]) == (4.8, "frames", False, 4)
    assert r.sample(1.0, st, 100667030, None, played=False)["t"] == 0.0  # no frame yet: not started


def test_video_rect_from_the_surfaceflinger_dump():
    name = "db39b6b SurfaceView[androidx.media3.demo.main/androidx.media3.demo.main.PlayerActivity](BLAST)#1078"
    dump = (f"  Layer [1078] {name}\n    visible reason= buffer=46630459932675 frame=73 contentDirty\n"
            "    bounds={0,1010,1492,1080} toDisplayTransform={ scale x=3.3750 y=3.3944  tx=0.0000 ty=1010.0000 }\n"
            "  Layer [81] VRI-ScreenDecorOverlayBottom#81\n    bounds={0,2287,2424,1080}\n")
    assert r.video_rect(dump, name) == {"x": 0, "y": 1010, "w": 1080, "h": 482}
    assert r.video_rect(dump, "other#1") is None
