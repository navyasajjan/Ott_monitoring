"""Live Watcher (D-119): python -m monitor.cli.livewatch --target NAME [--hours H]   (one item)
                         python -m monitor.cli.livewatch --plan                     (the watch list, D-121; the worker starts it)

Plays one live channel non-stop and records every second (monitor/livewatch.py). Runs until stopped (Ctrl-C, the
kill switch runs/PAUSE, the project pause), the login expires, or --hours pass. Prints to runs/logs/livewatch-*.log too.
A platform target needs `live_watch_ok: true` in targets.yaml (the platform team's written OK, Safety 3/4)."""

from __future__ import annotations

import argparse
import asyncio
import sys

from monitor import config, flowstore, livewatch, logfile, streams


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    if "--health" not in sys.argv:
        logfile.tee("livewatch")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target")
    ap.add_argument("--plan", action="store_true", help="keep every item on the dashboard's watch list playing (D-121)")
    ap.add_argument("--hours", type=float, default=None, help="stop after this many hours (default: until stopped)")
    ap.add_argument("--health", action="store_true", help="exit 0 if this target's watcher beat within a minute (Docker)")
    a = ap.parse_args()
    if a.health:  # Docker: the watched items beat within a minute (the plan: each active watch-list row)
        from monitor import db
        keys = [a.target] if a.target else [r["ref"] if r["kind"] == "target" else f"title-{r['ref']}" for r in livewatch.plan()]
        fresh = {r["target"] for r in db.connect().execute("SELECT target FROM live_watch WHERE ended_at IS NULL AND last_beat > now() - interval '60 seconds'")}
        sys.exit(0 if set(keys) <= fresh else 1)
    if a.plan:
        try:
            asyncio.run(livewatch.manage())
        except KeyboardInterrupt:
            pass
        sys.exit(0)
    if not a.target:
        ap.error("--target or --plan")
    target = next(({**t, "key": t["name"]} for t in config.load_targets() if t["name"] == a.target), None)
    project = flowstore.project(config.project_of(target)) if target else None
    if why := livewatch.why_not(target, project) or (target and streams.play_problem(target)):
        print(f"Not watched: {why}")
        sys.exit(1)
    if not project or project["state"] != "active":
        print(f"Not watched: project {config.project_of(target)} is not active")  # type: ignore[arg-type]
        sys.exit(1)
    try:
        why = asyncio.run(livewatch.run(target, project, a.hours))  # type: ignore[arg-type]
    except KeyboardInterrupt:
        why = "stopped by hand"
    sys.exit(0 if why in ("stopped by hand", "paused (kill switch or project pause)") or why.endswith("h done") else 1)


if __name__ == "__main__":
    cli()
