"""Read-only dashboard API over the monitor's own output (runs/, targets.yaml, runs/eval/).

Run:  uvicorn dashboard.api:app --host 127.0.0.1 --port 8080   (from poc/, after `npm run build` in dashboard/web)

The verdict, reasons and summary come from check.py's files and check.summary(); nothing is re-decided here.
Only two writes: the kill switch (runs/PAUSE) and result labels (runs/labels.jsonl), both logged to runs/audit.jsonl.
Never reads .env or any login state file. Optional HTTP basic auth: DASHBOARD_USER / DASHBOARD_PASSWORD.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check  # noqa: E402

RUNS = check.RUNS
WEB = Path(__file__).resolve().parent / "web" / "dist"
EVIDENCE = {"shot.png", "clip.webm", "clip.mp4", "samples.json", "result.json", "ffmpeg.log", "trace.zip"}
LABELS = {"real", "false", "unsure"}

app = FastAPI(title="Stream Monitor dashboard", docs_url=None, redoc_url=None)


@app.middleware("http")
async def basic_auth(request: Request, call_next: Any) -> Response:
    """Basic auth only when DASHBOARD_USER/PASSWORD are set (for the VM); localhost needs none."""
    user, pw = os.getenv("DASHBOARD_USER"), os.getenv("DASHBOARD_PASSWORD")
    if user and pw:
        want = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
        if not secrets.compare_digest(request.headers.get("authorization", ""), want):
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="monitor"'})
    return await call_next(request)


# --------------------------------------------------------------------------- readers

def _json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _started(folder: str) -> datetime | None:
    try:
        return datetime.strptime(folder[:15], "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def result_word(ok: bool, reasons: list[str], stats: dict[str, Any]) -> str:
    """PASS / WARN (passed with a suspect) / FAIL / BLOCKED (login expired) / MONITOR_ERROR."""
    if any(r.startswith("MONITOR_ERROR") for r in reasons):
        return "MONITOR_ERROR"
    if "SESSION_EXPIRED" in reasons:
        return "BLOCKED"
    if not ok:
        return "FAIL"
    return "WARN" if stats.get("suspect") else "PASS"


def plain(ok: bool, reasons: list[str], stats: dict[str, Any]) -> str:
    """The alert's own summary line for failures; a short line for passes."""
    if not ok:
        return check.summary(check.Verdict(ok, reasons, stats))
    start = stats.get("start_s")
    text = "Played fine" + (f" · started in {start:.1f} s" if start is not None else "")
    if stats.get("suspect"):
        text += " · suspect: " + ", ".join(s.replace("_", " ").lower() for s in stats["suspect"])
    return text


def _labels() -> dict[str, str]:
    out: dict[str, str] = {}
    f = RUNS / "labels.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            row = _json_line(line)
            if isinstance(row, dict) and isinstance(row.get("run_id"), str) and row.get("label") in LABELS:
                out[row["run_id"]] = row["label"]  # a hand-edited bad line is skipped, never a 500
    return out


def _json_line(line: str) -> dict[str, Any] | None:
    try:
        return json.loads(line)
    except ValueError:
        return None


def run_record(folder: Path, labels: dict[str, str] | None = None) -> dict[str, Any] | None:
    """One run folder -> one record. None while the run is still in progress (no result.json yet)."""
    res = _json(folder / "result.json")
    started = _started(folder.name)
    if not res or not started:
        return None
    ok, reasons, stats = bool(res.get("ok")), res.get("reasons", []), res.get("stats", {})
    samples = _json(folder / "samples.json", [])
    return {
        "id": folder.name, "target": folder.name[16:], "started_at": started.isoformat(),
        "result": result_word(ok, reasons, stats), "ok": ok, "reasons": reasons, "stats": stats,
        "summary": plain(ok, reasons, stats),
        "lines": [check.summary(check.Verdict(False, [r], {k: v for k, v in stats.items() if k != "net_errors"}))
                  for r in reasons],
        "duration_s": round(samples[-1]["ts"], 1) if samples and "ts" in samples[-1] else None,
        "files": sorted(f.name for f in folder.iterdir() if f.name in EVIDENCE),
        "label": (labels or {}).get(folder.name),
    }


def all_runs() -> list[dict[str, Any]]:
    """Every finished run, newest first."""
    if not RUNS.exists():
        return []
    labels = _labels()
    folders = sorted((p for p in RUNS.iterdir() if p.is_dir() and _started(p.name)), reverse=True)
    return [r for r in (run_record(p, labels) for p in folders) if r]


def targets() -> list[dict[str, Any]]:
    """targets.yaml without URLs' query strings, login file paths or anything secret."""
    out = []
    for t in check.load_targets():
        kind = t.get("kind", "hls")
        out.append({
            "id": t["name"], "kind": kind,
            "type": "control" if t.get("control") else "live" if t.get("live") else "page" if kind == "page" else "vod",
            "env": "platform" if kind not in check.TEST_KINDS else "public",
            "auth": "required" if check.needs_login(t) else "none",
            "audio": bool(t.get("expect_audio", True)), "window_s": t.get("window_s"),
            "url": check.clean_url(t.get("url", "")),
            "logged_in": check.needs_login(t) and (check.ROOT / check.state_path(t)).exists(),
        })
    return out


def incidents(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same rule as check.update_state: 2 failed runs in a row open an incident, the next PASS closes it."""
    names = {t["id"] for t in targets()}
    out: list[dict[str, Any]] = []
    for name in names:
        streak: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None
        for r in sorted((r for r in runs if r["target"] == name), key=lambda r: r["id"]):
            if r["ok"]:
                if cur:
                    cur.update(open=False, ended_at=r["started_at"])
                    out.append(cur)
                streak, cur = [], None
                continue
            streak.append(r)
            if cur:
                cur["runs"].append(r["id"])
            elif len(streak) >= 2:
                cur = {"target": name, "reason": streak[-1]["summary"], "result": streak[-1]["result"],
                       "started_at": streak[0]["started_at"], "ended_at": None, "open": True,
                       "runs": [s["id"] for s in streak]}
        if cur:
            out.append(cur)
    out.sort(key=lambda i: i["started_at"], reverse=True)
    return sorted(out, key=lambda i: not i["open"])  # open first, newest first within each group


def lab() -> dict[str, Any] | None:
    """Latest inject.py eval report (runs/eval/<time>.json): score() output plus rows."""
    files = sorted((RUNS / "eval").glob("*.json")) if (RUNS / "eval").exists() else []
    if not files:
        return None
    data = _json(files[-1], {})
    rows = data.get("rows", [])
    expect = {r["case"]: r["expect"] for r in rows}
    return {"file": files[-1].name, "at": datetime.fromtimestamp(files[-1].stat().st_mtime).isoformat(),
            "score": data.get("score"), "expect": expect, "rows": len(rows)}


def status() -> dict[str, Any]:
    """running (lock held) / paused (kill switch) / idle, plus the run in progress if any."""
    lock = RUNS / ".lock"
    running = lock.exists() and time.time() - lock.stat().st_mtime < 1800
    current = None
    if running and RUNS.exists():
        pending = [p for p in RUNS.iterdir() if p.is_dir() and _started(p.name) and not (p / "result.json").exists()]
        if pending:
            p = max(pending)
            current = {"id": p.name, "target": p.name[16:], "started_at": _started(p.name).isoformat(),  # type: ignore[union-attr]
                       "elapsed_s": round(time.time() - p.stat().st_ctime)}
    paused = (RUNS / "PAUSE").exists()
    since = datetime.fromtimestamp((RUNS / "PAUSE").stat().st_mtime).isoformat() if paused else None
    return {"state": "paused" if paused else "running" if running else "idle",
            "paused_since": since, "current": current, "now": datetime.now().isoformat()}


def health(runs: list[dict[str, Any]]) -> dict[str, Any]:
    now = datetime.now()
    per_hour = [0] * 24
    for r in runs:
        age_h = (now - datetime.fromisoformat(r["started_at"])).total_seconds() / 3600
        if 0 <= age_h < 24:
            per_hour[23 - int(age_h)] += 1
    disk = shutil.disk_usage(RUNS if RUNS.exists() else check.ROOT)
    logins = [{"target": t["id"], "logged_in": t["logged_in"]} for t in targets() if t["auth"] == "required"]
    return {"last_run_at": runs[0]["started_at"] if runs else None,
            "runs_today": sum(r["started_at"][:10] == now.date().isoformat() for r in runs),
            "runs_last_hour": per_hour[-1], "per_hour": per_hour,
            "disk_used_pct": round(100 * disk.used / disk.total), "logins": logins,
            "monitor_errors": sum(r["result"] == "MONITOR_ERROR" for r in runs)}


def audit(action: str, request: Request, **extra: Any) -> None:
    RUNS.mkdir(exist_ok=True)
    who = request.client.host if request.client else "?"
    row = {"ts": datetime.now().isoformat(timespec="seconds"), "action": action, "from": who, **extra}
    with (RUNS / "audit.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


# --------------------------------------------------------------------------- routes

@app.get("/api/status")
def api_status() -> dict[str, Any]:
    return status()


@app.get("/api/overview")
def api_overview() -> dict[str, Any]:
    """Everything the Overview, Runs, Incidents, Health and Targets pages need in one poll."""
    runs = all_runs()
    return {"status": status(), "targets": targets(), "runs": runs, "incidents": incidents(runs),
            "health": health(runs), "lab": lab()}


@app.get("/api/runs/{run_id}")
def api_run(run_id: str) -> dict[str, Any]:
    folder = _run_folder(run_id)
    rec = run_record(folder, _labels())
    if not rec:
        raise HTTPException(404, "run not finished or not found")
    return {**rec, "samples": _json(folder / "samples.json", [])}


class Label(BaseModel):
    label: str


@app.post("/api/runs/{run_id}/label")
def api_label(run_id: str, body: Label, request: Request) -> dict[str, str]:
    _run_folder(run_id)
    if body.label not in LABELS:
        raise HTTPException(400, f"label must be one of {sorted(LABELS)}")
    with (RUNS / "labels.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"run_id": run_id, "label": body.label, "ts": datetime.now().isoformat(timespec="seconds")}) + "\n")
    audit("label", request, run_id=run_id, label=body.label)
    return {"run_id": run_id, "label": body.label}


@app.post("/api/control/{action}")
def api_control(action: str, request: Request) -> dict[str, Any]:
    """Kill switch: the same runs/PAUSE file cron and check.py already obey. A run in progress finishes."""
    if action not in ("pause", "resume"):
        raise HTTPException(404)
    RUNS.mkdir(exist_ok=True)
    if action == "pause":
        (RUNS / "PAUSE").touch()
    else:
        (RUNS / "PAUSE").unlink(missing_ok=True)
    audit(action, request)
    return status()


@app.get("/evidence/{run_id}/{name}")
def evidence(run_id: str, name: str) -> FileResponse:
    """Only the known evidence files inside a run folder; anything else (.env, state, lock, ../) is 404."""
    if name not in EVIDENCE:
        raise HTTPException(404)
    path = _run_folder(run_id) / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


def _run_folder(run_id: str) -> Path:
    folder = (RUNS / run_id).resolve()
    if folder.parent != RUNS.resolve() or not _started(run_id) or not folder.is_dir():
        raise HTTPException(404)
    return folder


@app.exception_handler(404)
async def not_found(request: Request, exc: Exception) -> Response:
    if request.url.path.startswith(("/api/", "/evidence/")):
        return JSONResponse({"detail": "not found"}, status_code=404)
    index = WEB / "index.html"  # hash-routed single page: unknown paths get the app
    return FileResponse(index) if index.exists() else JSONResponse({"detail": "UI not built: npm run build"}, 404)


if WEB.exists():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
