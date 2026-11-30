"""Paths, targets.yaml loading and per-target settings (login file, login needed)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]  # poc/

RUNS = ROOT / "runs"

STATE_FILE = RUNS / "state.json"

LOCK_FILE = RUNS / ".lock"

PAUSE_FILE = RUNS / "PAUSE"

TEST_KINDS = ("hls", "dash")  # public test streams played in our local page; anything else is a platform page


def state_path(target: dict[str, Any]) -> Path:
    """Saved login session for a target: its own `state:` file (one per site, D-23), else STATE_PATH."""
    return Path(target.get("state") or os.getenv("STATE_PATH", "secrets/state.json"))


def needs_login(target: dict[str, Any]) -> bool:
    """auth: required | none (PRD BR-1108). Default: platform pages need a login, public test streams don't,
    so a 401/403 from a public CDN (geo-block) is never read as an expired session."""
    return target.get("auth", "none" if target.get("kind") in TEST_KINDS else "required") == "required"


def load_targets(path: Path = ROOT / "targets.yaml") -> list[dict[str, Any]]:
    """Read targets.yaml and apply defaults. Control targets come first."""
    import yaml

    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    targets = [{**cfg.get("defaults", {}), **t} for t in cfg["targets"]]
    app = yaml.safe_load((ROOT / "app_map.yaml").read_text(encoding="utf-8"))
    for t in targets:  # play_selector may name an app_map.yaml key: selectors live only there
        if t.get("play_selector") in app:
            t["play_selector"] = app[t["play_selector"]]
    return sorted(targets, key=lambda t: not t.get("control"))
