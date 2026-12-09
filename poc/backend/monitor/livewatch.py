"""Live Watcher (D-119): play one live channel non-stop and record every second of it.

One Chrome keeps the channel playing. Every second the player is read (the same SAMPLE_JS as a check: position,
buffered, frames shown, audio decoded, picture height, live edge, errors) and turned into one state: playing,
buffering, frozen, no_audio, paused, stopped or error. A problem that lasts becomes an event with start, end and
length; quality changes are events too. Per-minute numbers (seconds in each state, delay behind live, height) go to
live_watch_minutes. A screenshot is saved when a problem starts.

Never fails silently: a heartbeat every 10 s (the dashboard says "stopped" when it goes quiet); a hung or crashed
Chrome is a "monitor_down" event (never the channel's fault) and is restarted; Chrome is restarted once a day; the
kill switch and the project pause stop it; a logged-out page stops it with "Login expired".

Platform safety (CLAUDE.md Safety 3/4): a platform target is watched only when targets.yaml says `live_watch_ok`
(the platform team's written OK for non-stop playback) and the project allows at least 2 streams at once (one stays
free for scheduled runs). After the stream stops it reconnects (30 s, 1 min, 5 min, then every 5 min) only on our own
test / lab streams, or on a platform target with `live_watch_reconnect_ok`; otherwise it ends and alerts.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from monitor.detection import rules

PROBLEMS = ("no_start", "buffering", "frozen", "no_audio", "paused", "stopped", "error")
MIN_S = {"no_start": 1, "buffering": 1, "frozen": rules.FROZEN_S, "no_audio": rules.SILENCE_S, "paused": 2, "stopped": 1, "error": 1}
ALERT = {"no_start", "stopped", "error", "frozen", "buffering"}  # alert when one of these lasts rules.LIVE_ALERT_S
BACKOFF_S = (30, 60, 300)  # reconnect waits; then every 300 s
RESTART_EVERY_S = 24 * 3600  # a fresh Chrome once a day (memory)
BEAT_S = 10
QUALITY_HOLD_S = 10  # a quality change is noted once the new quality holds this long
MANAGER_LOCK = 8690  # Postgres advisory lock: one watch manager at a time (a second would play every item twice)
HUNG_S = 15  # a player read that takes longer: Chrome is hung -> monitor_down, restart
REPLAY_JS = "() => { const v = document.querySelector('video'); if (v) { v.currentTime = 0; v.play(); } }"


def state_of(prev: dict[str, Any] | None, cur: dict[str, Any] | None) -> str:
    """One second of the player in one word. No <video> = stopped; the clock not moving while not paused = buffering;
    the clock moving but no new frame = frozen; frames but no audio decoded = no_audio."""
    if cur is None:
        return "stopped"
    if cur.get("err"):
        return "error"
    if cur.get("ended"):
        return "stopped"
    if cur.get("paused"):
        return "paused"
    if prev is None:
        return "playing"
    if (cur.get("t") or 0) - (prev.get("t") or 0) <= rules.MOVING_S:
        return "buffering"
    fc = lambda s: s.get("pf") if s.get("pf") is not None else s.get("frames")  # noqa: E731
    if fc(cur) is not None and fc(prev) is not None and fc(cur) <= fc(prev):
        return "frozen"
    if cur.get("ab") is not None and prev.get("ab") is not None and cur["ab"] <= prev["ab"]:
        return "no_audio"
    return "playing"


class Tracker:
    """Turns 1 s readings into events and per-minute numbers. Pure: feed(ts, sample) returns what to save."""

    def __init__(self) -> None:
        self.prev: dict[str, Any] | None = None
        self.state, self.since = "starting", 0.0
        self.first: float | None = None  # first reading: start-up time runs from here
        self.played = False  # has it played at all since it was opened
        self.alerted = False
        self.height: int | None = None
        self.new_h: int | None = None  # a different quality seen since new_h_at
        self.new_h_at = 0.0
        self.minute: int | None = None
        self.secs: Counter[str] = Counter()
        self.lat: list[float] = []

    def feed(self, ts: float, cur: dict[str, Any] | None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        st = state_of(self.prev, cur)
        if self.first is None:
            self.first = ts
        if st == "playing":
            self.played = True
        elif not self.played:  # never played since it was opened: still starting, then "didn't start" (not paused / buffering)
            st = "starting" if ts - self.first < rules.LIVE_START_TIMEOUT_S else "no_start"
        m = int(ts // 60)
        if self.minute is not None and m != self.minute:
            out.append(self.close_minute())
        self.minute = m
        self.secs[st] += 1
        if cur and cur.get("seek_end") is not None and cur.get("t") is not None:
            self.lat.append(max(0.0, cur["seek_end"] - cur["t"]))
        h = (cur or {}).get("h") or None
        if h and self.height and h != self.height:  # a new quality counts once it holds QUALITY_HOLD_S (no start-up ramp noise)
            if self.new_h != h:
                self.new_h, self.new_h_at = h, ts
            elif ts - self.new_h_at >= QUALITY_HOLD_S:
                out.append({"type": "event", "kind": "quality", "at": self.new_h_at, "end": ts, "detail": {"from": self.height, "to": h}})
                self.height, self.new_h = h, None
        else:
            self.new_h = None
        self.height = self.height or h
        if st == "starting":
            self.prev = cur if cur is not None else self.prev
            return out
        if st != self.state:
            if self.state in PROBLEMS:
                length = ts - self.since
                if length >= MIN_S[self.state]:
                    out.append({"type": "close", "kind": self.state, "at": self.since, "end": ts, "seconds": round(length, 1),
                                "alerted": self.alerted})
                else:  # shorter than its minimum: not a problem; the event opened at its start goes
                    out.append({"type": "drop", "kind": self.state, "at": self.since})
            if st in PROBLEMS:
                out.append({"type": "open", "kind": st, "at": ts})
            self.state, self.since, self.alerted = st, ts, False
        elif st in ALERT and not self.alerted and ts - self.since >= rules.LIVE_ALERT_S:
            self.alerted = True
            out.append({"type": "alert", "kind": st, "at": self.since, "seconds": round(ts - self.since, 1)})
        self.prev = cur if cur is not None else self.prev
        return out

    def finish(self, ts: float) -> list[dict[str, Any]]:
        """Watching ends now: close the open problem (if long enough) and the current minute."""
        out: list[dict[str, Any]] = []
        if self.state in PROBLEMS and ts - self.since >= MIN_S[self.state]:
            out.append({"type": "close", "kind": self.state, "at": self.since, "end": ts, "seconds": round(ts - self.since, 1),
                        "alerted": self.alerted})
        if self.minute is not None:
            out.append(self.close_minute())
        self.state = "ended"
        return out

    def close_minute(self) -> dict[str, Any]:
        r = {"type": "minute", "minute": self.minute, "seconds": dict(self.secs), "height": self.height,
             "latency_avg": round(sum(self.lat) / len(self.lat), 1) if self.lat else None,
             "latency_max": round(max(self.lat), 1) if self.lat else None}
        self.secs, self.lat = Counter(), []
        return r


WORDS = {"playing": "playing fine", "starting": "starting", "no_start": "didn't start", "buffering": "buffering",
         "frozen": "picture not moving", "no_audio": "no sound decoded", "paused": "paused", "stopped": "no video", "error": "player error"}


def status_line(state: str, cur: dict[str, Any] | None, live: bool = True) -> str:
    """The log's every-10-s line, so a reader sees what is being checked: state, quality, delay (live) or time left
    (a movie), buffer ahead."""
    bits = [f"checking: {WORDS.get(state, state)}"]
    if cur:
        if cur.get("h"):
            bits.append(f"{cur['h']}p")
        if cur.get("seek_end") is not None and cur.get("t") is not None:
            gap = max(0.0, cur["seek_end"] - cur["t"])
            bits.append(f"{gap:.0f} s behind live" if live else f"{gap / 60:.0f} min left")
        if cur.get("be") is not None and cur.get("t") is not None:
            bits.append(f"{max(0.0, cur['be'] - cur['t']):.0f} s buffered")
    return " · ".join(bits)


async def page_says(page: Any) -> str:
    """What the viewer sees when a problem begins, in one short line: the app's message box, else the visible text near
    the player ("Loading ...", "Subscribe to watch", an error). Never a monitor error of its own."""
    from monitor.playback.browser import APP
    try:
        txt = ""
        if APP.get("error_dialog") and await page.locator(APP["error_dialog"]).first.is_visible():
            txt = await page.locator(APP["error_dialog"]).first.inner_text(timeout=2000)
        if not txt.strip():
            txt = await asyncio.wait_for(page.evaluate("() => document.body.innerText.slice(0, 400)"), 3)
        words = " ".join(txt.split())
        return f"page shows: {words[:120]}" if words else "page shows no text (blank or video only)"
    except Exception:  # noqa: BLE001
        return "page text not readable"


def summary(minutes: list[dict[str, Any]], events: list[dict[str, Any]]) -> dict[str, Any]:
    """Day numbers for the dashboard: % fine, buffering events and total, longest stall, average delay behind live."""
    total = sum(sum((m["seconds"] or {}).values()) for m in minutes)
    fine = sum((m["seconds"] or {}).get("playing", 0) for m in minutes)
    buf = [e for e in events if e["kind"] == "buffering" and e.get("seconds") is not None]
    lats = [m["latency_avg"] for m in minutes if m.get("latency_avg") is not None]
    return {"watched_s": total, "fine_pct": round(100 * fine / total, 1) if total else None, "buffering_events": len(buf),
            "buffering_s": round(sum(e["seconds"] for e in buf), 1), "longest_stall_s": max((e["seconds"] for e in buf), default=0),
            "delay_avg_s": round(sum(lats) / len(lats), 1) if lats else None,
            "problems": Counter(e["kind"] for e in events if e["kind"] in PROBLEMS)}


def why_not(target: dict[str, Any] | None, project: dict[str, Any] | None, busy: int = 0) -> str | None:
    """Why this may not be watched non-stop now; None if it may (Safety 3/4). `busy` = watchers already playing on the
    project: at most streams_at_once - 1 at once, so one screen always stays free for scheduled runs (D-121)."""
    if not target:
        return "not in targets.yaml or the catalogue"
    if not target.get("live") and not target.get("title_id"):
        return f"{target['name']} is not a live channel"
    if target.get("source") in ("test", "lab"):
        return None
    if not target.get("live_watch_ok"):
        return (f"{target['name']} is a platform target: non-stop playback needs the platform team's written OK "
                "(then set live_watch_ok: true on it in targets.yaml)")
    screens = int((project or {}).get("streams_at_once") or 1)
    if screens < 2:
        return "the project allows 1 stream at a time: watching non-stop would leave none for scheduled runs (set 2 or more)"
    if busy >= screens - 1:
        return f"all {screens - 1} watch screens are in use ({screens} streams at once, one kept free for scheduled runs)"
    return None


def target_for(project: str, kind: str, ref: str) -> dict[str, Any] | None:
    """What to play: a targets.yaml target by name, or a catalogue title (movie, episode, live ...) on its page, with its
    platform target's login and permissions. `key` names its sessions and evidence folder."""
    from urllib.parse import urljoin

    from monitor import config, titles
    if kind == "target":
        t = next((t for t in config.load_targets() if t["name"] == ref and config.project_of(t) == project), None)
        return {**t, "key": t["name"]} if t else None
    hit = titles.find(ref)
    if not hit or config.project_of(hit[1]) != project or not hit[0].get("playable"):
        return None
    row, base = hit
    return {**base, "name": f"watch-{row['id']}", "key": f"title-{row['id']}", "title_id": row["id"], "title": row["title"],
            "url": urljoin(base.get("login_url") or base["url"], row["path"]), "live": row["type"] == "live",
            "expected": {"title": row["title"]}}


def active(project: str) -> int:
    """Live Watchers playing now on this project (heartbeat within a minute): each uses one of its streams at once."""
    from monitor import db
    try:
        return db.connect().execute("SELECT count(*) AS n FROM live_watch WHERE project=%s AND ended_at IS NULL "
                                    "AND last_beat > now() - interval '60 seconds'", (project,)).fetchone()["n"]
    except Exception:  # noqa: BLE001  # table missing (before migration 013): none
        return 0


def may_reconnect(target: dict[str, Any]) -> bool:
    return target.get("source") in ("test", "lab") or bool(target.get("live_watch_reconnect_ok"))


# ---------------------------------------------------------------- database

def _ts(t: float) -> datetime:
    return datetime.fromtimestamp(t, timezone.utc)


def start(project: str, target: str) -> int:
    from monitor import db
    return db.connect().execute("INSERT INTO live_watch (project, target) VALUES (%s,%s) RETURNING id", (project, target)).fetchone()["id"]


def beat(wid: int, state: str) -> None:
    from monitor import db
    db.connect().execute("UPDATE live_watch SET last_beat=now(), state=%s WHERE id=%s", (state, wid))


MUTE_JS = "m => { const v = document.querySelector('video'); if (v && v.muted !== m) v.muted = m; }"


def muted(wid: int) -> bool:
    """Whether someone muted this Live Run on the speakers from Devices (D-129; default no: never muted by itself). The
    sound check is unaffected: it reads the decoded-audio count, which keeps counting while muted."""
    from monitor import db

    try:
        row = db.connect().execute("SELECT muted FROM live_watch WHERE id=%s", (wid,)).fetchone()
    except Exception:  # noqa: BLE001  # database blip or before migration 018: leave the sound as it is
        return False
    return bool(row["muted"]) if row else False


def end(wid: int, note: str) -> None:
    from monitor import db
    db.connect().execute("UPDATE live_watch SET ended_at=now(), state='ended', note=%s WHERE id=%s", (note[:300], wid))


def save(wid: int, target: str, rec: dict[str, Any], shot: str | None = None) -> None:
    """One tracker record into the database."""
    from psycopg.types.json import Jsonb

    from monitor import db
    con = db.connect()
    if rec["type"] == "minute":
        con.execute("INSERT INTO live_watch_minutes (target, minute, seconds, latency_avg, latency_max, height) VALUES "
                    "(%s,%s,%s,%s,%s,%s) ON CONFLICT (target, minute) DO UPDATE SET seconds=EXCLUDED.seconds, "
                    "latency_avg=EXCLUDED.latency_avg, latency_max=EXCLUDED.latency_max, height=EXCLUDED.height",
                    (target, _ts(rec["minute"] * 60), Jsonb(rec["seconds"]), rec["latency_avg"], rec["latency_max"], rec["height"]))
    elif rec["type"] == "open":
        con.execute("INSERT INTO live_watch_events (watch_id, target, kind, started_at, shot, detail) VALUES (%s,%s,%s,%s,%s,%s)",
                    (wid, target, rec["kind"], _ts(rec["at"]), shot, Jsonb(rec.get("detail") or {})))
    elif rec["type"] == "close":
        row = con.execute("SELECT id FROM live_watch_events WHERE watch_id=%s AND kind=%s AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
                          (wid, rec["kind"])).fetchone()
        if row:
            con.execute("UPDATE live_watch_events SET ended_at=%s, seconds=%s WHERE id=%s", (_ts(rec["end"]), rec["seconds"], row["id"]))
    elif rec["type"] == "drop":  # a problem that ended before its minimum: its opened event goes
        con.execute("DELETE FROM live_watch_events WHERE id = (SELECT id FROM live_watch_events WHERE watch_id=%s AND kind=%s "
                    "AND ended_at IS NULL ORDER BY id DESC LIMIT 1)", (wid, rec["kind"]))
    elif rec["type"] == "event":  # quality change, reconnect, restart, monitor_down, login_expired: one moment
        con.execute("INSERT INTO live_watch_events (watch_id, target, kind, started_at, ended_at, seconds, detail, shot) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", (wid, target, rec["kind"], _ts(rec["at"]), _ts(rec.get("end") or rec["at"]),
                                                         rec.get("seconds"), Jsonb(rec.get("detail") or {}), shot))


def log_line(wid: int | None, key: str, line: str) -> None:
    """One log line into live_watch_log; a database hiccup never stops watching (the file has it too)."""
    from monitor import db
    try:
        db.connect().execute("INSERT INTO live_watch_log (watch_id, target, line) VALUES (%s,%s,%s)", (wid, key, line[:500]))
    except Exception:  # noqa: BLE001
        pass


def drop_short(wid: int) -> None:
    """Problems that ended shorter than their minimum (e.g. a 2 s frozen) were opened at once; remove them."""
    from monitor import db
    db.connect().execute("DELETE FROM live_watch_events WHERE watch_id=%s AND ended_at IS NULL AND kind = ANY(%s)", (wid, list(PROBLEMS)))


# ---------------------------------------------------------------- the runner

def _alert(text: str) -> None:
    from monitor import alerts
    try:
        alerts.slack(text)
    except Exception as e:  # noqa: BLE001  # an alert failure never stops watching
        print(f"alert not sent ({type(e).__name__})", flush=True)


async def _open(pw: Any, target: dict[str, Any], out: Path, say: Any) -> tuple[Any, Any]:
    """A fresh Chrome on the channel, playing (the check's own open / pop-up / play steps)."""
    from monitor.playback import browser as br

    b = await br.launch(pw)
    state = br.state_path(target)
    ctx = await b.new_context(viewport={"width": br.VIEW_W, "height": br.VIEW_H},
                              storage_state=str(state) if target["kind"] == "page" and state.exists() else None)
    await ctx.add_init_script(br.EME_JS)
    if target.get("source") == "test":
        await ctx.route("**/*", await br._guard(say, [target["url"], target.get("license_url") or "", br.PLAYER_LIB]))
    p = br.Play(target, out, say, None, [], capture=False)
    p.page = await ctx.new_page()
    p.t0, p.wall0 = time.monotonic(), time.time()
    await br.open_app(p, {})
    await br.dismiss_popups(p, {})
    await br.start_playback(p, {})  # raises LoggedOut on the logged-out page
    return b, p.page


async def run(target: dict[str, Any], project: dict[str, Any], hours: float | None = None) -> str:
    """Watch until paused, stopped, the login expires, reconnecting is not allowed, or `hours` pass. Returns why it ended."""
    from monitor import config

    key = target.get("key") or target["name"]
    out = config.RUNS / "livewatch" / key
    out.mkdir(parents=True, exist_ok=True)
    name = shown(target)
    wid = start(project["id"], key)
    def say(m: str) -> None:  # the screen, the daily log file ([name] = which item) and the database (D-123)
        print(f"{time.strftime('%H:%M:%S')}  [{name}] {m}", flush=True)
        log_line(wid, key, m)
    say(f"Live Watcher #{wid}: {name} non-stop" + (f" for {hours} h" if hours else ""))
    stop_at = time.time() + hours * 3600 if hours else None
    try:
        why = await _loop(target, project, hours, key, out, name, wid, say, stop_at)
    except asyncio.CancelledError:  # stopped from the dashboard (watch list) or the manager is shutting down
        end(wid, "stopped from the watch list")
        say(f"Live Watcher #{wid} stopped from the watch list")
        raise
    end(wid, why)
    say(f"Live Watcher #{wid} ended: {why}")
    return why


async def _loop(target: dict[str, Any], project: dict[str, Any], hours: float | None, key: str, out: Path, name: str,
                wid: int, say: Any, stop_at: float | None) -> str:
    from playwright.async_api import async_playwright

    from monitor import config, pause
    from monitor.playback import browser as br

    tries, why = 0, ""
    async with async_playwright() as pw:
        while not why:
            b = page = None
            fresh, opened = False, time.time()
            try:
                b, page = await _open(pw, target, out, say)
                opened, tr, last_beat = time.time(), Tracker(), 0.0
                while True:
                    if config.PAUSE_FILE.exists() or pause.is_paused(project["id"]):
                        why = "paused (kill switch or project pause)"
                        break
                    if stop_at and time.time() > stop_at:
                        why = f"{hours} h done"
                        break
                    if time.time() - opened > RESTART_EVERY_S and may_reconnect(target):  # a new play session: only where reconnecting is allowed
                        save(wid, key, {"type": "event", "kind": "restart", "at": time.time(), "detail": {"why": "daily fresh Chrome"}})
                        say("daily fresh Chrome")
                        fresh = True
                        break
                    t0 = time.time()
                    await asyncio.wait_for(page.evaluate(MUTE_JS, muted(wid)), HUNG_S)  # every second: a new <video> too
                    cur = await asyncio.wait_for(page.evaluate(br.SAMPLE_JS, br.APP.get("ad_playing") or []), HUNG_S)
                    if cur and cur.get("ended") and not target.get("live"):  # a movie reached its end: play it again (D-121)
                        await page.evaluate(REPLAY_JS)
                        save(wid, key, {"type": "event", "kind": "replay", "at": t0, "detail": {"why": "reached the end, playing again from the start"}})
                        say("reached the end: playing again from the start")
                        tr.prev = None
                        await asyncio.sleep(1)
                        continue
                    for rec in tr.feed(t0, cur):
                        shot = None
                        if rec["type"] == "open":
                            shot = str(out / f"{time.strftime('%Y%m%d-%H%M%S')}-{rec['kind']}.png")
                            try:
                                await page.screenshot(path=shot)
                            except Exception:  # noqa: BLE001
                                shot = None
                            rec["detail"] = {"why": await page_says(page)}  # what the viewer saw when it began
                            say(f"{WORDS.get(rec['kind'], rec['kind'])} started · {rec['detail']['why']}")
                        if rec["type"] == "close":
                            say(f"{WORDS.get(rec['kind'], rec['kind'])} ended after {rec['seconds']} s")
                            if rec.get("alerted"):
                                _alert(f":large_green_circle: {name}: {rec['kind']} over after {rec['seconds']} s (Live Watcher)")
                        if rec["type"] == "alert":
                            _alert(f":red_circle: {name}: {rec['kind']} for {rec['seconds']} s now (Live Watcher)")
                            continue
                        save(wid, key, rec, shot)
                    if tr.state in ("stopped", "error") and t0 - tr.since >= rules.LIVE_ALERT_S:
                        break  # the stream is gone: reconnect below (or end)
                    if time.time() - last_beat >= BEAT_S:
                        beat(wid, tr.state)
                        last_beat = time.time()
                        say(status_line(tr.state, cur, bool(target.get("live"))))
                        try:  # the dashboard's live picture (overwritten every 10 s; DRM video may show black)
                            await asyncio.wait_for(page.screenshot(path=str(out / "now.tmp.jpg"), type="jpeg", quality=55), 5)
                            (out / "now.tmp.jpg").replace(out / "now.jpg")
                        except Exception:  # noqa: BLE001  # a missed picture never stops watching
                            pass
                    await asyncio.sleep(max(0.0, 1 - (time.time() - t0)))
                for rec in tr.finish(time.time()):
                    save(wid, key, rec)
                drop_short(wid)  # problems opened but shorter than their minimum
                if time.time() - opened > 300:  # it played a while: the next drop starts the waits from 30 s again
                    tries = 0
            except br.LoggedOut:
                save(wid, key, {"type": "event", "kind": "login_expired", "at": time.time()})
                _alert(f":red_circle: {name}: Login expired, Live Watcher stopped. Log in again (Logins & Test Accounts).")
                why = "login expired"
            except Exception as e:  # noqa: BLE001  # our side broke (Chrome crashed or hung): never the channel's fault
                save(wid, key, {"type": "event", "kind": "monitor_down", "at": time.time(),
                                           "detail": {"why": f"{type(e).__name__}: {str(e)[:200]}"}})
                say(f"monitor down: {type(e).__name__}: {e}")
            finally:
                if b:
                    try:
                        await b.close()
                    except Exception:  # noqa: BLE001
                        pass
            if why:
                break
            if fresh:
                continue
            if not may_reconnect(target):
                why = "the stream stopped; reconnecting on this platform needs the platform team's OK (live_watch_reconnect_ok)"
                _alert(f":red_circle: {name}: stream stopped, Live Watcher ended ({why}).")
                break
            wait = BACKOFF_S[min(tries, len(BACKOFF_S) - 1)]
            tries += 1
            save(wid, key, {"type": "event", "kind": "reconnect", "at": time.time(), "detail": {"wait_s": wait, "try": tries}})
            say(f"reconnect in {wait} s (try {tries})")
            beat(wid, "stopped")
            await asyncio.sleep(wait)
    return why


# ---------------------------------------------------------------- incidents and report numbers (D-124)

def incidents(project: str, lo: datetime, hi: datetime) -> list[dict[str, Any]]:
    """Live Run incidents: a stop, error, freeze, didn't-start or buffering that lasted LIVE_ALERT_S or more (the alert
    rule), started in [lo, hi) or still going. Open while it goes on, closed when it ended."""
    from monitor import db
    rows = db.connect().execute(
        "SELECT e.id, e.target, e.kind, e.started_at, e.ended_at, e.seconds, e.detail, e.shot IS NOT NULL AS has_shot, w.ended_at AS watch_end "
        "FROM live_watch_events e JOIN live_watch w ON w.id = e.watch_id WHERE w.project=%s AND e.kind = ANY(%s) "
        "AND ((e.started_at >= %s AND e.started_at < %s) OR e.ended_at IS NULL) ORDER BY e.started_at DESC",
        (project, list(ALERT), lo, hi)).fetchall()
    now = datetime.now(timezone.utc)
    titles = {(r["ref"] if r["kind"] == "target" else f"title-{r['ref']}"): r["title"] for r in plan(project, active=False) + plan(project)}
    out = []
    for r in rows:
        going = r["ended_at"] is None and r["watch_end"] is None
        secs = r["seconds"] if r["ended_at"] else ((now if going else r["watch_end"]) - r["started_at"]).total_seconds()
        if (secs or 0) < rules.LIVE_ALERT_S:
            continue
        out.append({"id": r["id"], "key": r["target"], "title": titles.get(r["target"], r["target"]), "kind": r["kind"],
                    "words": WORDS.get(r["kind"], r["kind"]), "why": (r["detail"] or {}).get("why"), "started_at": r["started_at"],
                    "ended_at": r["ended_at"] or (None if going else r["watch_end"]), "seconds": round(secs, 1), "open": going,
                    "has_shot": r["has_shot"]})
    return out


def period(project: str, lo: datetime, hi: datetime) -> dict[str, Any]:
    """A report period's Live Run numbers: time watched, % fine, buffering, longest stall, delay, incidents."""
    from monitor import db
    con = db.connect()
    keys = [r["target"] for r in con.execute("SELECT DISTINCT target FROM live_watch WHERE project=%s", (project,))]
    mins = con.execute("SELECT seconds, CASE WHEN target LIKE 'title-%%' THEN NULL ELSE latency_avg END AS latency_avg FROM live_watch_minutes "
                       "WHERE target = ANY(%s) AND minute >= %s AND minute < %s",  # delay behind live: live channels only
                       (keys, lo, hi)).fetchall()
    evs = con.execute("SELECT e.kind, e.seconds FROM live_watch_events e JOIN live_watch w ON w.id = e.watch_id WHERE w.project=%s "
                      "AND e.started_at >= %s AND e.started_at < %s AND e.ended_at IS NOT NULL", (project, lo, hi)).fetchall()
    inc = incidents(project, lo, hi)
    return {**summary(mins, evs), "items": len(keys), "incidents": len(inc), "incidents_open": sum(i["open"] for i in inc)}


# ---------------------------------------------------------------- the watch list (D-121)

def plan(project: str | None = None, active: bool = True) -> list[dict[str, Any]]:
    from monitor import db
    return db.connect().execute("SELECT * FROM live_watch_plan WHERE active=%s AND (%s::text IS NULL OR project=%s) ORDER BY id",
                                (active, project, project)).fetchall()


def add(project: str, kind: str, ref: str, by: str, start_at: Any = None, end_at: Any = None) -> dict[str, Any]:
    """Put one thing on the watch list. ValueError with the plain reason when it may not be watched (Safety 3/4)."""
    from monitor import db, flowstore
    t, p = target_for(project, kind, ref), flowstore.project(project)
    if why := why_not(t, p, len(plan(project))):
        raise ValueError(why)
    if any(r["kind"] == kind and r["ref"] == ref for r in plan(project)):
        raise ValueError(f"{t['title'] if t.get('title') else ref} is already being watched")  # type: ignore[union-attr]
    return db.connect().execute("INSERT INTO live_watch_plan (project, kind, ref, title, added_by, start_at, end_at) "
                                "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                                (project, kind, ref, shown(t), by, start_at, end_at)).fetchone()  # type: ignore[union-attr]


def shown(t: dict[str, Any]) -> str:
    """The watched item's own name: Tv9 Telugu (not the platform's 'aha (staging)'), the movie's title."""
    return (t.get("expected") or {}).get("title") or t.get("title") or t["name"]


def remove(pid: int, note: str = "stopped from the watch list") -> None:
    from monitor import db
    db.connect().execute("UPDATE live_watch_plan SET active=false, note=%s WHERE id=%s", (note[:300], pid))


async def manage(poll_s: float = 10) -> None:
    """The watch manager (started by the worker): one task, one Chrome per active watch-list row; a row taken off the
    list is stopped; a task that ends by itself (login expired, not allowed to reconnect) takes its row off with the
    reason. Nothing starts while the kill switch or the row's project pause is on (the running ones stop themselves)."""
    import psycopg

    from monitor import config, db, flowstore, pause

    hold = psycopg.connect(db.url(), autocommit=True, connect_timeout=3)  # kept open: the lock lives as long as it
    if not hold.execute("SELECT pg_try_advisory_lock(%s)", (MANAGER_LOCK,)).fetchone()[0]:
        print("another watch manager is running: this one stops (each item must play once, Safety 4)", flush=True)
        hold.close()
        return
    db.connect().execute("UPDATE live_watch SET ended_at=now(), state='ended', note='cut off (the watch manager restarted)' "
                         "WHERE ended_at IS NULL AND last_beat < now() - interval '60 seconds'")  # sessions of a manager that died
    tasks: dict[int, asyncio.Task[str]] = {}
    print("watch manager ready", flush=True)
    while True:
        now = datetime.now(timezone.utc)
        db.connect().execute("UPDATE live_watch SET ended_at=last_beat, state='ended', note='cut off (stopped answering)' "
                             "WHERE ended_at IS NULL AND last_beat < now() - interval '120 seconds'")  # a session whose watcher died
        for r in plan():  # D-122: its until time has passed: off the list (a running one is stopped below)
            if r.get("end_at") and r["end_at"] <= now:
                remove(r["id"], "finished: its until time was reached")
        rows = {r["id"]: r for r in plan() if not r.get("start_at") or r["start_at"] <= now}  # not started yet: waits
        for pid in [i for i in tasks if i not in rows]:  # taken off the list, or its until time came
            tasks.pop(pid).cancel()
        for pid, task in list(tasks.items()):
            if task.done():
                tasks.pop(pid)
                why = "crashed" if task.cancelled() or task.exception() else task.result()
                if why != "paused (kill switch or project pause)":
                    remove(pid, f"ended: {why}")
        for pid, r in rows.items():
            if pid in tasks or config.PAUSE_FILE.exists() or pause.is_paused(r["project"]):
                continue
            t, p = target_for(r["project"], r["kind"], r["ref"]), flowstore.project(r["project"])
            if why := why_not(t, p, sum(1 for i in tasks if rows[i]["project"] == r["project"])):
                remove(pid, f"not watched: {why}")
                continue
            print(f"watch manager: start {r['title']}", flush=True)
            tasks[pid] = asyncio.create_task(run(t, p))  # type: ignore[arg-type]
        await asyncio.sleep(poll_s)
