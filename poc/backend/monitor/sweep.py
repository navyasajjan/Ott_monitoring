"""Catalogue sweep: play every movie, episode, trailer and short on aha staging once, one at a time.

Usage (from poc/):
    python sweep.py --limit 10                 # next 10 unchecked items, types mixed
    python sweep.py --limit 200 --type movie   # a batch of one type

Each item: open its page, press Start Watching, watch WINDOW_S, judge with check.py's own rules.
Result per item: PASS, FAIL (won't start / buffering / frozen / black / no sound), NOT_AVAILABLE
("not released yet" / "coming soon"), or ERROR (the monitor broke, not the item).
Results: runs/sweep/results.jsonl, one line per item. Items already there are skipped, so a stopped
sweep continues where it left off. No retry and no Slack (BR-001). Stops on runs/PAUSE and when another
check holds the lock. A refused stream (401/403) fails only that item, after a check that the saved login
still works (My Aha shows "Active plan:"); if My Aha can't tell, the item is ERROR (retried next run).
Logged out, or REFUSED_STOP refused items in a row, stops the sweep: "re-login needed" (BR-003). Clips are kept only for FAIL, up to CLIP_CAP_MB."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from monitor import config, pause
from monitor.checks import account
from monitor.detection import rules
from monitor.playback import browser, player_api


CATALOG = config.RUNS / "catalog-myplex.json"

SWEEP = config.RUNS / "sweep"

RESULTS = SWEEP / "results.jsonl"

TARGET = "myplex-stag"  # login file + site come from this targets.yaml entry

TYPES = ("movie", "tvEpisode", "trailer", "shortVideo")  # the default batch (D-30)
OTHER = ("microDrama", "story")  # "Other" on the Run screen (D-102); promotions are collection pages, not videos

WINDOW_S = 20  # covers the 15 s start limit, then ~15 s of play for a normal 2-5 s start

CLIP_CAP_MB = int(os.getenv("SWEEP_CLIP_CAP_MB", "2000"))

APP = player_api.load_app_map()  # selectors and texts live in app_map.yaml, not in code

PLAY = APP["play_button"]

NOT_AVAILABLE = re.compile(APP["not_available"], re.I)

REFUSED_STOP = 3  # backup rule: this many refused items in a row = the login is gone, whatever My Aha says

WORDS = {"NO_START": "won't start", "BUFFERING": "buffering", "FROZEN": "frozen", "BLACK": "black",
         "AUDIO_SILENT": "no sound", "PLAYER_ERROR": "player error", "LIVE_STALLED": "live edge stuck"}


def order(catalog: list[dict[str, Any]], types: tuple[str, ...]) -> list[dict[str, Any]]:
    """Items of the wanted types, interleaved by type (movie, episode, trailer, short, movie, ...) so any
    --limit gives a mix. Stable: the same catalogue always gives the same order."""
    queues = [[x for x in catalog if x.get("type") == t] for t in types]
    out = []
    for i in range(max(map(len, queues), default=0)):
        out += [q[i] for q in queues if i < len(q)]
    return out


def load_done(path: Path = RESULTS) -> dict[str, dict[str, Any]]:
    """Results so far, by item id (last line wins). A broken line is skipped, never fatal."""
    done: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and "id" in row:
                done[str(row["id"])] = row
    return done


def to_check(items: list[dict[str, Any]], done: dict[str, dict[str, Any]], limit: int, again: bool = False) -> list[dict[str, Any]]:
    """Next items to check: not yet checked, or last time the monitor itself broke (ERROR gets another try).
    again (D-104): every title, never checked first, then the oldest check, so batch after batch covers them all."""
    if again:
        return sorted(items, key=lambda x: done.get(str(x["id"]), {}).get("at") or "")[:limit]
    return [x for x in items if done.get(str(x["id"]), {}).get("result") in (None, "ERROR")][:limit]


def classify(v: rules.Verdict, notice: bool) -> tuple[str, str]:
    """(result, one-line reason). A 'not released' notice wins only if playback never started: the text
    could also be a 'Coming soon' label elsewhere on the page, which must not hide a real FAIL."""
    if notice and v.stats.get("start_s") is None and not v.ok:
        return "NOT_AVAILABLE", "not released yet"
    if v.stats.get("logged_out"):  # the site showed its logged-out page: main() stops the batch (re-login)
        return "ERROR", "login expired: log in again"
    if "SESSION_EXPIRED" in v.reasons:  # login not logged out (main() turns "can't tell" into ERROR)
        return "FAIL", f"stream refused ({', '.join(v.stats.get('refused') or ['401/403'])})"
    if any(r.startswith("MONITOR_ERROR") for r in v.reasons):
        return "ERROR", "monitor error: " + v.reasons[0].partition(":")[2]
    if v.ok:
        start = v.stats.get("start_s")
        return "PASS", f"played, started in {start:.1f} s" if isinstance(start, (int, float)) else "played"
    words = [WORDS.get(r.partition(":")[0], r.lower()) for r in v.reasons]
    return "FAIL", ", ".join(dict.fromkeys(words))


def clip_mb(runs: Path = config.RUNS) -> float:
    """Disk used by kept sweep clips."""
    return sum(f.stat().st_size for f in runs.glob("*_sweep-*/clip.*")) / 1e6


def tidy(out: Path, result: str, cap_mb: int = CLIP_CAP_MB) -> bool:
    """Keep the clip only for FAIL and only under the cap. Returns True if a clip is kept."""
    shutil.rmtree(out / "pwvideo", ignore_errors=True)
    clips = list(out.glob("clip.*"))
    if result == "FAIL" and clips and clip_mb(out.parent) <= cap_mb:
        return True
    for c in clips:
        c.unlink(missing_ok=True)
    return False


def report(rows: list[dict[str, Any]], total: int, checked: int) -> str:
    """End-of-run summary: counts by type, then every FAIL / ERROR with its reason."""
    results = ("PASS", "FAIL", "NOT_AVAILABLE", "ERROR")
    lines = [f"{'type':<12}" + "".join(f"{r:>15}" for r in results)]
    for t in sorted({r["type"] for r in rows}):
        c = Counter(r["result"] for r in rows if r["type"] == t)
        lines.append(f"{t:<12}" + "".join(f"{c[r]:>15}" for r in results))
    c = Counter(r["result"] for r in rows)
    lines.append(f"{'all':<12}" + "".join(f"{c[r]:>15}" for r in results))
    bad = [r for r in rows if r["result"] in ("FAIL", "ERROR")]
    if bad:
        lines.append("\nFailed items:")
        lines += [f"  {r['result']:<6} {r['type']:<10} {r['title'][:40]:<40} {r['reason']}  ({r['path']})" for r in bad]
    lines.append(f"\nChecked so far: {checked} of {total}.")
    return "\n".join(lines)


async def check_item(pw: Any, base: dict[str, Any], item: dict[str, Any], want: set[str] | None = None, live: bool = False,
                     window_s: int = WINDOW_S, prefix: str = "sweep") -> tuple[rules.Verdict, Path | None, bool]:
    """Play one item with check.check_once; also notice the 'not released' dialog while it runs. A monitor's title
    item (D-75) passes its selected tests' codes (`want`), live for a channel, its playback length and prefix "title"."""
    seen: list[bool] = []
    tasks: list[asyncio.Task[None]] = []

    async def watch(page: Any, phase: str) -> None:  # check_once's hook: "setup" runs before the page opens
        if phase != "setup":
            return

        async def wait() -> None:
            try:
                await page.get_by_text(NOT_AVAILABLE).first.wait_for(timeout=(WINDOW_S + 30) * 1000)
                seen.append(True)
            except Exception:  # page closed or text never shown
                pass
        tasks.append(asyncio.create_task(wait()))

    target = {**base, "name": f"{prefix}-{item['id']}", "url": urljoin(base["login_url"], item["path"]),
              "live": live, "window_s": window_s, "play_selector": PLAY,
              "expected": {"title": item["title"]}}  # TC-D1
    try:
        v, out = await browser.check_once(pw, target, watch, want=want)
    except Exception as e:  # monitor-side crash (e.g. no play button): never an item verdict on its own
        v = rules.Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"])
        out = max(config.RUNS.glob(f"*_{prefix}-{item['id']}"), default=None)  # check_once logged the error there
        if out:
            shutil.rmtree(out / "pwvideo", ignore_errors=True)
    for t in tasks:
        t.cancel()
    return v, out, bool(seen)


async def logged_in(pw: Any, base: dict[str, Any]) -> bool | None:
    """Is the saved login still good? (TC-A1, checks/account.py: True / False / None = can't tell)."""
    return await account.session_state(pw, base, config.ROOT / config.state_path(base), APP)


def note(out: Path | None, line: str) -> None:
    """Add a sweep line to the item's log.txt (shown on the dashboard)."""
    if out and (out / "log.txt").exists():
        with (out / "log.txt").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}  {line}\n")


async def main(limit: int, types: tuple[str, ...], again: bool = False, progress: Any = None) -> int:
    """progress(dict): told before each title and at the end (done, left, passed, failed, now), for the Run screen."""
    from playwright.async_api import async_playwright

    base = next(t for t in config.load_targets() if t["name"] == TARGET)
    if pause.is_paused(config.project_of(base)):
        print(f"Project {config.project_of(base)} is paused (or its pause state is unknown): no sweep (D-68).")
        return 0
    if not (config.ROOT / config.state_path(base)).exists():
        print(f"No login file for {TARGET}: run python check.py --login {TARGET}")
        return 2
    items = order(json.loads(CATALOG.read_text(encoding="utf-8")), types)
    done = load_done()
    todo = to_check(items, done, limit, again)
    checked = sum(str(x["id"]) in done for x in items)
    print(f"{checked} of {len(items)} already checked; checking {len(todo)} now ({WINDOW_S} s each, one at a time).")
    SWEEP.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    cap_warned = False
    streak: list[dict[str, Any]] = []  # refused items in a row
    def tell(now: str | None) -> None:
        if progress:
            ok = sum(r["result"] == "PASS" for r in rows)
            bad = sum(r["result"] in ("FAIL", "NOT_AVAILABLE") for r in rows)
            progress({"done": len(rows), "left": len(todo) - len(rows), "passed": ok, "failed": bad,
                      "errors": len(rows) - ok - bad, "now": now})

    async with async_playwright() as pw, browser.reuse():  # one Chrome, a fresh context per title (D-78)
        for i, item in enumerate(todo, 1):
            tell(item["title"])
            if config.PAUSE_FILE.exists():
                print("Paused (runs/PAUSE). Stopping; the next run continues from here.")
                break
            os.utime(config.LOCK_FILE)  # a sweep outlives the 30-min stale-lock rule: keep the lock fresh
            v, out, notice = await check_item(pw, base, item)
            login: bool | None = True
            if "SESSION_EXPIRED" in v.reasons:  # stream refused: one bad title, or the login is gone?
                login = await logged_in(pw, base)
                note(out, {True: "login check after the refusal: still logged in (My Aha shows the plan)",
                           False: "login check after the refusal: LOGGED OUT, re-login needed",
                           None: "login check after the refusal: My Aha did not load, can't tell"}[login])
                if login is False:
                    print(f"Refused at '{item['title']}' and the saved login is logged out: stopping (not recorded). "
                          f"Re-login needed: python check.py --login {TARGET}")
                    break
            result, reason = classify(v, notice)
            if login is None:  # refusal not confirmed as this title's own: retry it next run, never a final FAIL
                result, reason = "ERROR", f"{reason}, login not confirmed: retried next run"
            kept = tidy(out, result) if out else False
            if result == "FAIL" and not kept and not cap_warned:
                print(f"WARNING: clip disk cap reached ({clip_mb():.0f} MB > {CLIP_CAP_MB} MB): "
                      "new FAIL clips are not kept (screenshot and result still are). Raise SWEEP_CLIP_CAP_MB or clear old clips.")
                cap_warned = True
            row = {"id": str(item["id"]), "title": item["title"], "type": item["type"], "path": item["path"],
                   "result": result, "reason": reason, "start_s": v.stats.get("start_s"),
                   "run": out.name if out else None, "clip": kept, "at": datetime.now().isoformat(timespec="seconds")}
            with RESULTS.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            rows.append(row)
            streak = streak + [row] if "SESSION_EXPIRED" in v.reasons else []
            print(f"[{i}/{len(todo)}] {result:<13} {item['type']:<10} {item['title'][:40]:<40} {reason}")
            if len(streak) >= REFUSED_STOP:  # each already recorded: FAIL if login confirmed, else ERROR (retried)
                print(f"{REFUSED_STOP} refused in a row (last: '{item['title']}'): stopping. "
                      f"Re-login may be needed: python check.py --login {TARGET}")
                break
    tell(None)
    print("\n" + report(rows, len(items), len(load_done())))
    return sum(r["result"] in ("FAIL", "ERROR") for r in rows)
