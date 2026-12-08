"""Fault injection: prove each detector catches its fault, and a clean run passes.

Usage:
    python inject.py                       # all faults against the control stream
    python inject.py --fault black_stream  # one fault
    python inject.py --alert               # also post each result to Slack, tagged [FAULT TEST]
    python inject.py --repeat 20 --healthy 15   # PRD-07 eval: catch rate, false alerts, detection time
    python inject.py --healthy 25               # 100 clean runs on the local lab stream (4 cases x 25)
    python inject.py --real 10                  # public test streams (Apple, Shaka) as a real-world check
    (with --healthy / --real, every fault row also runs once first, unless --fault picks some)

Only targets marked source: lab / test are ever used; platform targets are refused (P0-3, BR-1502).

Faults are injected in the browser only (page.route / page.evaluate), or in our own
local lab stream (live_*: ffmpeg writes a rolling live HLS into runs/lab-live/, served to
the player by page.route). Nothing is changed on the platform. Exit code 1 if any fault is missed.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from monitor import config, state
from monitor.faults import runner
from monitor.faults.cases import FAULTS


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fault", action="append", choices=list(FAULTS), help="run only this fault (repeatable)")
    ap.add_argument("--target", help="target name (default: the control stream)")
    ap.add_argument("--alert", action="store_true", help="post results to Slack")
    ap.add_argument("--repeat", type=int, default=1, help="run each fault N times (PRD-07: 20-30)")
    ap.add_argument("--healthy", type=int, default=0,
                    help="also run the local lab healthy set N times (clean control + hard negatives)")
    ap.add_argument("--real", type=int, default=0, help="also run the public test streams N times (real world)")
    a = ap.parse_args()
    if not state.acquire_lock():
        sys.exit("A check is running. Try again in a minute.")
    try:
        names = a.fault or [n for n, (_, e, _) in FAULTS.items() if e or not (a.healthy or a.real)]
        sys.exit(1 if asyncio.run(runner.main(names, a.target, a.alert, a.repeat, a.healthy, a.real)) else 0)
    finally:
        config.LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    cli()
