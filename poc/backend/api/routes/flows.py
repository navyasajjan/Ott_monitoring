"""Projects, the Action Library and user-made test flows (P1, D-54): create, save, validate, trial-run, publish,
duplicate, archive; flow runs with step results and logs. Runs go through the job queue (B2) and flow.py:
one stream at a time, never retried, refused while paused, only on active projects."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from monitor import config, flowstore, sweep
from api.routes.jobs import enqueue, refuse_if_paused
from api.services.readers import all_runs, audit, status
from monitor.flow.engine import SPECS
from monitor.flow.validate import validate
from monitor.playback.browser import APP

router = APIRouter()


class Body(BaseModel):
    definition: dict[str, Any]


class Archive(BaseModel):
    archived: bool


def _targets_of(pid: str) -> list[dict[str, Any]]:
    return [t for t in config.load_targets() if config.project_of(t) == pid]


def _run_project(target: str, projects: dict[str, str]) -> str | None:
    """A run folder's project: its target's; catalogue runs (sweep, picked title, search) belong to the catalogue target's
    project, as in readers.py."""
    if target.startswith(("sweep-", "title-", "search-")):
        target = sweep.TARGET
    return projects.get(target) or ("test-streams" if target.startswith("lab-") else None)


@router.get("/api/projects")
def api_projects() -> list[dict[str, Any]]:
    """Landing cards: each project with its targets, flows, last run and failures in the last 24 h."""
    of = {t["name"]: config.project_of(t) for t in config.load_targets()}
    since = (datetime.now() - timedelta(hours=24)).isoformat()
    runs = all_runs()  # newest first
    flows = flowstore.all_flows()
    out = []
    for p in flowstore.projects():
        mine = [r for r in runs if _run_project(r["target"], of) == p["id"] and r.get("source") != "fault"]  # D-29
        out.append({**p, "targets": [n for n, pid in of.items() if pid == p["id"]],
                    "flows": sum(f["project"] == p["id"] and not f["archived"] for f in flows),
                    "published": sum(f["project"] == p["id"] and bool(f["published"]) and not f["archived"] for f in flows),
                    "last_run": mine[0]["started_at"] if mine else None,
                    "runs_24h": sum(r["started_at"] >= since for r in mine),
                    "failures_24h": sum(r["started_at"] >= since and r["result"] == "FAIL" for r in mine),
                    "catalogue": of.get(sweep.TARGET) == p["id"]})  # Check live TV / sweep run only in this project
    return out


@router.get("/api/actions")
def api_actions() -> list[dict[str, Any]]:
    """The Action Library: what each action does, where it works, its parameters (JSON schema)."""
    return [{k: v for k, v in s.items() if k != "params"} | {"params": s["params"].model_json_schema()}
            for s in SPECS.values() if s["public"]]


@router.get("/api/app-map")
def api_app_map(target: str) -> dict[str, Any]:
    """Page and element names a flow on this target may use (names and selectors; no URLs, no logins)."""
    t = next((t for t in config.load_targets() if t["name"] == target), None)
    if not t:
        raise HTTPException(404, "no such target")
    if t["kind"] != "page":
        return {"kind": t["kind"], "nav": {}, "elements": {}}
    return {"kind": "page", "nav": APP.get("nav", {}), "elements": APP.get("elements", {})}


def _flow(fid: int) -> dict[str, Any]:
    f = flowstore.get(fid)
    if not f:
        raise HTTPException(404, "no such flow")
    return f


def _same_project(pid: str, definition: dict[str, Any]) -> None:
    t = next((t for t in config.load_targets() if t["name"] == definition.get("target")), None)
    if t and config.project_of(t) != pid:
        raise HTTPException(422, f"target {t['name']} belongs to project {config.project_of(t)}, not {pid}")


def _view(f: dict[str, Any]) -> dict[str, Any]:
    return {**f, "runs": [_run_view(r) for r in flowstore.runs(f["id"], limit=30)]}


def _run_view(r: dict[str, Any]) -> dict[str, Any]:
    """Until monitors.settle() has stored it (worker loop, Cancel): what happened to the job, by the same rule (D-72)."""
    st, js = r["state"], r.get("job_state")
    if st in ("queued", "running") and js not in (None, "queued", "running"):
        st = ("cancelled" if st == "queued" else "aborted") if js in ("cancelled", "aborted") else "error"
    return {**r, "state": st}


@router.get("/api/flows")
def api_flows(project: str | None = None) -> list[dict[str, Any]]:
    last = {}
    for r in flowstore.runs(limit=500):
        last.setdefault(r["flow_id"], _run_view(r))
    return [{**f, "last": last.get(f["id"])} for f in flowstore.all_flows(project)]


@router.post("/api/projects/{pid}/flows")
def api_flow_create(pid: str, body: Body, request: Request) -> dict[str, Any]:
    p = flowstore.project(pid)
    if not p:
        raise HTTPException(404, "no such project")
    if not body.definition.get("name"):
        raise HTTPException(422, "give the flow a name")
    _same_project(pid, body.definition)
    fid = flowstore.create(pid, body.definition)
    audit("flow-create", request, flow=fid, project=pid)
    return _view(_flow(fid))


@router.get("/api/flows/{fid}")
def api_flow(fid: int) -> dict[str, Any]:
    return _view(_flow(fid))


@router.put("/api/flows/{fid}")
def api_flow_save(fid: int, body: Body, request: Request) -> dict[str, Any]:
    f = _flow(fid)
    _same_project(f["project"], body.definition)
    ver = flowstore.save(fid, body.definition)
    audit("flow-save", request, flow=fid, version=ver)
    return _view(_flow(fid))


@router.post("/api/flows/{fid}/validate")
def api_flow_validate(fid: int, request: Request) -> dict[str, Any]:
    """Check the latest version; never runs anything. Returns the issues (empty = valid)."""
    f = _flow(fid)
    v = flowstore.version(fid)
    clean, issues = validate(v["definition"])
    if clean:
        try:
            _same_project(f["project"], clean)
        except HTTPException as e:
            issues.append({"step": None, "field": "target", "message": e.detail})
    flowstore.set_checked(fid, v["version"], clean, issues)
    audit("flow-validate", request, flow=fid, version=v["version"], issues=len(issues))
    return {"issues": issues, "flow": _view(_flow(fid))}


def _queue(fid: int, ver: dict[str, Any], trial: bool, request: Request) -> int:
    f = _flow(fid)
    if f["archived"]:
        raise HTTPException(409, "flow is archived")
    p = flowstore.project(f["project"])
    if not p or p["state"] != "active":
        raise HTTPException(409, f"project {f['project']} is {p['state'] if p else 'missing'}: no runs (CLAUDE.md Safety 3)")
    refuse_if_paused(f["project"])  # before the flow run row is made
    clean, issues = validate(ver["definition"])
    if issues or not clean:
        raise HTTPException(422, "not valid: " + "; ".join(i["message"] for i in issues[:3]))
    target = next(t for t in config.load_targets() if t["name"] == clean["target"])
    rid = flowstore.add_run(fid, ver["version"], trial, clean, flowstore.snapshot(target, APP))
    jid = enqueue("flow", {"flow_runs": [rid]}, request, project=f["project"], flow=fid, version=ver["version"], trial=trial)
    flowstore.link_job([rid], jid)
    return rid


@router.post("/api/flows/{fid}/trial")
def api_flow_trial(fid: int, request: Request) -> dict[str, Any]:
    """Queue one real run of the latest version (it must be valid). Same queue and limits as every run."""
    ver = flowstore.version(fid)
    if ver["state"] == "draft":
        raise HTTPException(409, "validate the flow first")
    rid = _queue(fid, ver, True, request)
    return {"flow_run": rid, "status": status()}


@router.post("/api/flows/{fid}/run")
def api_flow_run(fid: int, request: Request) -> dict[str, Any]:
    """Queue a run of the published version."""
    ver = flowstore.published(fid)
    if not ver:
        raise HTTPException(409, "publish the flow first")
    rid = _queue(fid, ver, False, request)
    return {"flow_run": rid, "status": status()}


@router.post("/api/flows/{fid}/publish")
def api_flow_publish(fid: int, request: Request) -> dict[str, Any]:
    """Create -> validate -> trial run -> review -> publish (ui.md §5): needs a finished trial of this version."""
    ver = flowstore.version(fid)
    if ver["state"] == "published":
        raise HTTPException(409, "already published")
    if ver["state"] != "validated":
        raise HTTPException(409, "validate the flow first")
    clean, issues = validate(ver["definition"], publish=True)
    if issues:
        raise HTTPException(422, "; ".join(i["message"] for i in issues[:3]))
    if not any(r["version"] == ver["version"] and r["trial"] and r["state"] in ("passed", "failed")
               for r in flowstore.runs(fid, limit=200)):
        raise HTTPException(409, "do a trial run of this version and review it first")
    flowstore.publish(fid, ver["version"])
    audit("flow-publish", request, flow=fid, version=ver["version"])
    return _view(_flow(fid))


@router.post("/api/flows/{fid}/duplicate")
def api_flow_duplicate(fid: int, request: Request) -> dict[str, Any]:
    f = _flow(fid)
    d = dict(flowstore.version(fid)["definition"])
    d["name"] = f"{d.get('name', f['name'])} (copy)"[:80]
    new = flowstore.create(f["project"], d)
    audit("flow-duplicate", request, flow=new, source=fid)
    return _view(_flow(new))


@router.post("/api/flows/{fid}/archive")
def api_flow_archive(fid: int, body: Archive, request: Request) -> dict[str, Any]:
    _flow(fid)
    flowstore.archive(fid, body.archived)
    audit("flow-archive" if body.archived else "flow-restore", request, flow=fid)
    return _view(_flow(fid))


def _flow_run(rid: int) -> dict[str, Any]:
    r = flowstore.run(rid)
    if not r:
        raise HTTPException(404, "no such flow run")
    return r


@router.get("/api/flow-runs/{rid}")
def api_flow_run_detail(rid: int) -> dict[str, Any]:
    """One run: the definition that ran, each step (expected, actual, status, evidence), log categories."""
    r = _run_view(_flow_run(rid))
    steps = flowstore.steps(rid) or (_live_steps(r) if r["state"] == "running" else [])
    return {**r, "steps": steps, "categories": flowstore.CATEGORIES}


def _live_steps(r: dict[str, Any]) -> list[dict[str, Any]]:
    """While a flow plays: its steps so far from the run folder's steps.json (RUNNING = started, not ended), the
    rest WAITING. Stored as step_results when the run ends."""
    f = config.RUNS / (r.get("run_id") or "-") / "steps.json"
    try:
        done = {s["n"]: s for s in json.loads(f.read_text(encoding="utf-8"))} if r.get("run_id") and f.exists() else {}
    except (OSError, ValueError):  # caught mid-write: the next refresh reads it
        done = {}
    out = []
    for n, st in enumerate(r["definition"].get("steps") or [], 1):
        s = done.get(n, {})
        out.append({"n": n, "step_id": st.get("id", f"s{n}"), "action": st["action"],
                    "status": s.get("status") or ("RUNNING" if s else "WAITING"), "start_s": s.get("start_s"),
                    "end_s": s.get("end_s"), "expected": s.get("expected"), "actual": s.get("actual"),
                    "error": s.get("error"), "note": s.get("note"), "evidence": s.get("evidence") or []})
    return out


@router.get("/api/flow-runs/{rid}/logs")
def api_flow_run_logs(rid: int, category: str | None = None, q: str | None = None) -> list[dict[str, Any]]:
    r = _flow_run(rid)
    if r["state"] == "running" and r.get("run_id") and not flowstore.logs(rid):  # still playing: the live log.txt
        f = config.RUNS / r["run_id"] / "log.txt"
        rows = [{"ts": ln[:8], "category": flowstore.category(ln[10:]), "message": ln[10:]}
                for ln in (f.read_text(encoding="utf-8", errors="replace").splitlines() if f.exists() else [])]
        return [x for x in rows if (not category or x["category"] == category) and (not q or q.lower() in x["message"].lower())]
    return flowstore.logs(rid, category, q)


@router.get("/api/flow-runs/{rid}/logs.txt", response_class=PlainTextResponse)
def api_flow_run_logs_txt(rid: int, category: str | None = None, q: str | None = None) -> PlainTextResponse:
    """Download (lines were cleaned of tokens when logged, D-31)."""
    _flow_run(rid)
    text = "\n".join(f"{x['ts']}  [{x['category']}]  {x['message']}" for x in flowstore.logs(rid, category, q))
    return PlainTextResponse(text + "\n", headers={"Content-Disposition": f'attachment; filename="flow-run-{rid}.log"'})
