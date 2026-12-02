"""App Discovery (read-only), Project Settings (plan v2 M6, D-67) and the per-project pause (D-68).

App Discovery shows what the monitor knows about a project's app: pages, elements and player facts from
app_map.yaml, each marked unverified when its line says so. Nothing is crawled (a crawler would be platform load
and needs its own OK). Project Settings changes one thing: the project's minimum interval between scheduled runs,
only with the platform team's OK (D-62), never under MIN_FLOOR, and logged to runs/audit.jsonl."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from monitor import config, db, flowstore
from monitor.dashboard.services.readers import audit
from monitor.playback import player_api
from monitor.playback.browser import APP

router = APIRouter()
MIN_FLOOR = 5  # minutes: plan v2 §5; lower only with a new decision


def unverified() -> set[str]:
    """Keys whose line in app_map.yaml says 'unverified' (top level, nav or elements)."""
    text = player_api.APP_MAP.read_text(encoding="utf-8") if player_api.APP_MAP.exists() else ""
    return {m.group(1) for line in text.splitlines() if "unverified" in line.lower()
            and (m := re.match(r"\s*([A-Za-z_][\w-]*)\s*:", line))}


@router.get("/api/projects/{project}/app-map")
def api_project_app_map(project: str) -> dict[str, Any]:
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    if not any(t.get("kind") == "page" and config.project_of(t) == project for t in config.load_targets()):
        return {"pages": {}, "elements": {}, "facts": {}, "unverified": []}
    facts = {k: v for k, v in APP.items() if isinstance(v, str) and k not in ("login_check_page",)}
    return {"pages": APP.get("nav", {}), "elements": APP.get("elements", {}), "facts": facts, "unverified": sorted(unverified())}


class Settings(BaseModel):
    min_interval_min: int = Field(ge=MIN_FLOOR, le=1440)


@router.put("/api/projects/{project}/settings")
def api_project_settings(project: str, body: Settings, request: Request) -> dict[str, Any]:
    """The project's minimum interval. Change it only with the platform team's OK (D-62); every change is audited."""
    p = flowstore.project(project)
    if not p:
        raise HTTPException(404, "no such project")
    db.connect().execute("UPDATE projects SET min_interval_min=%s WHERE id=%s", (body.min_interval_min, project))
    audit("project-settings", request, project=project, min_interval_min=body.min_interval_min, was=p["min_interval_min"])
    return flowstore.project(project) or {}


class Pause(BaseModel):
    paused: bool
    confirm: str = Field("", max_length=80)  # resume only: the project id, typed by a person (D-74)
    reason: str = Field("", max_length=300)


@router.post("/api/projects/{project}/pause")
def api_project_pause(project: str, body: Pause, request: Request) -> dict[str, Any]:
    """Pause or resume one project (D-68). Paused: nothing of it is scheduled, queued, started or run; a queued
    job of it is cancelled by the worker. The global kill switch (runs/PAUSE) still stops everything.
    Pausing is one click; resuming needs the project id typed again and a reason, both checked here (D-74)."""
    p = flowstore.project(project)
    if not p:
        raise HTTPException(404, "no such project")
    reason = body.reason.strip()
    if not body.paused and (body.confirm.strip() != project or len(reason) < 5):
        raise HTTPException(422, f"to resume, type the project id '{project}' and a reason (at least 5 characters)")
    db.connect().execute("UPDATE projects SET paused=%s WHERE id=%s", (body.paused, project))
    audit("project-pause" if body.paused else "project-resume", request, project=project,
          **({} if body.paused else {"reason": reason}))
    return flowstore.project(project) or {}
