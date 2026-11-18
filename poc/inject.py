"""Fault injection: prove each detector catches its fault, and a clean run passes.

Usage:
    python inject.py                       # all faults against the control stream
    python inject.py --fault black_stream  # one fault
    python inject.py --alert               # also post each result to Slack, tagged [FAULT TEST]

Faults are injected in the browser only (page.route / page.evaluate).
Nothing is changed on the platform. Exit code 1 if any fault is missed.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import re
import sys
from typing import TYPE_CHECKING

import check

if TYPE_CHECKING:
    from playwright.async_api import Page, Route

SEGMENT = re.compile(r"\.(ts|m4s|mp4|aac|m4a|m4v)(\?|$)", re.I)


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


# fault name -> (hook, reason the monitor must report; None = must PASS)
FAULTS = {
    "none": (none, None),
    "block_playlist": (block_playlist, "NO_START"),
    "delay_segments": (delay_segments, "BUFFERING"),
    "mute_audio": (mute_audio, "AUDIO_SILENT"),
    "black_stream": (black_stream, "BLACK"),
}


async def main(names: list[str], target_name: str | None, alert: bool) -> int:
    """Run each fault once (no retry) and print a caught/missed table."""
    from playwright.async_api import async_playwright

    targets = check.load_targets()
    target = next(t for t in targets if t["name"] == target_name) if target_name else targets[0]
    missed = 0
    async with async_playwright() as pw:
        for name in names:
            hook, expect = FAULTS[name]
            if expect == "AUDIO_SILENT" and not check.linux_capture():
                print(f"{name:16} SKIPPED  needs Xvfb + PulseAudio (run inside Docker)")
                continue
            v, out = await check.check_once(pw, target, hook)
            ok = v.ok if expect is None else expect in v.reasons
            missed += not ok
            got = "PASS" if v.ok else ",".join(v.reasons)
            print(f"{name:16} {'CAUGHT ' if ok else 'MISSED '} expected={expect or 'PASS'} got={got}  {out}")
            if alert:
                check.slack(f"[FAULT TEST] `{name}` on `{target['name']}`: {'caught' if ok else 'MISSED'} "
                            f"(expected {expect or 'PASS'}, got {got})", None if v.ok else out)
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
