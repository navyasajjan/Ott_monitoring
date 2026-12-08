"""The platform catalogue in Postgres (D-103): one row per title, new titles marked new, titles that disappear marked
removed (kept, never deleted). Each load is a catalogue_refreshes row.

The first load comes from the project's existing catalogue file (titles.source, aha: runs/catalog-myplex.json,
listed 2026-11-23); it happens by itself the first time the catalogue is read. "Get latest" (re-reading the lists
from the platform) is a later step and needs the user's OK first. Nothing here calls the platform.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from monitor import db, titles

PAGE = 50
# Catalogue page tabs -> the platform's own type names. Seasons and episodes are reached by opening a show.
TABS: dict[str, tuple[str, ...]] = {
    "live": ("live",), "movie": ("movie",), "shows": ("tvSeries", "microSeries"), "trailer": ("trailer",),
    "short": ("shortVideo",), "other": ("microDrama", "story", "promotion"),
}


def apply(project: str, raw: list[dict[str, Any]], at: datetime, source: str, who: str) -> dict[str, Any]:
    """Load one full list of the project's titles: insert new ones, refresh the ones still there (last_seen, and
    back from removed), mark the missing ones removed. Returns the refresh row."""
    extra = {str(x["id"]): x for x in raw if x.get("id") is not None}
    rows = [(project, r["id"], r["type"], r["title"], extra[r["id"]].get("code"), (r["path"] or "").split("?")[0] or None,
             extra[r["id"]].get("access"), extra[r["id"]].get("section"), r["series"], r["season"], at, at)
            for r in titles.build(raw)]
    con = db.connect()
    with con.transaction():
        con.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"catalogue:{project}",))  # one load per project at a time
        rid = con.execute("INSERT INTO catalogue_refreshes (project, source, started_at, by_who) VALUES (%s,%s,%s,%s) RETURNING id",
                          (project, source, at, who)).fetchone()["id"]
        known = {r["id"] for r in con.execute("SELECT id FROM catalogue_items WHERE project=%s", (project,))}
        with con.cursor() as cur:
            cur.executemany(
                "INSERT INTO catalogue_items (project, id, type, title, code, path, access, section, series_id, season_id, first_seen, last_seen) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (project, id) DO UPDATE SET type=EXCLUDED.type, "
                "title=EXCLUDED.title, code=EXCLUDED.code, path=EXCLUDED.path, access=EXCLUDED.access, section=EXCLUDED.section, "
                "series_id=EXCLUDED.series_id, season_id=EXCLUDED.season_id, last_seen=EXCLUDED.last_seen, removed_at=NULL", rows)
        seen = {r[1] for r in rows}
        gone = con.execute("UPDATE catalogue_items SET removed_at=%s WHERE project=%s AND removed_at IS NULL AND NOT (id = ANY(%s)) "
                           "RETURNING id", (at, project, list(seen))).fetchall()
        return con.execute("UPDATE catalogue_refreshes SET ended_at=now(), state='finished', total=%s, added=%s, removed=%s "
                           "WHERE id=%s RETURNING *", (len(seen), len(seen - known), len(gone), rid)).fetchone()


def ensure_loaded(project: str) -> None:
    """The first time: load the project's existing catalogue file, dated by the file, so nothing shows as new."""
    if db.connect().execute("SELECT 1 FROM catalogue_refreshes WHERE project=%s AND state='finished' LIMIT 1", (project,)).fetchone():
        return
    src = titles.source(project)
    if not src or not src[1].exists():
        return
    at = datetime.fromtimestamp(src[1].stat().st_mtime, timezone.utc)
    apply(project, json.loads(src[1].read_text(encoding="utf-8")), at, "file", f"first load from {src[1].name}")


def last_refresh(project: str) -> dict[str, Any] | None:
    return db.connect().execute("SELECT * FROM catalogue_refreshes WHERE project=%s ORDER BY started_at DESC, id DESC LIMIT 1",
                                (project,)).fetchone()


def listing(project: str, tab: str | None = None, q: str = "", access: str = "", new: bool = False, removed: bool = False,
            parent: str | None = None, page: int = 0) -> dict[str, Any]:
    """One page of titles. parent = a series (its seasons, and episodes with no season) or a season (its episodes).
    new = first seen in the latest load (never on the first load). removed = only titles that disappeared."""
    con = db.connect()
    refs = con.execute("SELECT started_at FROM catalogue_refreshes WHERE project=%s AND state='finished' ORDER BY started_at",
                       (project,)).fetchall()
    newest = refs[-1]["started_at"] if len(refs) > 1 else None  # the first load marks nothing new
    where, args = ["c.project=%s", "(c.removed_at IS NOT NULL) = %s"], [project, removed]
    if parent:
        where.append("(c.season_id=%s OR (c.series_id=%s AND (c.season_id IS NULL OR c.type IN ('tvSeason', 'microSeason'))))")
        args += [parent, parent]
    elif tab in TABS:
        where.append("c.type = ANY(%s)")
        args.append(list(TABS[tab]))
    if q.strip():
        where.append("c.title ILIKE %s")
        args.append(f"%{q.strip()}%")
    if access:
        where.append("c.access IS NULL" if access == "free" else "c.access=%s")
        args += [] if access == "free" else [access]
    if new:
        where.append("c.first_seen = %s")
        args.append(newest)
    sql = " AND ".join(where)
    total = con.execute(f"SELECT count(*) AS n FROM catalogue_items c WHERE {sql}", args).fetchone()["n"]
    items = con.execute(
        f"SELECT c.id, c.type, c.title, c.access, c.section, c.path, c.series_id, c.season_id, c.first_seen, c.last_seen, c.removed_at, "
        f"c.first_seen = %s AS new, (SELECT count(*) FROM catalogue_items k WHERE k.project=c.project AND k.removed_at IS NULL "
        f"AND (k.series_id=c.id OR k.season_id=c.id)) AS children "
        f"FROM catalogue_items c WHERE {sql} ORDER BY c.title, c.id LIMIT %s OFFSET %s",
        [newest, *args, PAGE, max(0, page) * PAGE]).fetchall()
    counts = {t: 0 for t in TABS}
    for r in con.execute("SELECT type, count(*) AS n FROM catalogue_items WHERE project=%s AND removed_at IS NULL GROUP BY type", (project,)):
        for t, kinds in TABS.items():
            if r["type"] in kinds:
                counts[t] += r["n"]
    gone = con.execute("SELECT count(*) AS n FROM catalogue_items WHERE project=%s AND removed_at IS NOT NULL", (project,)).fetchone()["n"]
    return {"total": total, "page": page, "page_size": PAGE, "items": items, "counts": counts, "removed": gone,
            "parent": con.execute("SELECT id, type, title, series_id FROM catalogue_items WHERE project=%s AND id=%s",
                                  (project, parent)).fetchone() if parent else None}
