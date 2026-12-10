"""The worker (backend B2): takes queued jobs one at a time and runs the same check.py / sweep.py commands
as the terminal (D-48), so the checking rules stay check.py's and sweep.py's own. It waits while the kill
switch (runs/PAUSE) is on or another check (cron, terminal) holds the lock. Stop ends the whole process tree.

Run:  python worker.py   (from poc/, next to the dashboard). It also starts the scheduler (monitor/scheduler.py) on its own
thread, so slots are queued on time while a check plays (D-86); SCHEDULER=0 if the scheduler runs as its own process.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys
import time
from typing import Any

import psycopg
from psycopg import Error as DbError

from monitor import config, db, flowstore, jobqueue, monitors, pause, procs, scheduler, state, sweep
from monitor.detection.media import linux_capture

POLL_S = 2  # how often an idle worker looks for a new job
STUCK_S = 1800  # a runner with no output this long is stuck: aborted so it cannot hold the queue forever (D-73)


def command(kind: str, args: dict[str, Any]) -> list[list[str]]:
    """The exact terminal commands (README), run one after another. Flows are flow run ids (flow.py validates
    each again before it runs); a monitor run checks its targets against targets.yaml again (runmonitor.py)."""
    if kind in ("live", "sweep"):  # queued from one project: refuse if the catalogue target is not that project's
        t = next((t for t in config.load_targets() if t["name"] == sweep.TARGET), None)
        if not t or args.get("project") != config.project_of(t):
            raise ValueError(f"{sweep.TARGET} is not a target of project {args.get('project')}")
    if kind == "live":
        return [[sys.executable, "-m", "monitor.cli.check", "--target", sweep.TARGET, "--no-alert"]]
    if kind == "sweep":
        return [[sys.executable, "-m", "monitor.cli.sweep", "--limit", str(int(args["limit"]))]]
    if kind == "flow":  # trial runs of a test flow
        flows = [int(i) for i in args.get("flow_runs") or []]
        if not flows:
            raise ValueError("nothing to run")
        return [[sys.executable, "-m", "monitor.cli.flow", *[x for i in flows for x in ("--run", str(i))]]]
    if kind == "login":  # a person types the OTP in the visible window; the job ends when they close it (D-40)
        name = str(args["target"])
        if name not in {t["name"] for t in config.load_targets()}:
            raise ValueError(f"not in targets.yaml: {name}")
        return [[sys.executable, "-m", "monitor.cli.check", "--login", name]]
    if kind == "monitor":
        return [[sys.executable, "-m", "monitor.cli.runmonitor", "--run", str(int(args["monitor_run"]))]]
    if kind == "funtest":  # functional testing (D-134): one Discover or test run
        return [[sys.executable, "-m", "funtest.cli", "--run", str(int(args["run"]))]]
    if kind == "catalogue":  # Get latest (D-117): reads the platform's title lists, never plays
        project = str(args["project"])
        if not re.fullmatch(r"[a-z0-9-]{1,40}", project):
            raise ValueError(f"bad project {project!r}")
        return [[sys.executable, "-m", "monitor.cli.catalogue", "--project", project]]
    raise ValueError(f"unknown job kind {kind!r}")


def child_env(kind: str) -> dict[str, str]:
    """A run's environment. Chrome is hidden unless HEADLESS=0 is set: a visible window can be closed by hand, which
    ends the check as a monitor error (audit 2026-12-04, #6). Login always shows its window (the OTP is typed there)."""
    # Docker records the Xvfb screen (D-80): a hidden Chrome would leave every clip blank, so it shows there
    hidden = {} if kind == "login" else {"HEADLESS": os.environ.get("HEADLESS", "0" if linux_capture() else "1")}
    return {**os.environ, "PYTHONUNBUFFERED": "1", **hidden}


def job_project(job: dict[str, Any]) -> str | None:
    """The project a job would run on (for the per-project pause, D-68)."""
    a = job["args"]
    if job["kind"] == "monitor":
        r = monitors.run(int(a["monitor_run"]))
        return r["project"] if r else None
    if job["kind"] == "flow":
        fr = flowstore.run(int((a.get("flow_runs") or [0])[0]))
        f = flowstore.get(fr["flow_id"]) if fr else None
        return f["project"] if f else None
    if job["kind"] in ("catalogue", "funtest"):
        return str(a["project"])
    name = a.get("target") if job["kind"] == "login" else sweep.TARGET  # live and sweep check aha
    t = next((t for t in config.load_targets() if t["name"] == name), None)
    return config.project_of(t) if t else None


def log_path(jid: int) -> Any:
    return config.RUNS / "jobs" / f"{jid}.log"


def owner_path(jid: int) -> Any:
    """Which process runs this job ('<pid> <start time>'), so a restarted worker can find its own orphan (D-73)."""
    return config.RUNS / "jobs" / f"{jid}.pid"


def end_orphans(jids: list[int]) -> int:
    """At worker start: a runner of a job cut off by the last worker stop may still be playing (on Windows a child
    outlives its parent). End it with its own children only if it is provably that runner: same pid AND same start
    time. Never any other process. Its lock is then free (its owner has ended). Returns how many were ended."""
    n = 0
    for jid in jids:
        f = owner_path(jid)
        owner = f.read_text(encoding="utf-8").strip() if f.exists() else ""
        if procs.running(owner):
            procs.kill_tree(int(owner.split()[0]))
            n += 1
        f.unlink(missing_ok=True)
    return n


def busy() -> str | None:
    """Why no job may start now, or None."""
    if (config.RUNS / "PAUSE").exists():
        return "paused"
    if state.lock_held(config.RUNS / ".lock"):  # not config.LOCK_FILE: tests point RUNS elsewhere
        return "another check holds the lock"
    return None


def kill(proc: subprocess.Popen[bytes]) -> None:
    """The whole tree: check.py's Chrome too. Then free the lock it could not remove itself."""
    procs.kill_tree(proc.pid)  # already gone is fine
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:  # a tree that ignores SIGTERM must not crash the worker
        if os.name != "nt":
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, 9)
        proc.kill()
        proc.wait(timeout=15)
    lock = config.RUNS / ".lock"
    if procs.running(lock.read_text(encoding="utf-8").strip() if lock.exists() else "") is not True:
        lock.unlink(missing_ok=True)  # it was this runner's (now ended); never a lock whose owner still runs


_unfinished: set[int] = set()  # jobs whose end could not be written (database away at that moment)
UNFINISHED = "the database was away when this job ended; its result is in the run folder and the job log"


def finish_unfinished() -> None:
    """Once the database answers again: a job whose end could not be written is closed (aborted, with the reason), not
    left 'running' until the next worker restart. Never re-run (BR-001)."""
    for jid in sorted(_unfinished):
        if (jobqueue.get(jid) or {}).get("state") == "running":
            jobqueue.finish(jid, "aborted", note=UNFINISHED)
        _unfinished.discard(jid)


def run_next() -> bool:
    """Run one queued job to its end. False if there was nothing to run (or not allowed now)."""
    if busy():
        return False
    job = jobqueue.claim()
    if not job:
        return False
    try:
        return _run(job)
    except Exception as e:  # claimed but never finished: never left 'running' with no process behind it
        if isinstance(e, DbError):
            _unfinished.add(job["id"])  # closed by finish_unfinished when the database is back
        own = owner_path(job["id"])
        with contextlib.suppress(Exception):
            if own.exists():  # its runner already started: end it too (Ctrl-C keeps the orphan path at restart)
                procs.kill_tree(int(own.read_text(encoding="utf-8").split()[0]))
                own.unlink(missing_ok=True)
            if (jobqueue.get(job["id"]) or {}).get("state") == "running":
                jobqueue.finish(job["id"], "failed", note=f"worker error: {type(e).__name__}"[:200])
        raise


def _run(job: dict[str, Any]) -> bool:
    proj = job_project(job)
    if proj and pause.is_paused(proj):  # paused (or pause state unknown) since it was queued: never run it (D-68)
        jobqueue.finish(job["id"], "cancelled", note=f"project {proj} is paused or not active")
        return True
    try:
        cmds = command(job["kind"], job["args"])
        if cmds and isinstance(cmds[0], str):  # one command given as a plain list (tests)
            cmds = [cmds]  # type: ignore[list-item]
    except (KeyError, ValueError) as e:
        jobqueue.finish(job["id"], "failed", note=str(e)[:200])
        return True
    log = log_path(job["id"])
    log.parent.mkdir(parents=True, exist_ok=True)
    code = 0
    for cmd in cmds:
        with log.open("ab") as out:  # the child keeps its own copy of the handle
            proc = subprocess.Popen(cmd, cwd=config.ROOT, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    env=child_env(job["kind"]), start_new_session=os.name != "nt")
        owner_path(job["id"]).write_text(f"{proc.pid} {procs.ident(proc.pid)}", encoding="utf-8")
        size, moved = -1, time.time()
        while proc.poll() is None:
            time.sleep(1)
            now_size = log.stat().st_size
            if now_size != size:
                size, moved = now_size, time.time()
            elif time.time() - moved > STUCK_S:  # no output for 30 min: stuck, never holds the queue forever
                kill(proc)
                jobqueue.finish(job["id"], "aborted", proc.returncode, f"stuck: no output for {STUCK_S // 60} min")
                owner_path(job["id"]).unlink(missing_ok=True)
                return True
            try:
                jobqueue.beat()
                stop = jobqueue.cancel_wanted(job["id"])
            except DbError:  # database gone for a moment: let the check finish, it does not need the database
                continue
            if stop:  # Aborting until the tree is gone and the lock is free, then aborted (D-72)
                kill(proc)
                jobqueue.finish(job["id"], "aborted", proc.returncode, "aborted by hand")
                owner_path(job["id"]).unlink(missing_ok=True)
                return True
        code = code or proc.returncode
    owner_path(job["id"]).unlink(missing_ok=True)
    jobqueue.finish(job["id"], "done", code)
    return True


WORKER_LOCK = 8689  # Postgres advisory lock id: held for the worker's whole life (D-89)


def only_worker() -> Any:
    """The one worker: a session lock on its own connection, released when the process ends (crash included). None if
    another worker holds it: a second worker would end the first's running jobs as 'orphans' (main below) and play a
    second stream at once (Safety 4). Keep the returned connection open."""
    con = psycopg.connect(db.url(), autocommit=True, connect_timeout=3)
    if con.execute("SELECT pg_try_advisory_lock(%s)", (WORKER_LOCK,)).fetchone()[0]:
        return con
    con.close()
    return None


def keep_only_worker(hold: Any) -> Any:
    """The lock dies with its connection (Postgres restart): take it again, or stop if another worker got it first.
    Asked between jobs. Raises DbError while the database is down (the loop waits and asks again)."""
    with contextlib.suppress(DbError):
        hold.execute("SELECT 1")
        return hold
    with contextlib.suppress(Exception):
        hold.close()
    if (again := only_worker()) is None:
        sys.exit("another worker took over while the database was away: this one stops (Safety 4)")
    return again


def health() -> int:
    """`python worker.py --health` for Docker (D-99): 0 if the worker checked in within WORKER_STALE_S, else 1."""
    from api.app import WORKER_STALE_S

    try:
        seen = jobqueue.worker_seen_s()
    except Exception:  # noqa: BLE001  # database down: the worker cannot work either
        return 1
    return 0 if seen is not None and seen < WORKER_STALE_S else 1


def main() -> None:
    if "--health" in sys.argv:
        sys.exit(health())
    config.RUNS.mkdir(exist_ok=True)
    from monitor import logfile

    logfile.tee("worker")  # runs/logs/worker-YYYY-MM-DD.log (D-120)
    hold = only_worker()  # kept open: the lock lives as long as this connection
    if hold is None:
        sys.exit("another worker is already running: this one stops (one job at a time, Safety 4)")
    cut = [j["id"] for j in jobqueue.recent(200) if j["state"] == "running"]
    if k := end_orphans(cut):
        print(f"{k} runner(s) left over from the last worker stop were ended (their own Chrome only)", flush=True)
    if n := jobqueue.lost():
        print(f"{n} job(s) were cut off by the last worker stop: marked aborted, not re-run", flush=True)
    if os.getenv("SCHEDULER", "1") != "0":  # SCHEDULER=0: the scheduler runs as its own process (python -m monitor.scheduler)
        scheduler.start()
    print("worker ready: one job at a time", flush=True)
    cleaned = 0.0
    manager: subprocess.Popen[bytes] | None = None  # the Live Watcher's watch manager (D-121), restarted if it dies
    manager_at = 0.0
    while True:
        try:
            hold = keep_only_worker(hold)
            jobqueue.beat()
            finish_unfinished()
            monitors.settle()  # no run stays Running or Waiting after its job ended (crash, stop, cancel)
            if (os.getenv("LIVE_WATCH_MANAGER", "1") != "0" and (manager is None or manager.poll() is not None)
                    and time.time() - manager_at > 60):  # at most once a minute (one already running elsewhere ends at once)
                manager_at = time.time()
                if manager is not None:
                    print(f"watch manager ended ({manager.returncode}): starting it again", flush=True)
                manager = subprocess.Popen([sys.executable, "-m", "monitor.cli.livewatch", "--plan"], cwd=config.ROOT,
                                           env=child_env("livewatch"), start_new_session=os.name != "nt")
            if time.time() - cleaned > 86400:  # auto-clean once a day (D-120): old videos, logs, per-minute numbers
                cleaned = time.time()
                try:
                    from monitor import cleanup
                    print(f"auto-clean: {cleanup.run()}", flush=True)
                except Exception as e:  # noqa: BLE001  # cleaning must never stop the worker
                    print(f"auto-clean failed: {type(e).__name__}: {e}", flush=True)
            if not run_next():
                time.sleep(POLL_S)
        except DbError as e:  # Postgres down: wait for it, don't crash
            print(f"database not reachable ({type(e).__name__}); retrying in 10 s", flush=True)
            time.sleep(10)


if __name__ == "__main__":
    main()
