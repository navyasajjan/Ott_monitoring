"""TC-F1..F4 + right language (checks/subtitles.py, pure). No browser."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.checks.subtitles import (  # noqa: E402
    file_format, lang_code, language_result, load_result, off_seek_result, parse_ttml, parse_vtt, present_result,
    render_result,
)

VTT = """WEBVTT
X-TIMESTAMP-MAP=MPEGTS:0,LOCAL:00:00:00.000

1
00:00:05.000 --> 00:00:07.500
<i>I will break</i> your legs!

00:00:08.000 --> 00:00:10.000 align:start
Line two
and more

00:00:11.000 --> 00:00:12.000

"""
CUES = parse_vtt(VTT)
TTML = """<?xml version="1.0"?><tt xmlns="http://www.w3.org/ns/ttml"><body><div>
<p begin="00:00:05.000" end="00:00:07.500">Hello <span>there</span></p><p begin="8s" end="10s">Bye</p>
</div></body></tt>"""
TELUGU = "నేను మీ కాళ్ళు విరగ్గొడతాను వెళ్ళిపో ఇక్కడినుండి ఇప్పుడే"
ENGLISH = "I will break your legs, now get out of here right away"


def status(r: dict) -> tuple:
    return r["status"], r["code"]


def test_parse_vtt_times_tags_and_empty_cues() -> None:
    assert CUES == [{"start": 5.0, "end": 7.5, "text": "I will break your legs!"},
                    {"start": 8.0, "end": 10.0, "text": "Line two and more"}]
    assert parse_vtt("1\n00:01:02,500 --> 00:01:03,000\nSRT line\n") == [{"start": 62.5, "end": 63.0, "text": "SRT line"}]


def test_parse_ttml_and_bad_xml() -> None:
    assert parse_ttml(TTML) == [{"start": 5.0, "end": 7.5, "text": "Hello there"}, {"start": 8.0, "end": 10.0, "text": "Bye"}]
    assert parse_ttml("<tt><p") == []


def test_file_format() -> None:
    assert file_format("https://cdn/x/en.vtt", "text/vtt", VTT) == "vtt"
    assert file_format("https://cdn/x/sub", "application/ttml+xml", TTML) == "ttml"
    assert file_format("https://cdn/x/sub.m4s", "video/mp4", "\x00\x00") is None


def test_lang_code() -> None:
    assert [lang_code(x) for x in ("en", "eng", "English", "English (CC)", "Telugu", None)] == \
        ["en", "en", "en", "en", "te", None]


def test_present() -> None:
    en = [{"lang": "en", "label": None}]
    assert status(present_result(en, None, ["en"])) == ("PASS", None)
    assert status(present_result(en, None, ["English", "te"])) == ("FAIL", "SUBS_MISSING:te")
    menu = [{"lang": None, "label": "English"}, {"lang": None, "label": "Hindi"}]
    assert status(present_result(en, menu, ["en"])) == ("FAIL", "SUBS_MENU_MISMATCH")


def test_load() -> None:
    ok = {"file": "en.vtt", "status": 200, "format": "vtt", "cues": CUES}
    assert status(load_result([ok], 900, 0)) == ("PASS", None)
    assert status(load_result([], 900, 0)) == ("FAIL", "SUBS_NOT_REQUESTED")
    assert load_result([], 900, 12)["status"] == "INCONCLUSIVE"                     # cues inside segments
    assert status(load_result([{**ok, "status": 404, "cues": []}], 900, 0)) == ("FAIL", "SUBS_NOT_LOADING")
    assert status(load_result([{**ok, "cues": []}], 900, 0)) == ("FAIL", "SUBS_EMPTY")
    late = [{**c, "start": c["start"] + 1000, "end": c["end"] + 1000} for c in CUES]
    assert status(load_result([{**ok, "cues": late}], 900, 0)) == ("FAIL", "SUBS_BAD_TIMING")
    assert load_result([{**ok, "format": None, "cues": None}], 900, 0)["status"] == "INCONCLUSIVE"


def samples(texts: list[str], t0: float = 4.0, overlay: bool = False) -> list[dict]:
    return [{"t": t0 + i, "active": [x] if x else [], "overlay": x if overlay else None} for i, x in enumerate(texts)]


GOOD = ["", "I will break your legs!", "I will break your legs!", "I will break your legs!",
        "Line two and more", "Line two and more", ""]


def test_render_pass() -> None:
    assert status(render_result(samples(GOOD), CUES)) == ("PASS", None)
    assert status(render_result(samples(GOOD, overlay=True), CUES)) == ("PASS", None)


def test_render_not_rendered() -> None:
    assert status(render_result(samples([""] * 7), CUES)) == ("FAIL", "SUBS_NOT_RENDERED")
    s = samples(GOOD)
    for x in s:
        x["overlay"] = ""                                                            # cue active, screen empty
    assert status(render_result(s, CUES)) == ("FAIL", "SUBS_NOT_RENDERED")


def test_render_frozen_and_out_of_sync() -> None:
    frozen = ["", *["I will break your legs!"] * 7]                                  # line two never comes
    assert status(render_result(samples(frozen), CUES)) == ("FAIL", "SUBS_FROZEN")
    late = ["", "", "", "", "", "", "", "I will break your legs!", "I will break your legs!",
            "I will break your legs!"]                                               # shown 4 s too late
    assert status(render_result(samples(late), CUES)) == ("FAIL", "SUBS_OUT_OF_SYNC")


def test_off_and_seek() -> None:
    off = {"t": 20, "active": [], "overlay": ""}
    assert status(off_seek_result(off, {"t": 8.5, "active": ["Line two and more"], "overlay": None}, CUES)) == ("PASS", None)
    assert status(off_seek_result({**off, "overlay": "Line two"}, None, CUES)) == ("FAIL", "SUBS_STUCK_ON")
    stuck = {"t": 70, "active": ["I will break your legs!"], "overlay": None}
    assert status(off_seek_result(off, stuck, CUES)) == ("FAIL", "SUBS_STUCK_AFTER_SEEK")


def test_language_by_script() -> None:
    assert status(language_result("en", [ENGLISH])) == ("PASS", None)
    assert status(language_result("Telugu", [TELUGU])) == ("PASS", None)
    assert status(language_result("te", [ENGLISH])) == ("FAIL", "SUBS_WRONG_LANG")
    assert status(language_result("en", [TELUGU])) == ("FAIL", "SUBS_WRONG_LANG")
    assert language_result("xx", [ENGLISH])["status"] == "INCONCLUSIVE"
    assert language_result("en", ["Hi"])["status"] == "INCONCLUSIVE"
