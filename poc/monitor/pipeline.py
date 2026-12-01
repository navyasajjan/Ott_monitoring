"""Automated pipelines (P3, ui.md §8): saved stages of published flows and packages, linked by "after".
Pure parts (validation, order, which stage may run) are here; pipeline.py runs them. Branches are logical
only: every stage and item runs one after another, so a pipeline never plays two streams at once (BR-001).
A failed stage with on_fail "stop" blocks every stage after it (BLOCKED, not FAILED); "continue" lets them run."""

from __future__ import annotations

import re
from typing import Any

ID = re.compile(r"^[a-z][a-z0-9_]{0,19}$")
MAX_STAGES, MAX_ITEMS = 20, 20


def issue(stage: str | None, field: str, message: str) -> dict[str, Any]:
    return {"step": stage, "field": field, "message": message}


def validate(d: dict[str, Any], flows: dict[int, str], packages: dict[int, str]) -> list[dict[str, Any]]:
    """flows: published flow ids of the project -> name; packages: runnable package ids -> name."""
    out: list[dict[str, Any]] = []
    if not str(d.get("name", "")).strip():
        out.append(issue(None, "name", "give the pipeline a name"))
    stages = d.get("stages")
    if not isinstance(stages, list) or not stages:
        return out + [issue(None, "stages", "add at least one stage")]
    if len(stages) > MAX_STAGES:
        out.append(issue(None, "stages", f"at most {MAX_STAGES} stages"))
    ids: list[str] = []
    for n, st in enumerate(stages, 1):
        sid = str(st.get("id", ""))
        where = sid or f"stage {n}"
        if not ID.match(sid):
            out.append(issue(where, "id", "id: lower-case letters, digits and _, starting with a letter"))
        elif sid in ids:
            out.append(issue(where, "id", f"same id as stage {ids.index(sid) + 1}"))
        ids.append(sid)
        extra = set(st) - {"id", "name", "items", "after", "on_fail"}
        if extra:
            out.append(issue(where, ", ".join(sorted(extra)), "not allowed here" + (" (no automatic retry, BR-001)" if "retry" in extra else "")))
        if st.get("on_fail", "stop") not in ("stop", "continue"):
            out.append(issue(where, "on_fail", "stop or continue"))
        items = st.get("items") or []
        if not items:
            out.append(issue(where, "items", "add at least one flow or package"))
        if len(items) > MAX_ITEMS:
            out.append(issue(where, "items", f"at most {MAX_ITEMS} items"))
        for it in items:
            kind, iid = it.get("kind"), it.get("id")
            known = flows if kind == "flow" else packages if kind == "package" else None
            if known is None:
                out.append(issue(where, "items", f"unknown item kind {kind!r}"))
            elif iid not in known:
                out.append(issue(where, "items", f"{kind} {iid} is not " + ("a published flow of this project" if kind == "flow" else "a runnable package")))
    for n, st in enumerate(stages, 1):
        for a in st.get("after") or []:
            if a not in ids:
                out.append(issue(st.get("id") or f"stage {n}", "after", f"{a!r} is not a stage of this pipeline"))
            elif a == st.get("id"):
                out.append(issue(st.get("id"), "after", "a stage cannot wait for itself"))
    if not out and order(stages) is None:
        out.append(issue(None, "after", "the stages wait for each other in a circle: no stage can start"))
    return out


def order(stages: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Stages in a runnable order (each after the ones it waits for, otherwise as written); None if there is a cycle."""
    done: list[str] = []
    left = list(stages)
    while left:
        ready = next((s for s in left if all(a in done for a in s.get("after") or [])), None)
        if ready is None:
            return None
        done.append(ready["id"])
        left.remove(ready)
    by = {s["id"]: s for s in stages}
    return [by[i] for i in done]


def depth(stages: list[dict[str, Any]]) -> dict[str, int]:
    """Column of each stage in the diagram: 0 for stages that wait for nothing, else 1 + the deepest it waits for."""
    out: dict[str, int] = {}
    for s in order(stages) or stages:
        out[s["id"]] = 1 + max((out.get(a, 0) for a in s.get("after") or []), default=-1)
    return out


def blocked_by(stage: dict[str, Any], states: dict[str, str], on_fail: dict[str, str]) -> str | None:
    """Why this stage may not run: a stage it waits for failed (with on_fail stop), was blocked or did not run."""
    for a in stage.get("after") or []:
        st = states.get(a)
        if st == "FAILED" and on_fail.get(a, "stop") == "stop":
            return f"{a} failed"
        if st in ("BLOCKED", "CANCELLED", None):
            return f"{a} did not run"
    return None
