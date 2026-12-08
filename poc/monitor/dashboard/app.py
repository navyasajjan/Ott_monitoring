"""Dashboard API over the monitor's own output (runs/, targets.yaml): every run, labelled by source
(platform, catalogue sweep, test stream, fault lab). Only platform + sweep runs count toward failures,
incidents and health (D-29). The dashboard never sends Slack messages.

Run:  uvicorn dashboard.api:app --host 127.0.0.1 --port 8080   (from poc/, after `npm run build` in dashboard/web)

The verdict, reasons and summary come from the run's files and rules.summary(); nothing is re-decided here.
Writes: the kill switch (runs/PAUSE), result labels (runs/labels.jsonl), and queue/stop/cancel of runs
(the job queue; worker.py runs them one at a time with the same commands as the terminal, D-48, D-55);
all logged to runs/audit.jsonl.
Reads only DATABASE_URL from .env (Postgres, D-52), never a login state file. Login, CSRF and per-project access: security.py (D-84).
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg import OperationalError

from monitor import config
from monitor.dashboard import security
from monitor.dashboard.routes import accounts, catalog, control, flows, jobs, monitors, project, reports, runs

WEB = config.ROOT / "dashboard" / "web" / "dist"  # the built React UI

app = FastAPI(title="Stream Monitor dashboard", docs_url=None, redoc_url=None)
for r in (runs.router, control.router, jobs.router, flows.router, monitors.router, accounts.router, project.router, catalog.router, reports.router):
    app.include_router(r)


WORKER_STALE_S = 120  # the worker checks in every few seconds, during a job too (jobqueue.beat)


def healthz() -> Response:
    """For Docker and a load balancer (D-99): 200 while this server and its database answer; 503 otherwise. No login,
    no data beyond two facts. A stopped worker does not make the dashboard unhealthy (it would restart the wrong
    container); it shows as worker_ok false and has its own health check (python worker.py --health)."""
    from monitor import jobqueue

    try:
        seen = jobqueue.worker_seen_s()
    except Exception:  # noqa: BLE001  # database down or not set up
        return JSONResponse({"ok": False, "db": False}, status_code=503)
    return JSONResponse({"ok": True, "db": True, "worker_ok": seen is not None and seen < WORKER_STALE_S})


@app.middleware("http")
async def guard(request: Request, call_next: Any) -> Response:
    """Login, CSRF and per-project access for every request (D-84, monitor/dashboard/security.py)."""
    if request.url.path == "/healthz" and request.method == "GET":
        return await run_in_threadpool(healthz)
    client = request.client.host if request.client else None
    user = security.authenticate(request.headers.get("authorization", ""), client)
    if user is None:
        return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="monitor"'})
    try:
        no = await run_in_threadpool(security.refuse, request.method, request.url.path, request.headers, user)
    except OperationalError:
        return JSONResponse({"detail": "Database not running: start Docker Desktop, then `docker compose up -d` in poc/"}, status_code=503)
    if no:
        return JSONResponse({"detail": no[1]}, status_code=no[0])
    request.state.user = user.name
    return await call_next(request)


@app.exception_handler(OperationalError)
async def db_down(request: Request, exc: Exception) -> Response:
    return JSONResponse({"detail": "Database not running: start Docker Desktop, then `docker compose up -d` in poc/"}, status_code=503)


@app.exception_handler(RequestValidationError)
async def plain_errors(request: Request, exc: RequestValidationError) -> Response:
    """A refused form value in plain words ("Minimum interval must be at least 5"), not the raw validator text (audit #28)."""
    return JSONResponse({"detail": "; ".join(plain(e) for e in exc.errors()) or "not valid"}, status_code=422)


def plain(e: dict[str, Any]) -> str:
    field = str(e.get("loc", ["", "value"])[-1]).replace("_", " ")
    field = {"min interval min": "minimum interval (minutes)"}.get(field, field).capitalize()
    ctx, kind = e.get("ctx") or {}, e.get("type", "")
    words = {"missing": "is required", "greater_than_equal": f"must be at least {ctx.get('ge')}",
             "greater_than": f"must be more than {ctx.get('gt')}", "less_than_equal": f"must be at most {ctx.get('le')}",
             "less_than": f"must be less than {ctx.get('lt')}", "string_too_long": f"is too long (at most {ctx.get('max_length')} characters)",
             "string_too_short": f"is too short (at least {ctx.get('min_length')} characters)",
             "int_parsing": "must be a whole number", "bool_parsing": "must be yes or no", "json_invalid": "is not valid JSON"}
    if kind in words:
        return f"{field} {words[kind]}"
    msg = str(e.get("msg", "not valid")).removeprefix("Value error, ")  # our own validators already speak plainly
    return msg if kind == "value_error" else f"{field}: {msg}"


@app.exception_handler(404)
async def not_found(request: Request, exc: Exception) -> Response:
    if request.url.path.startswith(("/api/", "/evidence/")):
        return JSONResponse({"detail": "not found"}, status_code=404)
    index = WEB / "index.html"  # hash-routed single page: unknown paths get the app
    return FileResponse(index) if index.exists() else JSONResponse({"detail": "UI not built: npm run build"}, 404)


if WEB.exists():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
