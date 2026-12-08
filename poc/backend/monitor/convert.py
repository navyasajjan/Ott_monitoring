"""Plan v2 M1 (D-62): copy packages, pipelines and their history into monitors, once.

Old tables are only read, never changed or deleted: they stay until the user approves dropping them.
Every converted row carries `legacy` ('package:3', 'execution:5', ...), so running it again adds nothing.
Pipeline branches are dropped (approved): stages become one ordered list in their run order."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import psycopg
from psycopg.types.json import Jsonb

from monitor import config, db, registry


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _iso(x: Any) -> str | None:
    """Job times may be text or timestamps: always ISO text, like the other run tables."""
    return x if x is None or isinstance(x, str) else x.isoformat(timespec="seconds")


def package_items(tests: list[str], targets: list[str]) -> list[dict[str, Any]]:
    """A package as monitor items: one check per target with its registry tests, then its flows (the order the
    worker ran them: check.py, then flow.py). A package ran every item even after a failure: on_fail continue."""
    checks = [t for t in tests if not t.startswith("flow:")]
    flows = [int(t[5:]) for t in tests if t.startswith("flow:") and t[5:].isdigit()]
    return ([{"kind": "check", "target": n, "tests": checks, "on_fail": "continue"} for n in targets if checks]
            + [{"kind": "flow", "flow": f, "on_fail": "continue"} for f in flows])



def order(stages: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Old pipeline stages in a runnable order (each after the ones it waited for); None if there was a cycle."""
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

def pipeline_items(definition: dict[str, Any], packages: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Stages in their run order, flattened; every item keeps its stage's on_fail. Branches are dropped."""
    out: list[dict[str, Any]] = []
    for st in order(definition["stages"]) or definition["stages"]:
        on_fail = st.get("on_fail", "stop")
        for it in st["items"]:
            if it["kind"] == "flow":
                out.append({"kind": "flow", "flow": it["id"], "on_fail": on_fail})
            elif (pk := packages.get(it["id"])) is not None:
                out += [{**x, "on_fail": on_fail} for x in package_items(pk["tests"], pk["targets"])]
    return out


def project_for(target_names: list[str], targets: dict[str, dict[str, Any]], default: str = "test-streams") -> str:
    """A package's project: its first known target's project."""
    return next((config.project_of(targets[n]) for n in target_names if n in targets), default)


def plan(con: psycopg.Connection) -> dict[str, list[dict[str, Any]]]:
    """Everything apply() would add, worked out from the old tables and targets.yaml. Writes nothing."""
    targets = {t["name"]: t for t in config.load_targets()}
    projects = con.execute("SELECT * FROM projects ORDER BY id").fetchall()
    have = {r["legacy"] for r in con.execute("SELECT legacy FROM monitors WHERE legacy IS NOT NULL")}
    have_runs = {r["legacy"] for r in con.execute("SELECT legacy FROM monitor_runs WHERE legacy IS NOT NULL")}
    have_env = {(r["project"], r["name"]) for r in con.execute("SELECT project, name FROM environments")}
    have_acc = {(r["project"], r["label"]) for r in con.execute("SELECT project, label FROM test_accounts")}

    envs, accounts, monitors, runs = [], [], [], []
    for p in projects:
        mine = [t for t in targets.values() if config.project_of(t) == p["id"]]
        name = "public" if p["id"] == "test-streams" else p["environment"]
        base = next((f"{u.scheme}://{u.netloc}" for t in mine if (u := urlsplit(t.get("url", ""))).netloc), None)
        if (p["id"], name) not in have_env:
            envs.append({"project": p["id"], "name": name, "base_url": base, "state": "active" if p["state"] == "active" else "blocked"})
        for t in mine:
            if config.needs_login(t) and (p["id"], f"{t['name']} login") not in have_acc:
                accounts.append({"project": p["id"], "label": f"{t['name']} login", "env": name,
                                 "session_file": str(config.state_path(t)).replace("\\", "/"),
                                 "note": "Saved session from `python check.py --login`; a person types the OTP"})

    # The 15-min cron check of each live platform page (README): now a scheduled monitor, left stopped so it
    # never doubles the cron; the user starts it once the cron line is removed (M2).
    runnable = [t["id"] for t in registry.TESTS if t["status"] in registry.RUNNABLE]
    for t in targets.values():
        if t.get("kind") == "page" and t.get("live") and t.get("source", "platform") == "platform" and f"cron:{t['name']}" not in have:
            monitors.append({"legacy": f"cron:{t['name']}", "project": config.project_of(t), "name": f"Live TV · {t.get('title') or t['name']}",
                             "items": [{"kind": "check", "target": t["name"], "tests": runnable, "on_fail": "continue"}],
                             "live_every_min": 15, "mode": "scheduled", "archived": False,
                             "alerts": {"slack": True, "after": 2, "recovery": True}, "account_of": t["name"],
                             "note": "Was the cron line (every 15 min). Start it here after removing the cron line."})

    packages = {r["id"]: r for r in con.execute("SELECT * FROM packages ORDER BY id")}
    for pk in packages.values():
        if f"package:{pk['id']}" not in have:
            monitors.append({"legacy": f"package:{pk['id']}", "project": project_for(pk["targets"], targets), "name": pk["name"],
                             "items": package_items(pk["tests"], pk["targets"]), "mode": "once", "archived": pk["archived"],
                             "alerts": {"slack": False, "after": 2, "recovery": True},  # package runs never alerted (--no-alert)
                             "note": f"Converted from package {pk['id']}"})
    for pl in con.execute("SELECT * FROM pipelines ORDER BY id"):
        if f"pipeline:{pl['id']}" not in have:
            monitors.append({"legacy": f"pipeline:{pl['id']}", "project": pl["project"], "name": pl["name"],
                             "items": pipeline_items(pl["definition"], packages), "mode": "once", "archived": pl["archived"],
                             "alerts": {"slack": False, "after": 2, "recovery": True},
                             "note": f"Converted from pipeline {pl['id']}; branches dropped (D-62): stages run in this order"})

    for ex in con.execute("SELECT e.*, j.state AS job_state, j.started_at AS js, j.ended_at AS je FROM executions e "
                          "LEFT JOIN jobs j ON j.id = e.job_id ORDER BY e.id"):
        if f"execution:{ex['id']}" not in have_runs:
            runs.append({"legacy": f"execution:{ex['id']}", "monitor": f"package:{ex['package_id']}", "job_id": ex["job_id"],
                         "definition": {"tests": ex["tests"], "targets": ex["targets"]},
                         "results": {"job_state": ex["job_state"]}, "created_at": ex["started_at"],
                         "started_at": _iso(ex["js"]), "ended_at": _iso(ex["je"])})
    for pr in con.execute("SELECT * FROM pipeline_runs ORDER BY id"):
        if f"pipeline_run:{pr['id']}" not in have_runs:
            runs.append({"legacy": f"pipeline_run:{pr['id']}", "monitor": f"pipeline:{pr['pipeline_id']}", "job_id": pr["job_id"],
                         "definition": pr["definition"], "results": {"state": pr["state"], "stages": pr["stages"]},
                         "created_at": pr["created_at"], "started_at": pr["started_at"], "ended_at": pr["ended_at"]})
    return {"environments": envs, "accounts": accounts, "monitors": monitors, "runs": runs}


def apply(con: psycopg.Connection) -> dict[str, int]:
    """Add what plan() lists, in one transaction (all or nothing). Returns how many rows of each were added."""
    p = plan(con)
    with con.transaction():
        for e in p["environments"]:
            con.execute("INSERT INTO environments (project, name, base_url, state) VALUES (%s,%s,%s,%s)",
                        (e["project"], e["name"], e["base_url"], e["state"]))
        env_id = {(r["project"], r["name"]): r["id"] for r in con.execute("SELECT id, project, name FROM environments")}
        for a in p["accounts"]:
            con.execute("INSERT INTO test_accounts (project, environment_id, label, session_file, note, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                        (a["project"], env_id.get((a["project"], a["env"])), a["label"], a["session_file"], a["note"], _now()))
        acc_id = {r["label"]: r["id"] for r in con.execute("SELECT id, label FROM test_accounts")}
        first_env = {}
        for (proj, _), i in sorted(env_id.items(), key=lambda kv: kv[1]):
            first_env.setdefault(proj, i)
        for m in p["monitors"]:
            con.execute("INSERT INTO monitors (project, name, environment_id, account_id, items, live_every_min, alerts, mode, note, legacy, archived, created_at, updated_at) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (m["project"], m["name"], first_env.get(m["project"]), acc_id.get(f"{m.get('account_of')} login"),
                         Jsonb(m["items"]), m.get("live_every_min"), Jsonb(m["alerts"]), m["mode"], m["note"], m["legacy"],
                         m["archived"], _now(), _now()))
        mon_id = {r["legacy"]: r["id"] for r in con.execute("SELECT id, legacy FROM monitors WHERE legacy IS NOT NULL")}
        for r in p["runs"]:
            con.execute("INSERT INTO monitor_runs (monitor_id, job_id, definition, state, results, legacy, created_at, started_at, ended_at) "
                        "VALUES (%s,%s,%s,'legacy',%s,%s,%s,%s,%s)",
                        (mon_id[r["monitor"]], r["job_id"], Jsonb(r["definition"]), Jsonb(r["results"]), r["legacy"],
                         r["created_at"], r["started_at"], r["ended_at"]))
    return {k: len(v) for k, v in p.items()}


def check(con: psycopg.Connection) -> list[str]:
    """After apply: every old package, pipeline and run has its converted row. Returns what is missing."""
    mons = {r["legacy"] for r in con.execute("SELECT legacy FROM monitors WHERE legacy IS NOT NULL")}
    runs = {r["legacy"] for r in con.execute("SELECT legacy FROM monitor_runs WHERE legacy IS NOT NULL")}
    missing = [f"package:{r['id']}" for r in con.execute("SELECT id FROM packages") if f"package:{r['id']}" not in mons]
    missing += [f"pipeline:{r['id']}" for r in con.execute("SELECT id FROM pipelines") if f"pipeline:{r['id']}" not in mons]
    missing += [f"execution:{r['id']}" for r in con.execute("SELECT id FROM executions") if f"execution:{r['id']}" not in runs]
    missing += [f"pipeline_run:{r['id']}" for r in con.execute("SELECT id FROM pipeline_runs") if f"pipeline_run:{r['id']}" not in runs]
    return missing


def main() -> None:
    import argparse
    import json

    from monitor import backup

    ap = argparse.ArgumentParser(description="Copy packages and pipelines into monitors (plan v2, D-62). Dry run unless --apply.")
    ap.add_argument("--apply", action="store_true", help="back up the database, then add the rows (old tables are not changed)")
    a = ap.parse_args()
    con = db.connect()
    if not a.apply:
        print(json.dumps(plan(con), indent=1, default=str))
        print("dry run: nothing written. Add --apply to back up and convert.")
        return
    print(f"backup: {backup.backup()}")
    print(f"added: {apply(con)}")
    missing = check(con)
    print("check: every old row converted" if not missing else f"check: MISSING {missing}")
    raise SystemExit(1 if missing else 0)


if __name__ == "__main__":
    main()
