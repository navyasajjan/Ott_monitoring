"""Run one queued monitor run (plan v2, D-62): python runmonitor.py --run ID

The worker starts this. Items run one after another, as saved:
  check  one target, only its selected tests (check.py rules: lock, no retry on a platform, alerts as the monitor says)
  flow   the flow's published version (flow.py rules); its steps, logs and evidence are its flow run
  search one typed name (D-76): searched for, opened and played like a viewer, every cycle again
  title  one catalogue title (D-75, kept for monitors saved before D-76), every cycle again
  sweep  one catalogue batch (sweep.py rules, at most 200, no Slack)
An item that fails with on_fail "stop" blocks every item after it (BLOCKED, not FAILED); "continue" carries on.
The kill switch between items cancels the rest. Progress is saved after each item.
Up to PARALLEL items play at once, each lane its own Chrome: a run of only test / lab stream checks (D-108); any other
run up to its project's streams_at_once (D-109, 1 unless the platform team agreed in writing).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from monitor import config, flowstore, monitors, pause, registry, state, streams
from monitor.detection.rules import Verdict


async def run_flow(fid: int, ver: int, job_id: int | None, session: str | None = None) -> dict[str, Any]:
    """Run one published flow version; returns the item result."""
    from playwright.async_api import async_playwright

    from monitor.cli import flow as flow_cli
    from monitor.flow.validate import validate
    from monitor.playback.browser import APP

    v = flowstore.version(fid, ver)
    f = flowstore.get(fid)
    name = f["name"] if f else f"flow {fid}"
    clean, issues = validate(v["definition"]) if v else (None, [{"message": "version not found"}])
    target = next((t for t in config.load_targets() if clean and t["name"] == clean["target"]), None)
    if issues or not clean or not target:
        return {"kind": "flow", "id": fid, "version": ver, "name": name, "result": "error",
                "note": "; ".join(i["message"] for i in issues)[:200] or "target missing"}
    if session and config.needs_login(target):  # the monitor's test account (D-69)
        target = {**target, "state": session}
    rid = flowstore.add_run(fid, ver, False, clean, flowstore.snapshot(target, APP))
    if job_id:
        flowstore.link_job([rid], job_id)
    async with async_playwright() as pw:
        ok = await flow_cli.run_one(pw, rid)
    r = flowstore.run(rid) or {}
    bad = next((x for x in flowstore.steps(rid) if x["status"] == "FAILED"), None)
    why = (f"step {bad['n']} {bad['action']}: {bad['error'] or bad['actual'] or 'failed'}" if bad
           else "; ".join(r.get("reasons") or []) or "see its steps")
    return {"kind": "flow", "id": fid, "version": ver, "name": name, "flow_run": rid, "note": "" if ok else why[:300],
            "result": "passed" if ok else ("error" if r.get("state") == "error" else "failed")}


def check_result(tests: list[str], row: dict[str, Any] | None, live: bool | None = None) -> dict[str, Any]:
    """A check item's result from runner.main's row and the run folder: state, evidence folder, each test's result."""
    if row is None:
        return {"state": "ERROR", "note": "not checked (login expired or control stream failing: see the log)"}
    res: dict[str, Any] = {}
    folder = Path(row["out"])
    if (folder / "result.json").exists():
        res = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    codes = registry.run_codes(res) if res else {str(r).split(":")[0] for r in row["reasons"]}
    st = "PASSED" if row["ok"] else "ERROR" if any(str(r).startswith("MONITOR_ERROR") for r in row["reasons"]) else "FAILED"
    if (res.get("stats") or {}).get("logged_out"):  # the login expired: could not run, not a stream failure
        st = "ERROR"
    return {"state": st, "run_id": folder.name if folder.is_dir() and folder != config.RUNS else None, "reasons": row["reasons"],
            "note": why_not(st, row, res), "tests": registry.results_for(tests, codes, live),
            "not_selected": (res.get("stats") or {}).get("not_selected", []),
            "start_s": (res.get("stats") or {}).get("start_s"),  # time to first frame; None = never started
            "login_expired": "SESSION_EXPIRED" in row["reasons"]}  # BR-003: later items BLOCKED


def why_not(st: str, row: dict[str, Any], res: dict[str, Any]) -> str:
    """The plain reason of an unsuccessful check item, with the step it stopped at; empty when it passed."""
    if st == "PASSED":
        return ""
    from monitor.detection.rules import Verdict, summary
    from monitor.playback.browser import LOGGED_OUT

    if (res.get("stats") or {}).get("logged_out"):
        return LOGGED_OUT

    stats = res.get("stats") or {}
    step = next((s for s in stats.get("steps") or [] if s.get("status") in ("FAILED", "ERROR")), None)
    at = f" at step {step['action']}" if step else ""
    if st == "ERROR":
        err = row.get("error") or ""
        return f"Monitor error{at} (our browser, not the stream): {row['reasons'][0].partition(':')[2]}" + (f": {err}" if err else "")
    return f"Failed{at}: {summary(Verdict(False, row['reasons'], stats))}"


def where(target: dict[str, Any] | None, d: dict[str, Any]) -> str | None:
    """Why this target may not run under the run's environment and account (D-69); None if it may."""
    if not target:
        return "not in targets.yaml"
    if d.get("project") and config.project_of(target) != d["project"]:  # checked again at run time, never trusted from the save
        return f"{target['name']} is not a target of project {d['project']}"
    if why := streams.play_problem(target):  # checked again before each play (D-93, D-97)
        return f"{target['name']}: {why}"
    env = d.get("environment")
    if env and env["state"] != "active":
        return f"environment {env['name']} is {env['state']}"
    if env and config.env_of(target) != env["name"]:
        return f"{target['name']} is in environment {config.env_of(target)}, not {env['name']}"
    acc = d.get("account")
    if acc and config.needs_login(target):
        if not monitors.safe_session(acc["session_file"]):
            return f"test account {acc['label']} has no usable session file"
        if not (config.ROOT / acc["session_file"]).exists():
            return f"test account {acc['label']} is not logged in (Logins & Test Accounts)"
    return None


def _env(d: dict[str, Any]) -> str:
    return (d.get("environment") or {}).get("name") or "default"


def scope(d: dict[str, Any]) -> str:
    """Where a failure count lives (D-89): project / environment / monitor. Two projects, environments or monitors
    checking the same target never share a count, so one cannot hide or trigger the other's DOWN alert."""
    return f"{d.get('project') or '-'}/{_env(d)}/m{d.get('monitor') or '-'}"


def tests_of(it: dict[str, Any]) -> str:
    return "+".join(sorted(it.get("tests") or [])) or "all"


def flow_key(d: dict[str, Any], fid: int, target: str) -> str:
    """A flow's own failure count (D-87, D-89): per project, environment, monitor, flow and target."""
    return f"flow:{scope(d)}/{fid}/{target}"


def flow_alert(d: dict[str, Any], fid: int, target: str, r: dict[str, Any]) -> None:
    """Count a flow result like a check result: `after` failures in a row alert (as the monitor says), a pass after DOWN
    resolves; our own crash is a monitor error (never DOWN); an expired login is the account's (BR-003)."""
    fr = flowstore.run(int(r["flow_run"])) if r.get("flow_run") else None
    reasons = list((fr or {}).get("reasons") or [])
    if r["result"] == "error":
        v = Verdict(False, [x for x in reasons if x.startswith("MONITOR_ERROR")] or ["MONITOR_ERROR:FlowError"])
    elif r["result"] == "failed":
        v = Verdict(False, reasons or [f"FLOW_FAILED: {r['name']}: {r.get('note') or 'a step failed'}"])
    else:
        v = Verdict(True)
    out = config.RUNS / fr["run_id"] if fr and fr.get("run_id") else config.RUNS
    count(d, flow_key(d, fid, target), v, out, f"flow {r['name']} on {target}")


def account_key(d: dict[str, Any]) -> str:
    return f"account:{d.get('project') or '-'}/{_env(d)}"


def count(d: dict[str, Any], key: str, v: Any, out: Path, label: str, legacy: str | None = None) -> None:
    """Count one item's result under its own key (D-89). An expired login is one incident of the project's account in
    that environment (BR-003), never a failure of the title or channel; a real pass also resolves that incident."""
    acc, who = account_key(d), f"login for {d.get('project') or '-'}"
    if "SESSION_EXPIRED" in v.reasons:
        state.update_state(acc, v, out, *alert_rules(d), label=who, legacy="account")
        return
    state.update_state(key, v, out, *alert_rules(d), label=label, legacy=legacy)
    if v.ok:
        state.update_state(acc, v, out, *alert_rules(d), label=who, legacy="account")


def alert_rules(d: dict[str, Any]) -> tuple[bool, int, bool]:
    """The monitor's alert settings as saved with the run: Slack on, alert after N failures in a row, recovery message."""
    a = d.get("alerts") or {}
    return bool(a.get("slack")), int(a.get("after") or 2), bool(a.get("recovery", True))


def session_of(d: dict[str, Any]) -> str | None:
    return (d.get("account") or {}).get("session_file")


async def run_title(it: dict[str, Any], d: dict[str, Any]) -> dict[str, Any]:
    """One catalogue title (D-75), played like a sweep item but every cycle (never skipped as 'already checked'),
    with only the selected tests that apply to it (a Live TV test on a movie is NOT_APPLICABLE). No retry (BR-001);
    alerts as the monitor says, after 2 failed runs in a row of that title."""
    from playwright.async_api import async_playwright

    from monitor import state, sweep, titles

    hit = titles.find(it["id"])
    if not hit:
        return {"state": "ERROR", "note": f"title {it['id']} is no longer in the catalogue (reloaded since it was picked)"}
    row, base = hit
    if why := where(base, d):
        return {"state": "ERROR", "note": why, "title": row["title"]}
    if not row["playable"]:
        return {"state": "ERROR", "note": f"{row['title']}: {row['why']}", "title": row["title"]}
    live = row["type"] == "live"
    want = registry.codes_for(it.get("tests") or [], live)
    if not want:
        return {"state": "ERROR", "note": "none of the selected tests apply to this title", "title": row["title"],
                "tests": registry.results_for(it.get("tests") or [], set(), live)}
    if session := session_of(d):
        base = {**base, "state": session}
    if not (config.ROOT / config.state_path(base)).exists():
        return {"state": "ERROR", "note": f"no login file for {base['name']}: log in first (Logins & Test Accounts)", "title": row["title"]}
    window = d.get("window_s") or ((base.get("window_s") or 25) if live else sweep.WINDOW_S)
    async with async_playwright() as pw:
        v, out, notice = await sweep.check_item(pw, base, row, want, live, window, prefix="title")
    result, reason = sweep.classify(v, notice)
    if out:
        sweep.tidy(out, result)
        count(d, f"title:{scope(d)}/{row['id']}/{tests_of(it)}", v, out, row["title"], legacy=f"title-{row['id']}")
    res: dict[str, Any] = {}
    if out and (out / "result.json").exists():
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    codes = registry.run_codes(res) if res else {str(r).split(":")[0] for r in v.reasons}
    st = {"PASS": "PASSED", "FAIL": "FAILED", "NOT_AVAILABLE": "FAILED"}.get(result, "ERROR")
    if v.stats.get("logged_out"):
        from monitor.playback.browser import LOGGED_OUT
        st, reason = "ERROR", LOGGED_OUT  # our login, not the title: could not run
    return {"state": st, "title": row["title"], "run_id": out.name if out else None, "reasons": v.reasons,
            "note": "" if st == "PASSED" else reason, "tests": registry.results_for(it.get("tests") or [], codes, live),
            "login_expired": "SESSION_EXPIRED" in v.reasons}


async def run_search(it: dict[str, Any], d: dict[str, Any]) -> dict[str, Any]:
    """One typed name (D-76): search for it, open the matching result, play, judge only the selected tests that apply.
    A failure before playback (not found, ambiguous, needs a subscription ...) is FAILED with its stage, and the
    tests are NOT_RUN. No retry (BR-001); alerts as the monitor says, after N failed runs in a row of that entry."""
    from playwright.async_api import async_playwright

    from monitor import search, sweep
    from monitor.detection.rules import Verdict
    from monitor.playback import browser

    base = next((t for t in config.load_targets() if t["name"] == it.get("target")), None)
    name = it["name"]
    if why := where(base, d):
        return {"state": "ERROR", "note": why, "title": name}
    hint = {"live": True, "any": None}.get(it.get("type") or "any", False)  # movie / series / episode: VOD
    tests = it.get("tests") or []
    if not registry.codes_for(tests, hint):
        return {"state": "ERROR", "note": "none of the selected tests apply to this entry", "title": name}
    if session := session_of(d):
        base = {**base, "state": session}  # type: ignore[dict-item]
    if not (config.ROOT / config.state_path(base)).exists():  # type: ignore[arg-type]
        return {"state": "ERROR", "note": f"no login file for {base['name']}: log in first (Logins & Test Accounts)", "title": name}  # type: ignore[index]
    window = d.get("window_s") or ((base.get("window_s") or 25) if hint else sweep.WINDOW_S)  # type: ignore[union-attr]
    target = search.target_for(base, it, bool(hint), window)  # type: ignore[arg-type]
    want = registry.codes_for(tests, hint)
    async with async_playwright() as pw:
        try:
            v, out = await browser.check_once(pw, target, want=want)
        except Exception as e:  # monitor-side crash: never a verdict on the content
            v, out = Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"]), getattr(e, "run_folder", None)  # never an older run's folder
    found = v.stats.get("search") or {}
    live = bool(target["live"])  # find_content sets it when the picked card says live
    stage = next((r for r in v.reasons if r in search.STAGES), None)
    if out:
        sweep.tidy(out, "PASS" if v.ok else "FAIL")
        count(d, f"search:{scope(d)}/{target['name']}/{tests_of(it)}", v, out, name, legacy=target["name"])
    row = {"title": name, "run_id": out.name if out else None, "reasons": v.reasons, "found": found.get("picked"),
           "method": found.get("method"), "login_expired": "SESSION_EXPIRED" in v.reasons}
    if stage:
        return {**row, "state": "FAILED", "stage": stage, "note": f"{search.STAGES[stage]}: {v.stats.get('journey', '')}",
                "tests": {t: "NOT_RUN" for t in tests}}
    if any(r.startswith("MONITOR_ERROR") for r in v.reasons):
        return {**row, "state": "ERROR", "note": "monitor error: " + v.reasons[0].partition(":")[2], "tests": {t: "NOT_RUN" for t in tests}}
    res: dict[str, Any] = {}
    if out and (out / "result.json").exists():
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    codes = registry.run_codes(res) if res else {str(r).split(":")[0] for r in v.reasons}
    _, reason = sweep.classify(v, False)
    return {**row, "state": "PASSED" if v.ok else "FAILED", "stage": None if v.ok else "PLAYBACK",
            "note": "" if v.ok else f"Playback failed: {reason}", "tests": registry.results_for(tests, codes, live)}


async def run_item(it: dict[str, Any], d: dict[str, Any], job_id: int | None, progress: Any = None) -> dict[str, Any]:
    if it["kind"] == "check":
        from monitor import runner

        target = next((t for t in config.load_targets() if t["name"] == it["target"]), None)
        if why := where(target, d):
            return {"state": "ERROR", "note": why}
        live = bool(target.get("live"))  # type: ignore[union-attr]
        want = registry.codes_for(it.get("tests") or [], live)
        if not want:
            return {"state": "ERROR", "note": "no selected test applies to this target",
                    "tests": registry.results_for(it.get("tests") or [], set(), live)}
        rows: list[dict[str, Any]] = []
        slack, after, recovery = alert_rules(d)
        keys = lambda t: (f"check:{scope(d)}/{t['name']}/{tests_of(it)}", account_key(d))  # noqa: E731
        await runner.main([it["target"]], slack, want, d.get("window_s"), rows, session_of(d), after, recovery, keys)
        return check_result(it["tests"], rows[0] if rows else None, live)
    if it["kind"] == "flow":
        pub = flowstore.published(int(it["flow"]))
        if not pub:
            return {"state": "ERROR", "note": f"flow {it['flow']} has no published version"}
        target = next((t for t in config.load_targets() if t["name"] == pub["definition"].get("target")), None)
        if why := where(target, d):
            return {"state": "ERROR", "note": why}
        r = await run_flow(int(it["flow"]), pub["version"], job_id, session_of(d))
        flow_alert(d, int(it["flow"]), target["name"], r)  # type: ignore[index]
        return {"state": {"passed": "PASSED", "failed": "FAILED"}.get(r["result"], "ERROR"), "name": r["name"],
                "flow_run": r.get("flow_run"), "note": r.get("note", "")}
    if it["kind"] == "search":
        return await run_search(it, d)
    if it["kind"] == "title":
        return await run_title(it, d)
    if it["kind"] == "sweep":
        from monitor import sweep

        limit = int(it.get("limit", 0))
        if not 1 <= limit <= 200:  # CLAUDE.md Safety 5
            return {"state": "ERROR", "note": "a catalogue batch is 1 to 200 titles"}
        if why := where(next((t for t in config.load_targets() if t["name"] == sweep.TARGET), None), d):
            return {"state": "ERROR", "note": f"catalogue sweep: {why}"}
        bad = await sweep.main(limit, tuple(it.get("types") or sweep.TYPES), bool(it.get("again")),  # chosen on the Run screen (D-102)
                               **({"progress": progress} if progress else {}))
        return {"state": "PASSED" if not bad else "FAILED", "note": "each title's result: Catalogue page, Last check column"}
    return {"state": "ERROR", "note": f"unknown item kind {it['kind']!r}"}


def name_of(it: dict[str, Any], targets: list[dict[str, Any]] = ()) -> dict[str, Any]:  # type: ignore[assignment]
    """The name the Run screen shows, also while the item still waits: a catalogue title's name, a target's `title`
    from targets.yaml (aha (staging) · Tv9 Telugu, not myplex-stag). Nothing else changes name."""
    if it["kind"] == "sweep":  # plain words on the screen, never "sweep"
        kinds = {"movie": "movies", "tvEpisode": "episodes", "trailer": "trailers", "shortVideo": "short videos",
                 "microDrama": "micro-dramas", "story": "stories"}
        what = " + ".join(kinds.get(k, k) for k in it.get("types") or ("movie", "tvEpisode", "trailer", "shortVideo"))
        how = "never checked first, then the oldest" if it.get("again") else "only ones never checked"
        return {"name": f"Checking up to {it.get('limit')} {what} one by one ({how})"}
    if it["kind"] == "check":
        t = next((t for t in targets if t["name"] == it.get("target")), None)
        return {"name": t["title"]} if t and t.get("title") else {}
    if it["kind"] != "title":
        return {}
    from monitor import titles

    hit = titles.find(str(it["id"]))
    return {"title": hit[0]["title"]} if hit else {}


def final_state(items: list[dict[str, Any]]) -> str:
    states = [i["state"] for i in items]
    if all(s == "PASSED" for s in states):
        return "passed"
    if "CANCELLED" in states and not {"FAILED", "ERROR"} & set(states):
        return "cancelled"
    if "FAILED" not in states and "ERROR" in states:  # only our side broke: could not run, not a stream failure
        return "error"
    return "failed"


PARALLEL = 4  # most items playing at once, each in its own Chrome (D-108); PARALLEL=1 in .env plays one at a time


def streams_allowed(project: dict[str, Any], d: dict[str, Any]) -> int:
    """Items of this run that may play at once on the platform: the run's environment's own limit if it has one
    (D-128), else 1 for production (D-126: one stream until the platform team agrees to more), else the project's
    streams_at_once (D-109)."""
    env = d.get("environment") or {}
    if env.get("streams_at_once"):
        return int(env["streams_at_once"])
    return 1 if env.get("name") == "production" else int(project.get("streams_at_once") or 1)


def lanes(items: list[dict[str, Any]], targets: list[dict[str, Any]], allowed: int = 1) -> int:
    """How many items of a run play at once. A run of nothing but checks of our own test or lab streams: up to PARALLEL
    (D-108). Any other run (a platform target, title, search, flow or catalogue batch): up to `allowed`, the project's
    streams_at_once, 1 unless the platform team agreed in writing (Safety 4, D-109). A catalogue batch still plays its
    own titles one after another."""
    from monitor.detection.media import linux_capture

    if linux_capture():  # shortcut: Docker records one shared screen and sound card, so parallel clips would mix; give each lane its own Xvfb display + sound sink to lift this
        return 1
    src = {t["name"]: t.get("source") for t in targets}
    phone = {t["name"] for t in targets if t.get("device") == "android"}
    if any(it.get("target") in phone for it in items):  # shortcut: one emulator plays one stream; the devices pool (M4) lifts this
        return 1
    ours = all(it["kind"] == "check" and src.get(it.get("target")) in ("test", "lab") for it in items)
    try:
        most = int(os.getenv("PARALLEL") or PARALLEL)
    except ValueError:  # a typo in .env must not stop every run
        most = PARALLEL
    return max(1, min(most, PARALLEL, len(items), PARALLEL if ours else allowed))


async def run(rid: int) -> bool:
    from monitor.playback import browser

    r = monitors.run(rid)
    if not r or r["state"] != "queued":
        print(f"monitor run {rid}: not queued, skipped")
        return True
    project = flowstore.project(r["project"])
    if not project or project["state"] != "active":
        monitors.update_run(rid, state="error", ended_at=monitors._now(),
                            results={"items": [], "note": f"project {r['project']} is not active"})
        return False
    if pause.is_paused(r["project"]):  # paused after it was queued (D-68)
        monitors.update_run(rid, state="cancelled", ended_at=monitors._now(),
                            results={"items": [], "note": f"project {r['project']} is paused"})
        return True
    d = {**r["definition"], "project": r["project"], "monitor": r["monitor_id"]}
    targets = config.load_targets()
    out: list[dict[str, Any]] = [{"n": n, "kind": it["kind"], "item": it, "state": "QUEUED", **name_of(it, targets)} for n, it in enumerate(d["items"], 1)]
    from monitor import livewatch

    free = max(1, streams_allowed(project, d) - livewatch.active(r["project"]))  # a Live Watcher plays one (D-119)
    many = lanes(d["items"], targets, free)
    monitors.update_run(rid, state="running", started_at=monitors._now(), results={"items": out})
    print(f"monitor run {rid}: {r['name']} ({len(out)} items, group {d.get('group')}, {many} at a time)", flush=True)
    seen: dict[str, Any] = {"stopped_by": None, "expired": False}
    todo = iter(out)  # one shared list: a free lane takes the next item, so no item plays twice

    async def play(row: dict[str, Any], lane: int) -> None:
        it = row["item"]
        if config.PAUSE_FILE.exists():
            row.update(state="CANCELLED", note="paused (kill switch)")
        elif seen["expired"]:  # BR-003: one account incident, not one failure per title
            row.update(state="BLOCKED", note="the login expired on an earlier item: log in again")
        elif seen["stopped_by"]:
            row.update(state="BLOCKED", note=f"item {seen['stopped_by']} failed and is set to stop the run")
        else:
            row.update(state="RUNNING", at=time.strftime("%H:%M:%S"), **({"chrome": lane} if many > 1 else {}))  # at: when it started (the screen)
            monitors.update_run(rid, results={"items": out})
            if config.LOCK_FILE.exists():
                config.LOCK_FILE.touch()  # a 50-title round outlives the 30-min stale-lock rule: keep the lock fresh
            t0 = time.monotonic()
            try:
                def told(p: dict[str, Any]) -> None:  # a title check: how many done / left, on the Run screen
                    row["progress"] = p
                    monitors.update_run(rid, results={"items": out})
                row.update(await run_item(it, d, r["job_id"], **({"progress": told} if it["kind"] == "sweep" else {})))
            except Exception as e:  # our side broke on this item: logged, never retried (BR-001), the others go on
                row.update(state="ERROR", note=f"Monitor error (our side, not the stream): {type(e).__name__}: {e}"[:300])
            row["took_s"] = round(time.monotonic() - t0, 1)
            seen["expired"] = seen["expired"] or bool(row.pop("login_expired", False))
            if row["state"] in ("FAILED", "ERROR") and it.get("on_fail", "stop") == "stop":
                seen["stopped_by"] = seen["stopped_by"] or row["n"]
        monitors.update_run(rid, results={"items": out})
        took = f" · took {row['took_s']} s" if "took_s" in row else ""
        first = f" · first frame {row['start_s']} s" if row.get("start_s") is not None else ""
        why = f" · {row['note']}" if row.get("note") else ""
        who = f"[Chrome {lane}] " if many > 1 else ""
        print(f"  {who}{row['n']}. {it['kind']} {it.get('name') or it.get('target') or it.get('flow') or it.get('id') or it.get('limit')}: "
              f"{row['state']}{took}{first}{why}", flush=True)

    async def lane(k: int) -> None:
        browser.LANE.set(k)  # this task's Chrome number: the Devices page shows its picture
        async with browser.reuse():  # this lane's own Chrome, shared by its items, fresh context each (D-78)
            for row in todo:
                await play(row, k)

    await asyncio.gather(*(lane(k) for k in range(1, many + 1)))
    final = final_state(out)
    monitors.update_run(rid, state=final, ended_at=monitors._now(), results={"items": out})
    print(f"monitor run {rid}: {final.upper()}", flush=True)
    return final == "passed"


def cli() -> None:
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=int, required=True, help="monitor run id")
    a = ap.parse_args()
    if config.PAUSE_FILE.exists():
        print("Paused (runs/PAUSE exists). Nothing run.")
        sys.exit(0)
    if not state.acquire_lock():
        print("Another check is running. Exiting.")
        sys.exit(0)
    try:
        sys.exit(0 if asyncio.run(run(a.run)) else 1)
    finally:
        config.LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    cli()
