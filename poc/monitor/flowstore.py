"""Projects, user-made test flows (with versions), flow runs, step results and logs in Postgres (P1, D-54).
A published version never changes: saving after publishing starts the next version as a draft."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from monitor import db
from monitor.evidence import clean_url


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- projects

def projects() -> list[dict[str, Any]]:
    return db.connect().execute("SELECT * FROM projects ORDER BY state = 'active' DESC, id").fetchall()


def project(pid: str) -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM projects WHERE id=%s", (pid,)).fetchone()


# ---------------------------------------------------------------- flows and versions

def create(project_id: str, definition: dict[str, Any]) -> int:
    con = db.connect()
    with con.transaction():
        fid = con.execute("INSERT INTO flows (project, name, created_at, updated_at) VALUES (%s,%s,%s,%s) RETURNING id",
                          (project_id, definition.get("name", "")[:80], _now(), _now())).fetchone()["id"]
        con.execute("INSERT INTO flow_versions (flow_id, version, definition, created_at) VALUES (%s,1,%s,%s)",
                    (fid, Jsonb(definition), _now()))
    return fid


def get(fid: int) -> dict[str, Any] | None:
    con = db.connect()
    f = con.execute("SELECT * FROM flows WHERE id=%s", (fid,)).fetchone()
    if f:
        f["versions"] = con.execute("SELECT * FROM flow_versions WHERE flow_id=%s ORDER BY version DESC", (fid,)).fetchall()
    return f


def all_flows(project_id: str | None = None) -> list[dict[str, Any]]:
    q = ("SELECT f.*, v.version, v.state, v.definition, "
         "(SELECT MAX(version) FROM flow_versions p WHERE p.flow_id=f.id AND p.state='published') AS published "
         "FROM flows f JOIN flow_versions v ON v.flow_id=f.id "
         "AND v.version=(SELECT MAX(version) FROM flow_versions w WHERE w.flow_id=f.id)")
    rows = db.connect().execute(q + (" WHERE f.project=%s" if project_id else "") + " ORDER BY f.archived, f.id",
                                (project_id,) if project_id else ()).fetchall()
    return rows


def save(fid: int, definition: dict[str, Any]) -> int:
    """Save into the latest version if it is not published, else start the next one. Returns the version."""
    con = db.connect()
    with con.transaction():
        last = con.execute("SELECT version, state FROM flow_versions WHERE flow_id=%s ORDER BY version DESC LIMIT 1 FOR UPDATE",
                           (fid,)).fetchone()
        if last["state"] == "published":
            ver = last["version"] + 1
            con.execute("INSERT INTO flow_versions (flow_id, version, definition, created_at) VALUES (%s,%s,%s,%s)",
                        (fid, ver, Jsonb(definition), _now()))
        else:
            ver = last["version"]
            con.execute("UPDATE flow_versions SET definition=%s, state='draft', issues='[]' WHERE flow_id=%s AND version=%s",
                        (Jsonb(definition), fid, ver))
        con.execute("UPDATE flows SET name=%s, updated_at=%s WHERE id=%s", (definition.get("name", "")[:80], _now(), fid))
    return ver


def version(fid: int, ver: int | None = None) -> dict[str, Any] | None:
    q = "SELECT * FROM flow_versions WHERE flow_id=%s" + (" AND version=%s" if ver else "") + " ORDER BY version DESC LIMIT 1"
    return db.connect().execute(q, (fid, ver) if ver else (fid,)).fetchone()


def published(fid: int) -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM flow_versions WHERE flow_id=%s AND state='published' "
                                "ORDER BY version DESC LIMIT 1", (fid,)).fetchone()


def set_checked(fid: int, ver: int, definition: dict[str, Any] | None, issues: list[dict[str, Any]]) -> None:
    """After validation: validated (with the cleaned definition) or back to draft with the issues."""
    con = db.connect()
    if definition is not None and not issues:
        con.execute("UPDATE flow_versions SET state='validated', definition=%s, issues='[]' "
                    "WHERE flow_id=%s AND version=%s AND state <> 'published'", (Jsonb(definition), fid, ver))
    else:
        con.execute("UPDATE flow_versions SET state='draft', issues=%s WHERE flow_id=%s AND version=%s AND state <> 'published'",
                    (Jsonb(issues), fid, ver))


def publish(fid: int, ver: int) -> None:
    db.connect().execute("UPDATE flow_versions SET state='published' WHERE flow_id=%s AND version=%s AND state='validated'",
                         (fid, ver))


def archive(fid: int, archived: bool) -> None:
    db.connect().execute("UPDATE flows SET archived=%s, updated_at=%s WHERE id=%s", (archived, _now(), fid))


# ---------------------------------------------------------------- runs, steps, logs

def snapshot(target: dict[str, Any], app: dict[str, Any]) -> dict[str, Any]:
    """What the run used, stored with it: the target (URLs without query strings) and the app map's flow parts."""
    t = {k: (clean_url(v) if isinstance(v, str) and v.startswith("http") else v) for k, v in target.items()}
    return {"target": t, "app_map": {k: app.get(k) for k in ("nav", "elements", "login_check_page")}}


def add_run(fid: int, ver: int, trial: bool, definition: dict[str, Any], snap: dict[str, Any]) -> int:
    return db.connect().execute(
        "INSERT INTO flow_runs (flow_id, version, trial, definition, snapshot, created_at) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
        (fid, ver, trial, Jsonb(definition), Jsonb(snap), _now())).fetchone()["id"]


def link_job(run_ids: list[int], job_id: int) -> None:
    db.connect().execute("UPDATE flow_runs SET job_id=%s WHERE id = ANY(%s)", (job_id, run_ids))


def run(rid: int) -> dict[str, Any] | None:
    return db.connect().execute(
        "SELECT r.*, f.name, f.project, j.state AS job_state FROM flow_runs r JOIN flows f ON f.id=r.flow_id "
        "LEFT JOIN jobs j ON j.id=r.job_id WHERE r.id=%s", (rid,)).fetchone()


def runs(fid: int | None = None, job_id: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
    """Newest first."""
    where, args = [], []
    if fid is not None:
        where.append("r.flow_id=%s")
        args.append(fid)
    if job_id is not None:
        where.append("r.job_id=%s")
        args.append(job_id)
    q = ("SELECT r.id, r.flow_id, r.version, r.trial, r.state, r.run_id, r.reasons, r.created_at, r.started_at, r.ended_at, "
         "r.job_id, j.state AS job_state, f.name, r.definition->>'target' AS target FROM flow_runs r JOIN flows f ON f.id=r.flow_id "
         "LEFT JOIN jobs j ON j.id=r.job_id" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY r.id DESC LIMIT %s")
    return db.connect().execute(q, (*args, limit)).fetchall()


def start_run(rid: int) -> None:
    db.connect().execute("UPDATE flow_runs SET state='running', started_at=%s WHERE id=%s", (_now(), rid))


def finish_run(rid: int, state: str, run_id: str | None, reasons: list[str], steps: list[dict[str, Any]],
               lines: list[str]) -> None:
    con = db.connect()
    with con.transaction():
        con.execute("UPDATE flow_runs SET state=%s, run_id=%s, reasons=%s, ended_at=%s WHERE id=%s",
                    (state, run_id, Jsonb(reasons), _now(), rid))
        for s in steps:
            con.execute("INSERT INTO step_results (flow_run_id, n, step_id, action, status, start_s, end_s, expected, actual, "
                        "error, note, evidence) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (rid, s["n"], s["id"], s["action"], s.get("status", "BLOCKED"), s.get("start_s"), s.get("end_s"),
                         s.get("expected"), s.get("actual"), s.get("error"), s.get("note"), Jsonb(s.get("evidence") or [])))
        with con.cursor() as cur:
            cur.executemany("INSERT INTO exec_logs (flow_run_id, ts, category, message) VALUES (%s,%s,%s,%s)",
                            [(rid, ln[:8], category(ln[10:]), ln[10:]) for ln in lines])


def steps(rid: int) -> list[dict[str, Any]]:
    return db.connect().execute("SELECT * FROM step_results WHERE flow_run_id=%s ORDER BY n", (rid,)).fetchall()


def logs(rid: int, cat: str | None = None, q: str | None = None) -> list[dict[str, Any]]:
    sql, args = "SELECT ts, category, message FROM exec_logs WHERE flow_run_id=%s", [rid]
    if cat:
        sql += " AND category=%s"
        args.append(cat)
    if q:
        sql += " AND message ILIKE %s"
        args.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    return db.connect().execute(sql + " ORDER BY id", args).fetchall()


# ui.md §10 categories, from the words the engine already logs (one log.txt line each)
_CATS = [("Errors", r"monitor error|traceback|exception"), ("DRM", r"licen[cs]e|widevine|drm|shaka_"),
         ("Network", r"^http \d{3}|ad request|refused|segment|playlist"), ("Evidence", r"screenshot|recording|clip"),
         ("Assertions", r"^step |^check [a-z_]+: |verdict|picture/sound checks"), ("Subtitles", r"subtitle"),
         ("Authentication", r"login|logged"), ("Navigation", r"^open |^go to |page loaded|clicked|typed|popup|play button"),
         ("Player", r"^t=|playing|playback|stall|frozen|buffer|paused|^\s*\d+(\.\d+)? s\b")]
CATEGORIES = ["Execution", *[c for c, _ in _CATS]]


def category(msg: str) -> str:
    m = msg.lower().strip()
    return next((c for c, rx in _CATS if re.search(rx, m)), "Execution")


# ---------------------------------------------------------------- pipelines (P3)

def create_pipeline(project_id: str, definition: dict[str, Any]) -> int:
    return db.connect().execute(
        "INSERT INTO pipelines (project, name, definition, created_at, updated_at) VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (project_id, str(definition.get("name", ""))[:80], Jsonb(definition), _now(), _now())).fetchone()["id"]


def save_pipeline(pid: int, definition: dict[str, Any]) -> None:
    db.connect().execute("UPDATE pipelines SET name=%s, definition=%s, updated_at=%s WHERE id=%s",
                         (str(definition.get("name", ""))[:80], Jsonb(definition), _now(), pid))


def archive_pipeline(pid: int, archived: bool) -> None:
    db.connect().execute("UPDATE pipelines SET archived=%s, updated_at=%s WHERE id=%s", (archived, _now(), pid))


def pipeline(pid: int) -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM pipelines WHERE id=%s", (pid,)).fetchone()


def pipelines(project_id: str | None = None) -> list[dict[str, Any]]:
    q = "SELECT * FROM pipelines" + (" WHERE project=%s" if project_id else "") + " ORDER BY archived, id"
    return db.connect().execute(q, (project_id,) if project_id else ()).fetchall()


def add_pipeline_run(pid: int, definition: dict[str, Any]) -> int:
    return db.connect().execute("INSERT INTO pipeline_runs (pipeline_id, definition, created_at) VALUES (%s,%s,%s) RETURNING id",
                                (pid, Jsonb(definition), _now())).fetchone()["id"]


def link_pipeline_job(rid: int, job_id: int) -> None:
    db.connect().execute("UPDATE pipeline_runs SET job_id=%s WHERE id=%s", (job_id, rid))


def pipeline_run(rid: int) -> dict[str, Any] | None:
    return db.connect().execute(
        "SELECT r.*, p.name, p.project, j.state AS job_state FROM pipeline_runs r JOIN pipelines p ON p.id=r.pipeline_id "
        "LEFT JOIN jobs j ON j.id=r.job_id WHERE r.id=%s", (rid,)).fetchone()


def pipeline_runs(pid: int, limit: int = 30) -> list[dict[str, Any]]:
    return db.connect().execute(
        "SELECT r.id, r.state, r.stages, r.created_at, r.started_at, r.ended_at, r.job_id, j.state AS job_state "
        "FROM pipeline_runs r LEFT JOIN jobs j ON j.id=r.job_id WHERE r.pipeline_id=%s ORDER BY r.id DESC LIMIT %s",
        (pid, limit)).fetchall()


def update_pipeline_run(rid: int, **cols: Any) -> None:
    sets = {k: Jsonb(v) if k == "stages" else v for k, v in cols.items()}
    db.connect().execute(f"UPDATE pipeline_runs SET {', '.join(f'{k}=%s' for k in sets)} WHERE id=%s",  # keys are ours
                         (*sets.values(), rid))


def now() -> str:
    return _now()
