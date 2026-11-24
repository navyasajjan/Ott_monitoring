"""Catalogue sweep: item order, resume, result words, clip cap and the end summary (no browser)."""

from __future__ import annotations

import json
from pathlib import Path

import check
import sweep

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
    V = check.Verdict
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
