"""P0-3: inject.py runs only on targets marked source: lab / test. Platform targets are refused."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitor import config  # noqa: E402
from monitor.faults.cases import allowed, pick_target  # noqa: E402


def test_platform_targets_in_targets_yaml_are_refused() -> None:
    targets = config.load_targets()
    for t in targets:
        if t["kind"] == "page":
            assert not allowed(t), t["name"]
            with pytest.raises(SystemExit, match="Refused"):
                pick_target(targets, t["name"])


def test_public_test_streams_are_allowed_and_the_default_is_the_control() -> None:
    targets = config.load_targets()
    assert all(allowed(t) for t in targets if t["kind"] in config.TEST_KINDS)
    assert pick_target(targets, None)["name"] == "control-apple-bipbop"


def test_a_target_without_a_source_is_refused_even_if_it_looks_like_a_test_stream() -> None:
    new = {"name": "new-channel", "kind": "hls", "url": "https://example.com/live.m3u8"}
    assert not allowed(new)
    with pytest.raises(SystemExit, match="Refused"):
        pick_target([new], "new-channel")


def test_unknown_target_name_exits() -> None:
    with pytest.raises(SystemExit, match="Unknown"):
        pick_target(config.load_targets(), "nope")
