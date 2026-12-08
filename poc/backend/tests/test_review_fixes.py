"""Review of PRs #2-#5 (2026-12-05): fixes for findings still present on the stack's tip."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from monitor import alerts, config, db, jobqueue, monitors, state, worker
from monitor.cli import runmonitor
from monitor.detection.rules import Verdict


@pytest.fixture()
def st(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")
    sent: list[str] = []
    monkeypatch.setattr(alerts, "slack", lambda msg, ev=None: sent.append(msg))
    return sent


def test_a_run_that_may_not_alert_never_moves_the_count(st: list[str]) -> None:
    bad = Verdict(False, ["NO_START"])
    state.update_state("ch", bad, Path("."), alert=True)       # cron: 1 failure
    state.update_state("ch", bad, Path("."), alert=False)      # dashboard check with --no-alert
    assert json.loads(config.STATE_FILE.read_text())["ch"] == {"fails": 1, "down": False}
    state.update_state("ch", bad, Path("."), alert=True)       # cron again: the 2nd alerting failure alerts
    assert len(st) == 1 and "DOWN `ch`" in st[0]


def test_an_expired_login_counts_for_the_account_not_the_title(monkeypatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(runmonitor.state, "update_state", lambda key, *a, **k: seen.append(key))
    d = {"project": "aha", "environment": {"name": "staging"}}
    runmonitor.count(d, "title:x/7", Verdict(False, ["SESSION_EXPIRED"]), Path("."), "T")
    runmonitor.count(d, "title:x/7", Verdict(False, ["NO_START"]), Path("."), "T")
    assert seen == ["account:aha/staging", "title:x/7"]
    runmonitor.count(d, "title:x/7", Verdict(True), Path("."), "T")  # a real pass also clears the login incident
    assert seen[2:] == ["title:x/7", "account:aha/staging"]


def test_old_counts_carry_over_and_messages_name_the_target(st: list[str]) -> None:
    """D-89: a target DOWN under its pre-D-89 key still gets its RESOLVED; the message names it, not the key."""
    config.STATE_FILE.write_text(json.dumps({"chan": {"fails": 2, "down": True}}))
    state.update_state("check:aha/staging/m1/chan/all", Verdict(True), Path("."), True, label="chan", legacy="chan")
    assert st == [":white_check_mark: RESOLVED `chan` is playing again"]
    assert "chan" not in json.loads(config.STATE_FILE.read_text())


def test_a_check_item_with_an_expired_login_blocks_the_items_after_it(tmp_path: Path) -> None:
    row = {"ok": False, "reasons": ["SESSION_EXPIRED"], "out": str(tmp_path / "none")}
    assert runmonitor.check_result([], row)["login_expired"] is True


def test_a_list_play_selector_does_not_break_target_loading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "app_map.yaml").write_text("play_button: '#play'\n", encoding="utf-8")
    t = tmp_path / "targets.yaml"
    t.write_text("targets:\n  - {name: a, play_selector: [x]}\n  - {name: b, play_selector: play_button}\n", encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    got = {x["name"]: x["play_selector"] for x in config._read_targets(t)[0]}
    assert got == {"a": ["x"], "b": "#play"}


def test_a_job_whose_setup_fails_is_finished_not_left_running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg: None) -> None:
    (tmp_path / "jobs").mkdir()
    monkeypatch.setattr(config, "RUNS", tmp_path)
    monkeypatch.setattr(worker, "busy", lambda: None)

    def boom(job: dict) -> str:
        raise RuntimeError("lookup failed")
    monkeypatch.setattr(worker, "job_project", boom)
    jid = jobqueue.add("live", {}, "me")
    with pytest.raises(RuntimeError):
        worker.run_next()
    j = jobqueue.get(jid)
    assert j["state"] == "failed" and "RuntimeError" in j["note"]


def test_pausing_a_monitor_never_aborts_a_run_the_worker_already_took(pg: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [{"name": "vod1", "live": False, "kind": "hls"}])
    con = db.connect()
    mid = con.execute("INSERT INTO monitors (project, name, items, mode, state, created_at, updated_at) VALUES "
                      "('test-streams','m','[{\"kind\":\"check\",\"target\":\"vod1\",\"tests\":[]}]','once','running','t','t') "
                      "RETURNING id").fetchone()["id"]
    taken = monitors.run_now(mid, "me", queue=True)
    waiting = monitors.run_now(mid, "me", queue=True)
    assert jobqueue.claim()["id"] == monitors.run(taken)["job_id"]  # the worker took the first; its run is still 'queued'
    monitors.set_state(mid, "paused")
    assert jobqueue.get(monitors.run(taken)["job_id"])["cancel"] is False
    assert monitors.run(taken)["state"] == "queued" and monitors.run(waiting)["state"] == "cancelled"


def test_check_counts_are_kept_apart_by_project_environment_monitor_test_and_target(monkeypatch) -> None:
    """D-89: two monitors (or projects, environments, test sets) checking one target never share a DOWN count."""
    import asyncio

    from monitor import runner
    keys: list[str] = []

    async def fake_main(*a):
        keys.append(a[-1]({"name": "chan"})[0])
        return 0
    monkeypatch.setattr(runmonitor.config, "load_targets", lambda *a, **k: [{"name": "chan", "live": False}])
    monkeypatch.setattr(runmonitor, "where", lambda *a: None)
    monkeypatch.setattr(runner, "main", fake_main)
    base = {"project": "aha", "monitor": 1, "environment": {"name": "staging"}}
    for d, tests in ((base, ["black-screen"]), ({**base, "monitor": 2}, ["black-screen"]), ({**base, "project": "x"}, ["black-screen"]),
                     ({**base, "environment": {"name": "prod"}}, ["black-screen"]), (base, ["black-screen", "buffering"])):
        asyncio.run(runmonitor.run_item({"kind": "check", "target": "chan", "tests": tests}, d, None))
    assert keys[0] == "check:aha/staging/m1/chan/black-screen" and len(set(keys)) == 5
    assert runner.cron_keys({"name": "chan", "project": "aha", "env": "staging"}) == ("check:aha/staging/cron/chan", "account:aha/staging")
