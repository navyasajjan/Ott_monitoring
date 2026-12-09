"""Android fault injection (D-127): prove each detector catches its fault on the emulator, and clean streams pass.

Usage (from poc/backend, the emulator running, Google's Media3 demo player installed):
    python -m monitor.cli.inject_android                  # every row
    python -m monitor.cli.inject_android --fault video_gap

Every row plays our own local lab stream (faults/streams.py, ffmpeg on this PC) in the demo player, served by
faults/android_lab.py on 127.0.0.1 (the emulator's 10.0.2.2). Nothing is played from or changed on a platform (D-35).
Sound is not checked on Android yet (the screen recorder has no audio), so the sound rows of the web table are absent.
Exit code 1 if any row is missed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from monitor import config, state
from monitor.devices import android
from monitor.devices.adb import Adb
from monitor.faults import android_lab
from monitor.faults.streams import LAB, LAB_WINDOW_S, live_source

# row -> (lab variant, server mode, what must be caught: None = must PASS, else any one of these codes)
CASES: dict[str, tuple[str, str, tuple[str, ...] | None]] = {
    "live_none": ("normal", "ok", None),
    "block_playlist": ("normal", "block_playlist", ("NO_START",)),
    "delay_segments": ("normal", "delay_segments", ("BUFFERING", "NO_START")),
    "live_stalled": ("normal", "ok", ("BUFFERING", "LIVE_STALLED")),  # the encoder dies at the first frame
    "video_gap": ("video_gap", "ok", ("FROZEN", "BUFFERING")),        # no video 8-18 s while sound and time go on
    "black_video": ("black_video", "ok", ("BLACK",)),
    "audio_only": ("audio_only", "ok", ("BLACK", "NO_START")),        # no video track: nothing on screen
    # hard negatives: healthy streams that look like faults; all must PASS
    "dark_scene": ("dark_scene", "ok", None),
    "static_scene": ("static_scene", "ok", None),
}
APP = "media3_demo"


def lab_target(url: str) -> dict[str, Any]:
    return {"name": "lab-android", "device": "android", "app": APP, "source": "lab", "kind": "hls", "live": True,
            "url": url, "window_s": LAB_WINDOW_S, "skip_s": 0, "expect_audio": False}


async def kill_source(_adb: Adb, phase: str) -> None:
    """live_stalled: the lab encoder stops once the picture is up; the playlist stops moving."""
    if phase == "playing" and (proc := LAB.get("proc")):
        proc.kill()


def caught(reasons: list[str], ok: bool, expect: tuple[str, ...] | None) -> bool:
    return ok if expect is None else any(code in reasons for code in expect)


async def main(names: list[str]) -> int:
    missed = 0
    for name in names:
        variant, mode, expect = CASES[name]
        with live_source(variant), android_lab.serve(mode) as url:
            v, out = await android.check_once(lab_target(url), fault=kill_source if name == "live_stalled" else None)
        ok = caught(v.reasons, v.ok, expect)
        missed += not ok
        (out / "fault.json").write_text(json.dumps({"case": name, "expect": list(expect or []), "device": "android"}),
                                        encoding="utf-8")
        got = "PASS" if v.ok else ",".join(v.reasons)
        print(f"{name:16} {'CAUGHT' if ok and expect else 'PASS  ' if ok else 'MISSED'} "
              f"expected={'/'.join(expect) if expect else 'PASS'} got={got}  {out}", flush=True)
    return missed


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fault", action="append", choices=list(CASES), help="run only this row (repeatable)")
    a = ap.parse_args()
    if not state.acquire_lock():
        sys.exit("A check is running. Try again in a minute.")
    try:
        sys.exit(1 if asyncio.run(main(a.fault or list(CASES))) else 0)
    finally:
        config.LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    cli()
