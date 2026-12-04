"""The flow engine: runs ordered steps, each an action from ACTIONS, and records one row per step.

A step can be skipped by `when` (sN.passed / sN.failed), limited by `timeout_s`, and on failure either stop the
flow (`on_fail: stop`, later steps BLOCKED, not FAILED: ui.md §10) or let it go on (`continue`). An action
reports an assertion with StepFailed(expected, actual) and "can't tell" with NotTested; any other error fails
its step with the error text. Nothing is ever retried here (BR-001). The built-in "Play target" flow
(playback/browser.py PLAY_TARGET) is what check.py runs; user-made flows run on the same engine (D-54, D-56).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel

from monitor.evidence import scrub

Handler = Callable[[Any, dict[str, Any]], Awaitable[Any]]

ACTIONS: dict[str, Handler] = {}
SPECS: dict[str, dict[str, Any]] = {}  # what the builder and the validator know about each action

ALL_KINDS = ("page", "hls", "dash")


class StepFailed(Exception):
    """An assertion did not hold: what was expected and what was seen."""

    def __init__(self, message: str, expected: str = "", actual: str = "") -> None:
        super().__init__(message)
        self.expected, self.actual = expected, actual


class JourneyFailed(StepFailed):
    """The viewer could not get to playback (not found in search, needs a subscription ...): a result with its own
    code, not a monitor error (D-76)."""

    def __init__(self, code: str, message: str, expected: str = "", actual: str = "") -> None:
        super().__init__(message, expected, actual)
        self.code = code


class NotTested(Exception):
    """The step could not tell (e.g. no subtitle track to check): not a failure, never a pass."""


class NoParams(BaseModel):
    model_config = {"extra": "forbid"}


def action(name: str, *, title: str = "", group: str = "Internal", params: type[BaseModel] = NoParams,
           kinds: tuple[str, ...] = ALL_KINDS, needs: tuple[str, ...] = (), gives: tuple[str, ...] = (),
           asserts: bool = False, public: bool = False, evidence: tuple[str, ...] = (), note: str = "",
           ) -> Callable[[Handler], Handler]:
    """Register a handler(ctx, params). `public` actions are offered in the builder. `needs` / `gives` are
    states such as "page" (a page is open) and "playing" (video has played), checked by the validator."""
    def add(fn: Handler) -> Handler:
        if name in ACTIONS:
            raise ValueError(f"action {name!r} registered twice")
        ACTIONS[name] = fn
        SPECS[name] = {"id": name, "title": title or name.replace("_", " ").capitalize(), "group": group,
                       "params": params, "kinds": kinds, "needs": needs, "gives": gives, "asserts": asserts,
                       "public": public, "evidence": evidence, "note": note or (fn.__doc__ or "").strip().split("\n")[0]}
        return fn
    return add


def _short(x: Any) -> str:
    return scrub(str(x))[:300]  # errors reach result.json, the DB and run notes: no query strings (Safety 8)


async def run_steps(ctx: Any, steps: list[dict[str, Any]], records: list[dict[str, Any]],
                    clock: Callable[[], float]) -> BaseException | None:
    """Run steps in order, appending one record each to `records` (kept even if the caller crashes).
    Returns the error of the first step that failed, or None; the caller decides whether to raise it."""
    error: BaseException | None = None
    stopped = False
    status: dict[str, str] = {}
    for n, st in enumerate(steps, 1):
        rec: dict[str, Any] = {"n": n, "id": st.get("id", f"s{n}"), "action": st["action"]}
        records.append(rec)
        if stopped:
            rec["status"] = "BLOCKED"
            status[rec["id"]] = "BLOCKED"
            continue
        if when := st.get("when"):
            ref, want = when.rsplit(".", 1)
            if status.get(ref) != {"passed": "PASSED", "failed": "FAILED"}[want]:
                rec["status"], rec["note"] = "SKIPPED", f"{ref} did not {want[:-2]}"
                status[rec["id"]] = "SKIPPED"
                continue
        rec["start_s"] = clock()
        if hasattr(ctx, "step_id"):
            ctx.step_id = rec["id"]
        try:
            handler = ACTIONS.get(st["action"])
            if handler is None:
                raise KeyError(f"unknown action {st['action']!r}")
            run = handler(ctx, st.get("params") or {})
            out = await (asyncio.wait_for(run, st["timeout_s"]) if st.get("timeout_s") else run)
            rec["status"] = "PASSED"
            if isinstance(out, dict):
                rec.update({k: _short(v) for k, v in out.items() if k in ("expected", "actual")})
        except NotTested as e:
            rec["status"], rec["error"] = "NOT_TESTED", _short(e)
        except StepFailed as e:
            rec["status"], rec["error"], rec["expected"], rec["actual"] = "FAILED", _short(e), _short(e.expected), _short(e.actual)
            error = error or e  # kept as raised: a JourneyFailed carries its stage code (D-76)
        except Exception as e:  # noqa: BLE001  # recorded, then handed back: the caller keeps its own crash handling
            rec["status"], rec["error"] = "FAILED", _short(f"{type(e).__name__}: {e}")
            if isinstance(e, asyncio.TimeoutError) and st.get("timeout_s"):  # the step's own limit (or a timeout inside it)
                rec["expected"], rec["actual"] = f"done within {st['timeout_s']} s", "timed out"
                rec["error"] = _short(e) or f"no result within {st['timeout_s']} s"
            error = error or e
        if rec["status"] == "FAILED":
            if error is None:
                error = StepFailed(rec["error"], rec.get("expected", ""), rec.get("actual", ""))
            if hook := getattr(ctx, "on_step_failed", None):
                try:
                    rec["evidence"] = await hook(rec["id"])
                except Exception:  # noqa: BLE001  # evidence is best effort; the failure itself is recorded
                    pass
            stopped = st.get("on_fail", "stop") == "stop"
        rec["end_s"] = clock()
        status[rec["id"]] = rec["status"]
    return error
