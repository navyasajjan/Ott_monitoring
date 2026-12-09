"""Devices on the dashboard (D-127): Chrome (web) with how many may play at once and what each plays now, and the
Android emulators and phones this computer sees, the test apps each one has, what it plays now and a screenshot.
Read straight from adb on every call: with one emulator a table would only copy what adb already knows. shortcut: no device pool table; add one (state, environment, lock) when several devices share runs."""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from monitor import config, db
from monitor.devices import android, device_of
from monitor.devices.adb import Adb, AdbError, devices
from api.services.readers import audit

router = APIRouter()


def _version(adb: Adb, package: str) -> str | None:
    """The app's versionName, or None if it is not installed."""
    m = re.search(r"versionName=(\S+)", adb.shell("dumpsys", "package", package))
    return m[1] if m else None


def _one_per_package(apps: dict[str, Any]) -> dict[str, Any]:
    """One row per installed app: two app_map entries may open the same package two ways (stream / taps)."""
    seen: dict[str, str] = {}
    return {k: a for k, a in apps.items() if a.get("package") and seen.setdefault(a["package"], k) == k}


def playing_now() -> list[dict[str, Any]]:
    """Every item playing now, from the running monitor runs (each item's lane = its Chrome) and the Live Watchers
    (each plays in its own Chrome). Empty while the database is down."""
    targets = config.load_targets()
    kind = {t["name"]: device_of(t) for t in targets}
    title = {t["name"]: t.get("title") or t["name"] for t in targets}  # "aha (staging)", never "myplex-stag"
    site = {t["name"]: urlsplit(t.get("url") or "").hostname or "" for t in targets}  # the address bar: host only
    out: list[dict[str, Any]] = []
    try:
        con = db.connect()
        for r in con.execute("SELECT r.id, m.project, m.name, r.results FROM monitor_runs r JOIN monitors m ON m.id = r.monitor_id "
                             "WHERE r.state = 'running' ORDER BY r.id").fetchall():
            for it in (r["results"] or {}).get("items") or []:
                if it.get("state") == "RUNNING":
                    target = (it.get("item") or {}).get("target")
                    out.append({"device": kind.get(target, "web"), "chrome": it.get("chrome") or 1, "run": r["id"],
                                "site": site.get(target, ""),
                                "project": r["project"], "what": it.get("name") or it.get("title") or title.get(target, target) or it.get("kind"),  # a catalogue title's own name
                                "since": it.get("at"), "by": r["name"]})
        from monitor import livewatch
        shown = {(r["ref"] if r["kind"] == "target" else f"title-{r['ref']}"): r["title"] for r in livewatch.plan(None, active=False) + livewatch.plan()}
        for w in con.execute("SELECT id, project, target, state, started_at, muted FROM live_watch WHERE ended_at IS NULL "
                             "AND last_beat > now() - interval '60 seconds' ORDER BY id").fetchall():
            out.append({"device": kind.get(w["target"], "web"), "chrome": None, "run": None, "project": w["project"],
                        "what": shown.get(w["target"]) or title.get(w["target"], w["target"]),  # Tv9 Telugu, the movie's own name "since": w["started_at"].isoformat(timespec="seconds"),
                        "by": f"Live Watcher ({w['state']})", "watch": w["id"], "state": w["state"],
                        "key": w["target"], "site": site.get(w["target"], ""),
                        "muted": w["muted"]})
    except Exception:  # noqa: BLE001  # database down or an old schema: the page still lists the devices
        return out
    return out


def _chromes() -> int:
    """How many Chromes one run may use on this computer (runmonitor.PARALLEL, .env PARALLEL)."""
    from monitor.cli.runmonitor import PARALLEL

    try:
        return max(1, min(PARALLEL, int(os.getenv("PARALLEL") or PARALLEL)))
    except ValueError:
        return PARALLEL


def _chromes_for(project: str | None) -> int:
    """The Chromes the picked project may use at once: a platform project's Streams at once (Project Settings, D-109),
    a project of only our own test / lab streams the computer's limit (PARALLEL)."""
    if not project:
        return _chromes()
    from monitor import flowstore
    from monitor.cli.runmonitor import streams_allowed
    p = flowstore.project(project)
    mine = [t for t in config.load_targets() if config.project_of(t) == project]
    if not p or not mine or all(t.get("source") in ("test", "lab") for t in mine):
        return _chromes()
    return max(1, streams_allowed(p, {}))


@router.get("/api/devices")
def api_devices(project: str | None = None) -> dict[str, Any]:
    now = playing_now()
    if project:  # only what plays for the picked project
        now = [p for p in now if p.get("project") == project]
    web = {"chromes": _chromes_for(project), "playing": [p for p in now if p["device"] == "web"]}
    phone_now = [p for p in now if p["device"] == "android"]
    try:
        serials = devices()
    except AdbError as e:  # no Android tools on this computer: say so, it is not an error of the dashboard
        return {"web": web, "devices": [], "note": str(e)}
    apps = android.load_apps()
    out = []
    for s in serials:
        adb = Adb(s)
        try:
            out.append({"serial": s, "model": adb.shell("getprop", "ro.product.model").strip(),
                        "android": adb.shell("getprop", "ro.build.version.release").strip(),
                        "emulator": s.startswith("emulator-"),
                        "apps": {k: _version(adb, a["package"]) for k, a in _one_per_package(apps).items()},
                        # one device today (D-127): an Android item plays on it; with several, the pool records which
                        "playing": phone_now if len(serials) == 1 else []})
        except AdbError as e:  # it went away between the list and the reads
            out.append({"serial": s, "error": str(e)})
    return {"web": web, "devices": out,
            "note": None if out else "No Android device connected: start the emulator (README, Android)."}


class Sound(BaseModel):
    muted: bool


@router.put("/api/devices/live-watch/{wid}/sound")
def api_live_watch_sound(wid: int, body: Sound, request: Request) -> dict[str, Any]:
    """Mute or unmute a Live Run Chrome on this computer's speakers (D-129). Only what is heard changes: the sound
    check still reads the decoded audio. The watcher applies it within a second."""
    row = db.connect().execute("UPDATE live_watch SET muted=%s WHERE id=%s AND ended_at IS NULL RETURNING id, target",
                               (body.muted, wid)).fetchone()
    if not row:
        raise HTTPException(404, "no Live Run playing with this id")
    audit("live-watch-sound", request, watch=wid, target=row["target"], muted=body.muted)
    return {"watch": wid, "muted": body.muted}


@router.get("/api/devices/web/{n}/screen")
def api_web_screen(n: int) -> Response:
    """A run's Chrome n: its picture of the last few seconds (saved every 5 s while it plays), with what it plays in
    the X-Playing header. 404 when nothing played on it in the last 30 s."""
    import time as _t
    from fastapi.responses import FileResponse
    pic = config.RUNS / "devices" / f"web-{int(n)}.jpg"
    if not 1 <= n <= 16 or not pic.is_file() or _t.time() - pic.stat().st_mtime > 30:
        raise HTTPException(404, "nothing playing on this Chrome")
    txt = pic.with_suffix(".txt")
    title = txt.read_text(encoding="utf-8")[:120] if txt.is_file() else ""
    return FileResponse(pic, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Playing": title.encode("ascii", "ignore").decode()})


@router.get("/api/devices/{serial}/screen")
def api_device_screen(serial: str) -> Response:
    """A screenshot now (PNG). Only a serial adb lists is accepted, never a free-form value."""
    if serial not in devices():
        raise HTTPException(404, "no such device")
    return Response(Adb(serial).run("exec-out", "screencap", "-p"), media_type="image/png",
                    headers={"Cache-Control": "no-store"})
