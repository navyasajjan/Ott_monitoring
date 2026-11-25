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
Logged out, or REFUSED_STOP refused items in a row, stops the sweep: "re-login needed" (BR-003). Clips are kept only for FAIL, up to CLIP_CAP_MB.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import check

CATALOG = check.RUNS / "catalog-myplex.json"
SWEEP = check.RUNS / "sweep"
RESULTS = SWEEP / "results.jsonl"
TARGET = "myplex-stag"  # login file + site come from this targets.yaml entry
TYPES = ("movie", "tvEpisode", "trailer", "shortVideo")
WINDOW_S = 20  # covers the 15 s start limit, then ~15 s of play for a normal 2-5 s start
CLIP_CAP_MB = int(os.getenv("SWEEP_CLIP_CAP_MB", "2000"))
PLAY = 'button:text-matches("(Start|Continue) Watching") >> visible=true >> nth=0'
NOT_AVAILABLE = re.compile(r"not released yet|coming soon", re.I)
LOGGED_IN = "Active plan:"  # shown on /my-aha only when logged in (docs/APP_DISCOVERY_GUIDE.md, logged-in sign)
LOGGED_OUT = "Create your aha experience"  # logged-out picker (same guide); a slow page shows neither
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


def to_check(items: list[dict[str, Any]], done: dict[str, dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Next items to check: not yet checked, or last time the monitor itself broke (ERROR gets another try)."""
    return [x for x in items if done.get(str(x["id"]), {}).get("result") in (None, "ERROR")][:limit]


def classify(v: check.Verdict, notice: bool) -> tuple[str, str]:
    """(result, one-line reason). A 'not released' notice wins only if playback never started: the text
    could also be a 'Coming soon' label elsewhere on the page, which must not hide a real FAIL."""
    if notice and v.stats.get("start_s") is None and not v.ok:
        return "NOT_AVAILABLE", "not released yet"
    if "SESSION_EXPIRED" in v.reasons:  # login not logged out (main() turns "can't tell" into ERROR)
        return "FAIL", f"stream refused ({', '.join(v.stats.get('refused') or ['401/403'])})"
    if any(r.startswith("MONITOR_ERROR") for r in v.reasons):
        return "ERROR", "monitor error: " + v.reasons[0].partition(":")[2]
    if v.ok:
        start = v.stats.get("start_s")
        return "PASS", f"played, started in {start:.1f} s" if isinstance(start, (int, float)) else "played"
    words = [WORDS.get(r.partition(":")[0], r.lower()) for r in v.reasons]
    return "FAIL", ", ".join(dict.fromkeys(words))


def clip_mb(runs: Path = check.RUNS) -> float:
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


async def check_item(pw: Any, base: dict[str, Any], item: dict[str, Any]) -> tuple[check.Verdict, Path | None, bool]:
    """Play one item with check.check_once; also notice the 'not released' dialog while it runs."""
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

    target = {**base, "name": f"sweep-{item['id']}", "url": urljoin(base["login_url"], item["path"]),
              "live": False, "window_s": WINDOW_S, "play_selector": PLAY}
    try:
        v, out = await check.check_once(pw, target, watch)
    except Exception as e:  # monitor-side crash (e.g. no play button): never an item verdict on its own
        v = check.Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"])
        out = max(check.RUNS.glob(f"*_sweep-{item['id']}"), default=None)  # check_once logged the error there
        if out:
            shutil.rmtree(out / "pwvideo", ignore_errors=True)
    for t in tasks:
        t.cancel()
    return v, out, bool(seen)


async def logged_in(pw: Any, base: dict[str, Any]) -> bool | None:
    """Is the saved login still good? Opens My Aha once with it. True: "Active plan:" shown. False: a clear
    logged-out sign (login page or the logged-out picker). None: neither within 15 s, so we can't tell."""
    browser = await pw.chromium.launch(channel=os.getenv("CHROME_CHANNEL", "chrome"), headless=True)
    try:
        ctx = await browser.new_context(storage_state=str(check.ROOT / check.state_path(base)))
        page = await ctx.new_page()
        try:
            await page.goto(urljoin(base["login_url"], "/my-aha"), wait_until="domcontentloaded")
        except Exception:
            return None
        try:
            await page.get_by_text(LOGGED_IN).or_(page.get_by_text(LOGGED_OUT)).first.wait_for(timeout=15_000)
        except Exception:  # slow page or unknown layout: only a login-page redirect counts as logged out
            return False if "login" in page.url.lower() else None
        return await page.get_by_text(LOGGED_IN).count() > 0
    finally:
        await browser.close()


def note(out: Path | None, line: str) -> None:
    """Add a sweep line to the item's log.txt (shown on the dashboard)."""
    if out and (out / "log.txt").exists():
        with (out / "log.txt").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}  {line}\n")


async def main(limit: int, types: tuple[str, ...]) -> int:
    from playwright.async_api import async_playwright

    base = next(t for t in check.load_targets() if t["name"] == TARGET)
    if not (check.ROOT / check.state_path(base)).exists():
        print(f"No login file for {TARGET}: run python check.py --login {TARGET}")
        return 2
    items = order(json.loads(CATALOG.read_text(encoding="utf-8")), types)
    done = load_done()
    todo = to_check(items, done, limit)
    checked = sum(str(x["id"]) in done for x in items)
    print(f"{checked} of {len(items)} already checked; checking {len(todo)} now ({WINDOW_S} s each, one at a time).")
    SWEEP.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    cap_warned = False
    streak: list[dict[str, Any]] = []  # refused items in a row
    async with async_playwright() as pw:
        for i, item in enumerate(todo, 1):
            if check.PAUSE_FILE.exists():
                print("Paused (runs/PAUSE). Stopping; the next run continues from here.")
                break
            os.utime(check.LOCK_FILE)  # a sweep outlives the 30-min stale-lock rule: keep the lock fresh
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
    print("\n" + report(rows, len(items), len(load_done())))
    return sum(r["result"] in ("FAIL", "ERROR") for r in rows)


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(check.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, required=True, help="check at most this many unchecked items")
    ap.add_argument("--type", action="append", choices=TYPES, help="only this type (repeatable); default all four")
    a = ap.parse_args()
    if check.PAUSE_FILE.exists():
        print("Paused (runs/PAUSE exists). Nothing checked.")
        sys.exit(0)
    if not check.acquire_lock():
        print("Another check is running. Exiting.")
        sys.exit(0)
    try:
        sys.exit(1 if asyncio.run(main(a.limit, tuple(a.type or TYPES))) else 0)
    finally:
        check.LOCK_FILE.unlink(missing_ok=True)
