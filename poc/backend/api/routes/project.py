"""App Discovery (read-only), Project Settings (plan v2 M6, D-67) and the per-project pause (D-68).

App Discovery shows what the monitor knows about a project's app: pages, elements and player facts from
app_map.yaml, each marked unverified when its line says so. Nothing is crawled (a crawler would be platform load
and needs its own OK). Project Settings changes one thing: the project's minimum interval between scheduled runs,
only with the platform team's OK (D-62), never under MIN_FLOOR, and logged to runs/audit.jsonl."""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from monitor import config, db, flowstore, streams
from api.services.readers import audit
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


class StreamsAtOnce(BaseModel):
    streams_at_once: int = Field(ge=1, le=4)


@router.put("/api/projects/{project}/streams")
def api_project_streams(project: str, body: StreamsAtOnce, request: Request) -> dict[str, Any]:
    """How many items of one run play at once on this project (D-109). More than 1 only with the platform team's written
    OK; every change is audited."""
    p = flowstore.project(project)
    if not p:
        raise HTTPException(404, "no such project")
    db.connect().execute("UPDATE projects SET streams_at_once=%s WHERE id=%s", (body.streams_at_once, project))
    audit("project-streams", request, project=project, streams_at_once=body.streams_at_once, was=p["streams_at_once"])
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


STREAMS_PROJECT = "test-streams"  # the only project the UI adds streams to (D-93; platforms need the written OK, Safety 3)


@router.get("/api/projects/{project}/streams")
def api_streams(project: str) -> dict[str, Any]:
    """The project's test streams: from targets.yaml (read-only here) and added from the dashboard (D-93)."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    if project != STREAMS_PROJECT:
        return {"can_add": False, "yaml": [], "added": []}
    yaml = [{"name": t["name"], "kind": t["kind"], "live": bool(t.get("live")), "source": t["source"]}
            for t in config.load_targets() if config.project_of(t) == project and t.get("added") != "dashboard"]
    added = [{k: (v.isoformat(timespec="seconds") if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in streams.rows()]
    return {"can_add": True, "yaml": yaml, "added": added}


class NewStream(BaseModel):
    name: str = Field(max_length=40)
    kind: Literal["hls", "dash"]
    url: str = Field(max_length=500)
    live: bool = False
    note: str | None = Field(None, max_length=300)


@router.post("/api/projects/{project}/streams")
def api_stream_add(project: str, body: NewStream, request: Request) -> dict[str, Any]:
    """Add a public HLS / DASH test stream (D-93): checked, then fetched once to see it answers, then stored."""
    if project != STREAMS_PROJECT:
        raise HTTPException(409, f"streams are added only to {STREAMS_PROJECT}: a platform target needs the platform team's written OK (Safety 3)")
    name, url = body.name.strip().lower(), body.url.strip()
    yaml_text = (config.ROOT / "config" / "targets.yaml").read_text(encoding="utf-8")  # commented-out targets too: re-enabling one must not clash
    taken = ({t["name"] for t in config.load_targets()} | {r["name"] for r in streams.rows()}  # disabled ones too
             | set(re.findall(r"name:\s*([\w-]+)", yaml_text)) | {p["id"] for p in flowstore.projects()})
    if why := streams.check(name, body.kind, url, taken):
        raise HTTPException(422, why)
    if why := streams.probe(body.kind, url):
        raise HTTPException(422, why)
    streams.add(name, body.kind, url, body.live, (body.note or "").strip() or None, getattr(request.state, "user", None))
    audit("stream-add", request, name=name, kind=body.kind, live=body.live)
    return api_streams(project)


class StreamState(BaseModel):
    enabled: bool


@router.post("/api/projects/{project}/streams/{name}/state")
def api_stream_state(project: str, name: str, body: StreamState, request: Request) -> dict[str, Any]:
    """Disable (or enable again) a stream added from the dashboard. Its runs stay; monitors that list it get
    'not in targets' for it until it is enabled again."""
    if project != STREAMS_PROJECT or not streams.set_enabled(name, body.enabled):
        raise HTTPException(404, "no such stream added from the dashboard")
    audit("stream-enable" if body.enabled else "stream-disable", request, name=name)
    return api_streams(project)
