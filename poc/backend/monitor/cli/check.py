"""OTT stream monitor POC: open a stream, watch it, decide PASS/FAIL, alert Slack.

Usage:
    python check.py                    # check every target, control stream first
    python check.py --target NAME      # check one target
    python check.py --no-alert         # dry run, print only
    python check.py --login NAME       # log in by hand once, save the session

Kill switch: create runs/PAUSE (or stop the cron job).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from monitor import config, registry, runner, state
from monitor.login import login


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # a Windows console (cp1252) crashed on Playwright's box-drawn errors
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", action="append", help="check only this target (repeatable)")
    ap.add_argument("--no-alert", action="store_true", help="print results, send nothing to Slack")
    ap.add_argument("--login", metavar="NAME", help="log in by hand for this target and save the session")
    ap.add_argument("--tests", metavar="ID,ID", help="run only these tests (registry ids, D-62); default every test")
    a = ap.parse_args()
    if a.login:
        asyncio.run(login(a.login))
        sys.exit(0)
    if config.PAUSE_FILE.exists() or os.getenv("MONITOR_PAUSED") == "1":
        print("Paused (runs/PAUSE exists). Nothing checked.")
        sys.exit(0)
    if not state.acquire_lock():
        print("Another check is running. Exiting.")
        sys.exit(0)
    try:
        want = registry.codes_for(a.tests.split(",")) if a.tests else None
        sys.exit(1 if asyncio.run(runner.main(a.target, not a.no_alert, want)) else 0)
    finally:
        config.LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    cli()
