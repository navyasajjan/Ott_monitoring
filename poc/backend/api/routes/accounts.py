"""Logins & Test Accounts (plan v2 M5, D-66): which targets of a project need a login, whether a session is saved
and since when, and a Log in button. Log in queues `check.py --login NAME` for the worker: a visible Chrome opens,
the email is filled in, the person types the OTP there and closes the window when done (CLAUDE.md Safety 7, D-40).
No OTP, password or cookie ever passes through the API; only the session file's name and time are read."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from monitor import config, db, flowstore, sweep
from api.routes.jobs import enqueue
from api.services.readers import all_runs, audit, status

router = APIRouter()


def expired_at(f: Any, target: str) -> str | None:
    """When a check made after this login was saved found the site logged out (D-115 stats.logged_out): that run's time,
    so the Logins page says Expired instead of Saved. None if no such check, or a later one played. The catalogue target's
    titles, searches and title checks use the same login (title-, search-, sweep- run folders)."""
    if not f.is_file() or not config.RUNS.is_dir():
        return None
    since = datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y%m%d-%H%M%S")
    mine = lambda n: n[16:] == target or (target == sweep.TARGET and n[16:].split("-")[0] in ("title", "search", "sweep"))  # noqa: E731
    for n in sorted((p.name for p in config.RUNS.iterdir() if len(p.name) > 16 and p.name[:15] > since and mine(p.name)), reverse=True)[:30]:
        r = config.RUNS / n / "result.json"
        res = json.loads(r.read_text(encoding="utf-8")) if r.is_file() else {}
        if res.get("ok") or (res.get("stats") or {}).get("start_s") is not None:  # played after the login: it works
            return None
        if (res.get("stats") or {}).get("logged_out"):
            return datetime.strptime(n[:15], "%Y%m%d-%H%M%S").isoformat()
    return None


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
        out.append({"target": t["name"], "title": t.get("title") or t["name"],
                    "account": labels.get(str(config.state_path(t)).replace("\\", "/"), t.get("title") or t["name"]),
                    "logged_in": f.exists(), "expired_at": expired_at(f, t["name"]),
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


# ---------------------------------------------------------------- project details (D-109)
# Environments with their test accounts and last run, and the last run of each target. An account's email lives only in
# secrets/accounts.json (CLAUDE.md Safety 8) and leaves the API masked; Postgres keeps the label and the session file name.

ACCOUNTS_FILE = "secrets/accounts.json"
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")


def _emails() -> dict[str, str]:
    f = config.ROOT / ACCOUNTS_FILE
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _mask(email: str | None) -> str | None:
    """pr***@ex***.com: enough to tell two accounts apart, not enough to log in with."""
    if not email or "@" not in email:
        return None
    user, host = email.split("@", 1)
    return f"{user[:2]}***@{host[:2]}***{'.' + host.rsplit('.', 1)[1] if '.' in host else ''}"


def _last(runs: list[dict[str, Any]]) -> dict[str, Any] | None:
    r = max(runs, key=lambda r: r["started_at"], default=None)
    return {k: r[k] for k in ("id", "started_at", "result", "summary")} if r else None


@router.get("/api/projects/{project}/details")
def api_project_details(project: str) -> dict[str, Any]:
    p = flowstore.project(project)
    if not p:
        raise HTTPException(404, "no such project")
    mine = [t for t in config.load_targets() if config.project_of(t) == project]
    names = {t["name"] for t in mine}
    cat = next((t for t in mine if t["name"] == sweep.TARGET), None)  # catalogue runs (sweep / title / search) play this target
    runs: dict[str, list[dict[str, Any]]] = {}
    for r in all_runs():
        name = "catalogue" if r["target"].startswith(("sweep-", "title-", "search-")) else r["target"]
        if (name in names or (name == "catalogue" and cat)) and r.get("source") != "fault":
            runs.setdefault(name, []).append(r)
    rows = [(t["name"], t.get("title") or t["name"], config.env_of(t), "Live TV" if t.get("live") else t["kind"]) for t in mine]
    if cat:  # the channel's own runs and the catalogue's titles apart, so a movie is never shown as the channel's last run
        rows.append(("catalogue", "Catalogue titles (movies, shows, trailers, shorts)", config.env_of(cat), "Catalogue"))
    targets = [{"name": n, "title": title, "env": env, "kind": kind, "last_run": _last(runs.get(n, [])), "runs": len(runs.get(n, []))}
               for n, title, env, kind in rows]
    con = db.connect()
    envs = con.execute("SELECT * FROM environments WHERE project=%s ORDER BY state = 'active' DESC, name", (project,)).fetchall()
    accs = con.execute("SELECT * FROM test_accounts WHERE project=%s ORDER BY id", (project,)).fetchall()
    emails, login_of = _emails(), {str(config.state_path(t)).replace("\\", "/"): t["name"] for t in mine if config.needs_login(t)}
    out_envs = []
    for e in envs:
        acc = []
        for a in (a for a in accs if a["environment_id"] == e["id"]):
            f = config.ROOT / (a["session_file"] or "-")
            target = login_of.get(a["session_file"] or "")
            acc.append({"id": a["id"], "label": a["label"], "email": _mask(emails.get(str(a["id"]))), "target": target,
                        "logged_in": f.is_file(), "expired_at": expired_at(f, target) if target else None, "saved_at": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds") if f.is_file() else None,
                        "can_log_in": bool(target) and e["state"] == "active" and p["state"] == "active"})
        in_env = [r for t in targets if t["env"] == e["name"] for r in runs.get(t["name"], [])]
        out_envs.append({"id": e["id"], "name": e["name"], "base_url": e["base_url"], "state": e["state"], "accounts": acc,
                         "streams_at_once": e.get("streams_at_once"),
                         "last_run": _last(in_env)})
    return {"project": p, "environments": out_envs, "targets": targets}


class NewEnvironment(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,19}$")  # staging, production, uat ...
    base_url: str = Field(max_length=200)

    @field_validator("base_url")
    @classmethod
    def _scheme_host_only(cls, v: str) -> str:
        u = urlsplit(v.strip())
        if u.scheme != "https" or not u.hostname or u.username or u.password or u.path.strip("/") or u.query or u.fragment:
            raise ValueError("Site address must be https://host only (no path, query or login)")
        return f"https://{u.netloc}"


@router.post("/api/projects/{project}/environments")
def api_add_environment(project: str, body: NewEnvironment, request: Request) -> dict[str, Any]:
    """Always added as blocked: nothing runs on it until the platform team's OK is confirmed in writing and a person
    unblocks it outside the dashboard (CLAUDE.md Safety 3)."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    row = db.connect().execute("INSERT INTO environments (project, name, base_url, state) VALUES (%s,%s,%s,'blocked') "
                               "ON CONFLICT (project, name) DO NOTHING RETURNING id", (project, body.name, body.base_url)).fetchone()
    if not row:
        raise HTTPException(409, f"{project} already has an environment {body.name}")
    audit("environment-add", request, project=project, environment=body.name, base_url=body.base_url, state="blocked")
    return api_project_details(project)


class EnvStreams(BaseModel):
    streams_at_once: int | None = Field(None, ge=1, le=4)  # None: the project's setting (production: 1)


@router.put("/api/projects/{project}/environments/{name}/streams")
def api_environment_streams(project: str, name: str, body: EnvStreams, request: Request) -> dict[str, Any]:
    """How many items of one run play at once in this environment (D-128). More than 1 only with the platform team's
    written OK (Safety 4); every change is audited."""
    con = db.connect()
    env = con.execute("SELECT * FROM environments WHERE project=%s AND name=%s", (project, name)).fetchone()
    if not env:
        raise HTTPException(404, "no such environment")
    con.execute("UPDATE environments SET streams_at_once=%s WHERE id=%s", (body.streams_at_once, env["id"]))
    audit("environment-streams", request, project=project, environment=name, streams_at_once=body.streams_at_once,
          was=env["streams_at_once"])
    return api_project_details(project)


class NewAccount(BaseModel):
    environment: str = Field(max_length=20)
    label: str = Field(min_length=1, max_length=60)
    email: str = Field(max_length=254, pattern=EMAIL.pattern)


@router.post("/api/projects/{project}/test-accounts")
def api_add_account(project: str, body: NewAccount, request: Request) -> dict[str, Any]:
    """A test account: label + its own session file in Postgres, the email in secrets/accounts.json (chmod 600).
    No password or OTP is ever taken: the login is the OTP window (D-40)."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    con = db.connect()
    env = con.execute("SELECT id FROM environments WHERE project=%s AND name=%s", (project, body.environment)).fetchone()
    if not env:
        raise HTTPException(404, f"{project} has no environment {body.environment}")
    slug = re.sub(r"[^a-z0-9]+", "-", body.label.lower()).strip("-")[:30] or "account"
    row = con.execute("INSERT INTO test_accounts (project, environment_id, label, session_file, note, created_at) "
                      "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (project, label) DO NOTHING RETURNING id",
                      (project, env["id"], body.label, f"secrets/state-{project}-{body.environment}-{slug}.json",
                       "Added from the dashboard; a person types the OTP", datetime.now().isoformat(timespec="seconds"))).fetchone()
    if not row:
        raise HTTPException(409, f"{project} already has an account named {body.label}")
    f = config.ROOT / ACCOUNTS_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({**_emails(), str(row["id"]): body.email.strip()}, indent=1), encoding="utf-8")
    os.chmod(f, 0o600)
    audit("test-account-add", request, project=project, environment=body.environment, label=body.label)  # never the email
    return api_project_details(project)
