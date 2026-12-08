"""rejudge.py: a later rule's reading goes beside a saved run, never into its result.json."""

import json

import pytest

from monitor.cli import rejudge
from monitor import config, sweep


@pytest.fixture(autouse=True)
def targets(monkeypatch):
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [{"name": sweep.TARGET}, {"name": "intro", "skip_s": 10}])


def _samples(stall=(2, 4)):
    """30 s of playback from ts 1 with the video time held flat over `stall` (a start-up stall)."""
    out, t = [], 0.0
    for ts in range(31):
        if ts >= 1 and not (stall[0] < ts <= stall[1]):
            t += 1.0
        out.append({"ts": float(ts), "t": t, "paused": False, "ended": False, "seek_end": None, "frames": ts * 25})
    return out


def _run(tmp_path, name, reasons, stats=None, samples=None):
    d = tmp_path / name
    d.mkdir()
    (d / "result.json").write_text(json.dumps({"ok": not reasons, "reasons": reasons, "stats": stats or {}}))
    (d / "samples.json").write_text(json.dumps(samples or _samples()))
    return d


def test_startup_stall_rejudged_beside_original(tmp_path):
    d = _run(tmp_path, "20261124-160653_sweep-1", ["BUFFERING"])
    before = (d / "result.json").read_bytes()
    assert rejudge.main(["--write", "--runs", str(tmp_path)]) == 0
    assert (d / "result.json").read_bytes() == before  # the recorded result is never edited
    new = json.loads((d / "rejudge.json").read_text())
    assert new["original"] == {"ok": False, "reasons": ["BUFFERING"]}
    assert new["new"]["ok"] is True and new["new"]["stats"]["startup_stall_s"] > 1


def test_other_reasons_kept(tmp_path):
    d = _run(tmp_path, "20261124-165433_sweep-2", ["BUFFERING", "BLACK"])
    assert rejudge.rejudge(d)["new"] == {"ok": False, "reasons": ["BLACK"], "stats": rejudge.rejudge(d)["new"]["stats"]}


def test_runs_whose_stalls_were_never_judged_are_left_alone(tmp_path):
    for name, reasons, stats in (("20261123-1_lab-live", ["SESSION_EXPIRED"], {}),
                                 ("20261204-1_bipbop", [], {"not_selected": ["BUFFERING"]})):
        d = _run(tmp_path, name, reasons, stats, _samples(stall=(10, 15)))  # a real 5 s mid stall
        assert rejudge.rejudge(d) is None
    assert rejudge.rejudge(_run(tmp_path, "20261124-100000_sweep-3", ["BUFFERING"], samples=_samples(stall=(10, 15)))) is None


def test_the_targets_skip_window_is_used_and_unknown_targets_are_left_alone(tmp_path):
    """A 5 s stall inside the target's skipped intro was never judged: the re-reading must not judge it either."""
    old = _run(tmp_path, "20261124-100000_intro", [], samples=_samples(stall=(3, 8)))
    assert rejudge.rejudge(old) is None
    assert rejudge.rejudge(_run(tmp_path, "20261124-100001_gone", ["BUFFERING"])) is None  # target removed: unknown skip
