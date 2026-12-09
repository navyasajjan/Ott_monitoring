"""Auto-clean (D-120): keep the disk from filling when checks run all day. python -m monitor.cleanup [--dry-run]

Run folders (runs/<YYYYmmdd-HHMMSS>_<target>/ only): after PASSED_DAYS a passed check keeps only its small files
(result.json, log.txt, steps.json, shot.png); after FAILED_DAYS a failed one drops its videos too. The folder itself
stays, so History, incidents and labels keep working. Also: job logs (runs/jobs) after JOB_DAYS, daily log files
(runs/logs) after LOG_DAYS, Live Watcher screenshots after FAILED_DAYS, its per-minute numbers after MINUTE_DAYS
(its events stay). Nothing else in runs/ is touched (sweep results, catalogue files, eval, labels, audit, backups).
The worker runs it once a day."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from monitor import config

PASSED_DAYS, FAILED_DAYS, JOB_DAYS, LOG_DAYS, MINUTE_DAYS = 7, 30, 30, 14, 90
KEEP = {"result.json", "log.txt", "steps.json", "shot.png"}
RUN_DIR = re.compile(r"^\d{8}-\d{6}_.+")
HEAVY_FAILED = {"pwvideo", "clip.webm", "clip.mp4", "trace.zip", "ffmpeg.log", "samples.json"}


def _age_days(p: Path, now: float) -> float:
    return (now - p.stat().st_mtime) / 86400


def _remove(p: Path, dry: bool) -> int:
    size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else p.stat().st_size
    if not dry:
        shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    return size


def run(dry: bool = False, now: float | None = None, runs: Path | None = None) -> dict[str, Any]:
    now, runs = now or time.time(), runs or config.RUNS
    freed, done = 0, {"passed": 0, "failed": 0, "job_logs": 0, "day_logs": 0, "watch_shots": 0}
    for d in (x for x in runs.iterdir() if x.is_dir() and RUN_DIR.match(x.name)) if runs.is_dir() else []:
        try:
            ok = json.loads((d / "result.json").read_text(encoding="utf-8")).get("ok") if (d / "result.json").exists() else False
        except ValueError:
            ok = False
        days = PASSED_DAYS if ok else FAILED_DAYS
        if _age_days(d / "result.json" if (d / "result.json").exists() else d, now) < days:
            continue
        drop = [f for f in d.iterdir() if (f.name not in KEEP) if ok or f.name in HEAVY_FAILED]
        if drop:
            freed += sum(_remove(f, dry) for f in drop)
            done["passed" if ok else "failed"] += 1
    for sub, days, key, pat in (("jobs", JOB_DAYS, "job_logs", "*.log"), ("logs", LOG_DAYS, "day_logs", "*.log"),
                                ("livewatch", FAILED_DAYS, "watch_shots", "**/*.png")):
        for f in (runs / sub).glob(pat) if (runs / sub).is_dir() else []:
            if f.is_file() and _age_days(f, now) >= days:
                freed += _remove(f, dry)
                done[key] += 1
    if not dry:
        try:
            from monitor import db
            db.connect().execute("DELETE FROM live_watch_minutes WHERE minute < now() - make_interval(days => %s)", (MINUTE_DAYS,))
            db.connect().execute("DELETE FROM live_watch_log WHERE at < now() - make_interval(days => %s)", (LOG_DAYS,))
        except Exception:  # noqa: BLE001  # no database (tests, a laptop without Postgres): files only
            pass
    return {**done, "freed_mb": round(freed / 1e6, 1), "dry_run": dry}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="only say what would be removed")
    print(run(ap.parse_args().dry_run))
