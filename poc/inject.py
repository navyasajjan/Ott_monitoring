"""Fault injection: prove each detector catches its fault, and a clean run passes.

Usage:
    python inject.py                       # all faults against the control stream
    python inject.py --fault black_stream  # one fault
    python inject.py --alert               # also post each result to Slack, tagged [FAULT TEST]

Faults are injected in the browser only (page.route / page.evaluate), or in our own
local lab stream (live_*: ffmpeg writes a rolling live HLS into runs/lab-live/, served to
the player by page.route). Nothing is changed on the platform. Exit code 1 if any fault is missed.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING

import check

if TYPE_CHECKING:
    from playwright.async_api import Page, Route

SEGMENT = re.compile(r"\.(ts|m4s|mp4|aac|m4a|m4v)(\?|$)", re.I)

# --------------------------------------------------------------------------- local live lab

LAB_DIR = check.RUNS / "lab-live"
LAB_URL = "https://monitor.local/lab/live.m3u8"
LAB_WINDOW_S = 30  # the stall starts at first frame, so give LIVE_FLAT_S (20 s) room to show
LAB: dict[str, subprocess.Popen[bytes]] = {}  # the running source, so a hook can kill it
LAB_TYPES = {".m3u8": "application/vnd.apple.mpegurl", ".ts": "video/mp2t"}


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
                                            "-c:a", "aac"],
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
        while not (playlist.exists() and playlist.read_text().count("#EXTINF") >= 3):
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("lab live source did not start (is ffmpeg installed?)")
            time.sleep(0.5)
        yield proc
    finally:
        proc.kill()
        proc.wait()
        LAB.pop("proc", None)


async def serve_lab(page: Page) -> None:
    """Answer the player's requests for LAB_URL and its segments from LAB_DIR."""

    async def handler(route: Route) -> None:
        f = LAB_DIR / route.request.url.split("?")[0].rsplit("/", 1)[-1]
        if f.is_file():
            await route.fulfill(body=f.read_bytes(), content_type=LAB_TYPES.get(f.suffix, "application/octet-stream"),
                               headers={"Cache-Control": "no-store"})
        else:
            await route.fulfill(status=404)

    await page.route(re.compile(r"//monitor\.local/lab/"), handler)


async def none(page: Page, phase: str) -> None:
    """Clean baseline: must PASS, or the other results mean nothing."""


async def block_playlist(page: Page, phase: str) -> None:
    """Every manifest request fails, like a CDN or origin outage."""
    if phase == "setup":
        await page.route(re.compile(r"\.(m3u8|mpd)(\?|$)"), lambda r: r.abort("connectionfailed"))


async def delay_segments(page: Page, phase: str) -> None:
    """After playback starts, every media segment arrives 10 s late: a slow CDN."""

    async def slow(route: Route) -> None:
        await asyncio.sleep(10)
        with contextlib.suppress(Exception):  # page may close while we wait
            await route.continue_()

    if phase == "playing":
        await page.route(SEGMENT, slow)


async def mute_audio(page: Page, phase: str) -> None:
    """Audio track goes silent while the picture keeps playing."""
    if phase == "playing":
        await page.evaluate("document.querySelector('video').muted = true")


async def black_stream(page: Page, phase: str) -> None:
    """Picture goes black while the player still thinks it is playing."""
    if phase == "playing":
        await page.evaluate("document.querySelector('video').style.filter = 'brightness(0)'")


async def live_none(page: Page, phase: str) -> None:
    """Clean live baseline on the lab stream: must PASS (no false LIVE_STALLED)."""
    if phase == "setup":
        await serve_lab(page)


async def live_stalled(page: Page, phase: str) -> None:
    """The live encoder dies after playback starts: the playlist stops moving (no ENDLIST)."""
    if phase == "setup":
        await serve_lab(page)
    if phase == "playing":
        LAB["proc"].kill()


async def player_hidden(page: Page, phase: str) -> None:
    """The player hides its <video> (error overlay, element removed): the black check must still run."""
    if phase == "playing":
        await page.evaluate("document.querySelector('video').style.display = 'none'")


async def session_expired(page: Page, phase: str) -> None:
    """The login is revoked mid-playback: cookies gone, media requests now answer 401."""
    await live_none(page, phase)
    if phase == "playing":
        await page.context.clear_cookies()
        await page.route(re.compile(r"//monitor\.local/lab/"), lambda r: r.fulfill(status=401))  # newest route wins


# fault name -> (hook, reason the monitor must report or None = must PASS, lab stream variant or None)
FAULTS = {
    "none": (none, None, None),
    "block_playlist": (block_playlist, "NO_START", None),
    "delay_segments": (delay_segments, "BUFFERING", None),
    "mute_audio": (mute_audio, "AUDIO_SILENT", None),
    "black_stream": (black_stream, "BLACK", None),
    "player_hidden": (player_hidden, "BLACK", None),
    "live_none": (live_none, None, "normal"),
    "live_stalled": (live_stalled, "LIVE_STALLED", "normal"),
    "video_gap": (live_none, "BUFFERING", "video_gap"),      # Chrome waits for missing video = a stall
    "video_only": (live_none, "AUDIO_SILENT", "video_only"),  # no audio track: decoded audio stays 0
    "audio_only": (live_none, "BLACK", "audio_only"),        # no video track: nothing on screen
    "session_expired": (session_expired, "SESSION_EXPIRED", "normal"),
    # hard negatives: healthy streams that look like faults; any FAIL here is a false alarm
    "dark_scene": (live_none, None, "dark_scene"),        # night scene / starfield, not BLACK
    "static_scene": (live_none, None, "static_scene"),    # scoreboard / studio graphic, not FROZEN
    "silence_gap": (live_none, None, "silence_gap"),      # 8 s pause in a film, not AUDIO_SILENT
}


async def main(names: list[str], target_name: str | None, alert: bool) -> int:
    """Run each fault once (no retry) and print a caught/missed table."""
    from playwright.async_api import async_playwright

    targets = check.load_targets()
    target = next(t for t in targets if t["name"] == target_name) if target_name else targets[0]
    lab = {**target, "name": "lab-live", "kind": "hls", "live": True, "url": LAB_URL, "auth": "required",
           "window_s": LAB_WINDOW_S, "skip_s": 0}
    missed = 0
    async with async_playwright() as pw:
        for name in names:
            hook, expect, variant = FAULTS[name]
            if name == "mute_audio" and not check.linux_capture():  # muted audio still decodes: needs silencedetect
                print(f"{name:16} SKIPPED  needs Xvfb + PulseAudio (run inside Docker)")
                continue
            if variant:  # fresh local lab stream per run
                with live_source(variant):
                    v, out = await check.check_once(pw, lab, hook)
            else:
                v, out = await check.check_once(pw, target, hook)
            ok = v.ok if expect is None else expect in v.reasons
            missed += not ok
            got = "PASS" if v.ok else ",".join(v.reasons)
            print(f"{name:16} {'CAUGHT ' if ok else 'MISSED '} expected={expect or 'PASS'} got={got}  {out}")
            if alert:
                check.slack(f"[FAULT TEST] `{name}` on `{target['name']}`: {'caught' if ok else 'MISSED'} "
                            f"(expected {expect or 'PASS'}, got {got})" + ("" if v.ok else "\n" + check.summary(v)),
                            None if v.ok else out)
    return missed


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(check.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fault", action="append", choices=list(FAULTS), help="run only this fault (repeatable)")
    ap.add_argument("--target", help="target name (default: the control stream)")
    ap.add_argument("--alert", action="store_true", help="post results to Slack")
    a = ap.parse_args()
    if not check.acquire_lock():
        sys.exit("A check is running. Try again in a minute.")
    try:
        sys.exit(1 if asyncio.run(main(a.fault or list(FAULTS), a.target, a.alert)) else 0)
    finally:
        check.LOCK_FILE.unlink(missing_ok=True)
