"""Test registry, test packages and package runs (Phase 1, D-51). A package run is check.py on the package's
targets through the job queue (B2): one stream at a time, no retry on a platform, refused while paused."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from monitor import config, flowstore, registry, store
from monitor.dashboard.routes.jobs import enqueue
from monitor.flow.validate import validate
from monitor.playback.browser import APP
from monitor.dashboard.services.readers import _json, _started, audit, run_record, status

router = APIRouter()
MAX_TARGETS = 200  # one batch at most, then a human review (CLAUDE.md Safety 5)


class Package(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    tests: list[str] = Field(min_length=1)
    targets: list[str] = Field(default_factory=list, max_length=MAX_TARGETS)  # for registry tests; flows bring their own

    @model_validator(mode="after")
    def _need_targets(self) -> "Package":
        if any(not _flow_id(t) for t in self.tests) and not self.targets:
            raise ValueError("pick at least one target for the checks")
        return self

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name is empty")
        return v.strip()

    @field_validator("tests")
    @classmethod
    def _tests(cls, v: list[str]) -> list[str]:
        """Registry tests that the engine has, and published flows ("flow:<id>", P1)."""
        known = registry.by_id()
        bad = [t for t in v if not (_flow_id(t) and flowstore.published(_flow_id(t)))  # type: ignore[arg-type]
               and (t not in known or known[t]["status"] not in registry.RUNNABLE)]
        if bad:
            raise ValueError(f"unknown, not built or not published: {bad}")
        return list(dict.fromkeys(v))

    @field_validator("targets")
    @classmethod
    def _targets(cls, v: list[str]) -> list[str]:
        names = {t["name"] for t in config.load_targets()}  # only targets.yaml names reach the command line
        if bad := [t for t in v if t not in names]:
            raise ValueError(f"not in targets.yaml: {bad}")
        return list(dict.fromkeys(v))


class Archive(BaseModel):
    archived: bool


class Run(BaseModel):
    tests: list[str] | None = None
    targets: list[str] | None = None


def _flow_id(item: str) -> int | None:
    """"flow:12" -> 12; a registry test id -> None."""
    return int(item[5:]) if item.startswith("flow:") and item[5:].isdigit() else None


def _package(pid: int) -> dict[str, Any]:
    p = store.get(pid)
    if not p:
        raise HTTPException(404, "no such package")
    return p


@router.get("/api/tests")
def api_tests() -> list[dict[str, Any]]:
    return registry.TESTS


@router.get("/api/package-targets")
def api_package_targets() -> list[dict[str, str]]:
    """Every target a package may use (targets.yaml names only: no URLs, no login paths)."""
    return [{"id": t["name"], "type": "control" if t.get("control") else "live" if t.get("live") else
             "platform page" if t.get("kind") == "page" else f"{t.get('source', 'test')} stream"} for t in config.load_targets()]


@router.get("/api/packages")
def api_packages() -> list[dict[str, Any]]:
    last: dict[int, dict[str, Any]] = {}
    for e, nxt in _with_next(store.executions()):  # newest first: keep the first per package
        if e["package_id"] not in last:
            d = _detail(e, nxt)
            last[e["package_id"]] = {k: d[k] for k in ("id", "started_at", "state", "results")}
    return [{**p, "last": last.get(p["id"])} for p in store.all_packages()]

@router.post("/api/packages")
def api_package_create(body: Package, request: Request) -> dict[str, Any]:
    pid = store.create(body.name, body.tests, body.targets)
    audit("package-create", request, package=pid, name=body.name)
    return _package(pid)


@router.put("/api/packages/{pid}")
def api_package_edit(pid: int, body: Package, request: Request) -> dict[str, Any]:
    _package(pid)
    store.update(pid, name=body.name, tests=body.tests, targets=body.targets)
    audit("package-edit", request, package=pid, name=body.name)
    return _package(pid)


@router.post("/api/packages/{pid}/duplicate")
def api_package_duplicate(pid: int, request: Request) -> dict[str, Any]:
    p = _package(pid)
    new = store.create(f"{p['name']} (copy)"[:80], p["tests"], p["targets"])
    audit("package-duplicate", request, package=new, source=pid)
    return _package(new)


@router.post("/api/packages/{pid}/archive")
def api_package_archive(pid: int, body: Archive, request: Request) -> dict[str, Any]:
    _package(pid)
    store.update(pid, archived=body.archived)
    audit("package-archive" if body.archived else "package-restore", request, package=pid)
    return _package(pid)


@router.post("/api/packages/{pid}/run")
def api_package_run(pid: int, body: Run, request: Request) -> dict[str, Any]:
    """Queue a run of all of a package, or some of its tests / targets. Refused while paused."""
    p = _package(pid)
    if p["archived"]:
        raise HTTPException(409, "package is archived")
    tests, targets = body.tests or p["tests"], body.targets or p["targets"]
    if set(tests) - set(p["tests"]) or set(targets) - set(p["targets"]):
        raise HTTPException(422, "only tests and targets that are in the package")
    flow_ids = [i for t in tests if (i := _flow_id(t))]
    checks = [t for t in tests if not _flow_id(t)]  # registry tests: one check.py playback per target
    runs = []
    for fid in flow_ids:  # each flow runs its published version on its own target, after the checks
        ver = flowstore.published(fid)
        clean, issues = validate(ver["definition"]) if ver else (None, [{"message": "not published"}])
        if issues or not clean:
            raise HTTPException(422, f"flow {fid} cannot run: " + "; ".join(i["message"] for i in issues[:2]))
        target = next(t for t in config.load_targets() if t["name"] == clean["target"])
        runs.append(flowstore.add_run(fid, ver["version"], False, clean, flowstore.snapshot(target, APP)))  # type: ignore[index]
    args: dict[str, Any] = {"targets": targets if checks else []}
    if runs:
        args["flow_runs"] = runs
    jid = enqueue("package", args, request, package=pid)
    flowstore.link_job(runs, jid)
    store.add_execution(pid, tests, targets if checks else [], jid)
    return status()


@router.get("/api/executions")
def api_executions(package: int | None = None) -> list[dict[str, Any]]:
    return [_detail(e, nxt) for e, nxt in _with_next(store.executions(package))]


def _with_next(rows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str | None]]:
    """Each execution with the start of the one after it (rows are newest first): its runs fall in between.
    Only for executions from before the queue (no job); queued ones are left out of the window."""
    everything = sorted((e for e in store.executions() if not e["job_id"]), key=lambda e: e["id"])
    after = {a["id"]: b["started_at"] for a, b in zip(everything, everything[1:])}
    return [(e, after.get(e["id"])) for e in rows]


def _runs(e: dict[str, Any], since: str | None, until: str | None) -> list[dict[str, Any]]:
    if not config.RUNS.exists() or not since:
        return []
    start = datetime.fromisoformat(since)
    end = datetime.fromisoformat(until) if until else None
    out = []
    for f in sorted(config.RUNS.iterdir()):
        t = _started(f.name)
        if f.is_dir() and t and t >= start and (end is None or t < end) and f.name[16:] in e["targets"]:
            rec = run_record(f)
            if rec:
                out.append({**rec, "codes": sorted(registry.run_codes(_json(f / "result.json", {})))})
    return out


def _detail(e: dict[str, Any], until: str | None) -> dict[str, Any]:
    flow_runs = flowstore.runs(job_id=e["job_id"]) if e["job_id"] else []
    if e["job_id"]:  # B2: the runs are the ones started between the job's start and end
        mine = {r["run_id"] for r in flow_runs}
        runs = [r for r in _runs(e, e["job_started"], e["job_ended"]) if r["id"] not in mine]  # flow folders are the flows' own
        state = {"queued": "queued", "running": "running", "cancelled": "cancelled", "failed": "failed"}.get(
            e["job_state"]) or ("finished" if len(runs) >= len(e["targets"]) else "incomplete")
    else:
        runs = _runs(e, e["started_at"], until)
        state = "finished" if len(runs) >= len(e["targets"]) else "incomplete"
    tests = registry.by_id()
    per_test = {tid: dict(Counter(registry.test_result(tests[tid], set(r["codes"])) for r in runs)) for tid in e["tests"] if tid in tests}
    for fr in flow_runs:  # a flow's result is its own steps: PASS / FAIL, or NOT_RUN if it could not run
        word = {"passed": "PASS", "failed": "FAIL"}.get(fr["state"], "NOT_RUN")
        c = per_test.setdefault(f"flow:{fr['flow_id']}", {})
        c[word] = c.get(word, 0) + 1
    results = Counter(r["result"] for r in runs)
    keep = {k: v for k, v in e.items() if k not in ("job_state", "job_started", "job_ended")}
    keep["flows"] = [{k: fr[k] for k in ("id", "flow_id", "name", "version", "state", "run_id", "target")} for fr in flow_runs]
    return {**keep, "state": state, "runs": [{k: r[k] for k in ("id", "target", "title", "result", "summary", "codes", "started_at")} for r in runs],
            "results": dict(results), "tests": per_test}

