"""Dashboard API over the monitor's own output (runs/, targets.yaml): every run, labelled by source
(platform, catalogue sweep, test stream, fault lab). Only platform + sweep runs count toward failures,
incidents and health (D-29). The dashboard never sends Slack messages.

Run:  uvicorn dashboard.api:app --host 127.0.0.1 --port 8080   (from poc/, after `npm run build` in dashboard/web)

The verdict, reasons and summary come from the run's files and rules.summary(); nothing is re-decided here.
Writes: the kill switch (runs/PAUSE), result labels (runs/labels.jsonl), and queue/stop/cancel of runs
(the job queue; worker.py runs them one at a time with the same commands as the terminal, D-48, D-55);
all logged to runs/audit.jsonl.
Reads only DATABASE_URL from .env (Postgres, D-52), never a login state file. Optional HTTP basic auth: DASHBOARD_USER / DASHBOARD_PASSWORD.
"""

from __future__ import annotations

import base64
import os
import secrets
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg import OperationalError

from monitor import config
from monitor.dashboard.routes import accounts, catalog, control, flows, jobs, monitors, project, runs

WEB = config.ROOT / "dashboard" / "web" / "dist"  # the built React UI

app = FastAPI(title="Stream Monitor dashboard", docs_url=None, redoc_url=None)
for r in (runs.router, control.router, jobs.router, flows.router, monitors.router, accounts.router, project.router, catalog.router):
    app.include_router(r)


@app.middleware("http")
async def basic_auth(request: Request, call_next: Any) -> Response:
    """Basic auth only when DASHBOARD_USER/PASSWORD are set (for the VM); localhost needs none."""
    user, pw = os.getenv("DASHBOARD_USER"), os.getenv("DASHBOARD_PASSWORD")
    if user and pw:
        want = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
        if not secrets.compare_digest(request.headers.get("authorization", ""), want):
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="monitor"'})
    return await call_next(request)


@app.exception_handler(OperationalError)
async def db_down(request: Request, exc: Exception) -> Response:
    return JSONResponse({"detail": "Database not running: start Docker Desktop, then `docker compose up -d` in poc/"}, status_code=503)


@app.exception_handler(404)
async def not_found(request: Request, exc: Exception) -> Response:
    if request.url.path.startswith(("/api/", "/evidence/")):
        return JSONResponse({"detail": "not found"}, status_code=404)
    index = WEB / "index.html"  # hash-routed single page: unknown paths get the app
    return FileResponse(index) if index.exists() else JSONResponse({"detail": "UI not built: npm run build"}, 404)


if WEB.exists():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
