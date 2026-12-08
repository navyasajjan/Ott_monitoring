"""player_api.py decide side: menu text -> readings, and SELECTOR_BROKEN when nothing can be read (P0-4).
Menu lines are the real ones from the aha staging live player, 2026-11-26."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.playback.player_api import load_app_map, menu_readings, tracks_result  # noqa: E402

APP = load_app_map()
QUALITY = ["Video Quality", "Auto", "Recommended", "High", "Up to 1080p", "Medium", "Up to 720p", "Low", "Up to 480p"]


def test_live_menus_no_audio_tracks_and_three_quality_heights() -> None:
    r = menu_readings(["Audio", "No audio tracks available"], [], QUALITY, APP)
    assert r == {"audio": [], "text": [], "heights": [1080, 720, 480], "active_height": None}


def test_vod_menus_list_tracks_and_skip_off() -> None:
    r = menu_readings(["Audio", "Telugu"], ["Subtitles", "Off", "English"], [], APP)
    assert r["audio"] == [{"lang": None, "label": "Telugu"}]
    assert r["text"] == [{"lang": None, "label": "English"}]   # "Off" is a choice, not a subtitle track


def test_api_readings_pass() -> None:
    res = tracks_result({"via": "vhs", "audio": [{"lang": None, "label": "default"}], "text": [],
                         "heights": [1080, 720, 480, 360, 240], "active_height": 480})
    assert (res["check_type"], res["status"], res["code"]) == ("player_api", "PASS", None)
    assert set(res) == {"check_type", "status", "code", "reason", "evidence", "readings"}


def test_nothing_readable_is_selector_broken_never_fail() -> None:
    res = tracks_result({"via": None})
    assert (res["status"], res["code"]) == ("INCONCLUSIVE", "SELECTOR_BROKEN")


def test_app_map_has_every_key_the_code_reads() -> None:
    keys = {"play_button", "not_available", "logged_in", "logged_out", "player_container", "audio_subs_button",
            "quality_button", "audio_panel", "subs_panel", "quality_panel", "panel_close", "menu_empty_texts",
            "quality_height"}
    assert keys <= set(APP)


def test_targets_play_selector_comes_from_app_map() -> None:
    from monitor import config

    aha = next(t for t in config.load_targets() if t["name"] == "myplex-stag")
    assert aha["play_selector"] == APP["play_button"]
    assert not any(t["name"] == "manorama" for t in config.load_targets())  # blocked by Akamai (D-39)
