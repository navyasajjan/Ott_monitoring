"""Run one queued monitor run (plan v2, D-62): python runmonitor.py --run ID

The worker starts this. Items run one after another, as saved:
  check  one target, only its selected tests (check.py rules: lock, no retry on a platform, alerts as the monitor says)
  flow   the flow's published version (flow.py rules); its steps, logs and evidence are its flow run
  sweep  one catalogue batch (sweep.py rules, at most 200, no Slack)
An item that fails with on_fail "stop" blocks every item after it (BLOCKED, not FAILED); "continue" carries on.
The kill switch between items cancels the rest. Progress is saved after each item.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from monitor import config, flowstore, monitors, pause, registry, state


async def run_flow(fid: int, ver: int, job_id: int | None, session: str | None = None) -> dict[str, Any]:
    """Run one published flow version; returns the item result."""
    from playwright.async_api import async_playwright

    from monitor.cli import flow as flow_cli
    from monitor.flow.validate import validate
    from monitor.playback.browser import APP

    v = flowstore.version(fid, ver)
    f = flowstore.get(fid)
    name = f["name"] if f else f"flow {fid}"
    clean, issues = validate(v["definition"]) if v else (None, [{"message": "version not found"}])
    target = next((t for t in config.load_targets() if clean and t["name"] == clean["target"]), None)
    if issues or not clean or not target:
        return {"kind": "flow", "id": fid, "version": ver, "name": name, "result": "error",
                "note": "; ".join(i["message"] for i in issues)[:200] or "target missing"}
    if session and config.needs_login(target):  # the monitor's test account (D-69)
        target = {**target, "state": session}
    rid = flowstore.add_run(fid, ver, False, clean, flowstore.snapshot(target, APP))
    if job_id:
        flowstore.link_job([rid], job_id)
    async with async_playwright() as pw:
        ok = await flow_cli.run_one(pw, rid)
    r = flowstore.run(rid)
    return {"kind": "flow", "id": fid, "version": ver, "name": name, "flow_run": rid,
            "result": "passed" if ok else ("error" if r and r["state"] == "error" else "failed")}


def check_result(tests: list[str], row: dict[str, Any] | None) -> dict[str, Any]:
    """A check item's result from runner.main's row and the run folder: state, evidence folder, each test's result."""
    if row is None:
        return {"state": "ERROR", "note": "not checked (login expired or control stream failing: see the log)"}
    res: dict[str, Any] = {}
    folder = Path(row["out"])
    if (folder / "result.json").exists():
        res = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    codes = registry.run_codes(res) if res else {str(r).split(":")[0] for r in row["reasons"]}
    st = "PASSED" if row["ok"] else "ERROR" if any(str(r).startswith("MONITOR_ERROR") for r in row["reasons"]) else "FAILED"
    return {"state": st, "run_id": folder.name if folder != config.RUNS else None, "reasons": row["reasons"],
            "tests": registry.results_for(tests, codes), "not_selected": (res.get("stats") or {}).get("not_selected", [])}


def where(target: dict[str, Any] | None, d: dict[str, Any]) -> str | None:
    """Why this target may not run under the run's environment and account (D-69); None if it may."""
    if not target:
        return "not in targets.yaml"
    env = d.get("environment")
    if env and env["state"] != "active":
        return f"environment {env['name']} is {env['state']}"
    if env and config.env_of(target) != env["name"]:
        return f"{target['name']} is in environment {config.env_of(target)}, not {env['name']}"
    acc = d.get("account")
    if acc and config.needs_login(target):
        if not monitors.safe_session(acc["session_file"]):
            return f"test account {acc['label']} has no usable session file"
        if not (config.ROOT / acc["session_file"]).exists():
            return f"test account {acc['label']} is not logged in (Logins & Test Accounts)"
    return None


def session_of(d: dict[str, Any]) -> str | None:
    return (d.get("account") or {}).get("session_file")


async def run_item(it: dict[str, Any], d: dict[str, Any], job_id: int | None) -> dict[str, Any]:
    if it["kind"] == "check":
        from monitor import runner

        target = next((t for t in config.load_targets() if t["name"] == it["target"]), None)
        if why := where(target, d):
            return {"state": "ERROR", "note": why}
        want = registry.codes_for(it.get("tests") or [])
        if not want:
            return {"state": "ERROR", "note": "no runnable test selected"}
        rows: list[dict[str, Any]] = []
        await runner.main([it["target"]], bool((d.get("alerts") or {}).get("slack")), want, d.get("window_s"), rows, session_of(d))
        return check_result(it["tests"], rows[0] if rows else None)
    if it["kind"] == "flow":
        pub = flowstore.published(int(it["flow"]))
        if not pub:
            return {"state": "ERROR", "note": f"flow {it['flow']} has no published version"}
        target = next((t for t in config.load_targets() if t["name"] == pub["definition"].get("target")), None)
        if why := where(target, d):
            return {"state": "ERROR", "note": why}
        r = await run_flow(int(it["flow"]), pub["version"], job_id, session_of(d))
        return {"state": {"passed": "PASSED", "failed": "FAILED"}.get(r["result"], "ERROR"), "name": r["name"],
                "flow_run": r.get("flow_run"), "note": r.get("note", "")}
    if it["kind"] == "sweep":
        from monitor import sweep

        limit = int(it.get("limit", 0))
        if not 1 <= limit <= 200:  # CLAUDE.md Safety 5
            return {"state": "ERROR", "note": "a catalogue batch is 1 to 200 titles"}
        bad = await sweep.main(limit, sweep.TYPES)
        return {"state": "PASSED" if not bad else "FAILED", "note": "results: Run History > Catalogue sweep"}
    return {"state": "ERROR", "note": f"unknown item kind {it['kind']!r}"}


def final_state(items: list[dict[str, Any]]) -> str:
    states = [i["state"] for i in items]
    if all(s == "PASSED" for s in states):
        return "passed"
    if "CANCELLED" in states and not {"FAILED", "ERROR"} & set(states):
        return "cancelled"
    return "failed"


async def run(rid: int) -> bool:
    r = monitors.run(rid)
    if not r or r["state"] != "queued":
        print(f"monitor run {rid}: not queued, skipped")
        return True
    project = flowstore.project(r["project"])
    if not project or project["state"] != "active":
        monitors.update_run(rid, state="error", ended_at=monitors._now(),
                            results={"items": [], "note": f"project {r['project']} is not active"})
        return False
    if pause.is_paused(r["project"]):  # paused after it was queued (D-68)
        monitors.update_run(rid, state="cancelled", ended_at=monitors._now(),
                            results={"items": [], "note": f"project {r['project']} is paused"})
        return True
    d = r["definition"]
    out: list[dict[str, Any]] = [{"n": n, "kind": it["kind"], "item": it, "state": "QUEUED"} for n, it in enumerate(d["items"], 1)]
    monitors.update_run(rid, state="running", started_at=monitors._now(), results={"items": out})
    print(f"monitor run {rid}: {r['name']} ({len(out)} items, group {d.get('group')})", flush=True)
    stopped_by: int | None = None
    for row in out:
        it = row["item"]
        if config.PAUSE_FILE.exists():
            row.update(state="CANCELLED", note="paused (kill switch)")
        elif stopped_by:
            row.update(state="BLOCKED", note=f"item {stopped_by} failed and is set to stop the run")
        else:
            row.update(state="RUNNING")
            monitors.update_run(rid, results={"items": out})
            row.update(await run_item(it, d, r["job_id"]))
            if row["state"] in ("FAILED", "ERROR") and it.get("on_fail", "stop") == "stop":
                stopped_by = row["n"]
        monitors.update_run(rid, results={"items": out})
        print(f"  {row['n']}. {it['kind']} {it.get('target') or it.get('flow') or it.get('limit')}: {row['state']}", flush=True)
    final = final_state(out)
    monitors.update_run(rid, state=final, ended_at=monitors._now(), results={"items": out})
    print(f"monitor run {rid}: {final.upper()}", flush=True)
    return final == "passed"


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=int, required=True, help="monitor run id")
    a = ap.parse_args()
    if config.PAUSE_FILE.exists():
        print("Paused (runs/PAUSE exists). Nothing run.")
        sys.exit(0)
    if not state.acquire_lock():
        print("Another check is running. Exiting.")
        sys.exit(0)
    try:
        sys.exit(0 if asyncio.run(run(a.run)) else 1)
    finally:
        config.LOCK_FILE.unlink(missing_ok=True)
