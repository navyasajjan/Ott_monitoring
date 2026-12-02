"""Monitors (plan v2, D-62): a saved setup of what to check, how often and who is alerted, and its runs.

A monitor is an ordered list of items: `check` (a target with selected tests), `flow` (a published test flow)
or `sweep` (catalogue batch). Its items are split into two groups, Live TV and VOD, each with its own interval.
The scheduler in worker.py calls tick(): due groups of running monitors are queued as one job each. Safety:
one worker runs one job at a time; never closer than the project's minimum interval; a missed slot is skipped,
never caught up (no automatic re-run, BR-001); a catalogue sweep only runs by hand (200 then review, Safety 5);
the kill switch (runs/PAUSE) holds every job."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Any

from psycopg.types.json import Jsonb

from monitor import config, db, flowstore, jobqueue

GROUPS = ("live", "vod")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def get(mid: int) -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM monitors WHERE id=%s", (mid,)).fetchone()


def all_monitors(project: str | None = None) -> list[dict[str, Any]]:
    q = "SELECT * FROM monitors" + (" WHERE project=%s" if project else "") + " ORDER BY archived, id"
    return db.connect().execute(q, (project,) if project else ()).fetchall()


def run(rid: int) -> dict[str, Any] | None:
    return db.connect().execute("SELECT r.*, m.project, m.name FROM monitor_runs r JOIN monitors m ON m.id = r.monitor_id "
                                "WHERE r.id=%s", (rid,)).fetchone()


def runs(mid: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
    q = ("SELECT r.*, m.name FROM monitor_runs r JOIN monitors m ON m.id = r.monitor_id"
         + (" WHERE r.monitor_id=%s" if mid is not None else "") + " ORDER BY r.id DESC LIMIT %s")
    return db.connect().execute(q, (mid, limit) if mid is not None else (limit,)).fetchall()


def update_run(rid: int, **cols: Any) -> None:
    vals = {k: Jsonb(v) if k == "results" else v for k, v in cols.items()}
    db.connect().execute(f"UPDATE monitor_runs SET {', '.join(f'{k}=%s' for k in vals)} WHERE id=%s",  # keys are ours
                         (*vals.values(), rid))


def group(item: dict[str, Any], targets: dict[str, dict[str, Any]]) -> str:
    """live: a check or flow on a Live TV target. vod: everything else (movies, episodes, catalogue)."""
    if item["kind"] == "check":
        return "live" if (targets.get(item.get("target")) or {}).get("live") else "vod"
    if item["kind"] == "flow":
        pub = flowstore.published(int(item["flow"]))
        tname = (pub or {}).get("definition", {}).get("target")
        return "live" if (targets.get(tname) or {}).get("live") else "vod"
    return "vod"


def interval_min(m: dict[str, Any], grp: str, floor: int) -> int | None:
    """Minutes between two runs of this group; None if the group is not scheduled. Never under the floor."""
    if m["mode"] == "continuous":
        return floor  # back to back, but never closer than the platform's approved minimum
    every = m["live_every_min"] if grp == "live" else m["vod_every_min"]
    return max(every, floor) if every else None


def context(m: dict[str, Any]) -> dict[str, Any]:
    """The monitor's environment and test account as the run will use them (D-69): names and the session file name
    only, never its contents."""
    con = db.connect()
    env = con.execute("SELECT name, state FROM environments WHERE id=%s", (m["environment_id"],)).fetchone()         if m.get("environment_id") else None
    acc = con.execute("SELECT label, session_file FROM test_accounts WHERE id=%s", (m["account_id"],)).fetchone()         if m.get("account_id") else None
    return {"environment": env, "account": acc}


def safe_session(name: str | None) -> bool:
    """A session file the run may use: a plain file under secrets/ (never a path outside it)."""
    parts = PurePosixPath(str(name or "").replace("\\", "/")).parts
    return len(parts) == 2 and parts[0] == "secrets" and parts[1] not in ("", ".", "..")


def enqueue(m: dict[str, Any], items: list[dict[str, Any]], by: str, grp: str = "all") -> int:
    """One monitor run as one job. The run keeps exactly what was asked (snapshot), including its environment and
    test account (D-69)."""
    con = db.connect()
    definition = {"items": items, "group": grp, "window_s": m["window_s"], "alerts": m["alerts"], **context(m)}
    with con.transaction():
        rid = con.execute("INSERT INTO monitor_runs (monitor_id, definition, created_at) VALUES (%s,%s,%s) RETURNING id",
                          (m["id"], Jsonb(definition), _now())).fetchone()["id"]
        jid = jobqueue.add("monitor", {"monitor_run": rid}, by)  # Refused rolls the run row back too
        con.execute("UPDATE monitor_runs SET job_id=%s WHERE id=%s", (jid, rid))
    return rid


def open_groups(mid: int) -> set[str]:
    """Groups of this monitor that already have a run waiting or running: never queue a second one."""
    rows = db.connect().execute("SELECT definition->>'group' AS g FROM monitor_runs WHERE monitor_id=%s "
                                "AND state IN ('queued', 'running')", (mid,)).fetchall()
    return {r["g"] for r in rows} | ({"live", "vod"} if any(r["g"] == "all" for r in rows) else set())


def tick(now: datetime | None = None) -> list[int]:
    """Queue every due group of every running monitor. Returns the new run ids."""
    now = now or datetime.now(timezone.utc)
    con = db.connect()
    targets = {t["name"]: t for t in config.load_targets()}
    made: list[int] = []
    # a paused project queues nothing (D-68)
    for m in con.execute("SELECT m.*, p.min_interval_min AS floor FROM monitors m JOIN projects p ON p.id = m.project "
                         "WHERE m.state='running' AND m.mode IN ('scheduled', 'continuous') AND NOT m.archived "
                         "AND p.state='active' AND NOT p.paused ORDER BY m.id").fetchall():
        busy = open_groups(m["id"])
        for grp in GROUPS:
            every = interval_min(m, grp, m["floor"])
            items = [i for i in m["items"] if i["kind"] != "sweep" and group(i, targets) == grp]
            col = f"next_{grp}_at"
            if every is None or not items or grp in busy or (m[col] and m[col] > now):
                continue
            try:
                made.append(enqueue(m, items, f"schedule:{m['id']}", grp))
            except jobqueue.Refused as e:  # queue full: try again at the next slot, never pile up
                print(f"monitor {m['id']} {grp}: not queued ({e})", flush=True)
            # the next slot counts from now: a slot missed while the worker was down is skipped, not caught up
            con.execute(f"UPDATE monitors SET {col}=%s WHERE id=%s", (now + timedelta(minutes=every), m["id"]))
    return made


def run_now(mid: int, by: str) -> int:
    """Run every item once now (also a catalogue sweep), whatever the monitor's mode or state."""
    m = get(mid)
    if not m or m["archived"]:
        raise jobqueue.Refused("monitor not found or archived")
    p = flowstore.project(m["project"])
    if not p or p["state"] != "active":
        raise jobqueue.Refused(f"project {m['project']} is not active: nothing runs (CLAUDE.md Safety 3)")
    if p["paused"]:
        raise jobqueue.Refused(f"project {m['project']} is paused: resume it in Project Settings first (D-68)")
    if "all" in open_groups(mid) or open_groups(mid) >= set(GROUPS):
        raise jobqueue.Refused("this monitor already has a run waiting or running")
    return enqueue(m, m["items"], by)


def set_state(mid: int, state: str) -> None:
    """running: scheduled groups start at their next slot (now if none). paused / stopped: nothing new is queued and
    waiting runs are cancelled; a run already playing finishes (Stop on the run ends it). stopped also clears the slots."""
    con = db.connect()
    with con.transaction():
        if state == "running":
            con.execute("UPDATE monitors SET state='running', next_live_at=COALESCE(next_live_at, now()), "
                        "next_vod_at=COALESCE(next_vod_at, now()), updated_at=%s WHERE id=%s", (_now(), mid))
            return
        extra = ", next_live_at=NULL, next_vod_at=NULL" if state == "stopped" else ""
        con.execute(f"UPDATE monitors SET state=%s{extra}, updated_at=%s WHERE id=%s", (state, _now(), mid))
        for r in con.execute("SELECT id, job_id FROM monitor_runs WHERE monitor_id=%s AND state='queued'", (mid,)).fetchall():
            if r["job_id"]:
                jobqueue.cancel(r["job_id"])
            con.execute("UPDATE monitor_runs SET state='cancelled', ended_at=%s WHERE id=%s", (_now(), r["id"]))
