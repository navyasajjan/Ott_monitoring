"""Monitors (plan v2, D-62): a saved setup of what to check, how often and who is alerted, and its runs.

A monitor is an ordered list of items: `check` (a target with selected tests), `flow` (a published test flow),
`title` (one catalogue title with selected tests, checked again every cycle, D-75) or `sweep` (catalogue batch). Its items are split into two groups, Live TV and VOD, each with its own interval.
The scheduler in worker.py calls tick(): due groups of running monitors are queued as one job each. Safety:
one worker runs one job at a time; never closer than the project's minimum interval; a missed slot is skipped,
never caught up (no automatic re-run, BR-001); a catalogue sweep only runs by hand (200 then review, Safety 5);
the kill switch (runs/PAUSE) holds every job."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from monitor import config, db, flowstore, jobqueue

GROUPS = ("live", "vod")
CALENDAR = ("once", "daily", "weekly", "custom")  # D-72; "interval" uses the Live TV / VOD minutes
TICK_LOCK = 5254  # the scheduler and Run now never queue the same monitor group twice


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def get(mid: int) -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM monitors WHERE id=%s", (mid,)).fetchone()


def all_monitors(project: str | None = None) -> list[dict[str, Any]]:
    q = "SELECT * FROM monitors" + (" WHERE project=%s" if project else "") + " ORDER BY archived, id"
    return db.connect().execute(q, (project,) if project else ()).fetchall()


_JOB = "j.state AS job_state, j.cancel AS job_cancel"  # job_cancel on a running job = Aborting (D-72)


def run(rid: int) -> dict[str, Any] | None:
    return db.connect().execute(f"SELECT r.*, m.project, m.name, {_JOB} FROM monitor_runs r JOIN monitors m ON m.id = r.monitor_id "
                                "LEFT JOIN jobs j ON j.id = r.job_id WHERE r.id=%s", (rid,)).fetchone()


def runs(mid: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
    q = (f"SELECT r.*, m.name, {_JOB} FROM monitor_runs r JOIN monitors m ON m.id = r.monitor_id LEFT JOIN jobs j ON j.id = r.job_id"
         + (" WHERE r.monitor_id=%s" if mid is not None else "") + " ORDER BY r.id DESC LIMIT %s")
    return db.connect().execute(q, (mid, limit) if mid is not None else (limit,)).fetchall()


def update_run(rid: int, **cols: Any) -> None:
    """Never over a stopped run: a runner left over from a crashed worker must not turn Aborted back into Running."""
    vals = {k: Jsonb(v) if k == "results" else v for k, v in cols.items()}
    db.connect().execute(f"UPDATE monitor_runs SET {', '.join(f'{k}=%s' for k in vals)} "  # keys are ours
                         "WHERE id=%s AND state NOT IN ('aborted', 'cancelled')", (*vals.values(), rid))


def settle() -> int:
    """Runs whose job has ended but that still say queued / running (stopped by hand, cancelled while waiting, cut
    off by a worker crash or restart, or a runner that died without its last write) get their final state (D-72):
    never started = cancelled; stopped while running = aborted (the item playing: ABORTED, items not reached:
    CANCELLED); anything else = error. Finished items, logs and evidence are kept. Returns how many runs changed."""
    con = db.connect()
    n = 0
    with con.transaction():
        for r in con.execute("SELECT r.id, r.state, r.results, j.state AS js, j.note FROM monitor_runs r JOIN jobs j ON j.id = r.job_id "
                             "WHERE r.state IN ('queued', 'running') AND j.state NOT IN ('queued', 'running')").fetchall():
            stopped = r["js"] in ("cancelled", "aborted")
            final = ("cancelled" if r["state"] == "queued" else "aborted") if stopped else "error"
            note = r["note"] or ("stopped by hand" if stopped else "the run ended without saving its result")
            items = (r["results"] or {}).get("items") or []
            for it in items:
                if it["state"] == "RUNNING":
                    it.update(state="ABORTED" if stopped else "ERROR", note=note)
                elif it["state"] == "QUEUED":
                    it.update(state="CANCELLED", note="not started: the run was stopped")
            con.execute("UPDATE monitor_runs SET state=%s, ended_at=COALESCE(ended_at, %s), results=%s WHERE id=%s",
                        (final, _now(), Jsonb({**(r["results"] or {}), "items": items, "note": note}), r["id"]))
            n += 1
        n += con.execute(
            "UPDATE flow_runs f SET state = CASE WHEN j.state IN ('cancelled', 'aborted') THEN "
            "(CASE WHEN f.state = 'queued' THEN 'cancelled' ELSE 'aborted' END) ELSE 'error' END, "
            "ended_at = COALESCE(f.ended_at, %s), reasons = jsonb_build_array(COALESCE(j.note, 'the job ended without a result')) "
            "FROM jobs j WHERE j.id = f.job_id AND f.state IN ('queued', 'running') AND j.state NOT IN ('queued', 'running')",
            (_now(),)).rowcount
    return n


def schedule_of(m: dict[str, Any]) -> dict[str, Any]:
    return m.get("schedule") or {"type": "interval"}


def calendar(m: dict[str, Any]) -> bool:
    """A clock schedule (once, daily, weekly, custom) rather than every N minutes."""
    return m["mode"] == "scheduled" and schedule_of(m)["type"] in CALENDAR


def next_slot(s: dict[str, Any], after: datetime) -> datetime | None:
    """The first clock slot of schedule s strictly after `after`, in the schedule's timezone; None if none is left
    (a one-time schedule that has passed). days: 0 = Monday; daily = every day."""
    tz = ZoneInfo(s.get("tz") or "UTC")
    if s["type"] == "once":
        at = datetime.fromisoformat(s["at"]).replace(tzinfo=tz)
        return at if at > after else None
    days = set(range(7)) if s["type"] == "daily" else set(s.get("days") or [])
    today = after.astimezone(tz).date()
    for d in range(8):
        day = today + timedelta(days=d)
        if day.weekday() in days:
            for t in sorted(s.get("times") or []):
                h, mi = map(int, t.split(":"))
                at = datetime(day.year, day.month, day.day, h, mi, tzinfo=tz)
                if at > after:
                    return at
    return None


def after_run(s: dict[str, Any], now: datetime, floor: int) -> datetime | None:
    """The next clock slot once a run was queued now: never closer than the project's minimum, and a slot missed
    while the worker was down is skipped, not caught up (no bursts)."""
    return next_slot(s, now + timedelta(minutes=floor) - timedelta(seconds=1))


def preview(s: dict[str, Any], floor: int, now: datetime | None = None, n: int = 3) -> list[datetime]:
    """The next n clock slots, as the scheduler will use them (shown before saving)."""
    out: list[datetime] = []
    at = next_slot(s, now or datetime.now(timezone.utc))
    while at and len(out) < n:
        out.append(at)
        at = after_run(s, at, floor)
    return out


def _floor(project: str) -> int:
    row = db.connect().execute("SELECT min_interval_min FROM projects WHERE id=%s", (project,)).fetchone()
    return row["min_interval_min"] if row else 15


def reslot(mid: int, now: datetime | None = None) -> None:
    """Set the next slots when a schedule starts, resumes or is edited. Clock schedules: the next slot from now, only
    for groups with items. Every N minutes: keep the slot it has, else now (as before D-72)."""
    m = get(mid)
    if not m:
        return
    now = now or datetime.now(timezone.utc)
    targets = {t["name"]: t for t in config.load_targets()}
    slot: dict[str, datetime | None] = {}
    for grp in GROUPS:
        col = f"next_{grp}_at"
        has = any(i["kind"] != "sweep" and group(i, targets) == grp for i in m["items"])
        if calendar(m):
            slot[col] = next_slot(schedule_of(m), now) if has else None
        else:  # an edit to a shorter interval applies now, not after the old, longer wait (review 2026-12-05)
            every = interval_min(m, grp, _floor(m["project"]))
            soon = now + timedelta(minutes=every) if every else None
            slot[col] = min(m[col], soon) if m[col] and soon else (m[col] or now)
    db.connect().execute("UPDATE monitors SET next_live_at=%s, next_vod_at=%s WHERE id=%s",
                         (slot["next_live_at"], slot["next_vod_at"], mid))


def duplicate(mid: int) -> int:
    """A copy of the monitor, created paused (stopped if run by hand) with no slots: Resume starts it (D-72)."""
    now = _now()
    return db.connect().execute(
        "INSERT INTO monitors (project, name, environment_id, account_id, items, live_every_min, vod_every_min, window_s, alerts, "
        "mode, note, schedule, state, created_at, updated_at) SELECT project, left(name || ' (copy)', 80), environment_id, "
        "account_id, items, live_every_min, vod_every_min, window_s, alerts, mode, note, schedule, "
        "CASE WHEN mode = 'once' THEN 'stopped' ELSE 'paused' END, %s, %s FROM monitors WHERE id=%s RETURNING id",
        (now, now, mid)).fetchone()["id"]


def group(item: dict[str, Any], targets: dict[str, dict[str, Any]]) -> str:
    """live: a check or flow on a Live TV target, or a live channel title. vod: everything else (movies, episodes, catalogue)."""
    if item["kind"] == "check":
        return "live" if (targets.get(item.get("target")) or {}).get("live") else "vod"
    if item["kind"] == "flow":
        pub = flowstore.published(int(item["flow"]))
        tname = (pub or {}).get("definition", {}).get("target")
        return "live" if (targets.get(tname) or {}).get("live") else "vod"
    if item["kind"] == "search":  # D-76: an entry typed as Live TV follows the Live TV interval
        return "live" if item.get("type") == "live" else "vod"
    if item["kind"] == "title":  # D-75: a live channel from the catalogue follows the Live TV interval
        from monitor import titles

        hit = titles.find(item["id"])
        return "live" if hit and hit[0]["type"] == "live" else "vod"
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
    env = con.execute("SELECT name, state, streams_at_once FROM environments WHERE id=%s", (m["environment_id"],)).fetchone()         if m.get("environment_id") else None
    acc = con.execute("SELECT label, session_file FROM test_accounts WHERE id=%s", (m["account_id"],)).fetchone()         if m.get("account_id") else None
    return {"environment": env, "account": acc}


def safe_session(name: str | None) -> bool:
    """A session file the run may use: a plain file under secrets/ (never a path outside it)."""
    parts = PurePosixPath(str(name or "").replace("\\", "/")).parts
    return len(parts) == 2 and parts[0] == "secrets" and parts[1] not in ("", ".", "..")


def enqueue(m: dict[str, Any], items: list[dict[str, Any]], by: str, grp: str = "all",
            planned_at: datetime | None = None) -> int:
    """One monitor run as one job. The run keeps exactly what was asked (snapshot), including its environment and
    test account (D-69). planned_at: the schedule slot it is for (D-86); a slot is queued at most once."""
    definition = {"items": items, "group": grp, "window_s": m["window_s"], "alerts": m["alerts"], **context(m)}
    return _queue(m["id"], definition, by, planned_at)


def _queue(mid: int, definition: dict[str, Any], by: str, planned_at: datetime | None = None) -> int:
    con = db.connect()
    with con.transaction():
        rid = con.execute("INSERT INTO monitor_runs (monitor_id, definition, created_at, planned_at) VALUES (%s,%s,%s,%s) "
                          "RETURNING id", (mid, Jsonb(definition), _now(), planned_at)).fetchone()["id"]
        jid = jobqueue.add("monitor", {"monitor_run": rid}, by)  # Refused rolls the run row back too
        con.execute("UPDATE monitor_runs SET job_id=%s WHERE id=%s", (jid, rid))
    return rid


RETRYABLE = ("FAILED", "ERROR")  # a failed item, or one that could not run


class NeedsConfirm(jobqueue.Refused):
    """The retry would play on a platform: the person must confirm first (D-90)."""


def platform(project: str) -> bool:
    """True unless every target of the project is our own test / lab stream. A project with no targets (flows only,
    or its targets commented out) counts as a platform: a retry there always asks first (D-90)."""
    mine = [t for t in config.load_targets() if config.project_of(t) == project]
    return not mine or any(t.get("source") not in ("test", "lab") for t in mine)


def retry(rid: int, n: int | None, by: str, confirmed: bool = False) -> int:
    """Queue item n (1-based) of a finished run once more, by a person's click (D-90); n=None: every failed or
    could-not-run item of the run as one new run, in their order (Retry all, D-114). Never automatic (BR-001): the
    run's own environment / account / length / alerts, queued behind other runs (one stream at a time).
    LookupError: no such run or item. Refused: still going, item passed, a catalogue batch, nothing to retry, project
    paused or not active, or the same items already wait. NeedsConfirm: a platform run without the person's confirm."""
    r = run(rid)
    rows = ((r or {}).get("results") or {}).get("items") or []
    if not r or (n is not None and not any(x.get("n") == n for x in rows)):
        raise LookupError(f"monitor run {rid} has no item {n}" if n is not None else f"no monitor run {rid}")
    if r["state"] in ("queued", "running"):
        raise jobqueue.Refused("the run is still going: wait for it to finish")
    if n is not None:
        row = next(x for x in rows if x.get("n") == n)
        if row["state"] not in RETRYABLE:
            raise jobqueue.Refused(f"item {n} is {row['state'].lower()}: only a failed or could-not-run item can be retried")
        if row["item"]["kind"] == "sweep":
            raise jobqueue.Refused("a catalogue batch is never retried: review it, then start the next batch (Safety 5)")
        picked = [row]
    else:  # a catalogue batch is never retried (Safety 5): left out, not refused
        picked = [x for x in rows if x["state"] in RETRYABLE and x["item"]["kind"] != "sweep"]
        if not picked:
            raise jobqueue.Refused("nothing to retry: no failed or could-not-run item (catalogue batches are never retried)")
    p = flowstore.project(r["project"])
    if not p or p["state"] != "active" or p["paused"]:
        raise jobqueue.Refused(f"project {r['project']} is paused or not active: nothing is queued (D-68, D-89)")
    if platform(r["project"]) and not confirmed:
        what = "one retry" if n is not None else f"a retry of {len(picked)} items, one at a time"
        raise NeedsConfirm(f"this plays on {r['project']} (a platform): confirm to queue {what}")
    items = [x["item"] for x in picked]
    retry_of = {"run": rid, "item": n} if n is not None else {"run": rid, "items": [x["n"] for x in picked]}
    definition = {**r["definition"], "items": items, "group": "all", "retry_of": retry_of}
    con = db.connect()
    with con.transaction():
        con.execute("SELECT pg_advisory_xact_lock(%s)", (TICK_LOCK,))  # two clicks at once queue one retry
        if con.execute("SELECT 1 FROM monitor_runs WHERE monitor_id=%s AND state IN ('queued', 'running') "
                       "AND definition->'items' = %s", (r["monitor_id"], Jsonb(items))).fetchone():
            raise jobqueue.Refused(f"{'this item is' if n is not None else 'these items are'} already waiting or playing")
        return _queue(r["monitor_id"], definition, by)


def open_groups(mid: int) -> set[str]:
    """Groups of this monitor that already have a run waiting or running: never queue a second one."""
    rows = db.connect().execute("SELECT definition->>'group' AS g FROM monitor_runs WHERE monitor_id=%s "
                                "AND state IN ('queued', 'running')", (mid,)).fetchall()
    return {r["g"] for r in rows} | ({"live", "vod"} if any(r["g"] == "all" for r in rows) else set())


def tick(now: datetime | None = None) -> list[int]:
    """Queue every due group of every running monitor. Returns the new run ids."""
    now = now or datetime.now(timezone.utc)
    con = db.connect()
    with con.transaction():
        con.execute("SELECT pg_advisory_xact_lock(%s)", (TICK_LOCK,))  # two workers ticking at once: one waits
        return _tick(con, now)


def _tick(con: Any, now: datetime) -> list[int]:
    """D-86: each slot is planned; the next one is counted from the planned slot, not from when it ran or was seen, so
    slots never drift. A slot whose group still has a run waiting or playing waits for it and then runs once (no
    overlap); slots missed meanwhile, or while nothing ticked, are skipped, never caught up (no bursts): the next slot
    is always in the future. planned_at vs queued_at shows how late a slot was queued (D-86)."""
    targets = {t["name"]: t for t in config.load_targets()}
    made: list[int] = []
    # a paused project queues nothing (D-68)
    for m in con.execute("SELECT m.*, p.min_interval_min AS floor FROM monitors m JOIN projects p ON p.id = m.project "
                         "WHERE m.state='running' AND m.mode IN ('scheduled', 'continuous') AND NOT m.archived "
                         "AND p.state='active' AND NOT p.paused ORDER BY m.id").fetchall():
        try:
            with con.transaction():  # a savepoint: a bad monitor rolls back only its own slots (D-89)
                made += _tick_one(con, m, now, targets)
        except psycopg.OperationalError:
            raise  # the database itself is gone: the whole tick waits for it
        except Exception as e:  # one bad row (schedule, item, duplicate slot) never stops the other monitors
            print(f"scheduler: monitor {m['id']} skipped this tick: {type(e).__name__}: {e}", flush=True)
    return made


def _tick_one(con: Any, m: dict[str, Any], now: datetime, targets: dict[str, Any]) -> list[int]:
    made: list[int] = []
    if m.get("active_until") and now >= m["active_until"]:  # D-122: its time window is over: it stops itself
        con.execute("UPDATE monitors SET state='stopped', next_live_at=NULL, next_vod_at=NULL, updated_at=%s WHERE id=%s", (_now(), m["id"]))
        print(f"monitor {m['id']}: until time reached, stopped", flush=True)
        return made
    if m.get("active_from") and now < m["active_from"]:  # D-122: not started yet
        return made
    busy = open_groups(m["id"])  # a group with a run waiting or running is never queued again (no overlap)
    cal, s = calendar(m), schedule_of(m)
    for grp in GROUPS:
        every = interval_min(m, grp, m["floor"])
        items = [i for i in m["items"] if i["kind"] != "sweep" and group(i, targets) == grp]
        col = f"next_{grp}_at"
        planned = m[col]
        if not items or (planned and planned > now):
            continue
        if (cal and planned is None) or (not cal and every is None):  # no clock slot left / group not scheduled
            continue
        if grp in busy:  # its last run still waits or plays: this slot waits for it, then runs once (late)
            continue
        planned = planned or now  # an interval group that never ran: its first slot is now
        nxt = following(s, planned, now, m["floor"]) if cal else _next_interval(planned, now, every)  # type: ignore[arg-type]
        try:
            made.append(enqueue(m, items, f"schedule:{m['id']}", grp, planned_at=planned))
        except jobqueue.Refused as e:  # queue full: try again at the next slot, never pile up
            print(f"monitor {m['id']} {grp}: not queued ({e})", flush=True)
        con.execute(f"UPDATE monitors SET {col}=%s WHERE id=%s", (nxt, m["id"]))
    if cal and s["type"] == "once":  # a one-time schedule that has queued all its groups ends by itself
        con.execute("UPDATE monitors SET state='stopped', updated_at=%s WHERE id=%s "
                    "AND next_live_at IS NULL AND next_vod_at IS NULL", (_now(), m["id"]))
    return made


def _next_interval(planned: datetime, now: datetime, every: int) -> datetime:
    """planned + every, moved on by whole intervals past now: on the planned grid, never in the past."""
    step = timedelta(minutes=every)
    nxt = planned + step
    if nxt <= now:
        nxt += step * ((now - nxt) // step + 1)
    return nxt


def following(s: dict[str, Any], planned: datetime, now: datetime, floor: int) -> datetime | None:
    """The clock slot after the planned one: at least the project's minimum after it, and in the future."""
    return next_slot(s, max(planned + timedelta(minutes=floor) - timedelta(seconds=1), now))


def upcoming(m: dict[str, Any], n: int = 3, now: datetime | None = None) -> list[datetime]:
    """The monitor's next n slots as the scheduler will queue them (schedule list, Phase 3): from its stored slots,
    moved on the same way _tick_one does. None while it is not running."""
    if m["state"] != "running" or m["mode"] not in ("scheduled", "continuous"):
        return []
    now = now or datetime.now(timezone.utc)
    floor, cal, s = _floor(m["project"]), calendar(m), schedule_of(m)
    targets = {t["name"]: t for t in config.load_targets()}
    out: list[datetime] = []
    for grp in GROUPS:
        at, every = m[f"next_{grp}_at"], interval_min(m, grp, floor)
        if at is None or (not cal and every is None):
            continue
        if not any(i["kind"] != "sweep" and group(i, targets) == grp for i in m["items"]):
            continue  # _tick_one never queues an empty group: its slot would sit at "now" for ever
        at = max(at, now)  # a slot due now is queued at the next tick
        for _ in range(n):
            out.append(at)
            nxt = after_run(s, at, floor) if cal else at + timedelta(minutes=every)  # type: ignore[operator]
            if nxt is None:
                break
            at = nxt
    lo, hi = m.get("active_from"), m.get("active_until")  # D-122: only slots inside the time window
    out = [max(a, lo) if lo else a for a in out if not hi or a < hi]
    return sorted(set(out))[:n]


def run_now(mid: int, by: str, items: list[dict[str, Any]] | None = None, queue: bool = False,
            settings: dict[str, Any] | None = None) -> int:
    """Run every item once now (also a catalogue sweep), whatever the monitor's mode or state. `items`: these
    (already validated) instead of the saved ones. `queue`: ad-hoc runs (Run selected, card Run) may wait behind each
    other, one stream at a time; a monitor's own Run now never queues a second run while one waits or plays (D-72).
    `settings`: this run's environment, account, length and alerts (already validated) instead of the monitor's."""
    m = get(mid)
    if not m or m["archived"]:
        raise jobqueue.Refused("monitor not found or archived")
    p = flowstore.project(m["project"])
    if not p or p["state"] != "active":
        raise jobqueue.Refused(f"project {m['project']} is not active: nothing runs (CLAUDE.md Safety 3)")
    if p["paused"]:
        raise jobqueue.Refused(f"project {m['project']} is paused: resume it in Project Settings first (D-68)")
    con = db.connect()
    with con.transaction():
        con.execute("SELECT pg_advisory_xact_lock(%s)", (TICK_LOCK,))
        if not queue and open_groups(mid):  # a double click or a schedule never piles up runs (D-72)
            raise jobqueue.Refused("this monitor already has a run waiting or running")
        return enqueue({**m, **(settings or {})}, m["items"] if items is None else items, by)


def set_state(mid: int, state: str) -> None:
    """running: scheduled groups start at their next slot (now if none). paused / stopped: nothing new is queued and
    waiting runs are cancelled; a run already playing finishes (Stop on the run ends it). stopped also clears the slots."""
    con = db.connect()
    with con.transaction():
        if state == "running":
            con.execute("UPDATE monitors SET state='running', updated_at=%s WHERE id=%s", (_now(), mid))
            reslot(mid)
            return
        extra = ", next_live_at=NULL, next_vod_at=NULL" if state == "stopped" else ""
        con.execute(f"UPDATE monitors SET state=%s{extra}, updated_at=%s WHERE id=%s", (state, _now(), mid))
        # only runs whose job still waits: a job the worker already took is playing and finishes (review 2026-12-05)
        for r in con.execute("SELECT r.id, r.job_id FROM monitor_runs r LEFT JOIN jobs j ON j.id = r.job_id "
                             "WHERE r.monitor_id=%s AND r.state='queued' AND (j.id IS NULL OR j.state='queued')",
                             (mid,)).fetchall():
            if r["job_id"]:
                jobqueue.cancel(r["job_id"])
            con.execute("UPDATE monitor_runs SET state='cancelled', ended_at=%s WHERE id=%s", (_now(), r["id"]))
