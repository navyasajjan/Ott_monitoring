"""Run one queued pipeline (P3): python pipeline.py --run ID

The worker starts this. Stages run one after another in "after" order; inside a stage, items run one after
another: a flow runs its pinned published version (monitor/cli/flow.py), a package runs its built-in checks
(check.py rules, no Slack) and then its flows. Same rules as check.py: refused while paused, one check at a time
(lock), never retried. The kill switch between items stops the rest (CANCELLED). Progress is saved after each item.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from monitor import config, flowstore, pipeline, registry, state, store


async def _flow(fid: int, ver: int, job_id: int | None) -> dict[str, Any]:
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
    rid = flowstore.add_run(fid, ver, False, clean, flowstore.snapshot(target, APP))
    if job_id:
        flowstore.link_job([rid], job_id)
    async with async_playwright() as pw:
        ok = await flow_cli.run_one(pw, rid)
    r = flowstore.run(rid)
    return {"kind": "flow", "id": fid, "version": ver, "name": name, "flow_run": rid,
            "result": "passed" if ok else ("error" if r and r["state"] == "error" else "failed")}


async def _package(pid: int, job_id: int | None) -> dict[str, Any]:
    from monitor import runner

    p = store.get(pid)
    if not p or p["archived"]:
        return {"kind": "package", "id": pid, "name": p["name"] if p else f"package {pid}", "result": "error", "note": "package missing or archived"}
    checks = [t for t in p["tests"] if not t.startswith("flow:") and t in registry.by_id()]
    names = {t["name"] for t in config.load_targets()}
    targets = [t for t in p["targets"] if t in names]
    failed, parts = 0, []
    if checks and targets:
        n = await runner.main(targets, False)  # check.py's own rules, no Slack
        failed += n
        parts.append(f"checks: {len(targets) - n} of {len(targets)} targets passed")
    for t in p["tests"]:
        if t.startswith("flow:") and t[5:].isdigit():
            pub = flowstore.published(int(t[5:]))
            r = await _flow(int(t[5:]), pub["version"], job_id) if pub else {"result": "error", "name": t}
            failed += r["result"] != "passed"
            parts.append(f"{r['name']}: {r['result']}")
    return {"kind": "package", "id": pid, "name": p["name"], "result": "passed" if not failed else "failed", "note": "; ".join(parts)[:300]}


async def run(rid: int) -> bool:
    r = flowstore.pipeline_run(rid)
    if not r or r["state"] != "queued":
        print(f"pipeline run {rid}: not queued, skipped")
        return True
    project = flowstore.project(r["project"])
    if not project or project["state"] != "active":
        flowstore.update_pipeline_run(rid, state="error", ended_at=flowstore.now(),
                                      stages={"_": {"state": "BLOCKED", "note": f"project {r['project']} is not active"}})
        return False
    d = r["definition"]
    stages = pipeline.order(d["stages"]) or []
    on_fail = {s["id"]: s.get("on_fail", "stop") for s in stages}
    states: dict[str, str] = {}
    progress: dict[str, Any] = {s["id"]: {"state": "QUEUED", "items": []} for s in stages}
    flowstore.update_pipeline_run(rid, state="running", started_at=flowstore.now(), stages=progress)
    print(f"pipeline run {rid}: {r['name']} ({len(stages)} stages)", flush=True)
    for st in stages:
        sid = st["id"]
        if config.PAUSE_FILE.exists():
            states[sid] = "CANCELLED"
            progress[sid] = {"state": "CANCELLED", "note": "paused (kill switch)", "items": []}
            continue
        if why := pipeline.blocked_by(st, states, on_fail):
            states[sid] = "BLOCKED"
            progress[sid] = {"state": "BLOCKED", "note": why, "items": []}
            flowstore.update_pipeline_run(rid, stages=progress)
            continue
        progress[sid] = {"state": "RUNNING", "items": []}
        flowstore.update_pipeline_run(rid, stages=progress)
        print(f"  stage {sid}: {st.get('name', sid)}", flush=True)
        for it in st["items"]:
            res = await (_flow(it["id"], it["version"], r["job_id"]) if it["kind"] == "flow" else _package(it["id"], r["job_id"]))
            progress[sid]["items"].append(res)
            flowstore.update_pipeline_run(rid, stages=progress)
            print(f"    {res['kind']} {res['name']}: {res['result']}", flush=True)
        states[sid] = "PASSED" if all(i["result"] == "passed" for i in progress[sid]["items"]) else "FAILED"
        progress[sid]["state"] = states[sid]
        flowstore.update_pipeline_run(rid, stages=progress)
    ok = all(s == "PASSED" for s in states.values())
    final = "passed" if ok else "cancelled" if "CANCELLED" in states.values() and "FAILED" not in states.values() else "failed"
    flowstore.update_pipeline_run(rid, state=final, ended_at=flowstore.now(), stages=progress)
    print(f"pipeline run {rid}: {final.upper()}", flush=True)
    return ok


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=int, required=True, help="pipeline run id")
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
