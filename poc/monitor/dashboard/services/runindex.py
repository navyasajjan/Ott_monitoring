"""Run index (B1, D-52): one Postgres row per finished run folder, so a dashboard poll reads one table
instead of every folder. The folders stay the evidence and the source of truth: a folder without a row is
read from its files and added once it has settled, and a row whose folder is gone is dropped. Every
check, sweep, cron run and fault-lab run reaches the index this way; the engine writes nothing here."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Json

from monitor import config, db
from monitor.dashboard.services import readers

SETTLE_S = 300  # files still change after result.json (clip moved or deleted, fault.json, lab clean-up)
# shortcut: a row is not updated if its folder changes after SETTLE_S, and the index assumes one runs/ folder
# per database (rows of folders this process can't see are dropped); add a folder mtime / runs-root column
# when a later clean-up job or a 2nd dashboard with its own runs/ appears.

COLS = ("id", "target", "started_at", "ok", "reasons", "stats", "duration_s", "files", "has_fault", "fault")

log = logging.getLogger(__name__)


def all_facts() -> list[dict[str, Any]]:
    """Facts of every finished run, newest first. Postgres down: read every folder, as before B1."""
    folders = {e.name: Path(e.path) for e in os.scandir(config.RUNS) if e.is_dir() and readers._started(e.name)}
    try:
        con = db.connect()
        indexed = {r["id"]: r for r in con.execute("SELECT * FROM runs")}
        if gone := [i for i in indexed if i not in folders]:
            con.execute("DELETE FROM runs WHERE id = ANY(%s)", (gone,))
    except psycopg.OperationalError as e:  # not set up, not started, or stopped since the last poll
        log.warning("run index: Postgres not reachable (%s); reading run folders", (str(e).strip().splitlines() or ["?"])[0])
        return [f for f in (readers.run_facts(folders[n]) for n in sorted(folders, reverse=True)) if f]
    out, now = [], time.time()
    for name in sorted(folders, reverse=True):
        if name in indexed:
            out.append(indexed[name])
            continue
        facts = readers.run_facts(folders[name])
        if not facts:
            continue
        out.append(facts)
        try:
            settled = now - (folders[name] / "result.json").stat().st_mtime > SETTLE_S
        except FileNotFoundError:  # removed since it was read (inject.py eval tidies caught cases)
            continue
        if settled:
            _add(con, facts)
    return out


def _add(con: psycopg.Connection, facts: dict[str, Any]) -> None:
    try:
        with con.transaction():  # a savepoint: one bad row (e.g. NaN in stats) never stops the others
            con.execute(f"INSERT INTO runs ({', '.join(COLS)}) VALUES ({', '.join(['%s'] * len(COLS))}) ON CONFLICT (id) DO NOTHING",
                        [Json(facts[c]) if c in ("reasons", "stats", "files", "fault") and facts[c] is not None else facts[c] for c in COLS])
    except psycopg.Error as e:
        log.warning("run index: %s not stored (%s); it is read from its files", facts["id"], type(e).__name__)
