"""D-108: a run of only test / lab stream checks plays up to PARALLEL items at once, each lane its own Chrome; anything
on a platform (or a title, search, flow, catalogue batch) still plays one at a time (Safety 4, BR-001)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from psycopg.types.json import Jsonb

from monitor import config, db, monitors
from monitor.cli import runmonitor
from monitor.detection import media

TEST = [{"name": f"t{i}", "source": "test", "live": False} for i in range(10)]
TARGETS = TEST + [{"name": "lab1", "source": "lab", "live": True}, {"name": "myplex-stag", "live": True}]


@pytest.fixture(autouse=True)
def _targets(monkeypatch) -> None:
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [dict(t) for t in TARGETS])
    monkeypatch.setattr(media, "linux_capture", lambda: False)
    monkeypatch.delenv("PARALLEL", raising=False)


def checks(*names: str) -> list[dict[str, Any]]:
    return [{"kind": "check", "target": n, "tests": [], "on_fail": "continue"} for n in names]


def test_lanes_only_for_our_own_streams() -> None:
    assert runmonitor.lanes(checks(*[f"t{i}" for i in range(10)]), TARGETS) == 4
    assert runmonitor.lanes(checks("t1", "lab1"), TARGETS) == 2  # never more lanes than items
    assert runmonitor.lanes(checks("t1", "myplex-stag"), TARGETS) == 1  # one platform target: the whole run plays alone
    assert runmonitor.lanes(checks("t1") + [{"kind": "title", "id": "1"}], TARGETS) == 1
    titles = [{"kind": "title", "id": str(i)} for i in range(6)]
    assert runmonitor.lanes(titles, TARGETS, allowed=4) == 4  # the project's written-OK limit (D-109)
    assert runmonitor.lanes(titles[:2], TARGETS, allowed=4) == 2 and runmonitor.lanes(titles, TARGETS, allowed=2) == 2
    assert runmonitor.lanes(checks("t1", "gone"), TARGETS) == 1  # unknown target: not known to be ours


def test_lanes_setting_and_docker(monkeypatch) -> None:
    many = checks(*[f"t{i}" for i in range(10)])
    monkeypatch.setenv("PARALLEL", "2")
    assert runmonitor.lanes(many, TARGETS) == 2
    monkeypatch.setenv("PARALLEL", "9")
    assert runmonitor.lanes(many, TARGETS) == 4  # never above PARALLEL
    monkeypatch.setenv("PARALLEL", "x")
    assert runmonitor.lanes(many, TARGETS) == 4
    monkeypatch.setattr(media, "linux_capture", lambda: True)  # one shared screen + sound card: clips would mix
    assert runmonitor.lanes(many, TARGETS) == 1
    assert runmonitor.lanes([{"kind": "title", "id": "1"}] * 4, TARGETS, allowed=4) == 1  # Docker: one for platforms too
    monkeypatch.setattr(media, "linux_capture", lambda: False)
    monkeypatch.setenv("PARALLEL", "1")  # .env switch: one at a time everywhere
    assert runmonitor.lanes([{"kind": "title", "id": "1"}] * 4, TARGETS, allowed=4) == 1


def _run(monkeypatch, items: list[dict[str, Any]], crash: str | None = None) -> tuple[dict[str, Any], list[str], int]:
    con = db.connect()
    mid = con.execute("INSERT INTO monitors (project, name, items, mode, state, created_at, updated_at) "
                      "VALUES ('test-streams','m',%s,'once','running','t','t') RETURNING id", (Jsonb(items),)).fetchone()["id"]
    rid = monitors.run_now(mid, "test")
    played: list[str] = []
    now = {"n": 0, "most": 0}

    async def fake(it: dict[str, Any], d: dict[str, Any], job_id: int | None) -> dict[str, Any]:
        played.append(it["target"])
        now["n"] += 1
        now["most"] = max(now["most"], now["n"])
        await asyncio.sleep(0.05)
        now["n"] -= 1
        if it["target"] == crash:
            raise RuntimeError("Chrome went away")
        return {"state": "PASSED"}
    monkeypatch.setattr(runmonitor, "run_item", fake)
    asyncio.run(runmonitor.run(rid))
    return monitors.run(rid), played, now["most"]


def test_twenty_test_streams_four_at_once_each_exactly_once(pg, monkeypatch) -> None:
    names = [f"t{i % 10}" for i in range(20)]
    r, played, most = _run(monkeypatch, checks(*names))
    rows = r["results"]["items"]
    assert most == 4 and sorted(played) == sorted(names)  # every item once, never twice
    assert [x["n"] for x in rows] == list(range(1, 21)) and {x["state"] for x in rows} == {"PASSED"}
    assert {x["chrome"] for x in rows} <= {1, 2, 3, 4} and r["state"] == "passed"


def test_a_platform_target_keeps_the_whole_run_one_at_a_time(pg, monkeypatch) -> None:
    r, played, most = _run(monkeypatch, checks("t1", "t2", "myplex-stag", "t3"))
    assert most == 1 and played == ["t1", "t2", "myplex-stag", "t3"] and "chrome" not in r["results"]["items"][0]


def test_a_crash_is_logged_once_and_the_other_lanes_go_on(pg, monkeypatch) -> None:
    r, played, _ = _run(monkeypatch, checks("t1", "t2", "t3", "t4", "t5"), crash="t2")
    rows = {x["item"]["target"]: x for x in r["results"]["items"]}
    assert played.count("t2") == 1  # never retried (BR-001)
    assert rows["t2"]["state"] == "ERROR" and "Chrome went away" in rows["t2"]["note"] and "took_s" in rows["t2"]
    assert all(rows[t]["state"] == "PASSED" for t in ("t1", "t3", "t4", "t5")) and r["state"] == "error"


def test_a_waiting_title_shows_its_name_and_a_started_item_its_clock(pg, monkeypatch) -> None:
    from monitor import titles

    monkeypatch.setattr(titles, "find", lambda cid: ({"title": "100 Crores"}, {}) if cid == "170493" else None)
    assert runmonitor.name_of({"kind": "title", "id": "170493"}) == {"title": "100 Crores"}
    assert runmonitor.name_of({"kind": "title", "id": "gone"}) == {} and runmonitor.name_of({"kind": "check", "target": "t1"}) == {}
    r, _, _ = _run(monkeypatch, checks("t1"))
    assert len(r["results"]["items"][0]["at"]) == 8  # HH:MM:SS


def test_a_platform_project_plays_as_many_as_its_setting(pg, monkeypatch) -> None:
    db.connect().execute("UPDATE projects SET streams_at_once=3 WHERE id='test-streams'")
    r, played, most = _run(monkeypatch, checks("t1", "myplex-stag", "t2", "t3", "t4", "t5"))
    assert most == 3 and sorted(played) == sorted(["t1", "myplex-stag", "t2", "t3", "t4", "t5"])


def test_a_catalogue_batch_row_says_what_it_plays() -> None:
    n = runmonitor.name_of({"kind": "sweep", "limit": 54, "types": ["shortVideo"], "again": True})["name"]
    assert n == "Checking up to 54 short videos one by one (never checked first, then the oldest)"
    assert "only ones never checked" in runmonitor.name_of({"kind": "sweep", "limit": 5, "types": ["movie", "tvEpisode"]})["name"]
