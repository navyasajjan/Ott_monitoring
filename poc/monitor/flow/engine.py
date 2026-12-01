"""The flow engine: runs ordered steps, each an action from ACTIONS, and records one row per step.
A failed step stops the flow: later steps are BLOCKED, not FAILED (ui.md §10). No step is ever retried
here (BR-001). The built-in "Play target" flow (playback/browser.py PLAY_TARGET) is what check.py runs."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

Handler = Callable[[Any, dict[str, Any]], Awaitable[Any]]

ACTIONS: dict[str, Handler] = {}


def action(name: str) -> Callable[[Handler], Handler]:
    """Register a handler(ctx, params) under an action id."""
    def add(fn: Handler) -> Handler:
        if name in ACTIONS:
            raise ValueError(f"action {name!r} registered twice")
        ACTIONS[name] = fn
        return fn
    return add


async def run_steps(ctx: Any, steps: list[dict[str, Any]], records: list[dict[str, Any]],
                    clock: Callable[[], float]) -> BaseException | None:
    """Run steps in order, appending one record each to `records` (kept even if the caller crashes).
    Returns the error of the step that failed, or None; the caller decides whether to raise it."""
    error: BaseException | None = None
    for n, st in enumerate(steps, 1):
        rec: dict[str, Any] = {"n": n, "id": st.get("id", f"s{n}"), "action": st["action"]}
        records.append(rec)
        if error is not None:
            rec["status"] = "BLOCKED"
            continue
        rec["start_s"] = clock()
        try:
            handler = ACTIONS.get(st["action"])
            if handler is None:
                raise KeyError(f"unknown action {st['action']!r}")
            await handler(ctx, st.get("params") or {})
            rec["status"] = "PASSED"
        except Exception as e:  # noqa: BLE001  # recorded, then handed back: the caller keeps its own crash handling
            rec["status"], rec["error"], error = "FAILED", f"{type(e).__name__}: {e}"[:200], e
        rec["end_s"] = clock()
    return error
