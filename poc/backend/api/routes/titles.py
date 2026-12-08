"""The platform catalogue page (D-103): every title in the database, with search, filters, pages and series ->
seasons -> episodes. Read only for now: "Get latest" (re-reading the lists from the platform) comes later."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from monitor import catalogue, flowstore, jobqueue, titles
from api.routes.jobs import enqueue

router = APIRouter()


@router.get("/api/projects/{project}/catalogue")
def api_catalogue(project: str, tab: str | None = None, q: str = Query("", max_length=100), access: str = "",
                  new: bool = False, removed: bool = False, parent: str | None = None, page: int = Query(0, ge=0)) -> dict[str, Any]:
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    if not titles.source(project):
        return {"has_catalogue": False}
    catalogue.ensure_loaded(project)
    return {"has_catalogue": True, "last_refresh": catalogue.last_refresh(project),
            **catalogue.listing(project, tab, q, access, new, removed, parent, page)}


@router.post("/api/projects/{project}/catalogue/refresh")
def api_catalogue_refresh(project: str, request: Request) -> dict[str, Any]:
    """Get latest (D-117): queue one re-read of the platform's title lists (no playback). One at a time per project."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    if not titles.source(project):
        raise HTTPException(409, f"{project} has no platform catalogue")
    if any(j["kind"] == "catalogue" and j["state"] in ("queued", "running") and (j["args"] or {}).get("project") == project
           for j in jobqueue.recent(50)):
        raise HTTPException(409, "Get latest is already waiting or running")
    return {"job": enqueue("catalogue", {"project": project}, request, project=project)}
