"""Automated pipelines (P3, ui.md §8): save, validate, run, cancel (through the job queue), progress per stage.
A pipeline only holds published flows of its project and packages; branches never run at the same time."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from monitor import flowstore, pipeline, store
from monitor.dashboard.routes.jobs import enqueue
from monitor.dashboard.services.readers import audit, status

router = APIRouter()


class Body(BaseModel):
    definition: dict[str, Any]


class Archive(BaseModel):
    archived: bool


def _choices(project: str) -> tuple[dict[int, str], dict[int, str]]:
    flows = {f["id"]: f["name"] for f in flowstore.all_flows(project) if f["published"] and not f["archived"]}
    packages = {p["id"]: p["name"] for p in store.all_packages() if not p["archived"]}
    return flows, packages


def _pipeline(pid: int) -> dict[str, Any]:
    p = flowstore.pipeline(pid)
    if not p:
        raise HTTPException(404, "no such pipeline")
    return p


def _run_view(r: dict[str, Any]) -> dict[str, Any]:
    st = r["state"]
    if st in ("queued", "running") and r.get("job_state") in ("cancelled", "failed", "done"):
        st = "cancelled" if r["job_state"] == "cancelled" else "error"
    return {**r, "state": st}


def _view(p: dict[str, Any]) -> dict[str, Any]:
    flows, packages = _choices(p["project"])
    return {**p, "issues": pipeline.validate(p["definition"], flows, packages),
            "depth": pipeline.depth(p["definition"].get("stages") or []),
            "runs": [_run_view(r) for r in flowstore.pipeline_runs(p["id"])]}


@router.get("/api/pipelines")
def api_pipelines(project: str | None = None) -> list[dict[str, Any]]:
    return [{**p, "last": next(iter(flowstore.pipeline_runs(p["id"], 1)), None)} for p in flowstore.pipelines(project)]


@router.get("/api/projects/{project}/pipeline-items")
def api_pipeline_items(project: str) -> dict[str, Any]:
    """What a stage may hold: the project's published flows and the runnable packages."""
    flows, packages = _choices(project)
    return {"flows": [{"id": k, "name": v} for k, v in flows.items()], "packages": [{"id": k, "name": v} for k, v in packages.items()]}


@router.post("/api/projects/{project}/pipelines")
def api_pipeline_create(project: str, body: Body, request: Request) -> dict[str, Any]:
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    if not str(body.definition.get("name", "")).strip():
        raise HTTPException(422, "give the pipeline a name")
    pid = flowstore.create_pipeline(project, body.definition)
    audit("pipeline-create", request, pipeline=pid, project=project)
    return _view(_pipeline(pid))


@router.get("/api/pipelines/{pid}")
def api_pipeline(pid: int) -> dict[str, Any]:
    return _view(_pipeline(pid))


@router.put("/api/pipelines/{pid}")
def api_pipeline_save(pid: int, body: Body, request: Request) -> dict[str, Any]:
    _pipeline(pid)
    flowstore.save_pipeline(pid, body.definition)
    audit("pipeline-save", request, pipeline=pid)
    return _view(_pipeline(pid))


@router.post("/api/pipelines/{pid}/archive")
def api_pipeline_archive(pid: int, body: Archive, request: Request) -> dict[str, Any]:
    _pipeline(pid)
    flowstore.archive_pipeline(pid, body.archived)
    audit("pipeline-archive" if body.archived else "pipeline-restore", request, pipeline=pid)
    return _view(_pipeline(pid))


@router.post("/api/pipelines/{pid}/run")
def api_pipeline_run(pid: int, request: Request) -> dict[str, Any]:
    """Validate, pin each flow's published version, queue one job. Same queue and limits as every run."""
    p = _pipeline(pid)
    if p["archived"]:
        raise HTTPException(409, "pipeline is archived")
    proj = flowstore.project(p["project"])
    if not proj or proj["state"] != "active":
        raise HTTPException(409, f"project {p['project']} is not active: no runs (CLAUDE.md Safety 3)")
    flows, packages = _choices(p["project"])
    issues = pipeline.validate(p["definition"], flows, packages)
    if issues:
        raise HTTPException(422, "not valid: " + "; ".join(i["message"] for i in issues[:3]))
    d = {**p["definition"], "stages": [
        {**st, "items": [{**it, "version": flowstore.published(it["id"])["version"]} if it["kind"] == "flow" else it  # type: ignore[index]
                         for it in st["items"]]} for st in p["definition"]["stages"]]}
    rid = flowstore.add_pipeline_run(pid, d)
    jid = enqueue("pipeline", {"pipeline_run": rid}, request, pipeline=pid)
    flowstore.link_pipeline_job(rid, jid)
    return {"pipeline_run": rid, "status": status()}


@router.get("/api/pipeline-runs/{rid}")
def api_pipeline_run_detail(rid: int) -> dict[str, Any]:
    r = flowstore.pipeline_run(rid)
    if not r:
        raise HTTPException(404, "no such pipeline run")
    return {**_run_view(r), "depth": pipeline.depth(r["definition"].get("stages") or [])}
