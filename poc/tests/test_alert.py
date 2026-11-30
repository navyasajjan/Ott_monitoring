"""Step 7: alert text = one plain-English summary per failure (rule + key numbers), no AI, no secrets."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor import alerts  # noqa: E402
from monitor import config  # noqa: E402
from monitor import evidence  # noqa: E402
from monitor import state  # noqa: E402
from monitor.detection import rules  # noqa: E402
from monitor.detection.rules import Verdict, summary  # noqa: E402
from monitor.evidence import clean_url  # noqa: E402


@pytest.mark.parametrize("reasons, stats, expected", [
    (["NO_START"], {"start_s": None}, "Did not start within 15 s"),
    (["PLAYER_ERROR:manifestLoadError", "NO_START"], {"start_s": None},
     "Player error: manifestLoadError; Did not start within 15 s"),
    (["BUFFERING"], {"stall_max_s": 7.42, "stall_total_s": 9.0}, "Stalled 7.4 s at once (limit 3 s), 9.0 s in total"),
    (["FROZEN"], {"frozen_s": 6.0}, "No new frames for 6.0 s while time ran (limit 4 s)"),
    (["LIVE_STALLED"], {"live_flat_s": 26.3}, "Live edge did not move for 26.3 s (limit 20 s)"),
    (["BLACK"], {"black_s": 7.2}, "Black and not moving for 7.2 s (limit 4 s)"),
    (["AUDIO_SILENT"], {"audio_bytes": 0}, "No audio decoded: the stream has no audio track"),
    (["AUDIO_SILENT"], {"audio_bytes": 900, "silence_s": 21.0}, "Silent for 21.0 s of the window"),
    (["SESSION_EXPIRED"], {}, "Media requests refused (401/403): the login may have expired (re-run check.py --login) or this stream is blocked"),
    (["MONITOR_ERROR:TimeoutError"], {}, "Monitor error (TimeoutError), not a channel problem"),
])
def test_summary_names_the_rule_and_its_numbers(reasons: list[str], stats: dict[str, Any], expected: str) -> None:
    assert summary(Verdict(False, reasons, stats)) == expected


def test_summary_adds_the_first_network_error() -> None:
    v = Verdict(False, ["NO_START"], {"net_errors": ["404 https://cdn.example/live/master.m3u8"]})
    assert summary(v) == "Did not start within 15 s. First network error: 404 https://cdn.example/live/master.m3u8"


def test_live_stall_time_is_in_the_stats() -> None:
    samples = [{"ts": float(i), "t": float(i), "paused": False, "ended": False, "seek_end": 30.0, "frames": i * 25}
               for i in range(1, 25)]
    assert rules.decide(samples, 0, 0, live=True).stats["live_flat_s"] == 23.0


def test_clean_url_drops_tokens_in_the_query() -> None:
    assert clean_url("https://cdn.x/a/seg1.ts?token=SECRET&exp=1") == "https://cdn.x/a/seg1.ts"
    assert len(clean_url("https://cdn.x/" + "ab/" * 100)) == 120  # long path of short parts (a 40+ char part is a token: *)


def test_down_alert_has_the_summary_and_evidence_not_raw_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sent: list[str] = []
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(alerts, "slack", lambda text, evidence=None: sent.append(text))
    v = Verdict(False, ["BLACK"], {"black_s": 7.2, "dark_s": 7.2})
    for _ in range(2):  # DOWN only after 2 failed runs in a row
        state.update_state("ch1", v, tmp_path / "run1", alert=True)
    assert len(sent) == 1
    assert "DOWN `ch1`: BLACK" in sent[0]
    assert "Black and not moving for 7.2 s (limit 4 s)" in sent[0]
    assert "run1" in sent[0] and "dark_s" not in sent[0]


# --- D-23: each platform target can keep its own login session file ---

def test_each_target_can_name_its_own_session_file(monkeypatch: pytest.MonkeyPatch) -> None:
    from monitor.config import state_path

    monkeypatch.delenv("STATE_PATH", raising=False)
    assert state_path({"state": "secrets/state-myplex.json"}) == Path("secrets/state-myplex.json")
    assert state_path({}) == Path("secrets/state.json")                   # default
    monkeypatch.setenv("STATE_PATH", "/app/secrets/other.json")
    assert state_path({}) == Path("/app/secrets/other.json")             # env default still works
    assert state_path({"state": "secrets/state-manorama.json"}) == Path("secrets/state-manorama.json")


def test_new_login_replaces_session_only_at_the_end(tmp_path: Path) -> None:
    from monitor.login import swap_state

    state, tmp = tmp_path / "state-myplex.json", tmp_path / "state-myplex.json.tmp"
    state.write_text("good session")
    assert swap_state(tmp, state) is False and state.read_text() == "good session"  # nothing saved: old one kept
    tmp.write_text("new session")
    assert swap_state(tmp, state) is True
    assert state.read_text() == "new session" and not tmp.exists()
    assert (tmp_path / "state-myplex.json.bak").read_text() == "good session"  # previous login recoverable


# --- log.txt per run: no tokens in URLs, which request was refused, at most LOG_MAX_LINES lines ---

def test_urls_lose_tokens_in_path_and_text() -> None:
    assert clean_url("https://cdn.x/hdntl=exp=1~acl=*~hmac=ab12/v/index.mpd?sig=S#t") == "https://cdn.x/*/v/index.mpd"
    assert clean_url("https://cdn.x/" + "a1B2" * 12 + "/seg.m4s") == "https://cdn.x/*/seg.m4s"
    text = evidence.scrub("Timeout loading https://cdn.x/a.mpd?token=SECRET (see https://y/z?k=SECRET)")
    assert "SECRET" not in text and "https://cdn.x/a.mpd" in text


@pytest.mark.parametrize("url,kind", [
    ("https://cdn.x/v/index.mpd?t=1", "playlist"), ("https://cdn.x/master.m3u8", "playlist"),
    ("https://cdn.x/v/seg-12.m4s", "segment"), ("https://cdn.x/a/1.ts?x=1", "segment"),
    ("https://lic.x/widevine/proxy", "licence"), ("https://api.x/drm/license?id=1", "licence"),
])
def test_request_kind(url: str, kind: str) -> None:
    assert evidence.request_kind(url) == kind


def test_log_is_capped_and_keeps_the_verdict(tmp_path: Path) -> None:
    lines = [f"line {i}" for i in range(500)] + ["verdict: FAIL BLACK"]
    evidence.write_log(tmp_path / "log.txt", lines, cap=200)
    got = (tmp_path / "log.txt").read_text(encoding="utf-8").splitlines()
    assert len(got) == 200 and got[0] == "line 0" and got[-1] == "verdict: FAIL BLACK"
    assert "lines cut" in got[179]
    evidence.write_log(tmp_path / "short.txt", ["a", "b"])
    assert (tmp_path / "short.txt").read_text(encoding="utf-8") == "a\nb\n"


def test_sample_line_in_plain_words() -> None:
    assert evidence.sample_line({"ts": 3.0}) == "  3.0 s  no video on the page yet"
    line = evidence.sample_line({"ts": 5.2, "t": 2.5, "pf": 60, "rs": 4, "ab": 12000, "err": "MEDIA_ERR_3"})
    assert line == "  5.2 s  video at 2.5 s, frames shown 60, ready 4, audio 12 KB, error MEDIA_ERR_3"
