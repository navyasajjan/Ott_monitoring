"""Readers over the monitor's own output (runs/, targets.yaml): one record per run, incidents, status,
health. The verdict and summary come from the run's files and rules.summary(); nothing is re-decided."""

from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from monitor import config, evidence, state, sweep
from api.services import runindex
from api.services.jobs import job_info, services
from monitor.detection import rules


EVIDENCE = {"shot.png", "clip.webm", "clip.mp4", "samples.json", "result.json", "ffmpeg.log", "trace.zip", "log.txt"}

LABELS = {"real", "false", "unsure"}


def _json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _started(folder: str) -> datetime | None:
    try:
        return datetime.strptime(folder[:15], "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def result_word(ok: bool, reasons: list[str], stats: dict[str, Any]) -> str:
    """PASS / WARN (passed with a suspect) / FAIL / BLOCKED (login expired) / MONITOR_ERROR."""
    if any(r.startswith("MONITOR_ERROR") for r in reasons):
        return "MONITOR_ERROR"
    if "SESSION_EXPIRED" in reasons:
        return "BLOCKED"
    if not ok:
        return "FAIL"
    return "WARN" if stats.get("suspect") else "PASS"


def plain(ok: bool, reasons: list[str], stats: dict[str, Any]) -> str:
    """The alert's own summary line for failures; a short line for passes."""
    if not ok:
        return rules.summary(rules.Verdict(ok, reasons, stats))
    start = stats.get("start_s")
    text = "Played fine" + (f" · started in {start:.1f} s" if start is not None else "")
    if stats.get("suspect"):
        text += " · suspect: " + ", ".join(s.replace("_", " ").lower() for s in stats["suspect"])
    return text


def _labels() -> dict[str, str]:
    out: dict[str, str] = {}
    f = config.RUNS / "labels.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            row = _json_line(line)
            if isinstance(row, dict) and isinstance(row.get("run_id"), str) and row.get("label") in LABELS:
                out[row["run_id"]] = row["label"]  # a hand-edited bad line is skipped, never a 500
    return out


def add_label(run_id: str, label: str) -> None:
    """A person's label on a run (real / false / unsure), appended to runs/labels.jsonl; the newest one wins."""
    with (config.RUNS / "labels.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"run_id": run_id, "label": label, "ts": datetime.now().isoformat(timespec="seconds")}) + "\n")


def _json_line(line: str) -> dict[str, Any] | None:
    try:
        return json.loads(line)
    except ValueError:
        return None

COUNTED = ("platform", "sweep")  # test-stream and fault-lab runs are shown, never counted (D-29)


def source(name: str, has_fault: bool, platform: set[str]) -> str:
    """platform (aha/Manorama targets) / sweep (catalogue item) / fault (inject.py) / test (public test stream)."""
    if name.startswith("sweep-"):
        return "sweep"
    if name == "lab-live" or has_fault:
        return "fault"
    return "platform" if name in platform or name.startswith(("title-", "search-")) else "test"  # a monitor's catalogue title (D-75) or searched name (D-76)


def run_facts(folder: Path) -> dict[str, Any] | None:
    """What a run folder's files say (the run index row, D-52). None while the run is in progress (no result.json)."""
    res = _json(folder / "result.json")
    started = _started(folder.name)
    if not res or not started:
        return None
    samples = _json(folder / "samples.json", [])
    has_fault = (folder / "fault.json").exists()
    return {"id": folder.name, "target": folder.name[16:], "started_at": started, "ok": bool(res.get("ok")),
            "reasons": res.get("reasons", []), "stats": res.get("stats", {}),
            "duration_s": round(samples[-1]["ts"], 1) if samples and "ts" in samples[-1] else None,
            "files": sorted(f.name for f in folder.iterdir() if f.name in EVIDENCE),
            "has_fault": has_fault, "fault": _json(folder / "fault.json") if has_fault else None}


def run_record(folder: Path, labels: dict[str, str] | None = None, platform: set[str] | None = None,
               swept: dict[str, dict[str, Any]] | None = None, titles: dict[str, str] | None = None) -> dict[str, Any] | None:
    """One run folder -> one record. None while the run is still in progress (no result.json yet)."""
    facts = run_facts(folder)
    return build_record(facts, labels, platform, swept, titles) if facts else None


def build_record(facts: dict[str, Any], labels: dict[str, str] | None = None, platform: set[str] | None = None,
                 swept: dict[str, dict[str, Any]] | None = None, titles: dict[str, str] | None = None) -> dict[str, Any]:
    """Run facts (from the folder or the run index) -> the record the pages show."""
    ok, reasons, stats, name = facts["ok"], facts["reasons"], facts["stats"], facts["target"]
    src = source(name, facts["has_fault"], platform if platform is not None else {t["id"] for t in targets()})
    result, summary, title = result_word(ok, reasons, stats), plain(ok, reasons, stats), (titles or {}).get(name, name)
    if src == "sweep":
        row = (swept if swept is not None else sweep.load_done(config.RUNS / "sweep" / "results.jsonl")).get(name[6:], {})
        title = row.get("title", title)
        if row.get("result") == "NOT_AVAILABLE":  # the platform said "not released yet": not a failure
            result, summary = "NOT_AVAILABLE", "Not released yet (platform message), nothing to play"
        elif result == "BLOCKED" and row.get("run") == facts["id"] and row.get("result") in ("FAIL", "ERROR"):
            # login was checked: this title's stream (FAIL), or can't tell (sweep ERROR = our side, retried)
            result = "FAIL" if row["result"] == "FAIL" else "MONITOR_ERROR"
            summary = str(row.get("reason", summary)).capitalize()
    elif src == "fault":
        fault = facts["fault"]
        if isinstance(fault, dict):
            title = f"Fault: {str(fault.get('case', '?')).replace('_', ' ')}"
            summary = f"Fault test, expected {fault.get('expect') or 'PASS'} · {summary}"
        else:  # lab run from before inject.py wrote fault.json: the case is unknown, don't guess it
            title, summary = "Fault: live lab", f"Fault test (case not recorded) · {summary}"
    return {
        "id": facts["id"], "target": name, "started_at": facts["started_at"].isoformat(), "source": src, "title": title,
        "result": result, "ok": ok, "reasons": reasons, "stats": stats,
        "summary": summary,
        "lines": [rules.summary(rules.Verdict(False, [r], {k: v for k, v in stats.items() if k != "net_errors"}))
                  for r in reasons],
        "duration_s": facts["duration_s"],
        "files": facts["files"],
        "label": (labels or {}).get(facts["id"]),
    }


def run_log(folder: Path, samples: list[dict[str, Any]]) -> list[str]:
    """The check's step log (log.txt). Older runs have none: rebuilt from their once-a-second readings."""
    f = folder / "log.txt"
    if f.exists():
        return f.read_text(encoding="utf-8", errors="replace").splitlines()
    if not samples:
        return []
    return ["(older run: no step log was saved; these are its once-a-second readings)"] +         [evidence.sample_line(s) for s in samples if isinstance(s, dict)]


def all_runs() -> list[dict[str, Any]]:
    """Every finished run (platform, catalogue sweep, test stream, fault lab), newest first. D-29.
    Finished runs come from the run index in Postgres (D-52); runs that just ended are read from their files."""
    if not config.RUNS.exists():
        return []
    labels, swept = _labels(), sweep.load_done(config.RUNS / "sweep" / "results.jsonl")
    platform = {t["id"] for t in targets()}
    titles = {t["name"]: t["title"] for t in config.load_targets() if t.get("title")}
    from monitor import titles as catalogue

    for t in config.load_targets():  # a picked catalogue title's run (title-<id>, D-75) shows the title's real name
        if t.get("catalog"):
            titles |= {f"title-{i}": r["title"] for i, r in catalogue.by_id(config.project_of(t)).items() if r.get("title")}
    return [build_record(f, labels, platform, swept, titles) for f in runindex.all_facts()]


def project_of_run(target: str, source: str | None, by_name: dict[str, dict[str, Any]] | None = None) -> str | None:
    """The project a run belongs to: its target's; catalogue runs (sweep / title / search) the catalogue target's;
    test-stream and lab runs whose target is gone (removed, or a disabled dashboard stream) test-streams."""
    by_name = by_name if by_name is not None else {t["name"]: t for t in config.load_targets()}
    if t := by_name.get(target):
        return config.project_of(t)
    if target.startswith(("sweep-", "title-", "search-")):
        cat = by_name.get(sweep.TARGET)
        return config.project_of(cat) if cat else None
    if target.startswith("lab-") or source in ("test", "fault"):
        return "test-streams"
    return None


def counted(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs that count toward failures, incidents and health: real platform + catalogue sweep only."""
    return [r for r in runs if r["source"] in COUNTED]


def targets() -> list[dict[str, Any]]:
    """Platform targets from targets.yaml (public test streams left out), without query strings or login paths."""
    out = []
    for t in config.load_targets():
        kind = t.get("kind", "hls")
        if kind in config.TEST_KINDS:
            continue
        out.append({
            "id": t["name"], "title": t.get("title") or t["name"], "kind": kind,
            "type": "control" if t.get("control") else "live" if t.get("live") else "page" if kind == "page" else "vod",
            "env": "platform" if kind not in config.TEST_KINDS else "public",
            "auth": "required" if config.needs_login(t) else "none",
            "audio": bool(t.get("expect_audio", True)), "window_s": t.get("window_s"),
            "url": evidence.clean_url(t.get("url", "")),
            "logged_in": config.needs_login(t) and (config.ROOT / config.state_path(t)).exists(),
        })
    return out


def incidents(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same rule as check.update_state: 2 failed runs in a row open an incident, the next PASS closes it.
    Only platform + sweep runs; NOT_AVAILABLE, BLOCKED (login expired: one account problem, BR-003,
    not a channel outage) and MONITOR_ERROR (our side broke) neither fail nor pass."""
    runs = [r for r in counted(runs) if r["result"] not in ("NOT_AVAILABLE", "BLOCKED", "MONITOR_ERROR")]
    out: list[dict[str, Any]] = []
    for name in {r["target"] for r in runs}:
        streak: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None
        for r in sorted((r for r in runs if r["target"] == name), key=lambda r: r["id"]):
            if r["ok"]:
                if cur:
                    cur.update(open=False, ended_at=r["started_at"])
                    out.append(cur)
                streak, cur = [], None
                continue
            streak.append(r)
            if cur:
                cur["runs"].append(r["id"])
                cur["last_at"] = r["started_at"]
            elif len(streak) >= 2:
                cur = {"key": f"{name}@{streak[0]['id']}", "target": name, "title": streak[-1].get("title") or name, "reason": streak[-1]["summary"], "result": streak[-1]["result"],
                       "started_at": streak[0]["started_at"], "ended_at": None, "open": True,
                       "runs": [s["id"] for s in streak], "last_at": streak[-1]["started_at"]}
        if cur:
            out.append(cur)
    out.sort(key=lambda i: i["started_at"], reverse=True)
    return sorted(out, key=lambda i: not i["open"])  # open first, newest first within each group


def status() -> dict[str, Any]:
    """running (lock held) / paused (kill switch) / idle, plus the run in progress if any."""
    lock = config.RUNS / ".lock"
    running = state.lock_held(lock)  # held while its owner runs (D-73)
    current = None
    if running and config.RUNS.exists():
        # any source; a folder left by a crashed run (no result.json) is ignored after 10 min
        pending = [p for p in config.RUNS.iterdir() if p.is_dir() and _started(p.name) and not (p / "result.json").exists()
                   and time.time() - p.stat().st_mtime < 600]
        if pending:
            p = max(pending)
            platform = {t["id"] for t in targets()}
            name = p.name[16:]
            title = sweep.load_done(config.RUNS / "sweep" / "results.jsonl").get(name[6:], {}).get("title") if name.startswith("sweep-") else None
            if name.startswith("sweep-") and not title:  # not in results yet: look it up in the catalogue
                cat = _json(config.RUNS / "catalog-myplex.json", []) or []
                title = next((x.get("title") for x in cat if str(x.get("id")) == name[6:]), None)
            if name.startswith("title-"):  # a monitor's catalogue title (D-75)
                from monitor import titles

                title = (titles.find(name[6:]) or ({"title": None},))[0]["title"]
            if name.startswith("search-"):  # a monitor's searched name (D-76): the slug before the short hash
                title = name[7:].rsplit("-", 1)[0].replace("-", " ")
            current = {"id": p.name, "target": name, "source": source(name, (p / "fault.json").exists(), platform), "title": title or name,
                       "started_at": _started(p.name).isoformat(),  # type: ignore[union-attr]
                       "elapsed_s": round(time.time() - p.stat().st_ctime), "log": run_log(p, [])[-15:]}
    paused = (config.RUNS / "PAUSE").exists()
    since = datetime.fromtimestamp((config.RUNS / "PAUSE").stat().st_mtime).isoformat() if paused else None
    health = services()  # one database try: when it is down, job_info would only wait for the same timeout again
    return {"state": "paused" if paused else "running" if running else "idle", "paused_since": since, "current": current,
            "now": datetime.now().isoformat(), "job": job_info() if health["db"] else None, "health": health,
            "watching": _watching() if health["db"] else 0}  # Live Run (D-121): items playing non-stop now


def _watching() -> int:
    """Live Run items playing now on any project (heartbeat within a minute)."""
    try:
        from monitor import db
        return db.connect().execute("SELECT count(*) AS n FROM live_watch WHERE ended_at IS NULL AND last_beat > now() - interval '60 seconds'").fetchone()["n"]
    except Exception:  # noqa: BLE001  # before migration 013, or the table is busy: none shown
        return 0


def health(runs: list[dict[str, Any]]) -> dict[str, Any]:
    runs = counted(runs)
    now = datetime.now()
    per_hour = [0] * 24
    for r in runs:
        age_h = (now - datetime.fromisoformat(r["started_at"])).total_seconds() / 3600
        if 0 <= age_h < 24:
            per_hour[23 - int(age_h)] += 1
    disk = shutil.disk_usage(config.RUNS if config.RUNS.exists() else config.ROOT)
    logins = [{"target": t["id"], "logged_in": t["logged_in"]} for t in targets() if t["auth"] == "required"]
    return {"last_run_at": runs[0]["started_at"] if runs else None,
            "runs_today": sum(r["started_at"][:10] == now.date().isoformat() for r in runs),
            "runs_last_hour": per_hour[-1], "per_hour": per_hour,
            "disk_used_pct": round(100 * disk.used / disk.total), "logins": logins,
            "monitor_errors": sum(r["result"] == "MONITOR_ERROR" for r in runs)}


def audit(action: str, request: Request, **extra: Any) -> None:
    config.RUNS.mkdir(exist_ok=True)
    who = request.client.host if request.client else "?"
    row = {"ts": datetime.now().isoformat(timespec="seconds"), "action": action, "from": who,
           "user": getattr(request.state, "user", None), **extra}
    with (config.RUNS / "audit.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def _run_folder(run_id: str) -> Path:
    folder = (config.RUNS / run_id).resolve()
    if folder.parent != config.RUNS.resolve() or not _started(run_id) or not folder.is_dir():
        raise HTTPException(404)
    return folder
