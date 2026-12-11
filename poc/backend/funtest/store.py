"""Functional testing in Postgres (D-134): runs, discovered pages, test cases and results (migration 020)."""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from monitor import db

FACT_KEYS = ("links", "buttons", "inputs", "forms", "search", "video", "open_error", "h1", "menu", "broken_images", "no_alt", "unnamed",
             "unlabeled", "js_errors", "bad_requests", "load_s", "template",
             "activity", "path", "small_targets", "crashes")  # Android screens (D-144); web pages leave them empty


def new_run(project: str, platform: str, kind: str, by: str, test_keys: list[str] | None = None, parent: int | None = None) -> int:
    return db.connect().execute(
        "INSERT INTO ft_runs (project, platform, kind, by_who, test_keys, parent_run) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
        (project, platform, kind, by, Jsonb(test_keys) if test_keys is not None else None, parent)).fetchone()["id"]


def run(rid: int) -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM ft_runs WHERE id=%s", (rid,)).fetchone()


def update(rid: int, **cols: Any) -> None:
    sets = ", ".join(f"{k}=%s" for k in cols)
    db.connect().execute(f"UPDATE ft_runs SET {sets} WHERE id=%s", (*cols.values(), rid))


def save_pages(rid: int, pages: list[dict[str, Any]]) -> None:
    with db.connect().cursor() as cur:
        cur.executemany("INSERT INTO ft_pages (run_id, url, final_url, status, title, depth, error, facts, shot) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        [(rid, p["url"], p.get("final_url"), p.get("status"), p.get("title"), p.get("depth"), bool(p.get("error")),
                          Jsonb({k: p.get(k) for k in FACT_KEYS}), p.get("shot")) for p in pages])


def save_tests(platform: str, tests: list[dict[str, Any]], retire: bool = True) -> dict[str, int]:
    """Upsert this Discover's tests; tests of the platform it no longer finds are retired (kept, inactive) unless
    retire=False (Fill gaps only adds)."""
    con = db.connect()
    with con.transaction():
        before = {r["key"] for r in con.execute("SELECT key FROM ft_tests WHERE platform=%s AND active", (platform,))}
        with con.cursor() as cur:
            cur.executemany("INSERT INTO ft_tests (platform, key, kind, name, spec) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (platform, key) "
                            "DO UPDATE SET name=EXCLUDED.name, spec=EXCLUDED.spec, active=true, last_seen=now()",
                            [(platform, t["key"], t["kind"], t["name"], Jsonb(t["spec"])) for t in tests])
        now = {t["key"] for t in tests}
        gone = con.execute("UPDATE ft_tests SET active=false WHERE platform=%s AND active AND NOT (key = ANY(%s)) RETURNING key",
                           (platform, list(now))).fetchall() if retire else []
    return {"tests": len(now), "new": len(now - before), "retired": len(gone)}


def tests(platform: str, keys: list[str] | None = None) -> list[dict[str, Any]]:
    if keys is not None:
        return db.connect().execute("SELECT * FROM ft_tests WHERE platform=%s AND key = ANY(%s) ORDER BY kind, name", (platform, keys)).fetchall()
    return db.connect().execute("SELECT * FROM ft_tests WHERE platform=%s AND active ORDER BY kind, name", (platform,)).fetchall()


def add_result(rid: int, t: dict[str, Any], r: dict[str, Any]) -> None:
    con = db.connect()
    con.execute("INSERT INTO ft_results (run_id, test_key, kind, name, state, reason, expected, actual, shot, log, seconds, steps, video, device, device_log) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", (rid, t["key"], t["kind"], t["name"], r["state"], r["reason"][:500],
                                                                        r["expected"][:500], r["actual"][:500], r["shot"], Jsonb(r["log"][-60:]), r["seconds"],
                                                                        Jsonb(r.get("steps") or []), r.get("video"), r.get("device"), r.get("device_log")))
    col = {"passed": "passed", "failed": "failed", "error": "errors", "skipped": "skipped"}[r["state"]]
    con.execute(f"UPDATE ft_runs SET done = done + 1, {col} = {col} + 1 WHERE id=%s", (rid,))


def failed_keys(rid: int) -> list[str]:
    return [r["test_key"] for r in db.connect().execute("SELECT test_key FROM ft_results WHERE run_id=%s AND state IN ('failed', 'error')", (rid,))]


def save_map(rid: int, screens: list[dict[str, Any]], actions: list[dict[str, Any]]) -> None:
    """The screens a Discover explored and every control it found on them (D-138)."""
    with db.connect().cursor() as cur:
        cur.executemany("INSERT INTO ft_screens (run_id, fp, url, template, path, depth, title, controls, browser) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        [(rid, x["fp"], x["url"], x["template"], Jsonb(x["path"]), x["depth"], x["title"], x["controls"], x["browser"]) for x in screens])
        cur.executemany("INSERT INTO ft_actions (run_id, from_fp, url, template, path, action, label, in_nav, card, status, outcome, reason, seconds, to_fp, browser) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        [(rid, x["from_fp"], x["url"], x["template"], Jsonb(x["path"]), Jsonb(x["action"]), x["label"][:300], x["in_nav"], x["card"],
                          x["status"], Jsonb(x["outcome"]) if x["outcome"] else None, x["reason"][:300], x["seconds"], x["to_fp"], x["browser"]) for x in actions])


def last_map(platform: str) -> tuple[int | None, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """The platform's current map: the last finished Discover plus the Fill-gaps runs after it (pages, screens, actions)."""
    con = db.connect()
    d = con.execute("SELECT id FROM ft_runs WHERE platform=%s AND kind='discover' AND state='passed' ORDER BY id DESC LIMIT 1", (platform,)).fetchone()
    if not d:
        return None, [], [], []
    ids = [d["id"], *(r["id"] for r in con.execute("SELECT id FROM ft_runs WHERE platform=%s AND kind='gaps' AND id > %s AND state IN ('passed', 'failed')",
                                                    (platform, d["id"])))]
    pages = list({x["url"]: x for x in con.execute("SELECT * FROM ft_pages WHERE run_id = ANY(%s) ORDER BY id", (ids,))}.values())  # each page once
    screens = con.execute("SELECT * FROM ft_screens WHERE run_id = ANY(%s) ORDER BY id", (ids,)).fetchall()
    acts = con.execute("SELECT * FROM ft_actions WHERE run_id = ANY(%s) ORDER BY id", (ids,)).fetchall()
    # one row per control, counted the way the explorer claims it (header controls once, others once per page type);
    # a control not tried in Discover but tried by a later Fill gaps run keeps the later, real result
    latest: dict[Any, dict[str, Any]] = {}
    for a in acts:
        act = a["action"]
        k = ("card", a["template"], act.get("to")) if act["role"] == "card" else (
            "*" if a["in_nav"] else a["template"], act["role"], act["name"], act.get("value"))
        if k not in latest or latest[k]["status"] == "budget" or a["status"] != "budget":
            latest[k] = a
    return d["id"], pages, screens, list(latest.values())


def user_journeys(platform: str) -> list[dict[str, Any]]:
    return db.connect().execute("SELECT * FROM ft_journeys WHERE platform=%s AND active ORDER BY id", (platform,)).fetchall()
