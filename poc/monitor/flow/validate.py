"""Test definitions (schema 1) and their validation before any run (ui.md §5). validate() never runs anything:
it returns the cleaned definition (defaults filled in) and a list of issues, each {step, field, message}
in plain words. A definition with issues cannot be trial-run, published or put in a package."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from monitor import config
from monitor.flow import actions  # noqa: F401  # registers the Action Library
from monitor.flow.engine import SPECS
from monitor.playback.browser import APP

ID = r"^[a-z][a-z0-9_]{0,19}$"
MAX_STEPS = 40


class Step(BaseModel):
    model_config = {"extra": "forbid"}  # e.g. "retry" is refused: no automatic retry (BR-001, D-54)
    id: str = Field(pattern=ID)
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    timeout_s: int | None = Field(None, ge=1, le=600)
    when: str | None = Field(None, pattern=ID[:-1] + r"\.(passed|failed)$")
    on_fail: Literal["stop", "continue"] = "stop"


class Definition(BaseModel):
    model_config = {"extra": "forbid"}
    schema_version: Literal[1] = 1
    name: str = Field(min_length=1, max_length=80)
    objective: str = Field("", max_length=500)
    requirements: list[str] = Field(default_factory=list, max_length=20)
    preconditions: str = Field("", max_length=500)
    expected: str = Field("", max_length=500)
    tags: list[str] = Field(default_factory=list, max_length=10)
    target: str = Field(min_length=1)
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)


def _issue(step: str | None, field: str, message: str) -> dict[str, Any]:
    return {"step": step, "field": field, "message": message}


def _pyd(e: ValidationError, step: str | None = None, prefix: str = "") -> list[dict[str, Any]]:
    out = []
    for err in e.errors():
        loc = [str(x) for x in err["loc"]]
        s = step
        if not s and len(loc) >= 2 and loc[0] == "steps":  # steps.3.when -> step 4
            s, loc = f"step {int(loc[1]) + 1}", loc[2:]
        msg = err["msg"].replace("Value error, ", "")
        if err["type"] == "extra_forbidden":
            msg = "not allowed here" + (" (no automatic retry, BR-001)" if loc and loc[-1] == "retry" else "")
        out.append(_issue(s, prefix + ".".join(loc), msg))
    return out


def _names(ref: str) -> dict[str, Any]:
    return APP.get(ref) or {}


def validate(definition: dict[str, Any], *, publish: bool = False) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Check a definition against the Action Library, the target and the app map. publish=True also asks for
    at least one checking step (a flow that only clicks proves nothing)."""
    try:
        d = Definition.model_validate(definition)
    except ValidationError as e:
        return None, _pyd(e)
    issues: list[dict[str, Any]] = []
    target = next((t for t in config.load_targets() if t["name"] == d.target), None)
    if target is None:
        return None, [_issue(None, "target", f"{d.target!r} is not in targets.yaml")]
    kind = target["kind"]
    if kind == "page" and config.needs_login(target) and not (config.ROOT / config.state_path(target)).exists():
        issues.append(_issue(None, "target", f"no saved login for {d.target}: a person logs in first "
                                             f"(python check.py --login {d.target})"))
    have: set[str] = set()
    seen: dict[str, int] = {}
    steps: list[dict[str, Any]] = []
    for n, st in enumerate(d.steps, 1):
        sid = st.id
        if sid in seen:
            issues.append(_issue(sid, "id", f"same id as step {seen[sid]}"))
        spec = SPECS.get(st.action)
        if spec is None or not spec["public"]:
            issues.append(_issue(sid, "action", f"unknown action {st.action!r}"))
            seen[sid] = n
            steps.append(st.model_dump())
            continue
        try:
            params = spec["params"].model_validate(st.params).model_dump()
        except ValidationError as e:
            issues += _pyd(e, sid, "params.")
            params = dict(st.params)
        for fname, f in spec["params"].model_fields.items():
            ref = (f.json_schema_extra or {}).get("ref") if isinstance(f.json_schema_extra, dict) else None
            v = params.get(fname)
            if ref and v and v not in _names(ref):
                issues.append(_issue(sid, f"params.{fname}", f"{v!r} is not in the app map ({ref}); "
                                                             f"known: {', '.join(sorted(_names(ref))) or 'none'}"))
        if st.action == "fill_text" and actions.unsafe_text(str(params.get("text", ""))):
            issues.append(_issue(sid, "params.text", "flows never type login, OTP, payment or account text"))
        if kind not in spec["kinds"]:
            issues.append(_issue(sid, "action", f"{spec['title']} is not supported on {d.target} ({kind} target)"))
        for need in spec["needs"]:
            if need not in have:
                issues.append(_issue(sid, "action", {"page": "open the app first (Open the app)",
                                                     "playing": "watch playback first (Watch playback and check it)"}
                                     .get(need, f"needs {need} first")))
        have |= set(spec["gives"])
        if st.when:
            ref = st.when.rsplit(".", 1)[0]
            if ref not in seen:
                issues.append(_issue(sid, "when", f"{ref} must be an earlier step"))
        seen[sid] = n
        steps.append({**st.model_dump(exclude_none=True), "params": params})
    if sum(s["action"] == "watch_playback" for s in steps) > 1:
        issues.append(_issue(None, "steps", "one playback per flow (one stream at a time, BR-001)"))
    if publish and not any(SPECS.get(s["action"], {}).get("asserts") for s in steps):
        issues.append(_issue(None, "steps", "add at least one checking step before publishing"))
    clean = {**d.model_dump(), "steps": steps}
    return clean, issues
