"""Live Watcher on the dashboard (D-119, D-121): the watch list (what plays non-stop, add / stop), and for one watched
item its state now, the last 24 h minute by minute, its events and the day's numbers. The watching itself is done by
the watch manager the worker starts (or the Compose live-watcher service)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from monitor import config, db, flowstore, livewatch
from api.services.readers import audit

router = APIRouter()
STALE_S = 60  # no heartbeat for this long: the watcher has stopped


def _key(r: dict[str, Any]) -> str:
    return r["ref"] if r["kind"] == "target" else f"title-{r['ref']}"


@router.get("/api/projects/{project}/live-watch")
def api_live_watch(project: str, key: str | None = None) -> dict[str, Any]:
    p = flowstore.project(project)
    if not p:
        raise HTTPException(404, "no such project")
    con = db.connect()
    now = datetime.now(timezone.utc)
    rows = livewatch.plan(project)
    sessions = {w["target"]: w for w in con.execute(
        "SELECT DISTINCT ON (target) * FROM live_watch WHERE project=%s ORDER BY target, id DESC", (project,)).fetchall()}

    def watcher(k: str) -> dict[str, Any] | None:
        w = sessions.get(k)
        if not w:
            return None
        alive = w["ended_at"] is None and (now - w["last_beat"]).total_seconds() < STALE_S
        return {"id": w["id"], "alive": alive, "state": w["state"] if alive else ("ended" if w["ended_at"] else "stopped"),
                "started_at": w["started_at"], "last_beat": w["last_beat"], "ended_at": w["ended_at"], "note": w["note"]}

    screens = int(p.get("streams_at_once") or 1)
    lives = [t for t in config.load_targets() if config.project_of(t) == project and t.get("live")]
    out: dict[str, Any] = {
        "screens": screens, "watch_screens": max(0, screens - 1),
        "list": [{"id": r["id"], "kind": r["kind"], "ref": r["ref"], "key": _key(r), "title": r["title"], "added_at": r["added_at"],
                  "start_at": r["start_at"], "end_at": r["end_at"],
                  "watcher": watcher(_key(r))} for r in rows],
        "ended": [{"title": r["title"], "note": r["note"]} for r in livewatch.plan(project, active=False)[-5:]],
        "channels": [{"ref": t["name"], "title": livewatch.shown(t), "why_not": livewatch.why_not({**t, "key": t["name"]}, p, 0)}
                     for t in lives],
        "can_add": livewatch.why_not({"name": "x", "live": True, "live_watch_ok": True}, p, len(rows)),  # only the screen limit
    }
    k = key or (out["list"][0]["key"] if out["list"] else None)
    if not k:
        return out
    day = now - timedelta(hours=24)
    minutes = con.execute("SELECT minute, seconds, latency_avg, latency_max, height FROM live_watch_minutes WHERE target=%s "
                          "AND minute >= %s ORDER BY minute", (k, day)).fetchall()
    events = con.execute("SELECT id, kind, started_at, ended_at, seconds, detail, shot IS NOT NULL AS has_shot FROM live_watch_events "
                         "WHERE target=%s AND started_at >= %s ORDER BY started_at DESC LIMIT 200", (k, day)).fetchall()
    w = watcher(k)
    open_ev = next((e for e in events if e["ended_at"] is None and e["kind"] == w["state"]), None) if w and w["alive"] else None  # only the problem it is in now
    return {**out, "key": k, "title": next((x["title"] for x in out["list"] if x["key"] == k), k), "watcher": w,
            "problem_now": open_ev, "minutes": minutes, "events": events,
            "day": livewatch.summary(minutes, [e for e in events if e["ended_at"] is not None])}


class Add(BaseModel):
    kind: Literal["target", "title"]
    ref: str = Field(min_length=1, max_length=80)
    start_at: datetime | None = None  # D-122: from (empty = now)
    end_at: datetime | None = None  # until (empty = until stopped)


@router.post("/api/projects/{project}/live-watch/list")
def api_live_watch_add(project: str, body: Add, request: Request) -> dict[str, Any]:
    """Watch this non-stop (a live channel or a catalogue title). Refused in plain words when it may not (Safety 3/4)."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    try:
        if body.end_at and (body.end_at <= (body.start_at or datetime.now(timezone.utc))):
            raise ValueError("Until must be after From (and in the future)")
        row = livewatch.add(project, body.kind, body.ref, request.client.host if request.client else "?", body.start_at, body.end_at)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    audit("live-watch-add", request, project=project, kind=body.kind, ref=body.ref)
    return row


@router.delete("/api/projects/{project}/live-watch/list/{pid}")
def api_live_watch_stop(project: str, pid: int, request: Request) -> dict[str, Any]:
    row = db.connect().execute("SELECT * FROM live_watch_plan WHERE id=%s AND project=%s AND active", (pid, project)).fetchone()
    if not row:
        raise HTTPException(404, "not on the watch list")
    livewatch.remove(pid)
    audit("live-watch-stop", request, project=project, ref=row["ref"])
    return {"stopped": pid}


@router.get("/api/projects/{project}/live-watch/incidents")
def api_live_watch_incidents(project: str, days: int = 7) -> list[dict[str, Any]]:
    """Incidents page: Live Run problems of 30 s or more in the last `days` (and every one still going)."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    now = datetime.now(timezone.utc)
    return livewatch.incidents(project, now - timedelta(days=max(1, min(days, 92))), now + timedelta(minutes=1))


@router.get("/api/projects/{project}/live-watch/sessions")
def api_live_watch_sessions(project: str, limit: int = 50) -> list[dict[str, Any]]:
    """History: each Live Run session (one watched item, from start to end), newest first, with its numbers."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    con = db.connect()
    now = datetime.now(timezone.utc)
    titles = {_key(r): r["title"] for r in livewatch.plan(project, active=False) + livewatch.plan(project)}
    out = []
    for w in con.execute("SELECT * FROM live_watch WHERE project=%s ORDER BY id DESC LIMIT %s", (project, max(1, min(limit, 500)))).fetchall():
        alive = w["ended_at"] is None and (now - w["last_beat"]).total_seconds() < STALE_S
        until = w["ended_at"] or (now if alive else w["last_beat"])
        mins = con.execute("SELECT seconds FROM live_watch_minutes WHERE target=%s AND minute >= date_trunc('minute', %s) AND minute <= %s",
                           (w["target"], w["started_at"], until)).fetchall()
        total = sum(sum((m["seconds"] or {}).values()) for m in mins)
        fine = sum((m["seconds"] or {}).get("playing", 0) for m in mins)
        kinds = con.execute("SELECT kind, count(*) AS n FROM live_watch_events WHERE watch_id=%s AND kind = ANY(%s) GROUP BY kind",
                            (w["id"], list(livewatch.PROBLEMS))).fetchall()
        out.append({"id": w["id"], "key": w["target"], "title": titles.get(w["target"], w["target"]), "started_at": w["started_at"],
                    "ended_at": w["ended_at"], "alive": alive, "watched_s": round((until - w["started_at"]).total_seconds()),
                    "fine_pct": round(100 * fine / total, 1) if total else None, "problems": {k["kind"]: k["n"] for k in kinds},
                    "note": w["note"] if w["ended_at"] else (None if alive else "stopped answering (no heartbeat)")})
    return out


@router.get("/api/projects/{project}/live-watch/log")
def api_live_watch_log(project: str, key: str, lines: int = 200) -> dict[str, Any]:
    """The watched item's own lines of today's Live Watcher log (runs/logs/livewatch-YYYY-MM-DD.log; yesterday's too
    just after midnight), newest last. The dashboard asks every 2 s."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    row = next((r for r in livewatch.plan(project) + livewatch.plan(project, active=False) if _key(r) == key), None)
    rows = db.connect().execute("SELECT at, line FROM live_watch_log WHERE target=%s ORDER BY id DESC LIMIT %s",
                                (key, max(1, min(lines, 1000)))).fetchall()  # from the database (D-123)
    out = [f"{r['at'].astimezone():%H:%M:%S}  {r['line']}" for r in reversed(rows)]
    return {"title": row["title"] if row else key, "lines": out, "file": f"runs/logs/livewatch-{datetime.now():%Y-%m-%d}.log"}


@router.get("/api/projects/{project}/live-watch/now/{key}")
def api_live_watch_now(project: str, key: str) -> FileResponse:
    """The watched item's latest picture (saved every 10 s while it plays)."""
    if not any(_key(r) == key for r in livewatch.plan(project)):
        raise HTTPException(404, "not on the watch list")
    base = (config.RUNS / "livewatch").resolve()
    f = (base / key / "now.jpg").resolve()
    if base not in f.parents or not f.is_file():
        raise HTTPException(404, "no picture yet")
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/api/projects/{project}/live-watch/shot/{event_id}")
def api_live_watch_shot(project: str, event_id: int) -> FileResponse:
    row = db.connect().execute("SELECT e.shot FROM live_watch_events e JOIN live_watch w ON w.id = e.watch_id "
                               "WHERE e.id=%s AND w.project=%s", (event_id, project)).fetchone()
    base = (config.RUNS / "livewatch").resolve()
    f = Path(row["shot"]).resolve() if row and row["shot"] else None
    if not f or base not in f.parents or not f.is_file():  # only the watcher's own screenshots, nothing else on disk
        raise HTTPException(404, "no screenshot")
    return FileResponse(f, media_type="image/png")
