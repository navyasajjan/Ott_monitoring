"""Test Cases and Test Flows as cards, and each one's execution journey (D-70). Real data only: a built-in test's
result in a run comes from that run (the monitor run's own per-test record when a monitor chose the tests, else the
run's result codes, when every test ran); a flow's from its flow runs and step results. No run = no numbers.

A built-in test is judged inside one shared playback (the built-in steps open app -> ... -> screenshot), so its
duration is that check run's duration, and its "judging step" is watch_playback (playback rules) or shadow_checks
(shadow checks). Built-in tests are engine rules: they cannot be edited, only duplicated into an editable flow."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from monitor import config, flowstore, monitors, registry
from monitor.dashboard.routes.flows import Body, api_flow_create
from monitor.dashboard.services.readers import all_runs
from monitor.flow.engine import SPECS
from monitor.playback.browser import PLAY_TARGET

router = APIRouter()
HISTORY = 30  # runs shown in Run History; cards show the last 10


def _targets(project: str) -> dict[str, dict[str, Any]]:
    return {t["name"]: t for t in config.load_targets() if config.project_of(t) == project}


def _chosen() -> dict[str, dict[str, str]]:
    """Check run folder -> the per-test results its monitor run recorded (only the tests that monitor chose)."""
    out: dict[str, dict[str, str]] = {}
    for r in monitors.runs(limit=1000):
        for it in (r["results"] or {}).get("items") or []:
            if it.get("run_id") and isinstance(it.get("tests"), dict):
                out[it["run_id"]] = it["tests"]
    return out


def _check_runs(project: str) -> list[dict[str, Any]]:
    names = _targets(project)
    return [r for r in all_runs() if r["target"] in names and r["source"] != "fault"]  # newest first; lab faults never count


def _result(test: dict[str, Any], run: dict[str, Any], chosen: dict[str, dict[str, str]]) -> str | None:
    """CLEAR / FAIL for this test in this run; None if the test did not run in it."""
    if run["id"] in chosen:
        res = chosen[run["id"]].get(test["id"])
        return None if res == "NOT_APPLICABLE" else res  # a Live TV test on a movie did not run (D-75)
    if test["status"] not in registry.RUNNABLE:
        return None
    return registry.test_result(test, registry.run_codes({"reasons": run["reasons"], "stats": run["stats"]}))


def _rate(words: list[str], good: str) -> float | None:
    words = [w for w in words if w != "ERROR"]  # our browser broke: the stream was not judged, so not in the rate
    return round(100 * sum(w == good for w in words) / len(words), 1) if words else None


def _test_history(test: dict[str, Any], runs: list[dict[str, Any]], chosen: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    out = []
    for r in runs:
        if (res := _result(test, r, chosen)) is not None:
            out.append({"run": r["id"], "target": r["target"], "at": r["started_at"], "result": res,
                        "duration_s": r["duration_s"], "summary": r["summary"]})
    return out


def _flow_history(fid: int) -> list[dict[str, Any]]:
    out = []
    for r in flowstore.runs(fid, limit=200):
        took = None
        if r.get("started_at") and r.get("ended_at"):
            from datetime import datetime
            took = round((datetime.fromisoformat(r["ended_at"]) - datetime.fromisoformat(r["started_at"])).total_seconds(), 1)
        out.append({"flow_run": r["id"], "run": r["run_id"], "at": r["created_at"], "result": r["state"].upper(),
                    "duration_s": took, "trial": r["trial"], "version": r["version"], "reasons": r.get("reasons") or []})
    return out


def _about(test: dict[str, Any]) -> str:
    """A plain description: the registry note, else what makes the test fail."""
    return test.get("note") or (f"Fails when the run reports {', '.join(test['codes'])}" if test["codes"] else "")


def _judge(test: dict[str, Any]) -> str:
    return "shadow_checks" if test["status"] in ("shadow", "partial") else "watch_playback"


@router.get("/api/projects/{project}/cards")
def api_cards(project: str) -> dict[str, Any]:
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    runs, chosen = _check_runs(project), _chosen()
    tests = []
    for t in registry.TESTS:
        if t["status"] not in registry.RUNNABLE:
            continue
        h = _test_history(t, runs, chosen)
        tests.append({"key": t["id"], "kind": "test", "id": t["id"], "name": t["name"], "category": t["category"],
                      "description": _about(t), "status": t["status"], "steps": len(PLAY_TARGET),
                      "last_result": h[0]["result"] if h else None, "last_duration_s": h[0]["duration_s"] if h else None,
                      "pass_rate": _rate([x["result"] for x in h], "CLEAR"), "runs": len(h),
                      "recent": [{"result": x["result"], "at": x["at"], "run": x["run"]} for x in h[:10]]})
    flows = []
    for f in flowstore.all_flows(project):
        if f["archived"]:
            continue
        h = _flow_history(f["id"])
        done = [x for x in h if x["result"] in ("PASSED", "FAILED")]
        d = f["definition"]
        flows.append({"key": f"flow:{f['id']}", "kind": "flow", "id": f["id"], "name": f["name"], "category": ", ".join(d.get("tags") or []) or "Flow",
                      "description": d.get("objective", ""), "status": "published" if f["published"] else f["state"],
                      "steps": len(d.get("steps") or []), "stages": [s["action"] for s in d.get("steps") or []],
                      "published": f["published"], "last_result": h[0]["result"] if h else None,
                      "last_duration_s": h[0]["duration_s"] if h else None, "pass_rate": _rate([x["result"] for x in done], "PASSED"),
                      "runs": len(h), "recent": [{"result": x["result"], "at": x["at"], "run": x["flow_run"]} for x in h[:10]]})
    return {"tests": tests, "flows": flows}


def _log(run_id: str) -> list[str]:
    """The run's own step log (log.txt: at most 200 lines, no tokens, D-31)."""
    f = config.RUNS / run_id / "log.txt"
    return f.read_text(encoding="utf-8", errors="replace").splitlines() if f.exists() else []


def _files(run_id: str | None) -> list[dict[str, str]]:
    if not run_id or not (config.RUNS / run_id).is_dir():
        return []
    keep = (".png", ".mp4", ".webm", ".txt", ".json")
    return [{"name": p.name, "url": f"/evidence/{run_id}/{p.name}"} for p in sorted((config.RUNS / run_id).iterdir())
            if p.is_file() and p.suffix in keep]


@router.get("/api/projects/{project}/journey/test/{tid}")
def api_test_journey(project: str, tid: str) -> dict[str, Any]:
    test = registry.by_id().get(tid)
    if not test or test["status"] not in registry.RUNNABLE or not flowstore.project(project):
        raise HTTPException(404, "no such runnable test in this project")
    runs = _check_runs(project)
    chosen = _chosen()
    h = _test_history(test, runs, chosen)
    last = next((r for r in runs if h and r["id"] == h[0]["run"]), None)
    judge = _judge(test)
    did = {s["action"]: s for s in ((last or {}).get("stats") or {}).get("steps") or []}
    steps = []
    for n, s in enumerate(PLAY_TARGET, 1):
        a = s["action"]
        ran = did.get(a)
        mine = a == judge
        failed = mine and h and h[0]["result"] == "FAIL"
        steps.append({"n": n, "action": a, "title": SPECS.get(a, {}).get("title", a), "about": SPECS.get(a, {}).get("note", ""),
                      "prerequisite": "the step before it passed" if n > 1 else "target reachable, login saved if needed",
                      "judges": mine, "expected": f"none of {', '.join(test['codes'])}" if mine else None,
                      "actual": ((last or {}).get("summary") if failed else "no problem found") if mine and h else None,
                      "status": ("FAILED" if failed else ran["status"]) if ran else ("NOT_RUN" if last else None),
                      "duration_s": round(ran["end_s"] - ran["start_s"], 2) if ran and ran.get("end_s") is not None else None,
                      "error": ", ".join(r for r in (last or {}).get("reasons", []) if r.split(":")[0] in test["codes"]) if failed else None})
    tg = _targets(project)
    return {"kind": "test", "id": tid, "name": test["name"], "category": test["category"], "status": test["status"],
            "description": _about(test), "steps": steps,
            "last": last and {"run": last["id"], "target": last["target"], "at": last["started_at"], "result": h[0]["result"],
                              "duration_s": last["duration_s"], "summary": last["summary"], "log": _log(last["id"]),
                              "files": _files(last["id"])},
            "history": h[:HISTORY], "pass_rate": _rate([x["result"] for x in h], "CLEAR"),
            "config": {"result_codes": test["codes"], "status": test["status"], "note": test.get("note", ""),
                       "judged_in": judge, "editable": False,
                       "targets": [{"id": n, "window_s": t.get("window_s"), "live": bool(t.get("live"))} for n, t in tg.items()]}}


@router.get("/api/journey/flow/{fid}")
def api_flow_journey(fid: int) -> dict[str, Any]:
    f = next((x for x in flowstore.all_flows() if x["id"] == fid), None)  # latest version + published number
    if not f:
        raise HTTPException(404, "no such flow")
    d = f["definition"]
    h = _flow_history(fid)
    last = h[0] if h else None
    did = {s["step_id"]: s for s in (flowstore.steps(last["flow_run"]) if last else [])}
    steps = []
    for n, s in enumerate(d.get("steps") or [], 1):
        r = did.get(s.get("id"))
        steps.append({"n": n, "action": s["action"], "title": s.get("name") or SPECS.get(s["action"], {}).get("title", s["action"]),
                      "about": SPECS.get(s["action"], {}).get("note", ""), "params": s.get("params") or {},
                      "prerequisite": s.get("when") or ("the step before it passed" if n > 1 else "target reachable"),
                      "on_fail": s.get("on_fail", "stop"), "timeout_s": s.get("timeout_s"), "judges": True,
                      "expected": r and r["expected"], "actual": r and r["actual"], "status": r and r["status"],
                      "duration_s": round(r["end_s"] - r["start_s"], 2) if r and r["end_s"] is not None and r["start_s"] is not None else None,
                      "error": r and r["error"]})
    done = [x for x in h if x["result"] in ("PASSED", "FAILED")]
    return {"kind": "flow", "id": fid, "name": f["name"], "category": ", ".join(d.get("tags") or []) or "Flow",
            "status": "published" if f["published"] else f["state"], "description": d.get("objective", ""), "steps": steps,
            "last": last and {"run": last["run"], "flow_run": last["flow_run"], "at": last["at"], "result": last["result"],
                              "duration_s": last["duration_s"], "summary": ", ".join(last["reasons"]) or last["result"].lower(),
                              "log": [f"{x['ts']}  [{x['category']}] {x['message']}" for x in flowstore.logs(last["flow_run"])],
                              "files": _files(last["run"])},
            "history": h[:HISTORY], "pass_rate": _rate([x["result"] for x in done], "PASSED"),
            "config": {"target": d.get("target"), "version": f.get("version"), "published": f["published"],
                       "tags": d.get("tags") or [], "editable": True, "project": f["project"]}}


@router.post("/api/projects/{project}/tests/{tid}/duplicate")
def api_test_duplicate(project: str, tid: str, request: Request) -> dict[str, Any]:
    """A built-in test as an editable flow: its public built-in steps on the project's first target."""
    test = registry.by_id().get(tid)
    tg = _targets(project)
    if not test or not tg:
        raise HTTPException(404, "no such test, or the project has no target")
    name, target = next(iter(tg.items()))
    steps = [{"id": f"s{n}", "action": s["action"]} for n, s in enumerate(PLAY_TARGET, 1)  # only steps that work on it
             if SPECS.get(s["action"], {}).get("public") and target["kind"] in (SPECS[s["action"]].get("kinds") or (target["kind"],))]
    return api_flow_create(project, Body(definition={"schema_version": 1, "name": f"{test['name']} (copy)"[:80],
                                                      "objective": _about(test) or test["name"], "target": name,
                                                      "tags": [test["category"]], "steps": steps}), request)
