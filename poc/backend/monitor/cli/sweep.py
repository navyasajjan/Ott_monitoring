"""Catalogue sweep: play every movie, episode, trailer and short on aha staging once, one at a time.

Usage (from poc/):
    python sweep.py --limit 10                 # next 10 unchecked items, types mixed
    python sweep.py --limit 200 --type movie   # a batch of one type

Each item: open its page, press Start Watching, watch WINDOW_S, judge with check.py's own rules.
Result per item: PASS, FAIL (won't start / buffering / frozen / black / no sound), NOT_AVAILABLE
("not released yet" / "coming soon"), or ERROR (the monitor broke, not the item).
Results: runs/sweep/results.jsonl, one line per item. Items already there are skipped, so a stopped
sweep continues where it left off. No retry and no Slack (BR-001). Stops on runs/PAUSE and when another
check holds the lock. A refused stream (401/403) fails only that item, after a check that the saved login
still works (My Aha shows "Active plan:"); if My Aha can't tell, the item is ERROR (retried next run).
Logged out, or REFUSED_STOP refused items in a row, stops the sweep: "re-login needed" (BR-003). Clips are kept only for FAIL, up to CLIP_CAP_MB.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from monitor import config, state, sweep


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, required=True, help="check at most this many unchecked items")
    ap.add_argument("--type", action="append", choices=sweep.TYPES + sweep.OTHER, help="only this type (repeatable); default the four of sweep.TYPES")
    ap.add_argument("--again", action="store_true", help="check titles already checked too, oldest check first (D-104)")
    a = ap.parse_args()
    if config.PAUSE_FILE.exists():
        print("Paused (runs/PAUSE exists). Nothing checked.")
        sys.exit(0)
    if not state.acquire_lock():
        print("Another check is running. Exiting.")
        sys.exit(0)
    try:
        sys.exit(1 if asyncio.run(sweep.main(a.limit, tuple(a.type or sweep.TYPES), a.again)) else 0)
    finally:
        config.LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    cli()
