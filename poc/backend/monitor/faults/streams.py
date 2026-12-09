"""Our own local lab streams (ffmpeg): a rolling live HLS, a subtitle VOD, served to the player by
page.route. Nothing here touches the platform (D-35)."""

from __future__ import annotations

import asyncio
import contextlib
import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from monitor import config

if TYPE_CHECKING:
    from playwright.async_api import Page, Route


LAB_DIR = config.RUNS / "lab-live"

LAB_URL = "https://monitor.local/lab/live.m3u8"

LAB_WINDOW_S = 30  # the stall starts at first frame, so give LIVE_FLAT_S (20 s) room to show

LAB: dict[str, subprocess.Popen[bytes]] = {}  # the running source, so a hook can kill it

LAB_TYPES = {".m3u8": "application/vnd.apple.mpegurl", ".ts": "video/mp2t", ".vtt": "text/vtt"}

SUBS_DIR = config.RUNS / "lab-subs"  # a 90 s VOD with one English WebVTT track (PRD-15 TC-F lab)

SUBS_LAB_URL = "https://monitor.local/lab-subs/master.m3u8"

SUBS_LEN_S = 90  # long enough for the F4 seek of +60 s

LAB_READ_WAIT_S = 0.5  # ffmpeg swaps live.m3u8 by temp file + rename: on Windows it is briefly missing or locked

VIDEO = ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25"]

AUDIO = ["-f", "lavfi", "-i", "sine=frequency=440"]

V_ENC = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "50", "-sc_threshold", "0"]

# variant -> ffmpeg inputs + encoding. video_gap: no video frames from 8 s to 18 s while audio and
# time carry on, so the player presents no new frames (FROZEN) even though it keeps "playing".
LAB_VARIANTS = {
    "normal": VIDEO + AUDIO + V_ENC + ["-c:a", "aac"],
    "video_only": VIDEO + V_ENC + ["-an"],
    "audio_only": AUDIO + ["-vn", "-c:a", "aac"],
    "video_gap": VIDEO + AUDIO + V_ENC + ["-vf", "select='not(between(t,8,18))'", "-fps_mode", "passthrough",
                                          "-c:a", "aac"],
    # Hard negatives (PRD-07): healthy streams that look like faults. All must PASS.
    "dark_scene": ["-f", "lavfi", "-i", "color=black:size=640x360:rate=25"] + AUDIO + [  # starfield: 4 moving dots
        "-filter_complex", "color=white:size=6x6:rate=25,split=4[a][b][c][d];"
        "[0:v][a]overlay=x='mod(t*40,W)':y=60[v1];[v1][b]overlay=x='mod(t*90,W)':y=170[v2];"
        "[v2][c]overlay=x='mod(t*25,W)':y=250[v3];[v3][d]overlay=x='mod(t*65,W)':y=320[v]",
        "-map", "[v]", "-map", "1:a"] + V_ENC + ["-c:a", "aac"],
    "static_scene": VIDEO + AUDIO + V_ENC + ["-vf", "loop=loop=-1:size=1:start=50,realtime",  # scoreboard: frame 50 repeats, at real-time speed
                                             "-c:a", "aac"],
    "silence_gap": VIDEO + AUDIO + V_ENC + ["-af", "volume=enable='between(t,8,16)':volume=0",  # pause in a film
                                            "-c:a", "aac"],    # Android (D-127): a dead black picture while sound plays (web paints black over its own page instead)
    "black_video": ["-f", "lavfi", "-i", "color=black:size=640x360:rate=25"] + AUDIO + V_ENC + ["-c:a", "aac"],
}


@contextlib.contextmanager
def live_source(variant: str = "normal") -> Iterator[subprocess.Popen[bytes]]:
    """Run a rolling live HLS lab stream (LAB_VARIANTS, 2 s segments) until the block ends."""
    shutil.rmtree(LAB_DIR, ignore_errors=True)
    LAB_DIR.mkdir(parents=True)
    proc = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-re", *LAB_VARIANTS[variant],
         "-f", "hls", "-hls_time", "2", "-hls_list_size", "6",
         # omit_endlist: a killed source must look like a stall, not a stream that ended normally
         "-hls_flags", "delete_segments+temp_file+omit_endlist", str(LAB_DIR / "live.m3u8")],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    LAB["proc"] = proc
    try:
        playlist, deadline = LAB_DIR / "live.m3u8", time.monotonic() + 30
        while _segments(playlist) < 3:
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("lab live source did not start (is ffmpeg installed?)")
            time.sleep(0.5)
        yield proc
    finally:
        proc.kill()
        proc.wait()
        LAB.pop("proc", None)


def _segments(playlist: Path) -> int:
    """Segments listed so far; 0 while ffmpeg swaps the file (on a Docker bind mount a read mid-swap fails with
    ENODATA, not FileNotFoundError: seen 2026-12-07)."""
    try:
        return playlist.read_text().count("#EXTINF")
    except OSError:
        return 0


def subs_cues(text: str = "the quick brown fox jumps over the lazy dog", shift: float = 0) -> str:
    """WebVTT for the subtitle lab: a 2.5 s cue every 3 s, numbered so each line differs."""
    out = ["WEBVTT", "X-TIMESTAMP-MAP=MPEGTS:0,LOCAL:00:00:00.000", ""]
    for i, start in enumerate(range(1, SUBS_LEN_S - 2, 3)):
        a, b = start + shift, start + 2.5 + shift
        out += [f"{int(a // 60):02d}:{a % 60:06.3f} --> {int(b // 60):02d}:{b % 60:06.3f}", f"Line {i + 1}: {text}", ""]
    return "\n".join(out)


@contextlib.contextmanager
def subs_source() -> Iterator[None]:
    """Write the subtitle lab: ffmpeg VOD HLS (2 s segments) + an English WebVTT rendition."""
    shutil.rmtree(SUBS_DIR, ignore_errors=True)
    SUBS_DIR.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *VIDEO, *AUDIO, "-t", str(SUBS_LEN_S), *V_ENC,
                    "-c:a", "aac", "-muxdelay", "0", "-muxpreload", "0", "-f", "hls", "-hls_time", "2",
                    "-hls_playlist_type", "vod", str(SUBS_DIR / "video.m3u8")],
                   check=True, stdin=subprocess.DEVNULL, timeout=120)
    (SUBS_DIR / "subs.vtt").write_text(subs_cues(), encoding="utf-8")
    (SUBS_DIR / "subs.m3u8").write_text(
        f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:{SUBS_LEN_S}\n#EXT-X-PLAYLIST-TYPE:VOD\n"
        f"#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:{SUBS_LEN_S}.0,\nsubs.vtt\n#EXT-X-ENDLIST\n", encoding="utf-8")
    (SUBS_DIR / "master.m3u8").write_text(
        '#EXTM3U\n#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="English",LANGUAGE="en",DEFAULT=NO,'
        'AUTOSELECT=NO,URI="subs.m3u8"\n#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360,SUBTITLES="subs"\n'
        "video.m3u8\n", encoding="utf-8")
    yield


async def read_lab_file(f: Path) -> bytes | None:
    """One of our own lab files, waiting out ffmpeg's playlist swap. None if it is really gone (an old
    segment ffmpeg deleted). Without the wait the player got a 404 on its own playlist (false FAIL)."""
    for _ in range(10):
        with contextlib.suppress(OSError):
            return f.read_bytes()
        await asyncio.sleep(LAB_READ_WAIT_S / 10)
    return None


async def serve_lab(page: Page, prefix: str = "lab", folder: Path = LAB_DIR) -> None:
    """Answer the player's requests for https://monitor.local/<prefix>/... from our own lab folder."""

    async def handler(route: Route) -> None:
        f = folder / route.request.url.split("?")[0].rsplit("/", 1)[-1]
        body = await read_lab_file(f)
        if body is None:
            await route.fulfill(status=404)
        else:
            await route.fulfill(body=body, content_type=LAB_TYPES.get(f.suffix, "application/octet-stream"),
                                headers={"Cache-Control": "no-store"})

    await page.route(re.compile(rf"//monitor\.local/{prefix}/"), handler)
