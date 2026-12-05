"""The scheduler (D-86): decides WHEN monitor runs are due and queues them; the worker only runs what is queued.

It ticks every TICK_S seconds on its own thread (or as its own process: `python -m monitor.scheduler`), so a slot is
queued on time even while a long check plays. Several schedulers may run: monitors.tick() holds an advisory lock and a
slot can be queued once (unique index), so nothing is queued twice. The kill switch and paused projects queue nothing.
"""

from __future__ import annotations

import contextlib
import threading

from psycopg import Error as DbError

from monitor import config, monitors

TICK_S = 15  # a slot is queued at most this late (plus the tick's own time)


def tick_once() -> list[int]:
    """Queue due monitor runs now. A bad monitor row is logged and never stops the scheduler."""
    if config.PAUSE_FILE.exists():
        return []  # paused: no new scheduled runs pile up
    try:
        made = monitors.tick()
    except DbError:
        raise
    except Exception as e:  # a bad monitor row must not stop the schedule of the others
        print(f"scheduler: {type(e).__name__}: {e}", flush=True)
        return []
    for rid in made:
        print(f"scheduled monitor run {rid}", flush=True)
    return made


def loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            tick_once()
        except DbError as e:  # Postgres down: try again next tick
            print(f"scheduler: database not reachable ({type(e).__name__})", flush=True)
        stop.wait(TICK_S)


def start() -> threading.Event:
    """Run the scheduler on a daemon thread; set the returned event to stop it."""
    stop = threading.Event()
    threading.Thread(target=loop, args=(stop,), name="scheduler", daemon=True).start()
    return stop


if __name__ == "__main__":
    config.RUNS.mkdir(exist_ok=True)
    print("scheduler ready", flush=True)
    with contextlib.suppress(KeyboardInterrupt):
        loop(threading.Event())
