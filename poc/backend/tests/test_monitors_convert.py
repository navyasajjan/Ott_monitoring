"""Plan v2 M1 (D-62): packages and pipelines become monitors, history is copied, old tables stay as they
were, a second run adds nothing, and the 005 rollback removes the new tables cleanly."""

from __future__ import annotations

from psycopg.types.json import Jsonb

from monitor import backup, convert, db


def test_package_items_checks_first_then_flows() -> None:
    items = convert.package_items(["black-screen", "flow:1", "freeze-detection"], ["a", "b"])
    assert items == [{"kind": "check", "target": "a", "tests": ["black-screen", "freeze-detection"], "on_fail": "continue"},
                     {"kind": "check", "target": "b", "tests": ["black-screen", "freeze-detection"], "on_fail": "continue"},
                     {"kind": "flow", "flow": 1, "on_fail": "continue"}]
    assert convert.package_items(["flow:2"], ["a"]) == [{"kind": "flow", "flow": 2, "on_fail": "continue"}]  # no check without tests


def test_pipeline_is_flattened_in_run_order_keeping_on_fail() -> None:
    d = {"stages": [{"id": "late", "after": ["first"], "on_fail": "stop", "items": [{"kind": "package", "id": 7}]},
                    {"id": "first", "after": [], "on_fail": "continue", "items": [{"kind": "flow", "id": 1}]}]}
    items = convert.pipeline_items(d, {7: {"tests": ["black-screen", "flow:2"], "targets": ["t"]}})
    assert items == [{"kind": "flow", "flow": 1, "on_fail": "continue"},
                     {"kind": "check", "target": "t", "tests": ["black-screen"], "on_fail": "stop"},
                     {"kind": "flow", "flow": 2, "on_fail": "stop"}]


def _old_data(con) -> None:
    con.execute("INSERT INTO packages (id, name, archived, tests, targets, created_at, updated_at) VALUES "
                "(1, 'Smoke', false, %s, %s, 't', 't'), (2, 'Old', true, %s, %s, 't', 't')",
                (Jsonb(["black-screen", "flow:1"]), Jsonb(["control-apple-bipbop"]), Jsonb(["freeze-detection"]), Jsonb(["control-apple-bipbop"])))
    job = con.execute("INSERT INTO jobs (kind, args, state, requested_by, created_at, started_at, ended_at) VALUES ('package', %s, 'done', 'test', '2026-12-01T10:00:01', '2026-12-01T10:00:02', '2026-12-01T10:01:00') RETURNING id",
                      (Jsonb({"targets": ["control-apple-bipbop"]}),)).fetchone()["id"]
    con.execute("INSERT INTO executions (package_id, started_at, tests, targets, job_id) VALUES (1, '2026-12-01T10:00:00', %s, %s, %s)",
                (Jsonb(["black-screen"]), Jsonb(["control-apple-bipbop"]), job))
    d = {"name": "P", "stages": [{"id": "a", "name": "A", "after": [], "on_fail": "stop", "items": [{"kind": "package", "id": 1}]}]}
    con.execute("INSERT INTO pipelines (project, name, definition, created_at, updated_at) VALUES ('test-streams', 'P', %s, 't', 't')", (Jsonb(d),))
    con.execute("INSERT INTO pipeline_runs (pipeline_id, definition, state, stages, created_at) VALUES (1, %s, 'failed', %s, 't')",
                (Jsonb(d), Jsonb({"a": {"state": "FAILED"}})))


def _count(con, table: str) -> int:
    return con.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]


def test_dry_run_writes_nothing_and_apply_converts_everything_once(pg) -> None:
    con = db.connect()
    _old_data(con)
    before = {t: _count(con, t) for t in ("packages", "executions", "pipelines", "pipeline_runs")}

    p = convert.plan(con)
    assert _count(con, "monitors") == 0 and _count(con, "monitor_runs") == 0  # plan only reads
    assert {m["legacy"] for m in p["monitors"]} >= {"package:1", "package:2", "pipeline:1"}

    added = convert.apply(con)
    assert convert.check(con) == []
    assert added["runs"] == 2
    assert {t: _count(con, t) for t in before} == before  # old tables untouched

    smoke = con.execute("SELECT * FROM monitors WHERE legacy='package:1'").fetchone()
    assert smoke["items"] == convert.package_items(["black-screen", "flow:1"], ["control-apple-bipbop"])
    assert smoke["state"] == "stopped" and smoke["mode"] == "once" and smoke["alerts"]["slack"] is False
    assert con.execute("SELECT archived FROM monitors WHERE legacy='package:2'").fetchone()["archived"] is True
    hist = con.execute("SELECT * FROM monitor_runs WHERE legacy='execution:1'").fetchone()
    assert hist["monitor_id"] == smoke["id"] and hist["state"] == "legacy" and hist["created_at"] == "2026-12-01T10:00:00"
    assert hist["job_id"] is not None and isinstance(hist["started_at"], str) and hist["results"]["job_state"] == "done"
    assert con.execute("SELECT results FROM monitor_runs WHERE legacy='pipeline_run:1'").fetchone()["results"]["state"] == "failed"
    for m in con.execute("SELECT * FROM monitors WHERE legacy LIKE 'cron:%'"):  # never doubles the cron line
        assert m["state"] == "stopped" and m["mode"] == "scheduled" and m["live_every_min"] == 15

    assert convert.apply(con) == {"environments": 0, "accounts": 0, "monitors": 0, "runs": 0}  # second run adds nothing


def test_no_secret_in_accounts(pg) -> None:
    con = db.connect()
    convert.apply(con)
    for a in con.execute("SELECT * FROM test_accounts"):
        assert set(a) == {"id", "project", "environment_id", "label", "session_file", "note", "created_at"}  # a file name, no password column


def test_rollback_removes_005_and_it_can_be_applied_again(pg) -> None:
    con = db.connect()
    convert.apply(con)
    backup.rollback_005()
    assert con.execute("SELECT to_regclass('monitors') AS t").fetchone()["t"] is None
    assert "org_id" not in con.execute("SELECT * FROM projects LIMIT 1").fetchone()
    assert db.migrate(con) == ["005_monitors.sql", "007_schedule.sql", "008_run_timing.sql", "015_time_windows.sql"]  # 007, 008, 015 add to its tables: back with it
    assert _count(con, "monitors") == 0


def test_backup_commands_use_the_container() -> None:
    assert backup.dump_cmd()[:5] == ["docker", "compose", "exec", "-T", "db"] and "-Fc" in backup.dump_cmd()
    assert "--clean" in backup.restore_cmd()
