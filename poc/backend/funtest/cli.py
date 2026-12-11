"""python -m funtest.cli --run ID: one queued functional-testing run (the worker starts it, D-134).

discover = open the platform's pages, note what is on them, write the test cases; test = run the chosen (or every
active) test case. A platform that is not approved, or has no saved login, is refused before anything opens. On a
platform (not the built-in demo) it takes the same one-check-at-a-time lock as the monitor (Safety 4)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

from monitor import config, state
from psycopg.types.json import Jsonb

from funtest import platforms, session, store

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


LOG: list[Path] = []  # this run's run.log (the dashboard reads it live)


def say(m: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')}  {m}"
    print(line, flush=True)
    for f in LOG:
        with f.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


async def run(rid: int) -> str:
    from playwright.async_api import async_playwright

    from funtest import crawl, execute, generate
    from monitor.playback.browser import launch

    r = store.run(rid)
    if not r or r["state"] != "queued":
        return "not queued"
    p = platforms.load(r["platform"])
    if why := platforms.why_not(p):
        store.update(rid, state="error", note=why[:300], ended_at=NOW())
        say(f"not run: {why}")
        return "error"
    store.update(rid, state="running", started_at=NOW())
    shots = config.RUNS / "funtest" / str(rid)
    shots.mkdir(parents=True, exist_ok=True)
    LOG[:] = [shots / "run.log"]
    if p["device"] == "android":  # an app on devices (D-144): no browser
        from funtest import droid_tests
        return await droid_tests.run(rid, r, p, shots, say)
    session.LIVE.clear()
    stop = asyncio.Event()
    async with async_playwright() as pw:
        browser = await launch(pw)
        snapper = asyncio.create_task(session.snap(shots, stop))
        try:
            if r["kind"] == "discover":
                say(f"Discover {p['title']}: up to {p['parallel']} browsers, {p['max_pages']} pages ({p['per_template']} per page type), "
                    f"{p['max_depth']} steps deep, {p['max_actions']} controls, {p['max_minutes']} min")
                c = await crawl.crawl(browser, p, shots, say, lambda: bool((store.run(rid) or {}).get("cancel")))
                pages = c.pages
                store.save_map(rid, c.screens, c.actions)
                store.save_pages(rid, pages)
                found = generate.generate(p, pages, c.actions)
                found += [generate.user_journey(p["name"], j) for j in store.user_journeys(p["name"])]  # never retired by Discover
                n = store.save_tests(p["name"], found)
                bad = sum(1 for pg in pages if pg.get("error"))
                note = (f"{len(pages)} pages ({bad} with an error), {len(c.screens)} screens, {c.pressed} controls tried, "
                        f"{n['tests']} test cases ({n['new']} new, {n['retired']} retired)")
                store.update(rid, state="aborted" if store.run(rid)["cancel"] else "passed", total=len(pages), done=len(pages), note=note, ended_at=NOW(), lanes=p["parallel"])
                say(note)
                return "passed"
            keys = r["test_keys"]
            if r["kind"] == "gaps":  # Fill gaps (D-138): explore only what the last Discover left, then test it
                disc, pages0, _, acts0 = store.last_map(p["name"])
                seed = crawl.gap_seed(p, pages0, acts0) if disc else None
                if not seed or not seed["tasks"]:
                    note = "no gaps: everything the last Discover found was tried" if disc else "no Discover yet: run Discover first"
                    store.update(rid, state="passed" if disc else "error", note=note, ended_at=NOW())
                    say(note)
                    return "passed" if disc else "error"
                say(f"Fill gaps of Discover #{disc}: {len(seed['tasks'])} screens / pages left, up to {p['parallel']} browsers")
                c = await crawl.crawl(browser, p, shots, say, lambda: bool((store.run(rid) or {}).get("cancel")), seed)
                store.save_map(rid, c.screens, c.actions)
                store.save_pages(rid, c.pages)
                found = generate.generate(p, c.pages, c.actions)
                n = store.save_tests(p["name"], found, retire=False)
                keys = [t["key"] for t in found]
                say(f"{len(c.pages)} new pages, {c.pressed} controls tried, {n['tests']} test cases ({n['new']} new): running them")
                store.update(rid, test_keys=Jsonb(keys))
            todo = store.tests(p["name"], keys)
            store.update(rid, total=len(todo))
            say(f"Run {len(todo)} test cases on {p['title']}, up to {p['parallel']} at once")
            cancelled = lambda: bool((store.run(rid) or {}).get("cancel"))  # noqa: E731

            def on_result(t, res):
                store.add_result(rid, t, res)
                say(f"  {res['state'].upper():7} {t['name']}{' · ' + res['reason'] if res['reason'] else ''}")
            lanes = await execute.execute(browser, p, todo, shots, on_result, cancelled, say)
            row = store.run(rid)
            final = "aborted" if row["cancel"] else "failed" if row["failed"] or row["errors"] else "passed"
            store.update(rid, state=final, lanes=lanes, ended_at=NOW(),
                         note=f"{row['passed']} passed, {row['failed']} failed, {row['errors']} could not run, {row['skipped']} skipped")
            say(f"run {rid}: {final.upper()} · {row['passed']} passed, {row['failed']} failed, {row['errors']} errors, {row['skipped']} skipped")
            return final
        finally:
            stop.set()
            await snapper
            session.LIVE.clear()
            await browser.close()


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=int, required=True)
    a = ap.parse_args()
    r = store.run(a.run)
    p = platforms.load(r["platform"]) if r else None
    locked = bool(p) and not p["demo"]  # a real platform: one check at a time with the monitor (Safety 4)
    if config.PAUSE_FILE.exists():
        store.update(a.run, state="cancelled", note="paused (kill switch)", ended_at=NOW())
        sys.exit(0)
    if locked and not state.acquire_lock():
        store.update(a.run, state="error", note="another check is playing: try again when it ends", ended_at=NOW())
        sys.exit(1)
    try:
        sys.exit(0 if asyncio.run(run(a.run)) in ("passed", "not queued") else 1)
    except Exception as e:  # noqa: BLE001  # never left 'running'
        store.update(a.run, state="error", note=f"{type(e).__name__}: {str(e)[:250]}", ended_at=NOW())
        raise
    finally:
        if locked:
            config.LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    cli()
