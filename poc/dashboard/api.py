"""Read-only dashboard API over the monitor's own output (runs/, targets.yaml): every run, labelled by source
(platform, catalogue sweep, test stream, fault lab). Only platform + sweep runs count toward failures,
incidents and health (D-29). The dashboard never sends Slack messages.

Run:  uvicorn dashboard.api:app --host 127.0.0.1 --port 8080   (from poc/, after `npm run build` in dashboard/web)

The verdict, reasons and summary come from check.py's files and check.summary(); nothing is re-decided here.
Writes: the kill switch (runs/PAUSE), result labels (runs/labels.jsonl), and start/stop of one run at a time
(the same check.py / sweep.py commands as the terminal, D-48); all logged to runs/audit.jsonl.
Never reads .env or any login state file. Optional HTTP basic auth: DASHBOARD_USER / DASHBOARD_PASSWORD.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from typing import Literal

from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check  # noqa: E402
import sweep  # noqa: E402

RUNS = check.RUNS
WEB = Path(__file__).resolve().parent / "web" / "dist"
EVIDENCE = {"shot.png", "clip.webm", "clip.mp4", "samples.json", "result.json", "ffmpeg.log", "trace.zip", "log.txt"}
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


COUNTED = ("platform", "sweep")  # test-stream and fault-lab runs are shown, never counted (D-29)


def source(folder: Path, platform: set[str]) -> str:
    """platform (aha/Manorama targets) / sweep (catalogue item) / fault (inject.py) / test (public test stream)."""
    name = folder.name[16:]
    if name.startswith("sweep-"):
        return "sweep"
    if name == "lab-live" or (folder / "fault.json").exists():
        return "fault"
    return "platform" if name in platform else "test"


def run_record(folder: Path, labels: dict[str, str] | None = None, platform: set[str] | None = None,
               swept: dict[str, dict[str, Any]] | None = None, titles: dict[str, str] | None = None) -> dict[str, Any] | None:
    """One run folder -> one record. None while the run is still in progress (no result.json yet)."""
    res = _json(folder / "result.json")
    started = _started(folder.name)
    if not res or not started:
        return None
    ok, reasons, stats = bool(res.get("ok")), res.get("reasons", []), res.get("stats", {})
    samples = _json(folder / "samples.json", [])
    name = folder.name[16:]
    src = source(folder, platform if platform is not None else {t["id"] for t in targets()})
    result, summary, title = result_word(ok, reasons, stats), plain(ok, reasons, stats), (titles or {}).get(name, name)
    if src == "sweep":
        row = (swept if swept is not None else sweep.load_done(RUNS / "sweep" / "results.jsonl")).get(name[6:], {})
        title = row.get("title", title)
        if row.get("result") == "NOT_AVAILABLE":  # the platform said "not released yet": not a failure
            result, summary = "NOT_AVAILABLE", "Not released yet (platform message), nothing to play"
        elif result == "BLOCKED" and row.get("run") == folder.name and row.get("result") in ("FAIL", "ERROR"):
            # login was checked: this title's stream (FAIL), or can't tell (sweep ERROR = our side, retried)
            result = "FAIL" if row["result"] == "FAIL" else "MONITOR_ERROR"
            summary = str(row.get("reason", summary)).capitalize()
    elif src == "fault":
        fault = _json(folder / "fault.json")
        if isinstance(fault, dict):
            title = f"Fault: {str(fault.get('case', '?')).replace('_', ' ')}"
            summary = f"Fault test, expected {fault.get('expect') or 'PASS'} · {summary}"
        else:  # lab run from before inject.py wrote fault.json: the case is unknown, don't guess it
            title, summary = "Fault: live lab", f"Fault test (case not recorded) · {summary}"
    return {
        "id": folder.name, "target": name, "started_at": started.isoformat(), "source": src, "title": title,
        "result": result, "ok": ok, "reasons": reasons, "stats": stats,
        "summary": summary,
        "lines": [check.summary(check.Verdict(False, [r], {k: v for k, v in stats.items() if k != "net_errors"}))
                  for r in reasons],
        "duration_s": round(samples[-1]["ts"], 1) if samples and "ts" in samples[-1] else None,
        "files": sorted(f.name for f in folder.iterdir() if f.name in EVIDENCE),
        "label": (labels or {}).get(folder.name),
    }


def run_log(folder: Path, samples: list[dict[str, Any]]) -> list[str]:
    """The check's step log (log.txt). Older runs have none: rebuilt from their once-a-second readings."""
    f = folder / "log.txt"
    if f.exists():
        return f.read_text(encoding="utf-8", errors="replace").splitlines()
    if not samples:
        return []
    return ["(older run: no step log was saved; these are its once-a-second readings)"] +         [check.sample_line(s) for s in samples if isinstance(s, dict)]


def all_runs() -> list[dict[str, Any]]:
    """Every finished run (platform, catalogue sweep, test stream, fault lab), newest first. D-29.
    shortcut: re-reads every run folder on each poll; fine for a few thousand runs, add a cache past that."""
    if not RUNS.exists():
        return []
    labels, swept = _labels(), sweep.load_done(RUNS / "sweep" / "results.jsonl")
    platform = {t["id"] for t in targets()}
    titles = {t["name"]: t["title"] for t in check.load_targets() if t.get("title")}
    folders = sorted((p for p in RUNS.iterdir() if p.is_dir() and _started(p.name)), reverse=True)
    return [r for r in (run_record(p, labels, platform, swept, titles) for p in folders) if r]


def counted(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs that count toward failures, incidents and health: real platform + catalogue sweep only."""
    return [r for r in runs if r["source"] in COUNTED]


def targets() -> list[dict[str, Any]]:
    """Platform targets from targets.yaml (public test streams left out), without query strings or login paths."""
    out = []
    for t in check.load_targets():
        kind = t.get("kind", "hls")
        if kind in check.TEST_KINDS:
            continue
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
    """Same rule as check.update_state: 2 failed runs in a row open an incident, the next PASS closes it.
    Only platform + sweep runs; NOT_AVAILABLE, BLOCKED (login expired: one account problem, BR-003,
    not a channel outage) and MONITOR_ERROR (our side broke) neither fail nor pass."""
    runs = [r for r in counted(runs) if r["result"] not in ("NOT_AVAILABLE", "BLOCKED", "MONITOR_ERROR")]
    out: list[dict[str, Any]] = []
    for name in {r["target"] for r in runs}:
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


def status() -> dict[str, Any]:
    """running (lock held) / paused (kill switch) / idle, plus the run in progress if any."""
    lock = RUNS / ".lock"
    running = lock.exists() and time.time() - lock.stat().st_mtime < 1800
    current = None
    if running and RUNS.exists():
        # any source; a folder left by a crashed run (no result.json) is ignored after 10 min
        pending = [p for p in RUNS.iterdir() if p.is_dir() and _started(p.name) and not (p / "result.json").exists()
                   and time.time() - p.stat().st_mtime < 600]
        if pending:
            p = max(pending)
            platform = {t["id"] for t in targets()}
            name = p.name[16:]
            title = sweep.load_done(RUNS / "sweep" / "results.jsonl").get(name[6:], {}).get("title") if name.startswith("sweep-") else None
            if name.startswith("sweep-") and not title:  # not in results yet: look it up in the catalogue
                cat = _json(RUNS / "catalog-myplex.json", []) or []
                title = next((x.get("title") for x in cat if str(x.get("id")) == name[6:]), None)
            current = {"id": p.name, "target": name, "source": source(p, platform), "title": title or name,
                       "started_at": _started(p.name).isoformat(),  # type: ignore[union-attr]
                       "elapsed_s": round(time.time() - p.stat().st_ctime), "log": run_log(p, [])[-15:]}
    paused = (RUNS / "PAUSE").exists()
    since = datetime.fromtimestamp((RUNS / "PAUSE").stat().st_mtime).isoformat() if paused else None
    return {"state": "paused" if paused else "running" if running else "idle",
            "paused_since": since, "current": current, "now": datetime.now().isoformat(), "job": job_info()}


def health(runs: list[dict[str, Any]]) -> dict[str, Any]:
    runs = counted(runs)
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
            "health": health(runs)}


@app.get("/api/sweep")
def api_sweep() -> dict[str, Any]:
    """Catalogue sweep results (runs/sweep/results.jsonl, written by sweep.py): one row per item, latest first."""
    rows = sorted(sweep.load_done(RUNS / "sweep" / "results.jsonl").values(), key=lambda r: r.get("at", ""), reverse=True)
    catalog = _json(RUNS / "catalog-myplex.json", [])
    total = len(sweep.order(catalog, sweep.TYPES)) if isinstance(catalog, list) else 0
    counts: dict[str, dict[str, int]] = {}
    for r in rows:
        c = counts.setdefault(r.get("type", "?"), {})
        c[r.get("result", "?")] = c.get(r.get("result", "?"), 0) + 1
    return {"total": total, "checked": len(rows), "counts": counts, "items": rows}


@app.get("/api/runs/{run_id}")
def api_run(run_id: str) -> dict[str, Any]:
    folder = _run_folder(run_id)
    titles = {t["name"]: t["title"] for t in check.load_targets() if t.get("title")}
    rec = run_record(folder, _labels(), titles=titles)
    if not rec:
        raise HTTPException(404, "run not finished or not found")
    samples = _json(folder / "samples.json", [])
    return {**rec, "samples": samples, "log": run_log(folder, samples)}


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


# --------------------------------------------------------------------------- start / stop a run (D-48)
# shortcut: the job lives in this process; restarting the dashboard forgets it (the lock still shows "running").

JOB: dict[str, Any] = {}


def _command(kind: str, limit: int) -> list[str]:
    """The exact terminal commands (README), so the checking rules are check.py's and sweep.py's own."""
    if kind == "live":
        return [sys.executable, "check.py", "--target", sweep.TARGET, "--no-alert"]
    return [sys.executable, "sweep.py", "--limit", str(limit)]


def job_info() -> dict[str, Any] | None:
    if not JOB:
        return None
    proc: subprocess.Popen[bytes] = JOB["proc"]
    code = proc.poll()
    lines = JOB["log"].read_text(encoding="utf-8", errors="replace").splitlines() if JOB["log"].exists() else []
    done = None
    if JOB["kind"] == "sweep":  # items written by this batch (sweep.py writes one line per item)
        rows = sweep.load_done(RUNS / "sweep" / "results.jsonl").values()
        done = sum(str(r.get("at", "")) >= JOB["started_at"] for r in rows)
    return {"kind": JOB["kind"], "limit": JOB["limit"], "started_at": JOB["started_at"], "running": code is None,
            "exit": code, "stopped": JOB.get("stopped", False), "done": done, "log": lines[-20:]}


class Start(BaseModel):
    kind: Literal["live", "sweep"]
    limit: int = Field(200, ge=1, le=200)  # one batch at most, then a human review (CLAUDE.md Safety 5)


@app.post("/api/run/start")
def api_run_start(body: Start, request: Request) -> dict[str, Any]:
    """Start one run in the background. Refused while paused, while this or any other check runs (BR-002)."""
    if JOB and JOB["proc"].poll() is None:
        raise HTTPException(409, "a run started from the dashboard is still going")
    st = status()
    if st["state"] != "idle":
        raise HTTPException(409, f"monitor is {st['state']}: no new run")
    RUNS.mkdir(exist_ok=True)
    log = RUNS / "dashboard-run.log"
    with log.open("wb") as out:  # the child keeps its own copy of the handle
        proc = subprocess.Popen(_command(body.kind, body.limit), cwd=check.ROOT, stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONUNBUFFERED": "1"},
                                start_new_session=os.name != "nt")
    JOB.clear()
    JOB.update(proc=proc, kind=body.kind, limit=body.limit, log=log, started_at=datetime.now().isoformat(timespec="seconds"))
    audit("run-start", request, kind=body.kind, limit=body.limit)
    return status()


@app.post("/api/run/stop")
def api_run_stop(request: Request) -> dict[str, Any]:
    """Stop the dashboard's run now: the whole process tree (Chrome too), then free the lock it held."""
    if JOB and JOB["proc"].poll() is None:
        proc = JOB["proc"]
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
        else:
            os.killpg(proc.pid, 15)
        proc.wait(timeout=15)
        (RUNS / ".lock").unlink(missing_ok=True)  # killed before its own finally: could not remove it
        JOB["stopped"] = True
        audit("run-stop", request, kind=JOB["kind"])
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
