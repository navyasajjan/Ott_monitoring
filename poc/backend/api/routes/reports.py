"""Reports (Phase 3 step 5, D-94): a daily or weekly summary per project, and CSV downloads of its runs and monitor
runs for a date range. Read-only. Counted like the Overview (D-29): only platform and catalogue runs count; test
and fault-lab runs are listed apart; monitor errors, not-available titles and expired logins never count as a pass
or a fail. Exports hold target names only, never URLs or credentials."""

from __future__ import annotations

import csv
import io
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from psycopg import OperationalError

from monitor import config, db, flowstore
from monitor import incidents as incidents_db
from api.services.readers import COUNTED, all_runs, incidents, project_of_run

router = APIRouter()
NOT_JUDGED = ("NOT_AVAILABLE", "BLOCKED", "MONITOR_ERROR")  # neither a pass nor a fail (D-29, BR-003, BR-004)
NL = chr(10)  # line break in the zip's text files
MAX_DAYS = 92


def _project_runs(project: str) -> list[dict[str, Any]]:
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    by_name = {t["name"]: t for t in config.load_targets()}
    return [r for r in all_runs() if project_of_run(r["target"], r["source"], by_name) == project]


def _window(period: str, end: date | None) -> tuple[datetime, datetime]:
    last = end or date.today()
    first = last - timedelta(days=0 if period == "day" else 6)
    return datetime.combine(first, datetime.min.time()), datetime.combine(last + timedelta(days=1), datetime.min.time())


def _inside(at: str | None, start: datetime, stop: datetime) -> bool:
    return bool(at) and start <= datetime.fromisoformat(at) < stop  # type: ignore[arg-type]


def _monitor_runs(project: str, start: datetime, stop: datetime) -> list[dict[str, Any]]:
    try:
        return db.connect().execute(
            "SELECT r.*, m.name FROM monitor_runs r JOIN monitors m ON m.id = r.monitor_id WHERE m.project=%s "
            "AND r.created_at >= %s AND r.created_at < %s AND r.state <> 'legacy' ORDER BY r.id",
            (project, start.isoformat(), stop.isoformat())).fetchall()
    except OperationalError:
        return []  # database down: the runs part of the report still works


@router.get("/api/projects/{project}/report")
def api_report(project: str, period: Literal["day", "week"] = "day", end: date | None = None) -> dict[str, Any]:
    """The project's summary for one day or the 7 days ending on `end` (default today)."""
    start, stop = _window(period, end)
    runs = _project_runs(project)
    inside = [r for r in runs if _inside(r["started_at"], start, stop)]
    counted = [r for r in inside if r["source"] in COUNTED]
    judged = [r for r in counted if r["result"] not in NOT_JUDGED]
    failed = [r for r in judged if not r["ok"]]
    days = []
    for n in range((stop - start).days):
        d0 = start + timedelta(days=n)
        j = [r for r in judged if _inside(r["started_at"], d0, d0 + timedelta(days=1))]
        days.append({"day": d0.date().isoformat(), "checks": len(j), "passed": sum(r["ok"] for r in j), "failed": sum(not r["ok"] for r in j)})
    try:
        incs = incidents_db.with_actions(incidents(runs))
    except OperationalError:
        incs = incidents(runs)
    opened = [i for i in incs if _inside(i["started_at"], start, stop)]
    closed = [i for i in incs if _inside(i["ended_at"], start, stop)]
    recover = [(datetime.fromisoformat(i["ended_at"]) - datetime.fromisoformat(i["started_at"])).total_seconds() / 60 for i in closed]
    mruns = _monitor_runs(project, start, stop)
    try:
        from monitor import livewatch
        live = livewatch.period(project, start.astimezone(), stop.astimezone())  # D-124: the Live Run part of the report
    except Exception:  # noqa: BLE001  # before migration 013
        live = None
    return {
        "live_run": live,
        "project": project, "period": period, "from": start.date().isoformat(), "to": (stop - timedelta(days=1)).date().isoformat(),
        "checks": len(judged), "passed": len(judged) - len(failed), "failed": len(failed),
        "pass_pct": round(100 * (len(judged) - len(failed)) / len(judged), 1) if judged else None,
        "failures_by_reason": dict(Counter(r["reasons"][0].split(":")[0] if r["reasons"] else r["result"] for r in failed).most_common()),
        "not_available": sum(r["result"] == "NOT_AVAILABLE" for r in counted),
        "login_blocked": sum(r["result"] == "BLOCKED" for r in counted),
        "monitor_errors": sum(r["result"] == "MONITOR_ERROR" for r in counted),
        "not_counted": len(inside) - len(counted),  # test-stream and fault-lab runs (D-29)
        "incidents": {"opened": len(opened), "closed": len(closed),
                      "open_now": sum(i["open"] and i.get("status") != "resolved_by_hand" for i in incs if datetime.fromisoformat(i["started_at"]) < stop),
                      "false_alarms": sum(bool(i.get("false_alarm")) for i in opened),
                      "mean_recover_min": round(sum(recover) / len(recover), 1) if recover else None},
        "monitor_runs": dict(Counter(r["state"] for r in mruns)),
        "retries": sum(bool((r["definition"] or {}).get("retry_of")) for r in mruns),
        "days": days,
    }


def _cell(v: Any) -> Any:
    """A text cell a spreadsheet would run as a formula (=, +, -, @, tab, CR) gets a leading quote (CSV injection)."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def _csv(name: str, header: list[str], rows: list[list[Any]]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows([[_cell(v) for v in row] for row in rows])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _range(start: date, end: date) -> tuple[datetime, datetime]:
    if end < start or (end - start).days >= MAX_DAYS:
        raise HTTPException(422, f"pick a range of 1 to {MAX_DAYS} days, the first day not after the last")
    return datetime.combine(start, datetime.min.time()), datetime.combine(end + timedelta(days=1), datetime.min.time())


@router.get("/api/projects/{project}/export/runs.csv")
def api_export_runs(project: str, start: date, end: date) -> Response:
    """Every run of the project in the range, oldest first, with whether it counts (D-29). Names only, no URLs."""
    lo, hi = _range(start, end)
    rows = sorted((r for r in _project_runs(project) if _inside(r["started_at"], lo, hi)), key=lambda r: r["started_at"])
    s = lambda r, k: (r["stats"] or {}).get(k)  # noqa: E731
    return _csv(f"{project}-runs-{start}-{end}.csv",
                ["run", "started_at", "target", "title", "source", "counted", "result", "reasons", "first_frame_s",
                 "stall_total_s", "black_s", "label"],
                [[r["id"], r["started_at"], r["target"], r.get("title") or "", r["source"], r["source"] in COUNTED, r["result"],
                  " ".join(r["reasons"]), s(r, "start_s"), s(r, "stall_total_s"), s(r, "black_s"), r.get("label") or ""] for r in rows])


@router.get("/api/projects/{project}/export/monitor-runs.csv")
def api_export_monitor_runs(project: str, start: date, end: date) -> Response:
    """Every monitor run of the project in the range: when it was planned, queued, started and ended, and its items."""
    lo, hi = _range(start, end)
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    rows = []
    for r in _monitor_runs(project, lo, hi):
        items = (r["results"] or {}).get("items") or []
        n = Counter(i["state"] for i in items)
        retry = (r["definition"] or {}).get("retry_of")
        rows.append([r["id"], r["name"], r["state"], r["planned_at"].isoformat() if r.get("planned_at") else "", r["created_at"],
                     r["started_at"] or "", r["ended_at"] or "", len(items) or len((r["definition"] or {}).get("items") or []),
                     n["PASSED"], n["FAILED"], n["ERROR"], n["BLOCKED"] + n["CANCELLED"] + n["ABORTED"],
                     f"{retry['run']}/{retry['item']}" if retry else ""])
    return _csv(f"{project}-monitor-runs-{start}-{end}.csv",
                ["monitor_run", "monitor", "state", "planned_at", "queued_at", "started_at", "ended_at", "items", "passed",
                 "failed", "could_not_run", "not_run", "retry_of"], rows)


@router.get("/api/projects/{project}/export/logs.zip")
def api_export_logs(project: str, start: date, end: date) -> Response:
    """Every log of the project in the range, in one zip (Reports > Download logs): each check's step log, each monitor
    run's log, the Live Run log per watched item, and the worker / Live Run daily files of those days. Logs never hold
    tokens or passwords (D-31); nothing else (videos, cookies, settings) goes in."""
    lo, hi = _range(start, end)
    runs = sorted((r for r in _project_runs(project) if _inside(r["started_at"], lo, hi)), key=lambda r: r["started_at"])
    buf, n = io.BytesIO(), Counter()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for r in runs:  # one check = one folder name; its log.txt
            f = config.RUNS / r["id"] / "log.txt"
            if f.is_file():
                z.write(f, f"checks/{r['id']}.log")
                n["checks"] += 1
        for m in _monitor_runs(project, lo, hi):  # the worker's output for each monitor run
            f = config.RUNS / "jobs" / f"{m['job_id']}.log"
            if m.get("job_id") and f.is_file():
                z.write(f, f"monitor-runs/run-{m['id']}-{(m['name'] or '').replace('/', '-')[:40]}.log")
                n["monitor_runs"] += 1
        try:
            rows = db.connect().execute(
                "SELECT l.target, l.at, l.line FROM live_watch_log l JOIN live_watch w ON w.id = l.watch_id WHERE w.project=%s "
                "AND l.at >= %s AND l.at < %s ORDER BY l.id", (project, lo.astimezone(), hi.astimezone())).fetchall()
        except Exception:  # noqa: BLE001  # before migration 016
            rows = []
        by_item: dict[str, list[str]] = {}
        for r in rows:
            by_item.setdefault(r["target"], []).append(f"{r['at'].astimezone():%Y-%m-%d %H:%M:%S}  {r['line']}")
        for key, lines in by_item.items():
            z.writestr(f"live-run/{key}.log", NL.join(lines) + NL)
            n["live_run_items"] += 1
        day = lo.date()
        while day < hi.date():  # the long-running programs' daily files (all projects: they are one file per day)
            for f in sorted((config.RUNS / "logs").glob(f"*-{day:%Y-%m-%d}.log")) if (config.RUNS / "logs").is_dir() else []:
                z.write(f, f"daily/{f.name}")
                n["daily_files"] += 1
            day += timedelta(days=1)
        z.writestr("README.txt", f"Logs of project {project}, {start} to {end} (local time)." + NL
                   + "".join(f"{k}: {v}" + NL for k, v in sorted(n.items())) + "checks/ = each check's step log; monitor-runs/ = each "
                   "run's worker output; live-run/ = Live Run lines per watched item; daily/ = worker and Live Run day files." + NL)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{project}-logs-{start}-{end}.zip"'})
