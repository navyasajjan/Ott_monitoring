"""Step 7: alert text = one plain-English summary per failure (rule + key numbers), no AI, no secrets."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check  # noqa: E402
from check import Verdict, clean_url, summary  # noqa: E402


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
    (["SESSION_EXPIRED"], {}, "Login expired: media requests refused (401/403). Re-run check.py --login"),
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
    assert check.decide(samples, 0, 0, live=True).stats["live_flat_s"] == 23.0


def test_clean_url_drops_tokens_in_the_query() -> None:
    assert clean_url("https://cdn.x/a/seg1.ts?token=SECRET&exp=1") == "https://cdn.x/a/seg1.ts"
    assert len(clean_url("https://cdn.x/" + "a" * 300)) == 120


def test_down_alert_has_the_summary_and_evidence_not_raw_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sent: list[str] = []
    monkeypatch.setattr(check, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(check, "slack", lambda text, evidence=None: sent.append(text))
    v = Verdict(False, ["BLACK"], {"black_s": 7.2, "dark_s": 7.2})
    for _ in range(2):  # DOWN only after 2 failed runs in a row
        check.update_state("ch1", v, tmp_path / "run1", alert=True)
    assert len(sent) == 1
    assert "DOWN `ch1`: BLACK" in sent[0]
    assert "Black and not moving for 7.2 s (limit 4 s)" in sent[0]
    assert "run1" in sent[0] and "dark_s" not in sent[0]


# --- D-23: each platform target can keep its own login session file ---

def test_each_target_can_name_its_own_session_file(monkeypatch: pytest.MonkeyPatch) -> None:
    from check import state_path

    monkeypatch.delenv("STATE_PATH", raising=False)
    assert state_path({"state": "secrets/state-myplex.json"}) == Path("secrets/state-myplex.json")
    assert state_path({}) == Path("secrets/state.json")                   # default
    monkeypatch.setenv("STATE_PATH", "/app/secrets/other.json")
    assert state_path({}) == Path("/app/secrets/other.json")             # env default still works
    assert state_path({"state": "secrets/state-manorama.json"}) == Path("secrets/state-manorama.json")


def test_new_login_replaces_session_only_at_the_end(tmp_path: Path) -> None:
    from check import swap_state

    state, tmp = tmp_path / "state-myplex.json", tmp_path / "state-myplex.json.tmp"
    state.write_text("good session")
    assert swap_state(tmp, state) is False and state.read_text() == "good session"  # nothing saved: old one kept
    tmp.write_text("new session")
    assert swap_state(tmp, state) is True
    assert state.read_text() == "new session" and not tmp.exists()
    assert (tmp_path / "state-myplex.json.bak").read_text() == "good session"  # previous login recoverable
