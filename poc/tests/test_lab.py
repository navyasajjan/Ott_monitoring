"""The local live lab source (inject.py): needs ffmpeg, ~6 s. Skipped when ffmpeg is missing."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import inject  # noqa: E402


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_live_source_rolls_and_a_kill_looks_like_a_stall() -> None:
    with inject.live_source() as proc:
        playlist = inject.LAB_DIR / "live.m3u8"
        assert playlist.read_text().count("#EXTINF") >= 3     # ready means 3+ segments
        assert "#EXT-X-ENDLIST" not in playlist.read_text()    # live, not VOD
        proc.kill()                                            # the live_stalled fault
        proc.wait(timeout=10)
        assert "#EXT-X-ENDLIST" not in playlist.read_text()    # a stall, not a normal end
