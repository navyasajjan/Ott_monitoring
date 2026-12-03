"""Catalogue titles as monitor content (D-75): every discovered title of a project with its stable id, its type,
whether it can be played on its own, and the series / season it belongs to.

Source: the `catalog:` file of the project's platform target in targets.yaml (aha: runs/catalog-myplex.json, listed
from the app's carousel API on 2026-11-23). Discovery time = that file's time.

Series and seasons are groups, not playable items: pressing Start Watching on a series page plays one episode, which
says nothing about the rest. Picking a series or season adds its episodes one by one. An episode's series / season is
the entry's own `series` / `season` id when discovery recorded it; otherwise it is matched on aha's code names
(`<show>-ws-s02-ep5-te-2025` -> show, season 2) and marked `inferred`. Episodes whose code has no `-ws-` stay
ungrouped (still selectable one by one)."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from monitor import config

PLAYABLE = ("live", "movie", "tvEpisode", "trailer", "shortVideo", "microDrama")
GROUPS = ("tvSeries", "tvSeason", "microSeries", "microSeason")  # select their episodes; never played themselves
# anything else (promotion, story) is a collection page with nothing to play
MAX_TITLES = int(os.getenv("MONITOR_MAX_TITLES", "50"))  # per monitor (D-75); raise only with the platform's OK
OVERHEAD_S = 8  # page open + Start Watching + close, per title (sweep: ~28 s for a 20 s window)

_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def source(project: str) -> tuple[dict[str, Any], Path] | None:
    """The project's platform target that has a catalogue, and the catalogue file; None if it has none."""
    for t in config.load_targets():
        if config.project_of(t) == project and t.get("catalog"):
            return t, config.ROOT / t["catalog"]
    return None


def _show(code: str) -> tuple[str, list[str]] | None:
    """aha code -> (show, the tokens after -ws-); None when the code has no -ws- part."""
    show, sep, rest = code.partition("-ws-")
    return (show, rest.split("-")) if sep and show else None


def _season_no(tokens: list[str]) -> int | None:
    return next((int(t[1:]) for t in tokens if re.fullmatch(r"s\d{1,2}", t)), None)


def _owner(show: str, tokens: list[str], series: dict[str, list[dict[str, Any]]]) -> dict[str, Any] | None:
    """The one series of this show; with several (e.g. a Telugu and a Tamil one), the one whose language token the
    code also has. None when it is not one clear series."""
    cands = series.get(show) or []
    if len(cands) > 1:
        cands = [s for s in cands if s["_lang"] and s["_lang"] in tokens]
    return cands[0] if len(cands) == 1 else None


def build(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Catalogue entries -> content rows: id, title, type, path, playable / why not, series, season, inferred."""
    rows = [{"id": str(x["id"]), "title": x.get("title") or str(x["id"]), "type": x.get("type") or "?", "path": x.get("path") or "",
             "series": str(x["series"]) if x.get("series") else None, "season": str(x["season"]) if x.get("season") else None,
             "inferred": False} for x in raw if x.get("id") is not None]
    codes = {str(x["id"]): x.get("code") or "" for x in raw}
    series: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if r["type"] == "tvSeries" and (p := _show(codes[r["id"]])):
            lang = re.search(r"(?:^|-)([a-z]{2})-\d{4}$", codes[r["id"]])
            series.setdefault(p[0], []).append({**r, "_lang": lang[1] if lang else None})
    seasons: dict[str, dict[int, list[str]]] = {}  # series id -> season number -> season ids
    for r in rows:
        if r["type"] == "tvSeason" and not r["series"] and (p := _show(codes[r["id"]])) and (s := _owner(*p, series)):
            r["series"], r["inferred"] = s["id"], True
            seasons.setdefault(s["id"], {}).setdefault(_season_no(p[1]) or 1, []).append(r["id"])
    for r in rows:
        if r["type"] != "tvEpisode" or r["series"] or not (p := _show(codes[r["id"]])) or not (s := _owner(*p, series)):
            continue
        r["series"], r["inferred"] = s["id"], True
        mine = seasons.get(s["id"]) or {}
        no = _season_no(p[1])
        if no is None and len(mine) == 1:  # a one-season show: its episodes often carry no sNN
            no = next(iter(mine))
        if no in mine and len(mine[no]) == 1:
            r["season"] = mine[no][0]
    for r in rows:
        r["playable"] = r["type"] in PLAYABLE and bool(r["path"])
        r["why"] = None if r["playable"] else ("a group: pick its episodes" if r["type"] in GROUPS
                                               else "a collection page: nothing to play" if r["path"] else "no page address")
    return rows


def load(project: str) -> dict[str, Any]:
    """The project's catalogue: {discovered_at, items, file}; no items when the project has none. Re-read only when
    the file changes."""
    src = source(project)
    if not src or not src[1].exists():
        return {"discovered_at": None, "items": [], "file": str(src[1].name) if src else None}
    path = src[1]
    mtime = path.stat().st_mtime
    hit = _cache.get(str(path))
    if not hit or hit[0] != mtime:
        raw = json.loads(path.read_text(encoding="utf-8"))
        hit = (mtime, {"discovered_at": datetime.fromtimestamp(mtime).isoformat(timespec="seconds"), "items": build(raw),
                       "file": path.name})
        _cache[str(path)] = hit
    return hit[1]


def by_id(project: str) -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in load(project)["items"]}


def members(items: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Series / season id -> its playable episode ids, in catalogue order."""
    out: dict[str, list[str]] = {}
    for r in items:
        if r["playable"]:
            for g in (r["series"], r["season"]):
                if g:
                    out.setdefault(g, []).append(r["id"])
    return out


def find(content_id: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(content row, the platform target it plays on) for a content id of any project; None if unknown."""
    for t in config.load_targets():
        if t.get("catalog") and (r := by_id(config.project_of(t)).get(str(content_id))):
            return r, t
    return None
