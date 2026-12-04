"""Picture and sound measuring with ffmpeg: black, dark, still and silent periods in the clip."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import sys
from pathlib import Path


def crop_area(rect: dict[str, float], page_w: int, page_h: int) -> dict[str, int]:
    """Video area to judge for black, with even sizes for ffmpeg. A hidden or 0x0 <video>
    (player error overlay, element removed) falls back to the whole page, never to no check."""
    if rect["w"] < 16 or rect["h"] < 16:
        return {"x": 0, "y": 0, "w": page_w, "h": page_h}
    return {"x": int(rect["x"]), "y": int(rect["y"]), "w": int(rect["w"]) // 2 * 2, "h": int(rect["h"]) // 2 * 2}


def linux_capture() -> bool:
    """True inside the Docker image: Xvfb + PulseAudio, so ffmpeg records screen + sound."""
    return sys.platform.startswith("linux") and bool(os.getenv("DISPLAY")) and bool(shutil.which("ffmpeg"))


async def run(*cmd: str) -> str:
    """Run a command and return its stderr (ffmpeg writes everything there)."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
    )
    _, err = await proc.communicate()
    return err.decode(errors="replace")


def longest(log: str, kind: str, total: float) -> float:
    """Longest black/silence period in an ffmpeg detector log (an open period runs to the end)."""
    best, start = 0.0, None
    for key, val in re.findall(rf"{kind}_(start|end|duration):\s*(-?[\d.]+)", log):
        if key == "start":
            start = float(val)
        elif key == "duration":
            best, start = max(best, float(val)), None
    if start is not None:
        best = max(best, total - start)
    return best


def intervals(log: str, name: str) -> list[tuple[float, float]]:
    """(start, end) periods printed by the ffmpeg filter instance blackdetect@<name>. ffmpeg < 7 (the Docker
    image's 6.1) prints the line without the name, so give this a log with one blackdetect only."""
    pat = rf"\[blackdetect(?:@{name})? @[^\]]*\] black_start:([\d.]+) black_end:([\d.]+)"
    return [(float(a), float(b)) for a, b in re.findall(pat, log)]


def longest_overlap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    """Longest time that is inside a period of `a` and a period of `b` at once."""
    return max((max(0.0, min(e1, e2) - max(s1, s2)) for s1, e1 in a for s2, e2 in b), default=0.0)


async def detect(clip: Path, rect: dict[str, float], skip: float,
                 has_audio: bool) -> tuple[float, float | None, float, float]:
    """Return longest (black, silence or None, still, dark) seconds inside the video area.

    dark  = blackdetect@pic: ≥ 98 % of pixels black (a night scene or starfield also counts).
    still = blackdetect@still on frame differences: no pixel changed by more than 10 %
            (pixel-max, so a few moving stars are motion; mean-based freezedetect missed them).
    black = dark AND still at the same time: a dead screen (D-19).
    """
    crop = f"crop={rect['w']}:{rect['h']}:{rect['x']}:{rect['y']}"  # already even ints (crop_area)
    src = ["ffmpeg", "-hide_banner", "-ss", f"{skip:.2f}", "-i", str(clip)]
    # one blackdetect per pass: ffmpeg < 7 does not name the instance in its log, so pic and still would mix
    log = await run(*src, "-vf", f"{crop},blackdetect@pic=d=1:pic_th=0.98",
                    *(["-af", "silencedetect=n=-50dB:d=1"] if has_audio else ["-an"]), "-f", "null", "-")
    still_log = await run(*src, "-an", "-vf", f"{crop},tblend=all_mode=difference,"
                          "blackdetect@still=d=1:pix_th=0.10:pic_th=1.0", "-f", "null", "-")
    (clip.parent / "ffmpeg.log").write_text(log + still_log, encoding="utf-8")
    times = re.findall(r"time=(\d+):(\d+):([\d.]+)", log)  # last progress line = clip length
    total = int(times[-1][0]) * 3600 + int(times[-1][1]) * 60 + float(times[-1][2]) if times else 0.0
    silence = longest(log, "silence", total) if has_audio else None
    dark, still = intervals(log, "pic"), intervals(still_log, "still")
    longest_of = lambda ps: max((e - s for s, e in ps), default=0.0)  # noqa: E731
    return longest_overlap(dark, still), silence, longest_of(still), longest_of(dark)
