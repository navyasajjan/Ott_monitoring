"""B1 (D-52): the run index in Postgres gives the same records as reading the run folders, takes a run only
once its folder has settled, drops rows whose folder is gone, and the dashboard still works without Postgres.
Also: migrations run once, and the old SQLite packages are copied once with their ids."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import psycopg
import pytest

from monitor import config, db, jobqueue, store
from monitor.dashboard.services import readers, runindex

TARGETS = [{"name": "chan", "kind": "page", "url": "https://x/live"}, {"name": "test", "kind": "hls", "url": "https://x/a.m3u8"}]


def make_run(name: str, ok: bool = True, reasons: list[str] | None = None, stats: dict | None = None,
             fault: str | None = None, age_s: float = 3600) -> Path:
    d = config.RUNS / name
    d.mkdir()
    (d / "result.json").write_text(json.dumps({"ok": ok, "reasons": reasons or [], "stats": stats or {"start_s": 2.5, "z": 1, "a": 2}}))
    (d / "samples.json").write_text(json.dumps([{"t": 0, "ts": 0.3}, {"t": 1, "ts": 25.44}]))
    (d / "shot.png").write_bytes(b"png")
    if fault is not None:
        (d / "fault.json").write_text(fault)
    old = time.time() - age_s
    os.utime(d / "result.json", (old, old))
    return d


@pytest.fixture()
def runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None) -> Path:
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(config, "load_targets", lambda: TARGETS)
    return tmp_path


def indexed() -> set[str]:
    return {r["id"] for r in db.connect().execute("SELECT id FROM runs")}


def from_files() -> list[dict]:
    """The records exactly as before B1: every folder read from its files."""
    folders = sorted((p for p in config.RUNS.iterdir() if p.is_dir() and readers._started(p.name)), reverse=True)
    return [r for r in (readers.run_record(p, readers._labels(), {"chan"}, {}, {}) for p in folders) if r]


def test_index_gives_the_same_records_as_the_files(runs: Path) -> None:
    make_run("20261123-100000_chan", False, ["BLACK"], {"black_s": 6.0})
    make_run("20261123-101500_chan")
    make_run("20261123-102000_test", fault=json.dumps({"case": "freeze", "expect": "FROZEN"}))
    make_run("20261123-102500_test", fault="not json")
    make_run("20261123-103000_sweep-42", False, ["SESSION_EXPIRED"])
    first = readers.all_runs()  # stores them
    assert indexed() == {p.name for p in runs.iterdir()}
    second = readers.all_runs()  # now read from Postgres
    assert first == second == from_files()
    assert [r["source"] for r in second] == ["sweep", "fault", "fault", "platform", "platform"]
    assert json.dumps(second[-1]["stats"]) == json.dumps({"black_s": 6.0})  # key order and numbers kept
    assert second[0]["duration_s"] == 25.4


def test_a_run_that_just_ended_is_shown_but_not_stored_yet(runs: Path) -> None:
    make_run("20261123-100000_chan", age_s=10)
    (runs / "20261123-101500_chan").mkdir()  # still running: no result.json
    assert [r["id"] for r in readers.all_runs()] == ["20261123-100000_chan"]
    assert indexed() == set()


def test_a_deleted_folder_leaves_the_index(runs: Path) -> None:
    d = make_run("20261123-100000_chan")
    readers.all_runs()
    import shutil
    shutil.rmtree(d)
    assert readers.all_runs() == []
    assert indexed() == set()


def test_a_row_postgres_refuses_is_still_shown(runs: Path) -> None:
    d = make_run("20261123-100000_chan")
    (d / "result.json").write_text('{"ok": true, "reasons": [], "stats": {"x": NaN}}')  # Python writes NaN, Postgres refuses it
    os.utime(d / "result.json", (0, 0))
    assert [r["id"] for r in readers.all_runs()] == ["20261123-100000_chan"]
    assert indexed() == set()


def test_dashboard_works_without_postgres(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_run("20261123-100000_chan", False, ["FROZEN"])
    monkeypatch.setattr(db, "connect", lambda: (_ for _ in ()).throw(psycopg.OperationalError("connection refused")))
    assert readers.all_runs() == from_files()


def test_dashboard_works_when_postgres_stops_after_connecting(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_run("20261123-100000_chan")

    class Stale:
        def execute(self, *a: object) -> None:
            raise psycopg.OperationalError("server closed the connection unexpectedly")

    monkeypatch.setattr(db, "connect", lambda: Stale())
    assert readers.all_runs() == from_files()


def test_dashboard_works_without_database_url(runs: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    make_run("20261123-100000_chan")
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setattr(config, "ROOT", tmp_path)  # no .env here
    assert readers.all_runs() == from_files()


def test_labels_and_new_targets_apply_to_stored_runs(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_run("20261123-100000_other")
    readers.all_runs()
    (runs / "labels.jsonl").write_text(json.dumps({"run_id": "20261123-100000_other", "label": "real"}) + "\n")
    monkeypatch.setattr(config, "load_targets", lambda: TARGETS + [{"name": "other", "kind": "page", "url": "https://y"}])
    r = readers.all_runs()[0]
    assert (r["label"], r["source"]) == ("real", "platform")  # worked out when read, not frozen in the row


def test_migrations_run_once(pg: None) -> None:
    con = db.connect()
    assert db.migrate(con) == []
    assert con.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"] >= 1


def test_old_sqlite_packages_are_copied_once_with_their_ids(runs: Path) -> None:
    with closing(sqlite3.connect(runs / "monitor.db")) as lite, lite:
        lite.executescript("""CREATE TABLE packages (id INTEGER PRIMARY KEY, name TEXT, archived INTEGER, tests TEXT, targets TEXT, created_at TEXT, updated_at TEXT);
            CREATE TABLE executions (id INTEGER PRIMARY KEY, package_id INTEGER, started_at TEXT, tests TEXT, targets TEXT);
            INSERT INTO packages VALUES (5, 'Mine', 1, '["black-screen"]', '["chan"]', '2026-11-30T10:00:00', '2026-11-30T11:00:00');
            INSERT INTO executions VALUES (3, 5, '2026-11-30T12:00:00', '["black-screen"]', '["chan"]');""")
    assert store.all_packages() == [{"id": 5, "name": "Mine", "archived": True, "tests": ["black-screen"], "targets": ["chan"],
                                     "created_at": "2026-11-30T10:00:00", "updated_at": "2026-11-30T11:00:00"}]
    assert [e["id"] for e in store.executions(5)] == [3]
    assert store.create("New", [], ["chan"]) == 6  # ids continue after the copied ones
    assert store.add_execution(5, [], ["chan"], jobqueue.add("package", {"targets": ["chan"]}, "me")) == 4
    assert len(store.all_packages()) == 2  # copied once, not again


def test_targets_are_read_again_when_the_file_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "app_map.yaml").write_text("x: 1\n")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    f = tmp_path / "targets.yaml"
    f.write_text("targets:\n  - {name: a}\n")
    first = config.load_targets(f)
    first[0]["name"] = "changed by a caller"
    assert config.load_targets(f)[0]["name"] == "a"  # each caller gets its own copy
    f.write_text("targets:\n  - {name: b}\n")
    os.utime(f, (time.time() + 5, time.time() + 5))
    assert config.load_targets(f)[0]["name"] == "b"
