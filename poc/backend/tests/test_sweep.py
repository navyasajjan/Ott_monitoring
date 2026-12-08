"""Catalogue sweep: item order, resume, result words, clip cap and the end summary (no browser)."""

from __future__ import annotations

import json
from pathlib import Path

from monitor import config

from monitor import sweep

from monitor.detection import rules

CAT = [{"id": f"{t}{i}", "title": f"{t} {i}", "type": t, "path": f"/{t}/x{i}"}
       for t in ("movie", "tvEpisode", "trailer", "shortVideo", "tvSeries") for i in range(3)]


def test_order_mixes_types_and_skips_others() -> None:
    got = [x["id"] for x in sweep.order(CAT, sweep.TYPES)]
    assert got[:4] == ["movie0", "tvEpisode0", "trailer0", "shortVideo0"]
    assert len(got) == 12 and not any(i.startswith("tvSeries") for i in got)
    assert [x["id"] for x in sweep.order(CAT, ("trailer",))] == ["trailer0", "trailer1", "trailer2"]


def test_resume_skips_done_and_survives_bad_lines(tmp_path: Path) -> None:
    f = tmp_path / "results.jsonl"
    f.write_text('{"id": "movie0", "result": "PASS"}\nnot json\n{"id": "trailer0", "result": "FAIL"}\n'
                 '{"id": "movie0", "result": "FAIL"}\n', encoding="utf-8")
    done = sweep.load_done(f)
    assert set(done) == {"movie0", "trailer0"} and done["movie0"]["result"] == "FAIL"  # last line wins
    todo = sweep.to_check(sweep.order(CAT, sweep.TYPES), done, 3)
    assert [x["id"] for x in todo] == ["tvEpisode0", "shortVideo0", "movie1"]
    done["tvEpisode0"] = {"id": "tvEpisode0", "result": "ERROR"}  # the monitor broke: try it again next time
    assert [x["id"] for x in sweep.to_check(sweep.order(CAT, sweep.TYPES), done, 2)] == ["tvEpisode0", "shortVideo0"]
    assert sweep.load_done(tmp_path / "missing.jsonl") == {}


def test_classify_words() -> None:
    V = rules.Verdict
    assert sweep.classify(V(False, ["NO_START"]), notice=True) == ("NOT_AVAILABLE", "not released yet")
    assert sweep.classify(V(True, [], {"start_s": 2.34}), False) == ("PASS", "played, started in 2.3 s")
    assert sweep.classify(V(False, ["NO_START"]), False) == ("FAIL", "won't start")
    assert sweep.classify(V(False, ["BUFFERING", "FROZEN", "BLACK", "AUDIO_SILENT"]), False) == \
        ("FAIL", "buffering, frozen, black, no sound")
    assert sweep.classify(V(False, ["MONITOR_ERROR:TimeoutError"]), False) == ("ERROR", "monitor error: TimeoutError")
    # a "Coming soon" label on the page must not hide a title that started and then broke
    assert sweep.classify(V(False, ["FROZEN"], {"start_s": 2.0}), notice=True) == ("FAIL", "frozen")
    assert sweep.classify(V(True, [], {"start_s": 2.0}), notice=True)[0] == "PASS"


def test_not_available_text_matches_platform_wording() -> None:
    assert sweep.NOT_AVAILABLE.search("This movie not released yet, please stay tuned for the updates")
    assert sweep.NOT_AVAILABLE.search("Coming Soon")
    assert not sweep.NOT_AVAILABLE.search("Start Watching")


def test_clips_kept_only_for_fail_and_under_cap(tmp_path: Path) -> None:
    def run(name: str, mb: int) -> Path:
        d = tmp_path / f"20261124-100000_sweep-{name}"
        (d / "pwvideo").mkdir(parents=True)
        (d / "clip.webm").write_bytes(b"x" * mb * 1_000_000)
        (d / "shot.png").write_bytes(b"png")
        return d

    assert sweep.tidy(run("a", 1), "FAIL", cap_mb=3) is True
    for res in ("PASS", "NOT_AVAILABLE", "ERROR"):
        d = run(res, 1)
        assert sweep.tidy(d, res, cap_mb=3) is False and not list(d.glob("clip.*")) and (d / "shot.png").exists()
    over = run("b", 5)  # 1 + 5 MB > 3 MB cap: dropped, evidence screenshot stays
    assert sweep.tidy(over, "FAIL", cap_mb=3) is False and not (over / "clip.webm").exists()
    assert (over / "shot.png").exists() and not (over / "pwvideo").exists()
    assert sweep.clip_mb(tmp_path) == 1.0


def test_report_counts_by_type_and_lists_failures() -> None:
    rows = [{"id": "1", "title": "A", "type": "movie", "path": "/movie/a", "result": "PASS", "reason": "played"},
            {"id": "2", "title": "B", "type": "movie", "path": "/movie/b", "result": "FAIL", "reason": "frozen"},
            {"id": "3", "title": "C", "type": "trailer", "path": "/trailer/c", "result": "NOT_AVAILABLE", "reason": "not released yet"}]
    text = sweep.report(rows, total=2103, checked=3)
    movie = next(line for line in text.splitlines() if line.startswith("movie"))
    assert movie.split() == ["movie", "1", "1", "0", "0"]
    assert "frozen" in text and "/movie/b" in text and "/trailer/c" not in text
    assert "Checked so far: 3 of 2103." in text
    json.dumps(rows)  # rows are what goes into results.jsonl


def test_refused_stream_is_a_fail_naming_the_request() -> None:
    V = rules.Verdict
    v = V(False, ["SESSION_EXPIRED"], {"blocked": True, "refused": ["403 on licence"]})
    assert sweep.classify(v, False) == ("FAIL", "stream refused (403 on licence)")
    assert sweep.classify(V(False, ["SESSION_EXPIRED"]), False) == ("FAIL", "stream refused (401/403)")


def run_sweep(tmp_path, monkeypatch, verdicts, login):
    """main() with a fake browser: each item gets the next verdict; logged_in() answers `login`."""
    import asyncio
    import contextlib

    import playwright.async_api

    cat = [{"id": str(i), "title": f"M{i}", "type": "movie", "path": f"/movie/m{i}"} for i in range(len(verdicts))]
    (tmp_path / "cat.json").write_text(json.dumps(cat))
    (tmp_path / "state.json").write_text("{}")
    (tmp_path / ".lock").write_text("")
    monkeypatch.setattr(sweep, "CATALOG", tmp_path / "cat.json")
    monkeypatch.setattr(sweep, "SWEEP", tmp_path / "sweep")
    monkeypatch.setattr(sweep, "RESULTS", tmp_path / "sweep" / "r.jsonl")
    monkeypatch.setattr(config, "LOCK_FILE", tmp_path / ".lock")
    monkeypatch.setattr(config, "PAUSE_FILE", tmp_path / "PAUSE")
    monkeypatch.setattr(config, "load_targets", lambda: [{"name": sweep.TARGET, "login_url": "https://x/", "state": str(tmp_path / "state.json")}])
    queue = list(verdicts)

    async def fake_item(pw, base, item):
        d = tmp_path / f"run{item['id']}"
        d.mkdir()
        (d / "log.txt").write_text("start\n")
        return queue.pop(0), d, False

    async def fake_login(pw, base):
        return login

    @contextlib.asynccontextmanager
    async def fake_pw():
        yield None

    monkeypatch.setattr(sweep, "check_item", fake_item)
    monkeypatch.setattr(sweep, "logged_in", fake_login)
    monkeypatch.setattr(playwright.async_api, "async_playwright", fake_pw)
    asyncio.run(sweep.main(10, ("movie",)))
    return sweep.load_done(sweep.RESULTS)


def test_refused_but_still_logged_in_fails_one_title_and_continues(tmp_path, monkeypatch) -> None:
    V = rules.Verdict
    refused = V(False, ["SESSION_EXPIRED"], {"refused": ["403 on playlist"]})
    done = run_sweep(tmp_path, monkeypatch, [refused, V(True, [], {"start_s": 2.0})], login=True)
    assert done["0"]["result"] == "FAIL" and done["0"]["reason"] == "stream refused (403 on playlist)"
    assert done["1"]["result"] == "PASS"
    assert "still logged in" in (tmp_path / "run0" / "log.txt").read_text(encoding="utf-8")


def test_refused_and_logged_out_stops_without_recording(tmp_path, monkeypatch) -> None:
    V = rules.Verdict
    done = run_sweep(tmp_path, monkeypatch, [V(False, ["SESSION_EXPIRED"]), V(True, [])], login=False)
    assert done == {}  # nothing recorded: the item is checked again after the re-login
    assert "re-login needed" in (tmp_path / "run0" / "log.txt").read_text(encoding="utf-8")


def test_three_refused_in_a_row_stops_and_retries_them(tmp_path, monkeypatch) -> None:
    V = rules.Verdict
    r = V(False, ["SESSION_EXPIRED"])
    done = run_sweep(tmp_path, monkeypatch, [r, r, r, V(True, [])], login=None)  # My Aha didn't load
    assert {k: v["result"] for k, v in done.items()} == {"0": "ERROR", "1": "ERROR", "2": "ERROR"}  # "3" not reached
    assert sweep.to_check([{"id": i} for i in "0123"], done, 10) == [{"id": i} for i in "0123"]


def test_three_refused_with_login_confirmed_stops_but_moves_on_next_run(tmp_path, monkeypatch) -> None:
    V = rules.Verdict
    r = V(False, ["SESSION_EXPIRED"])
    done = run_sweep(tmp_path, monkeypatch, [r, r, r, V(True, [])], login=True)  # 3 truly blocked titles
    assert {k: v["result"] for k, v in done.items()} == {"0": "FAIL", "1": "FAIL", "2": "FAIL"}
    assert sweep.to_check([{"id": i} for i in "0123"], done, 10) == [{"id": "3"}]  # not stuck on them forever


def test_one_refused_login_unknown_is_retried_not_failed(tmp_path, monkeypatch) -> None:
    V = rules.Verdict
    done = run_sweep(tmp_path, monkeypatch, [V(False, ["SESSION_EXPIRED"]), V(True, [])], login=None)
    assert done["0"]["result"] == "ERROR" and done["1"]["result"] == "PASS"


def test_again_checks_every_title_oldest_check_first() -> None:
    items = [{"id": i} for i in ("a", "b", "c", "d")]
    done = {"a": {"result": "PASS", "at": "2026-12-02"}, "b": {"result": "FAIL", "at": "2026-12-01"}, "c": {"result": "ERROR", "at": "2026-12-03"}}
    assert [x["id"] for x in sweep.to_check(items, done, 10)] == ["c", "d"]  # default: only not checked yet (ERROR again)
    assert [x["id"] for x in sweep.to_check(items, done, 10, again=True)] == ["d", "b", "a", "c"]  # never checked, then oldest
    assert [x["id"] for x in sweep.to_check(items, done, 2, again=True)] == ["d", "b"]  # still one batch of `limit`


def test_a_title_check_tells_how_many_are_done_and_left(tmp_path, monkeypatch) -> None:
    """The Run screen's "1 of 2 done · 1 left" (told before each title and at the end)."""
    V = rules.Verdict
    told: list[dict] = []
    real = sweep.main

    async def main(limit, types, again=False):
        return await real(limit, types, again, progress=told.append)
    monkeypatch.setattr(sweep, "main", main)
    run_sweep(tmp_path, monkeypatch, [V(True, [], {"start_s": 2.0}), V(False, ["FROZEN"])], login=True)
    assert [(t["done"], t["left"]) for t in told] == [(0, 2), (1, 1), (2, 0)]
    assert told[0]["now"] == "M0" and told[-1]["now"] is None and told[-1]["passed"] == 1 and told[-1]["failed"] == 1
