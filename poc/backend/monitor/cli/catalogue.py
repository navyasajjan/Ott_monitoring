"""Get latest (D-117): python -m monitor.cli.catalogue --project aha

Re-reads the project's platform title lists (monitor/catalogue_fetch.py, no playback) and loads them into the database
(new titles marked New, missing ones Removed) and into the project's catalogue file (the title picker and title checks
read it; the old file is kept as .prev). Refused while paused or while another check holds the lock. Nothing is loaded
if the login has expired or the new list looks cut short (fewer than half the titles now listed)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from datetime import datetime, timezone

from monitor import catalogue, config, db, pause, state, titles

SHORT = 0.5  # a new list under half the current one is treated as cut short, never as titles removed


def too_short(new: int, now: int) -> bool:
    return now > 0 and new < now * SHORT


async def run(project: str) -> int:
    from monitor import catalogue_fetch
    from monitor.playback.browser import LoggedOut

    src = titles.source(project)
    if not src:
        print(f"Project {project} has no platform catalogue.")
        return 1
    target, path = src
    print(f"Get latest for {project}: reading the lists of {target['name']} (one request at a time, at most "
          f"{catalogue_fetch.MAX_REQUESTS}, no playback)", flush=True)
    try:
        items, rows, made = await catalogue_fetch.fetch(target, lambda m: print(m, flush=True))
    except LoggedOut as e:
        print(f"Nothing loaded. {e}")
        return 1
    catalogue.ensure_loaded(project)
    now = db.connect().execute("SELECT count(*) AS n FROM catalogue_items WHERE project=%s AND removed_at IS NULL",
                               (project,)).fetchone()["n"]
    print(f"{len(items)} titles in {rows} rows ({made} requests); {now} listed before", flush=True)
    if too_short(len(items), now):
        print(f"Nothing loaded: {len(items)} is under half of the {now} titles listed now, so the list looks cut short "
              "(not marked removed). Try again later.")
        return 1
    r = catalogue.apply(project, items, datetime.now(timezone.utc), "platform", "Get latest")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".prev"))
    os.replace(tmp, path)  # whole file or nothing
    print(f"Loaded: {r['total']} titles, {r['added']} new, {r['removed']} removed. File updated: {path.name}", flush=True)
    return 0


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    a = ap.parse_args()
    if config.PAUSE_FILE.exists() or pause.is_paused(a.project):
        print("Paused: nothing read.")
        sys.exit(0)
    if not state.acquire_lock():  # one thing at a time on the platform (Safety 4)
        print("Another check is running. Exiting.")
        sys.exit(0)
    try:
        sys.exit(asyncio.run(run(a.project)))
    finally:
        config.LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    cli()
