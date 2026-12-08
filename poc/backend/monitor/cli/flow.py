"""Run queued user-made test flows (P1): python flow.py --run ID [--run ID ...]

The worker starts this for trial runs and for package runs with flows. Same rules as check.py: refused while
paused, one check at a time (lock), no Slack, never retried. Each flow is validated again before it runs and only
runs if its project is active; the result goes to the flow_runs row (steps + logs) and the run folder (evidence).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from monitor import config, flowstore, monitors, pause, state


async def run_one(pw: object, rid: int) -> bool:
    """One flow run. Returns True if it passed."""
    from monitor.flow.validate import validate
    from monitor.playback import browser

    r = flowstore.run(rid)
    if not r or r["state"] != "queued":
        print(f"flow run {rid}: not queued, skipped")
        return True
    project = flowstore.project(r["project"])
    clean, issues = validate(r["definition"])
    target = next((t for t in config.load_targets() if t["name"] == r["definition"]["target"]), None)
    if not project or project["state"] != "active" or issues or not clean or not target \
            or config.project_of(target) != r["project"]:
        why = (f"project {r['project']} is {project['state'] if project else 'missing'}" if not project or project["state"] != "active"
               else "; ".join(i["message"] for i in issues) or "target not in this project")
        print(f"flow run {rid}: not run: {why}")
        flowstore.finish_run(rid, "error", None, [f"NOT_RUN: {why}"[:200]], [], [])
        return False
    chosen = ((r.get("snapshot") or {}).get("target") or {}).get("state")
    if chosen and chosen != target.get("state") and monitors.safe_session(chosen):  # the monitor's test account (D-69)
        target = {**target, "state": chosen}
    flowstore.start_run(rid)
    lines: list[str] = []
    print(f"flow run {rid}: {r['name']} v{r['version']} on {target['name']}", flush=True)
    try:
        v, out = await browser.check_once(pw, target, flow=clean["steps"], lines=lines,  # type: ignore[arg-type]
                                          on_start=lambda o: flowstore.set_folder(rid, o.name))
    except Exception as e:  # noqa: BLE001  # monitor-side crash: check_once wrote the log and a MONITOR_ERROR result
        out = getattr(e, "run_folder", None) or max((p for p in config.RUNS.glob(f"*_{target['name']}") if p.is_dir()), default=None)
        res = json.loads((out / "result.json").read_text()) if out and (out / "result.json").exists() else {}
        flowstore.finish_run(rid, "error", out.name if out else None, [f"MONITOR_ERROR:{type(e).__name__}"],
                             res.get("stats", {}).get("steps", []), lines)
        print(f"  MONITOR_ERROR {type(e).__name__}: {e}")
        return False
    flowstore.finish_run(rid, "passed" if v.ok else "failed", out.name, v.reasons, v.stats.get("steps", []), lines)
    print(f"  {'PASS' if v.ok else 'FAIL'} {v.reasons}  -> {out}", flush=True)
    return v.ok


async def main(ids: list[int]) -> int:
    from playwright.async_api import async_playwright

    failed = 0
    async with async_playwright() as pw:
        for rid in ids:
            if config.PAUSE_FILE.exists():  # the kill switch also stops the rest
                print("Paused (runs/PAUSE exists): remaining flows not run.")
                break
            fr = flowstore.run(rid)
            f = flowstore.get(fr["flow_id"]) if fr else None
            if f and pause.is_paused(f["project"]):
                print(f"flow run {rid}: project {f['project']} is paused or not active (D-68, D-89): not run")
                flowstore.finish_run(rid, "cancelled", None, ["PROJECT_PAUSED"], [], [])
                continue
            failed += not await run_one(pw, rid)
    return failed


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=int, action="append", required=True, help="flow run id (repeatable)")
    a = ap.parse_args()
    if config.PAUSE_FILE.exists():
        print("Paused (runs/PAUSE exists). Nothing run.")
        sys.exit(0)
    if not state.acquire_lock():
        print("Another check is running. Exiting.")
        sys.exit(0)
    try:
        sys.exit(1 if asyncio.run(main(a.run)) else 0)
    finally:
        config.LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    cli()
