"""Re-judge saved runs under the current stall rule (D-85) without changing them.

A run's result.json is the record of what the monitor said at the time and is never edited. When the current
rule would judge the run's stalls differently, the new reading goes into rejudge.json beside it.

    python -m monitor.cli.rejudge        # list runs whose BUFFERING verdict changes
    python -m monitor.cli.rejudge --write   # also write rejudge.json into each of them

Only BUFFERING is re-judged: the other reasons need the recording (ffmpeg) or the target's settings, which
this rule change does not touch, so they are kept as they were.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from monitor import config, sweep
from monitor.detection.rules import decide

RULE = "D-85"
RUNS = config.RUNS


def skip_of(folder: Path) -> float | None:
    """The target's skip_s, as the check used it; None if the target is no longer in targets.yaml."""
    name = folder.name[16:]
    name = sweep.TARGET if name.startswith("sweep-") else name  # catalogue items play the catalogue target
    t = next((t for t in config.load_targets() if t["name"] == name), None)
    return float(t.get("skip_s", 0)) if t else None


def rejudge(folder: Path) -> dict | None:
    """The new evaluation of one run folder, or None when it does not change (or cannot be read, or its target and
    so its skip_s is unknown)."""
    try:
        old = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        samples = json.loads((folder / "samples.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(samples, list) or not isinstance(old.get("reasons"), list):
        return None
    st = old.get("stats") or {}
    # stalls were never judged: login expired / never started (decide stops early) or BUFFERING not selected
    if {"SESSION_EXPIRED", "NO_START"} & set(old["reasons"]) or "BUFFERING" in st.get("not_selected", []):
        return None
    if (skip := skip_of(folder)) is None:
        return None
    v = decide(samples, 0, None, live="live_flat_s" in st, expect_audio=False, skip_s=skip)
    was, now = "BUFFERING" in old["reasons"], "BUFFERING" in v.reasons
    if was == now:
        return None
    reasons = [r for r in old["reasons"] if r != "BUFFERING"] + (["BUFFERING"] if now else [])
    keep = ("stall_max_s", "stall_total_s", "startup_stall_s", "mid_stall_s", "stall_at_startup")
    return {"rule": RULE, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "original": {"ok": old.get("ok"), "reasons": old["reasons"]},
            "new": {"ok": not reasons, "reasons": reasons, "stats": {k: v.stats[k] for k in keep if k in v.stats}}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="write rejudge.json beside each changed run")
    ap.add_argument("--runs", type=Path, default=RUNS)
    a = ap.parse_args(argv)
    changed = 0
    for folder in sorted(p for p in a.runs.iterdir() if p.is_dir()):
        new = rejudge(folder)
        if new is None:
            continue
        changed += 1
        print(f"{folder.name}: {new['original']['reasons']} -> {new['new']['reasons'] or 'PASS'}")
        if a.write:
            (folder / "rejudge.json").write_text(json.dumps(new, indent=2), encoding="utf-8")
    print(f"{changed} run(s) judged differently under {RULE}" + (" (rejudge.json written)" if a.write else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
