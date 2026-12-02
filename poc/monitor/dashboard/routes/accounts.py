"""Logins & Test Accounts (plan v2 M5, D-66): which targets of a project need a login, whether a session is saved
and since when, and a Log in button. Log in queues `check.py --login NAME` for the worker: a visible Chrome opens,
the email is filled in, the person types the OTP there and closes the window when done (CLAUDE.md Safety 7, D-40).
No OTP, password or cookie ever passes through the API; only the session file's name and time are read."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from monitor import config, db, flowstore
from monitor.dashboard.routes.jobs import enqueue
from monitor.dashboard.services.readers import status

router = APIRouter()


def _logins(project: str) -> list[dict[str, Any]]:
    return [t for t in config.load_targets() if config.project_of(t) == project and config.needs_login(t)]


@router.get("/api/projects/{project}/accounts")
def api_accounts(project: str) -> list[dict[str, Any]]:
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    labels = {r["session_file"]: r["label"] for r in db.connect().execute(
        "SELECT label, session_file FROM test_accounts WHERE project=%s", (project,)).fetchall()}
    out = []
    for t in _logins(project):
        f = config.ROOT / config.state_path(t)
        out.append({"target": t["name"], "account": labels.get(str(config.state_path(t)).replace("\\", "/"), t["name"]),
                    "logged_in": f.exists(),
                    "saved_at": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds") if f.exists() else None})
    return out


@router.post("/api/projects/{project}/accounts/{target}/login")
def api_login(project: str, target: str, request: Request) -> dict[str, Any]:
    """Open the login window (through the worker). Refused for a target that needs no login or a blocked project."""
    p = flowstore.project(project)
    if not p or p["state"] != "active":
        raise HTTPException(409, f"project {project} is not active: no login (CLAUDE.md Safety 3)")
    if target not in {t["name"] for t in _logins(project)}:
        raise HTTPException(422, f"{target} needs no login in {project}")
    enqueue("login", {"target": target}, request, project=project)
    return status()
