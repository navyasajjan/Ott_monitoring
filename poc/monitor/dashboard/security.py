"""Who may change what on the dashboard (D-84). One middleware guards every request:

1. Login. With users set up, HTTP basic auth on every request. With none, only this machine may connect
   (a dashboard bound to a VM address with no users refuses everyone else).
2. CSRF. A request that changes something (not GET/HEAD/OPTIONS) needs the `X-Monitor-Request: 1` header, which a
   form or a link on another site cannot send (and a script on another site cannot send it without a CORS
   preflight, which this server never answers), and, when the browser names an Origin, our own.
3. Access. viewer: read only. operator: changes in its own projects. admin: everything, incl. the kill switch.
   The project of a change is read from its path (project, monitor, flow, job, run); a write whose project
   cannot be told (or that is global) is admin-only.

Users: DASHBOARD_USER / DASHBOARD_PASSWORD in .env (one admin, as before), and/or secrets/dashboard_users.json:
  [{"user": "ops", "password": "<python -m monitor.dashboard.security hash>", "role": "operator", "projects": ["test-streams"]}]
Passwords are stored only as PBKDF2 hashes there; .env keeps its single plain admin password (as before, D-52).
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from monitor import config

SAFE = {"GET", "HEAD", "OPTIONS"}
HEADER = "x-monitor-request"
ROLES = ("viewer", "operator", "admin")
USERS_FILE = config.ROOT / "secrets" / "dashboard_users.json"
ITER = 200_000


@dataclass(frozen=True)
class User:
    name: str
    role: str
    projects: frozenset[str] | None  # None = every project

    def may_change(self, project: str | None) -> bool:
        if self.role == "admin":
            return True
        return self.role == "operator" and project is not None and (self.projects is None or project in self.projects)


LOCAL = User("local", "admin", None)


def hash_password(pw: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    return f"pbkdf2${ITER}${salt}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), ITER).hex()}"


def _check(stored: str, pw: str) -> bool:
    try:
        _, it, salt, want = stored.split("$")
    except ValueError:
        return False
    got = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), int(it)).hex()
    return secrets.compare_digest(got, want)


def users() -> dict[str, tuple[str, User]]:
    """name -> (stored password, user). Read on each request: a changed file applies without a restart."""
    out: dict[str, tuple[str, User]] = {}
    u, pw = os.getenv("DASHBOARD_USER"), os.getenv("DASHBOARD_PASSWORD")
    if u and pw:
        out[u] = ("plain$" + pw, User(u, "admin", None))
    if USERS_FILE.exists():
        for row in json.loads(USERS_FILE.read_text(encoding="utf-8")):
            role = row.get("role", "viewer")
            if role not in ROLES or not row.get("user") or not row.get("password"):
                continue  # a broken row never grants anything
            projects = row.get("projects", [])
            out[row["user"]] = (row["password"], User(row["user"], role, None if projects == "*" else frozenset(projects)))
    return out


def authenticate(header: str, client: str | None) -> User | None:
    """The user this request comes from; None = refuse (401)."""
    known = users()
    if not known:  # no users: this machine only (dev), as before
        return LOCAL if _loopback(client) else None
    try:
        kind, _, token = header.partition(" ")
        name, _, pw = base64.b64decode(token).decode().partition(":") if kind.lower() == "basic" else ("", "", "")
    except (ValueError, UnicodeDecodeError):
        return None
    stored, user = known.get(name, ("", None))  # type: ignore[assignment]
    if user is None:
        _check(hash_password("x", "0" * 32), pw)  # same work for an unknown name
        return None
    ok = secrets.compare_digest(stored[6:], pw) if stored.startswith("plain$") else _check(stored, pw)
    return user if ok else None


def _loopback(host: str | None) -> bool:
    if host in ("testclient", "localhost"):  # FastAPI's TestClient
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def csrf_ok(method: str, headers: Any) -> str | None:
    """Why this change request is refused as cross-site; None if it may go on."""
    if method in SAFE:
        return None
    if headers.get(HEADER) != "1":
        return "missing X-Monitor-Request header (changes come only from the dashboard itself)"
    origin = headers.get("origin")
    if origin and origin != "null" and urlsplit(origin).netloc != headers.get("host"):
        return "request from another site"
    if origin == "null" or headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return "request from another site"
    return None


def _monitor(mid: str) -> str | None:
    from monitor import monitors
    return (monitors.get(int(mid)) or {}).get("project")


def _flow(fid: str) -> str | None:
    from monitor import flowstore
    return (flowstore.get(int(fid)) or {}).get("project")


def _job(jid: str) -> str | None:
    from monitor import jobqueue, worker
    job = jobqueue.get(int(jid))
    return worker.job_project(job) if job else None


def _run(run_id: str) -> str | None:
    from monitor.dashboard.services import readers
    try:
        facts = readers.run_facts(readers._run_folder(run_id))
    except Exception:  # unknown run: the route itself answers 404
        return None
    t = next((t for t in config.load_targets() if facts and t["name"] == facts.get("target")), None)
    return config.project_of(t) if t else None


def _incident(key: str) -> str | None:
    """An incident's project, from its target as the reports count it (catalogue titles: the catalogue's project)."""
    from monitor.dashboard.services import readers
    return readers.project_of_run(key.rpartition("@")[0], None)


def _catalogue(_: str) -> str | None:
    from monitor.dashboard.routes.jobs import catalogue_project
    return catalogue_project()


def _monitor_run(rid: str) -> str | None:
    from monitor import monitors
    return (monitors.run(int(rid)) or {}).get("project")


# The project a change belongs to, from its path. Anything not listed (the kill switch, unknown paths) is admin-only.
RESOLVE: list[tuple[re.Pattern[str], Callable[[str], str | None]]] = [
    (re.compile(r"^/api/projects/([^/]+)/"), lambda p: p),
    (re.compile(r"^/api/monitors/(\d+)(?:/|$)"), _monitor),
    (re.compile(r"^/api/monitor-runs/(\d+)(?:/|$)"), _monitor_run),
    (re.compile(r"^/api/flows/(\d+)(?:/|$)"), _flow),
    (re.compile(r"^/api/jobs/(\d+)(?:/|$)"), _job),
    (re.compile(r"^/api/runs/([^/]+)/label$"), _run),
    (re.compile(r"^/api/incidents/([^/]+)/action$"), _incident),
    (re.compile(r"^/api/run/(start|stop)$"), _catalogue),
]


def project_of_path(path: str) -> str | None:
    for rx, fn in RESOLVE:
        if m := rx.match(path):
            return fn(m.group(1))
    return None


def refuse(method: str, path: str, headers: Any, user: User) -> tuple[int, str] | None:
    """(status, reason) if this user may not make this request; None if allowed."""
    if method in SAFE:
        return None
    if why := csrf_ok(method, headers):
        return 403, why
    if user.role == "admin":
        return None
    if user.role == "viewer":
        return 403, f"{user.name} may only look (viewer)"
    project = project_of_path(path)
    if not user.may_change(project):
        return 403, f"{user.name} may not change {'project ' + project if project else 'this (admin only)'}"
    return None


if __name__ == "__main__":  # python -m monitor.dashboard.security hash  -> paste into secrets/dashboard_users.json
    import getpass
    print(hash_password(getpass.getpass("password: ")))
