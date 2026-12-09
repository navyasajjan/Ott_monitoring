"""Monitors from the Overview (plan v2 M3, D-64): list, create, edit, run once, start / pause / stop, archive,
and their runs with per-item progress. The safety rules are checked here, never only in the UI:
targets come from targets.yaml and must belong to the project; a catalogue batch is 1 to 200 titles (Safety 5);
an interval is never under the project's approved minimum; nothing runs while paused or on an inactive project;
catalogue titles (D-75) must be playable titles of the project's catalogue; searched names (D-76) need a page target
of the project and a known language; titles and names together at most titles.MAX_TITLES per monitor."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator, model_validator

from monitor import config, db, flowstore, jobqueue, monitors, registry, search, sweep, titles
from api.services.readers import audit, status

router = APIRouter()


class Item(BaseModel):
    kind: Literal["check", "flow", "search", "title", "sweep"]
    target: str | None = None
    id: str | None = Field(None, max_length=40)  # a catalogue title's stable id (D-75)
    name: str | None = Field(None, max_length=120)  # a searched name (D-76) and its optional hints
    type: Literal["any", "live", "movie", "series", "episode"] = "any"
    language: str | None = Field(None, max_length=20)
    season: int | None = Field(None, ge=1, le=99)
    episode: int | None = Field(None, ge=1, le=9999)
    tests: list[str] = Field(default_factory=list)
    flow: int | None = None
    limit: int | None = None
    types: list[Literal["movie", "tvEpisode", "trailer", "shortVideo", "microDrama", "story"]] | None = None  # sweep only (D-102)
    again: bool = False  # sweep only: titles already checked too, oldest check first (D-104)
    on_fail: Literal["stop", "continue"] = "continue"

    def clean(self) -> dict[str, Any]:
        keep = {"check": ("target", "tests"), "flow": ("flow",), "title": ("id", "tests"), "sweep": ("limit", "types", "again"),
                "search": ("target", "name", "type", "language", "season", "episode", "tests")}[self.kind]
        return {"kind": self.kind, **{k: getattr(self, k) for k in keep}, "on_fail": self.on_fail}


class Schedule(BaseModel):
    """When a scheduled monitor runs (D-72). interval: the Live TV / VOD minutes; once: one date and time; daily: one
    time every day; weekly: one time on the chosen days; custom: several times on the chosen days. days: 0 = Monday."""
    type: Literal["interval", "once", "daily", "weekly", "custom"] = "interval"
    tz: str = "Asia/Kolkata"
    at: str | None = None
    days: list[int] = Field(default_factory=list, max_length=7)
    times: list[str] = Field(default_factory=list, max_length=24)

    @field_validator("tz")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"unknown timezone {v!r}") from None
        return v

    def clean(self) -> dict[str, Any]:
        """Only what this type uses; raises ValueError in plain words."""
        if self.type == "interval":
            return {"type": "interval"}
        if self.type == "once":
            try:
                at = datetime.fromisoformat(self.at or "").replace(tzinfo=ZoneInfo(self.tz))
            except ValueError:
                raise ValueError("a one-time schedule needs a date and time") from None
            if at <= datetime.now(ZoneInfo(self.tz)):
                raise ValueError("the one-time date and time has already passed")
            return {"type": "once", "tz": self.tz, "at": at.strftime("%Y-%m-%dT%H:%M")}
        times = sorted(set(self.times))
        if not times or any(not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in times):
            raise ValueError("give at least one time as HH:MM")
        if self.type in ("daily", "weekly") and len(times) != 1:
            raise ValueError(f"a {self.type} schedule has one time; use Custom for several")
        days = sorted(set(self.days))
        if self.type != "daily" and (not days or any(not 0 <= d <= 6 for d in days)):
            raise ValueError("pick at least one day")
        return {"type": self.type, "tz": self.tz, "times": times, **({} if self.type == "daily" else {"days": days})}


def gaps_ok(times: list[str], floor: int) -> str | None:
    """Two times of one day closer than the project's minimum (also across midnight): the plain-word problem."""
    mins = sorted(int(t[:2]) * 60 + int(t[3:]) for t in times)
    if len(mins) < 2:
        return None
    for a, b in zip(mins, mins[1:] + [mins[0] + 1440]):
        if b - a < floor:
            return f"times {a // 60 % 24:02d}:{a % 60:02d} and {b // 60 % 24:02d}:{b % 60:02d} are under this project's minimum of {floor} min apart"
    return None


class Monitor(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    environment_id: int | None = None
    account_id: int | None = None
    items: list[Item] = Field(min_length=1, max_length=200)
    live_every_min: int | None = Field(None, ge=1, le=10080)
    vod_every_min: int | None = Field(None, ge=1, le=10080)
    window_s: int | None = Field(None, ge=5, le=600)
    alerts: dict[str, Any] = Field(default_factory=lambda: {"slack": False, "after": 2, "recovery": True})
    mode: Literal["once", "scheduled", "continuous"] = "once"
    schedule: Schedule = Field(default_factory=Schedule)
    note: str = Field("", max_length=500)
    active_from: datetime | None = None  # D-122: nothing is queued before, the schedule stops itself at active_until
    active_until: datetime | None = None

    @model_validator(mode="after")
    def _window(self) -> "Monitor":
        if self.active_from and self.active_until and self.active_until <= self.active_from:
            raise ValueError("Until must be after From")
        return self

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name is empty")
        return v.strip()

    @field_validator("alerts")
    @classmethod
    def _alerts(cls, v: dict[str, Any]) -> dict[str, Any]:
        after = v.get("after", 2)
        if not isinstance(after, int) or not 1 <= after <= 10:
            raise ValueError("alert after 1 to 10 failures in a row")
        return {"slack": bool(v.get("slack")), "after": after, "recovery": bool(v.get("recovery", True))}


class State(BaseModel):
    state: Literal["running", "paused", "stopped"]


class Archive(BaseModel):
    archived: bool


def check(project: str, body: Monitor) -> list[dict[str, Any]]:
    """The monitor's items, validated against this project. Raises 422 with the first problems in plain words."""
    p = flowstore.project(project)
    if not p:
        raise HTTPException(404, "no such project")
    mine = {t["name"] for t in config.load_targets() if config.project_of(t) == project}
    known = registry.by_id()
    flows = {f["id"]: f for f in flowstore.all_flows() if f["project"] == project and not f["archived"]}
    cat = titles.by_id(project)
    bad: list[str] = []
    seen: set[str] = set()
    keep: list[Item] = []
    pages = {t["name"] for t in config.load_targets() if config.project_of(t) == project and t["kind"] == "page"}
    for n, it in enumerate(body.items, 1):
        if it.kind == "search":
            it.name = " ".join((it.name or "").split())
            if it.language and not search.lang_name(it.language):
                bad.append(f"item {n}: unknown language {it.language!r} (one of {', '.join(sorted(search.LANGS.values()))})")
            it.language = search.lang_name(it.language) if it.language else None
            k = search.key(it.model_dump())
            if k in seen:  # the same name and hints typed twice: searched once
                continue
            seen.add(k)
            if not it.name:
                bad.append(f"item {n}: the name is empty")
            elif it.target not in pages:
                bad.append(f"item {n}: {it.target} is not a platform target of {project} (search needs the app's own pages)")
            elif not it.tests:
                bad.append(f"item {n}: pick at least one test")
            elif off := [t for t in it.tests if t not in known or known[t]["status"] not in registry.RUNNABLE]:
                bad.append(f"item {n}: not runnable {off}")
            elif not registry.codes_for(it.tests, {"live": True, "any": None}.get(it.type, False)):
                bad.append(f"item {n}: none of the chosen tests apply to {it.name} ({'Live TV' if it.type == 'live' else 'VOD'})")
        if it.kind == "title":
            if it.id in seen:  # picked twice (a series and one of its episodes): checked once
                continue
            seen.add(str(it.id))
            r = cat.get(str(it.id))
            if not r:
                bad.append(f"item {n}: {it.id} is not a title in {project}'s catalogue")
            elif not r["playable"]:
                bad.append(f"item {n}: {r['title']} is {r['why']}")
            elif not it.tests:
                bad.append(f"item {n}: pick at least one test")
            elif off := [t for t in it.tests if t not in known or known[t]["status"] not in registry.RUNNABLE]:
                bad.append(f"item {n}: not runnable {off}")
            elif not registry.codes_for(it.tests, r["type"] == "live"):
                bad.append(f"item {n}: none of the chosen tests apply to {r['title']} ({'Live TV' if r['type'] == 'live' else 'VOD'})")
        keep.append(it)
        if it.kind == "check":
            if it.target not in mine:
                bad.append(f"item {n}: {it.target} is not a target of {project}")
            if not it.tests:
                bad.append(f"item {n}: pick at least one test")
            if off := [t for t in it.tests if t not in known or known[t]["status"] not in registry.RUNNABLE]:
                bad.append(f"item {n}: not runnable {off}")
        elif it.kind == "flow":
            if it.flow not in flows or not flowstore.published(it.flow):
                bad.append(f"item {n}: flow {it.flow} is not a published flow of {project}")
        elif it.kind == "sweep" and not (it.limit and 1 <= it.limit <= 200):  # CLAUDE.md Safety 5
            bad.append(f"item {n}: a catalogue batch is 1 to 200 titles")
        elif it.kind == "sweep" and sweep.TARGET not in mine:  # the sweep plays this target's catalogue only
            bad.append(f"item {n}: the catalogue sweep plays {sweep.TARGET}, which is not a target of {project}")
    if len(seen) > titles.MAX_TITLES:
        bad.append(f"{len(seen)} titles and names: at most {titles.MAX_TITLES} per monitor (one stream at a time)")
    floor = p["min_interval_min"]
    for label, v in (("Live TV", body.live_every_min), ("Movies & episodes", body.vod_every_min)):
        if v is not None and v < floor:
            bad.append(f"{label} every {v} min is under this project's minimum of {floor} min")
    if body.mode == "scheduled" and body.schedule.type == "interval" and not (body.live_every_min or body.vod_every_min):
        bad.append("a scheduled monitor needs at least one interval")
    if body.mode == "scheduled":
        try:
            sched = body.schedule.clean()
            if why := gaps_ok(sched.get("times") or [], floor):
                bad.append(why)
        except ValueError as e:
            bad.append(str(e))
    con = db.connect()
    env = con.execute("SELECT * FROM environments WHERE id=%s AND project=%s", (body.environment_id, project)).fetchone()         if body.environment_id else None
    acc = con.execute("SELECT * FROM test_accounts WHERE id=%s AND project=%s", (body.account_id, project)).fetchone()         if body.account_id else None
    if body.environment_id and not env:
        bad.append("environment is not in this project")
    if env and env["state"] != "active":
        bad.append(f"environment {env['name']} is {env['state']}: nothing runs there")
    if env:  # D-69: every target (checks and flows) must be in the chosen environment
        tgt = {t["name"]: t for t in config.load_targets()}
        names = [it.target for it in body.items if it.kind in ("check", "search")] +                 [((flowstore.published(it.flow) or {}).get("definition") or {}).get("target") for it in body.items if it.kind == "flow"]
        if any(it.kind == "title" for it in body.items) and (src := titles.source(project)):
            names.append(src[0]["name"])
        if off := sorted({n for n in names if n in tgt and config.env_of(tgt[n]) != env["name"]}):
            bad.append(f"not in environment {env['name']}: {off}")
    if body.account_id and not acc:
        bad.append("test account is not in this project")
    if acc and env and acc["environment_id"] not in (None, env["id"]):
        bad.append(f"test account {acc['label']} belongs to another environment")
    if bad:
        raise HTTPException(422, "; ".join(bad[:4]))
    return [it.clean() for it in keep]


def sched_of(body: Monitor) -> dict[str, Any] | None:
    """The schedule to store: only for a scheduled monitor (check() has validated it)."""
    return body.schedule.clean() if body.mode == "scheduled" else None


def _get(mid: int) -> dict[str, Any]:
    m = monitors.get(mid)
    if not m:
        raise HTTPException(404, "no such monitor")
    return m


def _view(m: dict[str, Any], last: dict[str, Any] | None) -> dict[str, Any]:
    out = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in m.items()}
    return {**out, "last": last and {k: last[k] for k in ("id", "state", "created_at", "started_at", "ended_at")}}


@router.get("/api/tests")
def api_tests() -> list[dict[str, Any]]:
    """The test registry: Test Cases (runnable) and Detection rules (all, read-only)."""
    return registry.TESTS


@router.get("/api/monitors/legacy/{key}")
def api_monitor_legacy(key: str) -> dict[str, Any]:
    """An old #package/<id> or #pipeline/<id> link: the monitor it was converted into (D-62)."""
    m = db.connect().execute("SELECT id, project FROM monitors WHERE legacy=%s", (key,)).fetchone()
    if not m:
        raise HTTPException(404, "no monitor was converted from this")
    return m


@router.get("/api/projects/{project}/monitors")
def api_monitors(project: str) -> list[dict[str, Any]]:
    last: dict[int, dict[str, Any]] = {}
    for r in monitors.runs(limit=500):  # newest first: the first per monitor is its latest
        last.setdefault(r["monitor_id"], r)
    return [_view(m, last.get(m["id"])) for m in monitors.all_monitors(project)
            if not (m["name"] == RUN_NOW and m["mode"] == "once")]  # ad-hoc runs' holder: its runs show, not a card


@router.get("/api/projects/{project}/monitor-options")
def api_monitor_options(project: str) -> dict[str, Any]:
    """What the setup panel may offer: this project's environments, accounts (no secrets), targets, tests and flows."""
    p = flowstore.project(project)
    if not p:
        raise HTTPException(404, "no such project")
    from monitor import sweep

    con = db.connect()
    return {
        "min_interval_min": p["min_interval_min"], "paused": p["paused"],
        "environments": con.execute("SELECT id, name, state FROM environments WHERE project=%s ORDER BY id", (project,)).fetchall(),
        "accounts": con.execute("SELECT id, label, environment_id FROM test_accounts WHERE project=%s ORDER BY id", (project,)).fetchall(),
        "targets": [{"id": t["name"], "live": bool(t.get("live")), "source": t.get("source", "test"), "window_s": t.get("window_s"),
                     "env": config.env_of(t), "login": config.needs_login(t), "title": t.get("title") or t["name"],
                     "shows": (t.get("expected") or {}).get("title")}  # what it plays: Tv9 Telugu
                    for t in config.load_targets() if config.project_of(t) == project],
        "tests": [{k: t[k] for k in ("id", "name", "category", "status", "only")} for t in registry.TESTS if t["status"] in registry.RUNNABLE],
        "flows": [{"id": f["id"], "name": f["name"]} for f in flowstore.all_flows()
                  if f["project"] == project and not f["archived"] and f["published"]],
        "titles": _timing(project),
        "search": {"max": titles.MAX_TITLES, "overhead_s": search.OVERHEAD_S, "vod_s": sweep.WINDOW_S,
                   "languages": sorted(search.LANGS.values()), "stages": search.STAGES,
                   "targets": [{"id": t["name"], "env": config.env_of(t), "live_s": t.get("window_s") or 25}
                               for t in config.load_targets() if config.project_of(t) == project and t["kind"] == "page"]},
    }


def _timing(project: str) -> dict[str, Any] | None:
    """What the title picker needs besides the list (D-75): the limit and the seconds per title for the estimate."""
    src = titles.source(project)
    if not src:
        return None
    from monitor import sweep

    return {"max": titles.MAX_TITLES, "overhead_s": titles.OVERHEAD_S, "vod_s": sweep.WINDOW_S, "live_s": src[0].get("window_s") or 25}


@router.get("/api/projects/{project}/content")
def api_content(project: str) -> dict[str, Any]:
    """Every discovered title of the project (D-75), its series / season groups and when it was discovered."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    c = titles.load(project)
    keys = ("id", "title", "type", "playable", "why", "series", "season", "inferred")
    return {"discovered_at": c["discovered_at"], "file": c["file"], "items": [{k: r[k] for k in keys} for r in c["items"]],
            "groups": titles.members(c["items"])}


def _missing(project: str) -> list[dict[str, Any]]:
    """Monitors of this project whose saved titles are no longer in the catalogue (they would be ERROR when run)."""
    cat = titles.by_id(project)
    out = []
    for m in monitors.all_monitors(project):
        gone = [i["id"] for i in m["items"] if i["kind"] == "title" and i["id"] not in cat]
        if gone and not m["archived"]:
            out.append({"monitor": m["id"], "name": m["name"], "ids": gone})
    return out


@router.post("/api/projects/{project}/content/reload")
def api_content_reload(project: str, request: Request) -> dict[str, Any]:
    """Read the catalogue file again (after a new discovery replaced it) and say which saved titles are gone.
    Discovering from the platform itself is a separate, approved browse run; this never calls the platform."""
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    titles._cache.clear()
    c = titles.load(project)
    audit("content-reload", request, project=project, titles=len(c["items"]))
    return {"discovered_at": c["discovered_at"], "count": len(c["items"]), "missing": _missing(project)}


@router.get("/api/monitors/{mid}/titles")
def api_monitor_titles(mid: int, limit: int = 10) -> list[dict[str, Any]]:
    """Each title (D-75) or searched name (D-76) of the monitor with its own history: the last `limit` results, newest
    first, with each test's result, the stage that failed, what search picked, reason and evidence folder."""
    m = _get(mid)
    cat = titles.by_id(m["project"])

    def ident(i: dict[str, Any]) -> str:
        return search.key(i) if i["kind"] == "search" else str(i["id"])
    hist: dict[str, list[dict[str, Any]]] = {}
    for r in monitors.runs(mid, 200):
        for it in (r["results"] or {}).get("items") or []:
            if it.get("kind") in ("title", "search") and it["state"] not in ("QUEUED", "RUNNING"):
                h = hist.setdefault(ident(it["item"]), [])
                if len(h) < min(limit, 50):
                    h.append({"run": r["id"], "at": r["started_at"], "state": it["state"], "note": it.get("note", ""),
                              "tests": it.get("tests") or {}, "run_id": it.get("run_id"), "stage": it.get("stage"),
                              "found": it.get("found"), "method": it.get("method")})
    out = []
    for i in m["items"]:
        if i["kind"] == "title":
            c = cat.get(i["id"]) or {}
            out.append({"id": i["id"], "title": c.get("title") or i["id"], "type": c.get("type"), "history": hist.get(i["id"], [])})
        elif i["kind"] == "search":
            out.append({"id": ident(i), "title": i["name"], "type": i.get("type"), "history": hist.get(ident(i), [])})
    return out


@router.post("/api/projects/{project}/monitors")
def api_monitor_create(project: str, body: Monitor, request: Request) -> dict[str, Any]:
    reserved(body)
    items = check(project, body)
    now = monitors._now()
    mid = db.connect().execute(
        "INSERT INTO monitors (project, name, environment_id, account_id, items, live_every_min, vod_every_min, window_s, "
        "alerts, mode, schedule, note, active_from, active_until, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (project, body.name, body.environment_id, body.account_id, Jsonb(items), body.live_every_min, body.vod_every_min,
         body.window_s, Jsonb(body.alerts), body.mode, Jsonb(sched_of(body)), body.note, body.active_from, body.active_until, now, now)).fetchone()["id"]
    audit("monitor-create", request, monitor=mid, name=body.name)
    return _view(_get(mid), None)


RUN_NOW = "Run now"  # the hidden run-once monitor per project that ad-hoc runs belong to (Run selected, card Run)


def reserved(body: Monitor) -> None:
    if body.mode == "once" and body.name.lower() == RUN_NOW.lower():
        raise HTTPException(422, f'"{RUN_NOW}" is the name of ad-hoc runs: pick another name')


@router.post("/api/projects/{project}/run-now")
def api_run_now(project: str, body: Monitor, request: Request) -> dict[str, Any]:
    """Queue the chosen items once, as a run of the project's "Run now" monitor, without editing that monitor (an edit
    would stop it and cancel its waiting runs). Several can wait; the worker plays them one at a time."""
    if status()["state"] == "paused":
        raise HTTPException(409, "monitor is paused: no new run")
    body = body.model_copy(update={"name": RUN_NOW, "mode": "once"})
    items = check(project, body)  # also: the environment and account belong to this project
    con = db.connect()
    with con.transaction():  # two first clicks at once make one "Run now" monitor, not two
        con.execute("SELECT pg_advisory_xact_lock(%s)", (monitors.TICK_LOCK,))
        m = con.execute("SELECT id FROM monitors WHERE project=%s AND name=%s AND mode='once' AND NOT archived ORDER BY id LIMIT 1",
                        (project, RUN_NOW)).fetchone()
        if not m:
            now = monitors._now()
            m = con.execute("INSERT INTO monitors (project, name, items, alerts, mode, schedule, created_at, updated_at) "
                            "VALUES (%s,%s,%s,%s,'once',%s,%s,%s) RETURNING id",
                            (project, RUN_NOW, Jsonb(items), Jsonb(body.alerts), Jsonb(sched_of(body)), now, now)).fetchone()
    settings = {"environment_id": body.environment_id, "account_id": body.account_id, "window_s": body.window_s,
                "alerts": body.alerts}  # this run's own, not the shared monitor's
    try:
        rid = monitors.run_now(m["id"], request.client.host if request.client else "?", items, queue=True, settings=settings)
    except jobqueue.Refused as e:
        raise HTTPException(409, str(e)) from None
    audit("monitor-run", request, monitor=m["id"], run=rid, adhoc=len(items))
    return {"run": rid}


@router.put("/api/monitors/{mid}")
def api_monitor_edit(mid: int, body: Monitor, request: Request) -> dict[str, Any]:
    m = _get(mid)
    reserved(body)
    items = check(m["project"], body)
    db.connect().execute(
        "UPDATE monitors SET name=%s, environment_id=%s, account_id=%s, items=%s, live_every_min=%s, vod_every_min=%s, "
        "window_s=%s, alerts=%s, mode=%s, schedule=%s, note=%s, active_from=%s, active_until=%s, updated_at=%s WHERE id=%s",
        (body.name, body.environment_id, body.account_id, Jsonb(items), body.live_every_min, body.vod_every_min,
         body.window_s, Jsonb(body.alerts), body.mode, Jsonb(sched_of(body)), body.note, body.active_from, body.active_until, monitors._now(), mid))
    if m["state"] == "running":  # new times or frequency take effect now; past runs are untouched (they keep a snapshot)
        if body.mode == "once":
            monitors.set_state(mid, "stopped")
        else:
            monitors.reslot(mid)
    audit("monitor-edit", request, monitor=mid, name=body.name)
    return _view(_get(mid), None)


@router.post("/api/monitors/{mid}/duplicate")
def api_monitor_duplicate(mid: int, request: Request) -> dict[str, Any]:
    """A copy, paused (nothing runs until Resume), with no history of its own (D-72)."""
    _get(mid)
    new = monitors.duplicate(mid)
    audit("monitor-duplicate", request, monitor=mid, copy=new)
    return _view(_get(new), None)


@router.delete("/api/monitors/{mid}")
def api_monitor_delete(mid: int, request: Request) -> dict[str, Any]:
    """Delete = stop and hide it. Its runs, results and evidence stay in Run History (D-72); Show archived brings it back."""
    _get(mid)
    monitors.set_state(mid, "stopped")
    db.connect().execute("UPDATE monitors SET archived=true, updated_at=%s WHERE id=%s", (monitors._now(), mid))
    audit("monitor-delete", request, monitor=mid)
    return _view(_get(mid), None)


class Preview(BaseModel):
    schedule: Schedule


@router.post("/api/projects/{project}/schedule-preview")
def api_schedule_preview(project: str, body: Preview) -> dict[str, Any]:
    """The next clock slots of a schedule, before it is saved; the problem in plain words if it is not valid."""
    p = flowstore.project(project)
    if not p:
        raise HTTPException(404, "no such project")
    try:
        s = body.schedule.clean()
    except ValueError as e:
        return {"next": [], "problem": str(e)}
    if s["type"] == "interval":
        return {"next": [], "problem": None}
    return {"next": [t.isoformat() for t in monitors.preview(s, p["min_interval_min"])],
            "problem": gaps_ok(s.get("times") or [], p["min_interval_min"])}


@router.post("/api/monitors/{mid}/run")
def api_monitor_run(mid: int, request: Request) -> dict[str, Any]:
    """Run every item once now. Refused while paused, on an inactive project, or with a run already waiting."""
    if status()["state"] == "paused":
        raise HTTPException(409, "monitor is paused: no new run")
    try:
        rid = monitors.run_now(mid, request.client.host if request.client else "?")
    except jobqueue.Refused as e:
        raise HTTPException(409, str(e)) from None
    audit("monitor-run", request, monitor=mid, run=rid)
    return {"run": rid}


@router.post("/api/monitors/{mid}/state")
def api_monitor_state(mid: int, body: State, request: Request) -> dict[str, Any]:
    m = _get(mid)
    if body.state == "running":
        if m["archived"]:
            raise HTTPException(409, "monitor is archived")
        if m["mode"] == "once":
            raise HTTPException(409, "a run-once monitor has no schedule: use Run once, or set how often first")
        p = flowstore.project(m["project"])
        if not p or p["state"] != "active":
            raise HTTPException(409, f"project {m['project']} is not active: nothing runs (CLAUDE.md Safety 3)")
        if p["paused"]:
            raise HTTPException(409, f"project {m['project']} is paused: resume it in Project Settings first (D-68)")
    monitors.set_state(mid, body.state)
    audit(f"monitor-{body.state}", request, monitor=mid)
    return _view(_get(mid), None)


@router.post("/api/monitors/{mid}/archive")
def api_monitor_archive(mid: int, body: Archive, request: Request) -> dict[str, Any]:
    _get(mid)
    if body.archived:
        monitors.set_state(mid, "stopped")
    db.connect().execute("UPDATE monitors SET archived=%s, updated_at=%s WHERE id=%s", (body.archived, monitors._now(), mid))
    audit("monitor-archive" if body.archived else "monitor-restore", request, monitor=mid)
    return _view(_get(mid), None)


@router.get("/api/schedules")
def api_schedules() -> list[dict[str, Any]]:
    """Every scheduled monitor of every project in one list (Phase 3 step 2): state, next 3 slots, last run.
    Pause / Resume / Stop use /api/monitors/{id}/state (per-project access, D-84)."""
    projects = {p["id"]: p for p in flowstore.projects()}
    out = []
    for m in monitors.all_monitors():
        if m["archived"] or m["mode"] == "once":
            continue
        p = projects.get(m["project"]) or {}
        last = monitors.runs(m["id"], 1)
        held = bool(p.get("paused")) or p.get("state") != "active"  # nothing is queued for it (D-68, D-89)
        out.append({"id": m["id"], "project": m["project"], "name": m["name"], "state": m["state"], "mode": m["mode"],
                    "schedule": monitors.schedule_of(m), "live_every_min": m["live_every_min"], "vod_every_min": m["vod_every_min"],
                    "project_held": held, "next": [] if held else [t.isoformat() for t in monitors.upcoming(m)],
                    "last": last and {k: last[0][k] for k in ("id", "state", "created_at", "ended_at")} or None})
    return out


@router.get("/api/projects/{project}/monitor-runs")
def api_monitor_runs(project: str, monitor: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
    rows = monitors.runs(monitor, min(limit, 200) if monitor else 500)
    mine = {m["id"] for m in monitors.all_monitors(project)}
    return [r for r in rows if r["monitor_id"] in mine][:limit]


class Retry(BaseModel):
    confirm: bool = False  # the person confirmed a platform (aha) playback


@router.post("/api/monitor-runs/{rid}/items/{n}/retry")
def api_item_retry(rid: int, n: int, body: Retry, request: Request) -> dict[str, Any]:
    """Manual Retry (D-90): queue one failed item again. 428 asks the UI to confirm a platform playback."""
    if status()["state"] == "paused":
        raise HTTPException(409, "monitor is paused: no new run")
    try:
        new = monitors.retry(rid, n, request.client.host if request.client else "?", body.confirm)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except monitors.NeedsConfirm as e:
        raise HTTPException(428, str(e)) from None
    except jobqueue.Refused as e:
        raise HTTPException(409, str(e)) from None
    audit("monitor-retry", request, run=rid, item=n, retry=new)
    return {"run": new}


@router.post("/api/monitor-runs/{rid}/retry")
def api_run_retry(rid: int, body: Retry, request: Request) -> dict[str, Any]:
    """Retry all (D-114): every failed or could-not-run item of a finished run as one new run. 428 asks to confirm a platform."""
    if status()["state"] == "paused":
        raise HTTPException(409, "monitor is paused: no new run")
    try:
        new = monitors.retry(rid, None, request.client.host if request.client else "?", body.confirm)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except monitors.NeedsConfirm as e:
        raise HTTPException(428, str(e)) from None
    except jobqueue.Refused as e:
        raise HTTPException(409, str(e)) from None
    audit("monitor-retry-all", request, run=rid, retry=new)
    return {"run": new}


@router.get("/api/monitor-runs/{rid}")
def api_monitor_run(rid: int) -> dict[str, Any]:
    r = monitors.run(rid)
    if not r:
        raise HTTPException(404, "no such monitor run")
    return r
