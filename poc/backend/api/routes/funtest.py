"""Functional testing on the dashboard (D-134): the project's platforms (with why one may not run), Discover / Run /
Rerun failed as queued jobs (one at a time, like every run), Abort (finishes the tests playing, skips the rest),
Cancel (a waiting run), live progress, results with reason / expected / actual / screenshot / log, the test cases with
their last result, coverage, and history."""

from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from api.routes.jobs import enqueue
from api.services.readers import audit
from funtest import actions as A
from funtest import platforms, store
from monitor import config, db, flowstore, jobqueue

router = APIRouter()
BASE = "/api/projects/{project}/funtest"


def _platform(project: str, name: str) -> dict[str, Any]:
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    p = platforms.load(name)
    if not p or p.get("project") != project:
        raise HTTPException(404, f"no platform {name!r} in project {project}")
    return p


def _view(r: dict[str, Any]) -> dict[str, Any]:
    """A run as shown: a run whose job ended without it finishing (Stop, crash) says so."""
    out = dict(r)
    if r["state"] in ("queued", "running") and r.get("job_id"):
        j = jobqueue.get(r["job_id"]) or {}
        if j.get("state") in ("cancelled", "aborted", "failed", "done"):
            out["state"] = {"cancelled": "cancelled", "aborted": "aborted"}.get(j["state"], "error")
            out["note"] = r.get("note") or {"cancelled": "cancelled before it started", "aborted": "stopped"}.get(j["state"], "the run ended early")
    out["pct"] = round(100 * r["done"] / r["total"]) if r["total"] else (100 if r["state"] not in ("queued", "running") else 0)
    return out


@router.get(BASE)
def api_funtest(project: str) -> dict[str, Any]:
    if not flowstore.project(project):
        raise HTTPException(404, "no such project")
    con = db.connect()
    out = []
    for p in platforms.all_platforms(project):
        kinds = {r["kind"]: r["n"] for r in con.execute("SELECT kind, count(*) AS n FROM ft_tests WHERE platform=%s AND active GROUP BY kind", (p["name"],))}
        runs = con.execute("SELECT * FROM ft_runs WHERE platform=%s ORDER BY id DESC LIMIT 1", (p["name"],)).fetchall()
        out.append({"name": p["name"], "title": p.get("title") or p["name"], "base_url": p["base_url"], "why_not": platforms.why_not(p),
                    "parallel": p["parallel"], "max_pages": p["max_pages"], "tests": kinds, "test_count": sum(kinds.values()),
                    "last_run": _view(runs[0]) if runs else None, "device": p["device"],
                    "safety": {"never_click": p["block_click"], "forms": p["forms"], "playback": p["allow_playback"]},
                    **(_android(p) if p["device"] == "android" else {})})
    return {"platforms": out}


class NewRun(BaseModel):
    platform: str = Field(min_length=1, max_length=40)
    kind: Literal["discover", "test", "gaps"]
    keys: list[str] | None = Field(None, max_length=2000)  # only these tests
    rerun_failed_of: int | None = None                     # the failed tests of this run


@router.post(f"{BASE}/runs")
def api_funtest_run(project: str, body: NewRun, request: Request) -> dict[str, Any]:
    p = _platform(project, body.platform)
    if why := platforms.why_not(p):
        raise HTTPException(409, why)
    busy = db.connect().execute("SELECT id FROM ft_runs WHERE platform=%s AND state IN ('queued', 'running') ORDER BY id DESC LIMIT 1", (p["name"],)).fetchone()
    if busy and _view(store.run(busy["id"]))["state"] in ("queued", "running"):  # type: ignore[arg-type]
        raise HTTPException(409, f"run #{busy['id']} of {p['title']} is still waiting or running")
    keys, parent = body.keys, None
    if body.rerun_failed_of:
        old = store.run(body.rerun_failed_of)
        if not old or old["platform"] != p["name"]:
            raise HTTPException(404, "no such run")
        keys, parent = store.failed_keys(old["id"]), old["id"]
        if not keys:
            raise HTTPException(409, f"run #{old['id']} has no failed tests")
    if body.kind == "test" and not store.tests(p["name"], keys):
        raise HTTPException(409, "no test cases yet: run Discover first")
    if body.kind == "gaps" and not store.last_map(p["name"])[0]:
        raise HTTPException(409, "no Discover yet: run Discover first")
    by = request.client.host if request.client else "?"
    rid = store.new_run(project, p["name"], body.kind, by, keys, parent)
    jid = enqueue("funtest", {"run": rid, "project": project}, request, project=project, platform=p["name"], what=body.kind)
    store.update(rid, job_id=jid)
    return _view(store.run(rid))  # type: ignore[arg-type]


@router.get(f"{BASE}/runs")
def api_funtest_runs(project: str, platform: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    rows = db.connect().execute("SELECT * FROM ft_runs WHERE project=%s AND (%s::text IS NULL OR platform=%s) ORDER BY id DESC LIMIT %s",
                                (project, platform, platform, max(1, min(limit, 200)))).fetchall()
    return [_view(r) for r in rows]


@router.get(f"{BASE}/runs/{{rid}}")
def api_funtest_run_detail(project: str, rid: int) -> dict[str, Any]:
    r = store.run(rid)
    if not r or r["project"] != project:
        raise HTTPException(404, "no such run")
    con = db.connect()
    results = con.execute("SELECT id, test_key, kind, name, state, reason, expected, actual, shot IS NOT NULL AS has_shot, video IS NOT NULL AS has_video, log, seconds, at, steps, "
                          "device, device_log IS NOT NULL AS has_log FROM ft_results WHERE run_id=%s ORDER BY id", (rid,)).fetchall()
    pages = con.execute("SELECT id, url, final_url, status, title, depth, error, facts, shot IS NOT NULL AS has_shot FROM ft_pages "
                        "WHERE run_id=%s ORDER BY id", (rid,)).fetchall() if r["kind"] == "discover" else []
    for x in results:
        x["steps"] = _step_view(x["steps"])
    return {**_view(r), "results": results, "pages": pages, **_compare(r, results)}


BAD = ("failed", "error")


def _compare(r: dict[str, Any], results: list[dict[str, Any]]) -> dict[str, Any]:
    """Regression: each result against the same test in the run before (a rerun: against the run it reran; otherwise the
    last full run). new_failure = passed before, fails now; fixed = failed before, passes now."""
    if r["kind"] != "test":
        return {"compared_with": None, "changes": {}}
    con = db.connect()
    prev = r["parent_run"] or (con.execute(
        "SELECT id FROM ft_runs WHERE platform=%s AND kind='test' AND test_keys IS NULL AND id < %s AND done > 0 ORDER BY id DESC LIMIT 1",
        (r["platform"], r["id"])).fetchone() or {}).get("id")
    before = {x["test_key"]: x["state"] for x in con.execute("SELECT test_key, state FROM ft_results WHERE run_id=%s", (prev,))} if prev else {}
    counts: dict[str, int] = {}
    for x in results:
        was, now = before.get(x["test_key"]), x["state"]
        x["change"] = ("" if not prev else "new_test" if was is None else "new_failure" if now in BAD and was == "passed"
                       else "still_failing" if now in BAD and was in BAD else "fixed" if now == "passed" and was in BAD else "")
        if x["change"]:
            counts[x["change"]] = counts.get(x["change"], 0) + 1
    return {"compared_with": prev, "changes": counts}


@router.post(f"{BASE}/runs/{{rid}}/abort")
def api_funtest_abort(project: str, rid: int, request: Request) -> dict[str, Any]:
    """Waiting: cancelled now. Running: the tests playing finish, the rest are skipped ('aborted')."""
    r = store.run(rid)
    if not r or r["project"] != project:
        raise HTTPException(404, "no such run")
    v = _view(r)
    if v["state"] not in ("queued", "running"):
        raise HTTPException(409, f"run #{rid} has already ended ({v['state']})")
    store.update(rid, cancel=True)
    if v["state"] == "queued" and r.get("job_id"):
        jobqueue.cancel(r["job_id"])
        store.update(rid, state="cancelled", note="cancelled before it started")
    audit("funtest-abort", request, project=project, run=rid)
    return _view(store.run(rid))  # type: ignore[arg-type]


@router.get(f"{BASE}/tests")
def api_funtest_tests(project: str, platform: str) -> list[dict[str, Any]]:
    _platform(project, platform)
    return db.connect().execute(
        "SELECT t.key, t.kind, t.name, t.spec, t.first_seen, r.state AS last_state, r.reason AS last_reason, r.at AS last_at FROM ft_tests t "
        "LEFT JOIN LATERAL (SELECT state, reason, at FROM ft_results x WHERE x.test_key = t.key ORDER BY x.id DESC LIMIT 1) r ON true "
        "WHERE t.platform=%s AND t.active ORDER BY t.kind, t.name", (platform,)).fetchall()


@router.get(f"{BASE}/coverage")
def api_funtest_coverage(project: str, platform: str) -> dict[str, Any]:
    """What the last Discover found vs what has tests and how they did in the last test run."""
    p = _platform(project, platform)
    con = db.connect()
    disc = con.execute("SELECT id FROM ft_runs WHERE platform=%s AND kind='discover' AND state='passed' ORDER BY id DESC LIMIT 1", (platform,)).fetchone()
    last = con.execute("SELECT id FROM ft_runs WHERE platform=%s AND kind='test' AND done > 0 ORDER BY id DESC LIMIT 1", (platform,)).fetchone()
    pages = con.execute("SELECT facts, error FROM ft_pages WHERE run_id=%s", (disc["id"],)).fetchall() if disc else []
    found = {"pages": len(pages), "pages_with_errors": sum(1 for x in pages if x["error"]),
             "links": len({ln["href"] for x in pages for ln in x["facts"].get("links") or []}),
             "buttons": len({(b["name"]) for x in pages for b in x["facts"].get("buttons") or [] if b.get("name")}),
             "never_pressed": len({b["name"] for x in pages for b in x["facts"].get("buttons") or [] if b.get("name") and platforms.blocked(p, b["name"])}),
             "forms": sum(len(x["facts"].get("forms") or []) for x in pages), "search_boxes": sum(1 for x in pages if x["facts"].get("search")),
             "video_pages": sum(1 for x in pages if x["facts"].get("video"))}
    tests = {r["kind"]: r["n"] for r in con.execute("SELECT kind, count(*) AS n FROM ft_tests WHERE platform=%s AND active GROUP BY kind", (platform,))}
    by_kind: dict[str, dict[str, int]] = {}
    for r in (con.execute("SELECT kind, state, count(*) AS n FROM ft_results WHERE run_id=%s GROUP BY kind, state", (last["id"],)).fetchall() if last else []):
        by_kind.setdefault(r["kind"], {})[r["state"]] = r["n"]
    return {"discover_run": disc["id"] if disc else None, "test_run": last["id"] if last else None, "found": found, "tests": tests, "results": by_kind}


def _shot(path: str | None) -> FileResponse:
    base = (config.RUNS / "funtest").resolve()
    f = Path(path).resolve() if path else None
    if not f or base not in f.parents or not f.is_file():
        raise HTTPException(404, "no screenshot")
    return FileResponse(f, media_type="image/jpeg" if f.suffix == ".jpg" else "image/png")


@router.get(f"{BASE}/results/{{res_id}}/shot")
def api_funtest_result_shot(project: str, res_id: int) -> FileResponse:
    row = db.connect().execute("SELECT x.shot FROM ft_results x JOIN ft_runs r ON r.id = x.run_id WHERE x.id=%s AND r.project=%s", (res_id, project)).fetchone()
    return _shot(row["shot"] if row else None)


@router.get(f"{BASE}/pages/{{page_id}}/shot")
def api_funtest_page_shot(project: str, page_id: int) -> FileResponse:
    row = db.connect().execute("SELECT x.shot FROM ft_pages x JOIN ft_runs r ON r.id = x.run_id WHERE x.id=%s AND r.project=%s", (page_id, project)).fetchone()
    return _shot(row["shot"] if row else None)


def _run_dir(project: str, rid: int) -> Path:
    r = store.run(rid)
    if not r or r["project"] != project:
        raise HTTPException(404, "no such run")
    return config.RUNS / "funtest" / str(rid)


@router.get(f"{BASE}/runs/{{rid}}/log")
def api_funtest_log(project: str, rid: int, after: int = 0) -> dict[str, Any]:
    """The run's live log from line `after` on; the page asks every second with the `next` it got."""
    f = _run_dir(project, rid) / "run.log"
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines() if f.is_file() else []
    return {"lines": lines[max(0, after):], "next": len(lines)}


@router.get(f"{BASE}/runs/{{rid}}/live")
def api_funtest_live(project: str, rid: int) -> list[dict[str, Any]]:
    """Each browser's latest picture (taken every second while the run plays) and how old it is."""
    import time
    return [{"browser": int(f.stem.split("-")[1]), "age_s": round(time.time() - f.stat().st_mtime, 1)}
            for f in sorted(_run_dir(project, rid).glob("live-*.jpg"))]


@router.get(f"{BASE}/runs/{{rid}}/live/{{n}}")
def api_funtest_live_shot(project: str, rid: int, n: int) -> FileResponse:
    f = _run_dir(project, rid) / f"live-{n}.jpg"
    if not f.is_file():
        raise HTTPException(404, "no picture")
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "no-store"})



def _step_view(steps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [{**{k: v for k, v in x.items() if k != "shot"}, "has_shot": bool(x.get("shot"))} for x in steps or []]


@router.get(f"{BASE}/results/{{res_id}}/steps/{{n}}")
def api_funtest_step_shot(project: str, res_id: int, n: int) -> FileResponse:
    """The picture of the screen after step n of one result."""
    row = db.connect().execute("SELECT x.steps FROM ft_results x JOIN ft_runs r ON r.id = x.run_id WHERE x.id=%s AND r.project=%s",
                               (res_id, project)).fetchone()
    st = next((x for x in (row["steps"] or []) if x.get("n") == n), None) if row else None
    f = Path(st["shot"]).resolve() if st and st.get("shot") else None
    if not f or (config.RUNS / "funtest").resolve() not in f.parents or not f.is_file():
        raise HTTPException(404, "no picture")
    return FileResponse(f, media_type="image/jpeg")


@router.get(f"{BASE}/tests/{{key}}")
def api_funtest_test(project: str, key: str, platform: str) -> dict[str, Any]:
    """One test case: what it does, its last result step by step, and its recent history."""
    _platform(project, platform)
    con = db.connect()
    t = con.execute("SELECT key, kind, name, spec, active, first_seen, last_seen FROM ft_tests WHERE platform=%s AND key=%s", (platform, key)).fetchone()
    if not t:
        raise HTTPException(404, "no such test case")
    hist = con.execute("SELECT x.id, x.run_id, x.state, x.reason, x.expected, x.actual, x.seconds, x.at, x.log, x.steps, x.shot IS NOT NULL AS has_shot, "
                       "x.video IS NOT NULL AS has_video, x.device, x.device_log IS NOT NULL AS has_log "
                       "FROM ft_results x JOIN ft_runs r ON r.id = x.run_id WHERE r.platform=%s AND x.test_key=%s ORDER BY x.id DESC LIMIT 10",
                       (platform, key)).fetchall()
    for h in hist:
        h["steps"] = _step_view(h["steps"])
    return {**t, "last": hist[0] if hist else None, "history": [{k: h[k] for k in ("id", "run_id", "state", "reason", "at", "seconds")} for h in hist]}


def _sig(url: str, path: list[dict[str, Any]], action: dict[str, Any]) -> str:
    u = urlsplit(url)
    return f"{(u.path or '/') + (f'?{u.query}' if u.query else '')}|{A.json_key(path)}|{A.json_key([action])}"


@router.get(f"{BASE}/coverage/map")
def api_funtest_coverage_map(project: str, platform: str) -> dict[str, Any]:
    """Coverage drill-down (D-138): every page found with its health and test cases, every control with what happened
    to it (tested / blocked / failed while exploring / not tried) and its test, the flows to each screen, and the gaps
    (controls not tried, page types linked to but never opened). Counts come only from stored runs, never estimated."""
    p = _platform(project, platform)
    disc, pages, screens, acts = store.last_map(platform)
    con = db.connect()
    tests = con.execute(
        "SELECT t.key, t.kind, t.name, t.spec, r.state, r.reason, r.id AS result_id FROM ft_tests t "
        "LEFT JOIN LATERAL (SELECT x.state, x.reason, x.id FROM ft_results x WHERE x.test_key = t.key ORDER BY x.id DESC LIMIT 1) r ON true "
        "WHERE t.platform=%s AND t.active", (platform,)).fetchall()
    word = lambda s: {"passed": "passed", "failed": "failed", "error": "failed", "skipped": "blocked"}.get(s or "", "not run")  # noqa: E731
    by_url: dict[str, list[dict[str, Any]]] = {}
    by_sig: dict[str, dict[str, Any]] = {}
    for t in tests:
        sp = t["spec"]
        row = {"key": t["key"], "kind": t["kind"], "name": t["name"], "result": word(t["state"]), "reason": t["reason"], "result_id": t["result_id"]}
        url = sp.get("url") or sp.get("from")
        if url:
            by_url.setdefault(url.split("#")[0], []).append(row)
        if "action" in sp:
            by_sig[_sig(p["base_url"] + sp["url"], sp.get("path") or [], sp["action"])] = row
    page_rows = []
    for x in pages:
        f = x["facts"] or {}
        u = urlsplit(x["url"])
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        ts = by_url.get(path, [])
        page_rows.append({
            "id": x["id"], "url": path, "template": f.get("template") or platforms.template(x["url"]), "title": x["title"], "status": x["status"],
            "error": x["error"], "load_s": f.get("load_s"), "js_errors": len(f.get("js_errors") or []), "bad_requests": len(f.get("bad_requests") or []),
            "broken_images": len(f.get("broken_images") or []), "no_alt": f.get("no_alt") or 0, "unnamed": f.get("unnamed") or 0,
            "unlabeled": f.get("unlabeled") or 0, "has_shot": bool(x["shot"]), "open_error": f.get("open_error"),
            "health": {k: next((t["result"] for t in ts if t["kind"] == k), None) for k in ("page", "health", "mobile", "a11y", "template")},
            "tests": ts, "controls": sum(1 for a in acts if a["url"] == x["url"])})
    ctl = []
    for a in acts:
        t = by_sig.get(_sig(a["url"], a["path"], a["action"]))
        state = ("blocked" if a["status"] == "blocked" else "not tried" if a["status"] == "budget"
                 else t["result"] if t else "no test")
        ctl.append({"id": a["id"], "page": urlsplit(a["url"]).path or "/", "template": a["template"], "screen": " > ".join([a["template"], *(A.label(s) for s in a["path"])]),
                    "label": a["label"], "explore": a["status"], "outcome": A.says(a["outcome"]) if a["outcome"] else a["reason"],
                    "state": state, "test": t, "browser": a["browser"]})
    flows = [{"screen": " > ".join([s["template"], *(A.label(a) for a in s["path"])]), "steps": len(s["path"]), "depth": s["depth"], "url": urlsplit(s["url"]).path or "/",
              "tests": [c["test"] for c in ctl if c["screen"].startswith(" > ".join([s["template"], *(A.label(a) for a in s["path"])])) and c["test"]][:20]}
             for s in screens if s["path"]]
    flows += [{"screen": t["name"], "steps": len((t["spec"] or {}).get("steps") or []), "depth": None, "url": None,
               "tests": [{"key": t["key"], "kind": t["kind"], "name": t["name"], "result": word(t["state"]), "reason": t["reason"], "result_id": t["result_id"]}]}
              for t in tests if t["kind"] == "flow"]
    seed = crawl_gaps(p, pages, acts)
    count: dict[str, int] = {}
    for c in ctl:
        count[c["state"]] = count.get(c["state"], 0) + 1
    return {"discover_run": disc, "pages": page_rows, "controls": ctl, "flows": flows,
            "gaps": {"not_tried": [c for c in ctl if c["state"] == "not tried"], "page_types": seed},
            "counts": {"pages": len(page_rows), "screens": len(screens), "controls": len(ctl), **count,
                       "tests": len(tests), "tests_by_result": {w: sum(1 for t in tests if word(t["state"]) == w) for w in ("passed", "failed", "blocked", "not run")}}}


def crawl_gaps(p: dict[str, Any], pages: list[dict[str, Any]], acts: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Page types seen in links but never opened (what Fill gaps would open first)."""
    from funtest.crawl import gap_seed
    seed = gap_seed(p, pages, acts)
    return [{"template": platforms.template(t["url"]), "example": urlsplit(t["url"]).path} for t in seed["tasks"] if t.get("new_type")]



JPEG_START, JPEG_END, CRLF = bytes([0xFF, 0xD8]), bytes([0xFF, 0xD9]), bytes([13, 10])


@router.get(f"{BASE}/runs/{{rid}}/live/{{n}}/stream")
async def api_funtest_live_stream(project: str, rid: int, n: int, request: Request) -> StreamingResponse:
    """Live video of browser n while the run plays (D-140): each new frame Chrome sends (live-<n>.jpg) as a
    multipart JPEG stream (an <img> shows it as video). Keeps the 'watching' file fresh so the worker streams;
    ends when the run ends or the viewer leaves."""
    folder = _run_dir(project, rid)
    f, watch = folder / f"live-{n}.jpg", folder / "watching"

    async def frames() -> Any:
        last, check = 0, 0.0
        while not await request.is_disconnected():
            folder.mkdir(parents=True, exist_ok=True)
            watch.touch()
            m = f.stat().st_mtime_ns if f.is_file() else 0
            if m != last:
                data = f.read_bytes()
                if data[:2] == JPEG_START and data[-2:] == JPEG_END:  # a whole JPEG, not one being written
                    last = m
                    yield b"--frame" + CRLF + b"Content-Type: image/jpeg" + CRLF + b"Content-Length: " + str(len(data)).encode() + CRLF + CRLF + data + CRLF
            if time.monotonic() > check:
                check = time.monotonic() + 2
                if _view(store.run(rid) or {"state": "error", "done": 0, "total": 0})["state"] not in ("queued", "running"):
                    return
            await asyncio.sleep(0.05)
    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame", headers={"Cache-Control": "no-store"})


@router.get(f"{BASE}/results/{{res_id}}/video")
def api_funtest_result_video(project: str, res_id: int) -> FileResponse:
    """The short video of a failed test (D-140)."""
    row = db.connect().execute("SELECT x.video FROM ft_results x JOIN ft_runs r ON r.id = x.run_id WHERE x.id=%s AND r.project=%s", (res_id, project)).fetchone()
    f = Path(row["video"]).resolve() if row and row["video"] else None
    if not f or (config.RUNS / "funtest").resolve() not in f.parents or not f.is_file():
        raise HTTPException(404, "no video")
    return FileResponse(f, media_type="video/mp4" if f.suffix == ".mp4" else "video/webm")


STEP_KINDS = {"goto", "click", "click_card", "do", "fill", "press", "expect_text", "expect_url", "expect_page"}


class JourneyIn(BaseModel):
    platform: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    steps: list[dict[str, Any]] = Field(min_length=1, max_length=40)


def _check_steps(p: dict[str, Any], steps: list[dict[str, Any]]) -> None:
    """A journey's steps (D-140): known kinds only, short text, starts by opening a page of this platform, never a
    never-open address. Clicks on never-press words are allowed here and come out Blocked when run."""
    for i, st in enumerate(steps, 1):
        kinds = [k for k in st if k in STEP_KINDS]
        if len(kinds) != 1 or set(st) - STEP_KINDS - {"value"}:
            raise HTTPException(422, f"step {i}: one of {', '.join(sorted(STEP_KINDS))}")
        v = st[kinds[0]]
        if kinds[0] == "do":
            if not isinstance(v, dict) or not str(v.get("role") or "") or not str(v.get("name") or ""):
                raise HTTPException(422, f"step {i}: a control needs a role and a name")
        elif not isinstance(v, str) or not v.strip() or len(v) > 300:
            raise HTTPException(422, f"step {i}: needs text (at most 300 characters)")
        if kinds[0] == "fill" and not str(st.get("value") or ""):
            raise HTTPException(422, f"step {i}: what to type")
        if kinds[0] == "goto" and (not v.startswith("/") or platforms.blocked_url(p, v)):
            raise HTTPException(422, f"step {i}: open a page of this platform by its path (starting with /), not a never-open page")
    if "goto" not in steps[0]:
        raise HTTPException(422, "a journey starts by opening a page")


def _journey_out(platform: str, j: dict[str, Any]) -> dict[str, Any]:
    from funtest.generate import user_journey
    t = user_journey(platform, j)
    store.save_tests(platform, [t], retire=False)
    return {**t, "id": j["id"]}


@router.post(f"{BASE}/journeys")
def api_funtest_journey_add(project: str, body: JourneyIn, request: Request) -> dict[str, Any]:
    p = _platform(project, body.platform)
    _check_steps(p, body.steps)
    j = db.connect().execute("INSERT INTO ft_journeys (platform, name, steps, by_who) VALUES (%s,%s,%s,%s) RETURNING *",
                             (p["name"], body.name.strip(), Jsonb(body.steps), request.client.host if request.client else "?")).fetchone()
    audit("funtest-journey-add", request, project=project, platform=p["name"], journey=j["id"])
    return _journey_out(p["name"], j)


@router.put(f"{BASE}/journeys/{{jid}}")
def api_funtest_journey_edit(project: str, jid: int, body: JourneyIn, request: Request) -> dict[str, Any]:
    p = _platform(project, body.platform)
    _check_steps(p, body.steps)
    j = db.connect().execute("UPDATE ft_journeys SET name=%s, steps=%s, updated_at=now() WHERE id=%s AND platform=%s AND active RETURNING *",
                             (body.name.strip(), Jsonb(body.steps), jid, p["name"])).fetchone()
    if not j:
        raise HTTPException(404, "no such journey")
    audit("funtest-journey-edit", request, project=project, platform=p["name"], journey=jid)
    return _journey_out(p["name"], j)


@router.delete(f"{BASE}/journeys/{{jid}}")
def api_funtest_journey_delete(project: str, jid: int, platform: str, request: Request) -> dict[str, Any]:
    """Retire a person's journey (kept, inactive, with its results)."""
    from funtest.generate import key
    p = _platform(project, platform)
    con = db.connect()
    if not con.execute("UPDATE ft_journeys SET active=false WHERE id=%s AND platform=%s AND active RETURNING id", (jid, p["name"])).fetchone():
        raise HTTPException(404, "no such journey")
    con.execute("UPDATE ft_tests SET active=false WHERE platform=%s AND key=%s", (p["name"], key(p["name"], "flow", {"jid": jid})))
    audit("funtest-journey-delete", request, project=project, platform=p["name"], journey=jid)
    return {"deleted": jid}


@router.get(f"{BASE}/suggest")
def api_funtest_suggest(project: str, platform: str) -> dict[str, Any]:
    """What the journey editor can offer (from the last Discover): page addresses, page types, and the names of the
    buttons, links and controls seen on them."""
    _platform(project, platform)
    _, pages, _, acts = store.last_map(platform)
    paths = sorted({(urlsplit(x["url"]).path or "/") + (f"?{urlsplit(x['url']).query}" if urlsplit(x["url"]).query else "") for x in pages})
    names = sorted({ln.get("name") for x in pages for ln in (x["facts"] or {}).get("links") or [] if ln.get("name")}
                   | {a["action"].get("name") for a in acts if a["action"].get("name")} - {None})
    return {"paths": paths[:300], "types": sorted({(x["facts"] or {}).get("template") or platforms.template(x["url"]) for x in pages}), "names": names[:500]}


# ---- Android apps (D-144) --------------------------------------------------------------------------------------------
def _android(p: dict[str, Any]) -> dict[str, Any]:
    """An app platform's devices (what adb sees, which this platform may use, the app version on each) and its last
    registered APK."""
    from funtest import apk
    from monitor.devices.adb import devices
    try:
        seen = devices()
    except Exception:  # noqa: BLE001  # no adb on this computer: no devices
        seen = []
    devs = []
    for s in seen:
        ver = None
        with contextlib.suppress(Exception):
            ver = apk.installed_version(s, p["package"])
        emu = s.startswith("emulator-")
        devs.append({"serial": s, "emulator": emu, "allowed": emu or bool(p["real_devices"]), "installed": ver})
    app = db.connect().execute("SELECT id, version_name, version_code, facts, added_at FROM ft_apps WHERE platform=%s ORDER BY id DESC LIMIT 1",
                               (p["name"],)).fetchone()
    return {"package": p["package"], "devices": devs, "app": app, "staging_only": bool(p["staging_only"])}


class AppIn(BaseModel):
    platform: str = Field(min_length=1, max_length=40)
    path: str = Field(min_length=5, max_length=400)   # the APK file on this computer


@router.post(f"{BASE}/apps")
def api_funtest_app_add(project: str, body: AppIn, request: Request) -> dict[str, Any]:
    """Register an APK: read what it is (aapt2); it must be the platform's own app. Nothing is installed or opened."""
    p = _platform(project, body.platform)
    if p["device"] != "android":
        raise HTTPException(409, f"{p['title']} is a web platform: it has no APK")
    f = Path(body.path.strip().strip('"')).expanduser()
    return _register(project, p, f if f.is_absolute() else config.ROOT / f, request)


APK_MAX_MB = 300   # an OTT app is 50-150 MB; anything bigger is not what we expect


@router.post(f"{BASE}/apps/upload")
async def api_funtest_app_upload(project: str, platform: str, name: str, request: Request) -> dict[str, Any]:
    """Upload an APK from the browser as the request body (plain bytes: no multipart package needed), keep it under
    runs/apks/ and register it like a path. Nothing is installed or opened."""
    from funtest import apk
    p = _platform(project, platform)
    if p["device"] != "android":
        raise HTTPException(409, f"{p['title']} is a web platform: it has no APK")
    if not name.lower().endswith(".apk"):
        raise HTTPException(422, "pick an .apk file")
    folder = config.RUNS / "apks"
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"upload-{time.time_ns()}.apk"  # analyse() reads .apk files only
    size = 0
    try:
        with tmp.open("wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > APK_MAX_MB * 1024 * 1024:
                    raise HTTPException(413, f"the file is bigger than {APK_MAX_MB} MB")
                out.write(chunk)
        if size == 0:
            raise HTTPException(422, "the file is empty")
        try:
            facts = apk.analyse(tmp)
        except Exception:  # noqa: BLE001
            raise HTTPException(422, "this is not an Android app (APK) file") from None
        if facts["package"] != p["package"]:
            raise HTTPException(409, f"this APK is {facts['package']}; {p['title']} tests {p['package']}")
        f = folder / f"{facts['package']}-{facts['version_code']}-{facts['sha256'][:8]}.apk"
        tmp.replace(f)  # the same file uploaded twice lands on the same name
    finally:
        tmp.unlink(missing_ok=True)
    return _register(project, p, f, request)


def _register(project: str, p: dict[str, Any], f: Path, request: Request) -> dict[str, Any]:
    """Read an APK (aapt2); it must be the platform's own app; store it once per file (sha256)."""
    from funtest import apk
    try:
        facts = apk.analyse(f)
    except Exception as e:  # noqa: BLE001  # not a file, not an APK, aapt2 missing: say which
        raise HTTPException(422, str(e)[:300]) from None
    if facts["package"] != p["package"]:
        raise HTTPException(409, f"this APK is {facts['package']}; {p['title']} tests {p['package']}")
    row = db.connect().execute(
        "INSERT INTO ft_apps (platform, package, version_name, version_code, sha256, path, facts, by_who) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (platform, sha256) DO UPDATE SET path=EXCLUDED.path RETURNING id, platform, package, version_name, version_code, facts, added_at",
        (p["name"], facts["package"], facts["version_name"], facts["version_code"], facts["sha256"], str(f), Jsonb(facts),
         request.client.host if request.client else "?")).fetchone()
    audit("funtest-app-add", request, project=project, platform=p["name"], app=row["id"], version=facts["version_name"])
    return row


@router.get(f"{BASE}/apps")
def api_funtest_apps(project: str, platform: str) -> list[dict[str, Any]]:
    _platform(project, platform)
    return db.connect().execute("SELECT id, version_name, version_code, facts, added_at FROM ft_apps WHERE platform=%s ORDER BY id DESC LIMIT 20",
                                (platform,)).fetchall()


@router.post(f"{BASE}/apps/{{aid}}/staging")
def api_funtest_app_staging(project: str, aid: int, request: Request) -> dict[str, Any]:
    """A person confirms this APK is the staging build (D-145): staging_only platforms install nothing else."""
    row = db.connect().execute("SELECT platform FROM ft_apps WHERE id=%s", (aid,)).fetchone()
    if not row:
        raise HTTPException(404, "no such APK")
    _platform(project, row["platform"])
    db.connect().execute("""UPDATE ft_apps SET facts = facts || '{"staging": true}'::jsonb WHERE id=%s""", (aid,))
    audit("funtest-app-staging", request, project=project, platform=row["platform"], app=aid)
    return {"id": aid, "staging": True}


class InstallIn(BaseModel):
    serial: str = Field(pattern=r"^[\w.:-]{3,60}$")


@router.post(f"{BASE}/apps/{{aid}}/install")
def api_funtest_app_install(project: str, aid: int, body: InstallIn, request: Request) -> dict[str, Any]:
    """Install (or update, keeping the app's data) a registered APK on one device: only for an approved platform,
    only on an emulator unless the platform allows real phones."""
    from funtest import apk
    from monitor.devices.adb import devices
    row = db.connect().execute("SELECT * FROM ft_apps WHERE id=%s", (aid,)).fetchone()
    if not row:
        raise HTTPException(404, "no such APK")
    p = _platform(project, row["platform"])
    if why := platforms.why_not(p):
        raise HTTPException(409, why)
    if p["staging_only"] and not (row["facts"] or {}).get("staging"):
        raise HTTPException(409, f"{p['title']} tests the staging build only: tick \"This is the staging build\" first")
    if body.serial not in devices():
        raise HTTPException(409, f"{body.serial} is not connected")
    if not (apk.is_emulator(body.serial) or p["real_devices"]):
        raise HTTPException(409, f"{body.serial} is a real phone: {p['title']} installs on emulators only (real_devices: false)")
    f = Path(row["path"])
    if not f.is_file():
        raise HTTPException(410, f"the APK file is gone: {f.name}")
    try:
        ver = apk.install(body.serial, f)
    except Exception as e:  # noqa: BLE001
        if "UPDATE_INCOMPATIBLE" in str(e):
            raise HTTPException(409, "the app on this device was signed with another key (another build of it): press Uninstall, then Install") from None
        raise HTTPException(502, f"install failed: {str(e)[:250]}") from None
    audit("funtest-app-install", request, project=project, platform=p["name"], app=aid, serial=body.serial, version=ver)
    return {"serial": body.serial, "installed": ver}


class UninstallIn(BaseModel):
    platform: str = Field(min_length=1, max_length=40)
    serial: str = Field(pattern=r"^[\w.:-]{3,60}$")


@router.post(f"{BASE}/apps/uninstall")
def api_funtest_app_uninstall(project: str, body: UninstallIn, request: Request) -> dict[str, Any]:
    """Remove the platform's app (and its data) from one device, e.g. before installing a build signed with another key.
    Only the platform's own package, only on a device the platform may use."""
    from funtest import apk
    from monitor.devices.adb import devices
    p = _platform(project, body.platform)
    if p["device"] != "android":
        raise HTTPException(409, f"{p['title']} is a web platform: it has no app")
    if body.serial not in devices():
        raise HTTPException(409, f"{body.serial} is not connected")
    if not (apk.is_emulator(body.serial) or p["real_devices"]):
        raise HTTPException(409, f"{body.serial} is a real phone: {p['title']} uses emulators only (real_devices: false)")
    try:
        apk.uninstall(body.serial, p["package"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"uninstall failed: {str(e)[:250]}") from None
    audit("funtest-app-uninstall", request, project=project, platform=p["name"], serial=body.serial)
    return {"serial": body.serial, "installed": None}


@router.get(f"{BASE}/results/{{res_id}}/devicelog")
def api_funtest_device_log(project: str, res_id: int) -> FileResponse:
    """The app's own log lines during a failed Android test (secrets hidden when it was written)."""
    row = db.connect().execute("SELECT x.device_log FROM ft_results x JOIN ft_runs r ON r.id = x.run_id WHERE x.id=%s AND r.project=%s",
                               (res_id, project)).fetchone()
    f = Path(row["device_log"]).resolve() if row and row["device_log"] else None
    if not f or (config.RUNS / "funtest").resolve() not in f.parents or not f.is_file():
        raise HTTPException(404, "no app log")
    return FileResponse(f, media_type="text/plain; charset=utf-8")
