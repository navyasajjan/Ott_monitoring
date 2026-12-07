"""Read routes: status, overview, catalogue sweep, one run, evidence files; and result labels."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from monitor import config, sweep
from monitor.dashboard.services.readers import (
    EVIDENCE,
    LABELS,
    _json,
    _labels,
    _run_folder,
    all_runs,
    audit,
    health,
    incidents,
    run_log,
    run_record,
    status,
    targets,
)


router = APIRouter()


@router.get("/api/status")
def api_status() -> dict[str, Any]:
    return status()


@router.get("/api/overview")
def api_overview() -> dict[str, Any]:
    """Everything the Overview, Runs, Incidents, Health and Targets pages need in one poll."""
    runs = all_runs()
    return {"status": status(), "targets": targets(), "runs": runs, "incidents": incidents(runs),
            "health": health(runs)}


@router.get("/api/sweep")
def api_sweep() -> dict[str, Any]:
    """Catalogue sweep results (runs/sweep/results.jsonl, written by sweep.py): one row per item, latest first."""
    rows = sorted(sweep.load_done(config.RUNS / "sweep" / "results.jsonl").values(), key=lambda r: r.get("at", ""), reverse=True)
    catalog = _json(config.RUNS / "catalog-myplex.json", [])
    total = len(sweep.order(catalog, sweep.TYPES)) if isinstance(catalog, list) else 0
    counts: dict[str, dict[str, int]] = {}
    for r in rows:
        c = counts.setdefault(r.get("type", "?"), {})
        c[r.get("result", "?")] = c.get(r.get("result", "?"), 0) + 1
    return {"total": total, "checked": len(rows), "counts": counts, "items": rows, "window_s": sweep.WINDOW_S}


@router.get("/api/runs/{run_id}")
def api_run(run_id: str) -> dict[str, Any]:
    folder = _run_folder(run_id)
    titles = {t["name"]: t["title"] for t in config.load_targets() if t.get("title")}
    rec = run_record(folder, _labels(), titles=titles)
    if not rec:
        raise HTTPException(404, "run not finished or not found")
    samples = _json(folder / "samples.json", [])
    # a later rule's reading (rejudge.py); result.json above stays what the monitor said at the time
    return {**rec, "samples": samples, "log": run_log(folder, samples), "rejudge": _json(folder / "rejudge.json", None)}


class Label(BaseModel):
    label: str


@router.post("/api/runs/{run_id}/label")
def api_label(run_id: str, body: Label, request: Request) -> dict[str, str]:
    _run_folder(run_id)
    if body.label not in LABELS:
        raise HTTPException(400, f"label must be one of {sorted(LABELS)}")
    with (config.RUNS / "labels.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"run_id": run_id, "label": body.label, "ts": datetime.now().isoformat(timespec="seconds")}) + "\n")
    audit("label", request, run_id=run_id, label=body.label)
    return {"run_id": run_id, "label": body.label}


FLOW_SHOT = re.compile(r"(shot|fail)-[a-z][a-z0-9_]{0,19}\.png")  # a flow step's screenshot (step ids are this shape)


@router.get("/evidence/{run_id}/{name}")
def evidence(run_id: str, name: str) -> FileResponse:
    """Only the known evidence files inside a run folder; anything else (.env, state, lock, ../) is 404."""
    if name not in EVIDENCE and not FLOW_SHOT.fullmatch(name):
        raise HTTPException(404)
    path = _run_folder(run_id) / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)
