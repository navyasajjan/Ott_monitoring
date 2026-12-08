"""The local live lab source (inject.py): needs ffmpeg, ~6 s. Skipped when ffmpeg is missing."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor.faults import streams  # noqa: E402


@pytest.fixture(autouse=True)
def _own_lab_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Not the real runs/lab-live: two test runs (or inject.py) at once would overwrite each other's segments."""
    monkeypatch.setattr(streams, "LAB_DIR", tmp_path / "lab-live")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_live_source_rolls_and_a_kill_looks_like_a_stall() -> None:
    with streams.live_source() as proc:
        playlist = streams.LAB_DIR / "live.m3u8"
        assert playlist.read_text().count("#EXTINF") >= 3     # ready means 3+ segments
        assert "#EXT-X-ENDLIST" not in playlist.read_text()    # live, not VOD
        proc.kill()                                            # the live_stalled fault
        proc.wait(timeout=10)
        assert "#EXT-X-ENDLIST" not in playlist.read_text()    # a stall, not a normal end


def streams_in_first_segment() -> set[str]:
    """codec types (video/audio) ffprobe finds in the lab's first segment."""
    import subprocess

    seg = sorted(streams.LAB_DIR.glob("*.ts"))[0]
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                          str(seg)], capture_output=True, text=True, check=True).stdout
    return set(out.split())


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="needs ffmpeg")
@pytest.mark.parametrize("variant, expected", [
    ("normal", {"video", "audio"}),
    ("video_only", {"video"}),
    ("audio_only", {"audio"}),
    ("video_gap", {"video", "audio"}),
    ("dark_scene", {"video", "audio"}),      # hard negatives: must PASS
    ("static_scene", {"video", "audio"}),
    ("silence_gap", {"video", "audio"}),
])
def test_lab_variants_have_the_right_tracks(variant: str, expected: set[str]) -> None:
    with streams.live_source(variant):
        assert streams_in_first_segment() == expected


def test_lab_file_waits_out_the_playlist_swap(tmp_path: Path) -> None:
    """ffmpeg's temp-file rename leaves live.m3u8 missing for a moment: serve it once it is back, not 404."""
    import asyncio

    f = tmp_path / "live.m3u8"

    async def swap() -> bytes | None:
        async def put_back() -> None:
            await asyncio.sleep(0.15)
            f.write_bytes(b"#EXTM3U")
        task = asyncio.create_task(put_back())
        body = await streams.read_lab_file(f)
        await task
        return body

    assert asyncio.run(swap()) == b"#EXTM3U"
    assert asyncio.run(streams.read_lab_file(tmp_path / "gone.ts")) is None   # really deleted: 404


def test_the_start_wait_rides_out_a_playlist_mid_swap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Docker bind mount answered ENODATA (errno 61) for a read during ffmpeg's rename: not a crash, just not ready."""
    f = tmp_path / "live.m3u8"
    assert streams._segments(f) == 0  # not there yet
    f.write_text("#EXTM3U\n#EXTINF:2,\na.ts\n#EXTINF:2,\nb.ts\n")
    assert streams._segments(f) == 2
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (_ for _ in ()).throw(OSError(61, "No data available")))
    assert streams._segments(f) == 0
