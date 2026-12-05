"""Paths, targets.yaml loading and per-target settings (login file, login needed)."""

from __future__ import annotations

import copy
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


def env_of(target: dict[str, Any]) -> str:
    """The environment a target belongs to (D-69): its `env:`, else `public` for test and lab streams."""
    return target.get("env") or ("public" if target.get("source") in ("test", "lab") else "default")


def project_of(target: dict[str, Any]) -> str:
    """The dashboard project a target belongs to (P1): its `project:`, else test-streams for public test and
    lab streams, else its own name."""
    return target.get("project") or ("test-streams" if target.get("source") in ("test", "lab") else target["name"])


_cache: dict[tuple[Path, float, float], list[dict[str, Any]]] = {}


def load_targets(path: Path = ROOT / "targets.yaml") -> list[dict[str, Any]]:
    """targets.yaml with defaults applied, control targets first. Parsed again only when targets.yaml or
    app_map.yaml changes (a dashboard poll asks 4 times, ~16 ms each); callers get their own copy."""
    key = (path, path.stat().st_mtime, (ROOT / "app_map.yaml").stat().st_mtime)
    targets = _cache.get(key)
    if targets is None:  # local copy: another dashboard thread may clear the cache meanwhile
        targets = _read_targets(path)
        _cache.clear()
        _cache[key] = targets
    return copy.deepcopy(targets)


def _read_targets(path: Path) -> list[dict[str, Any]]:
    import yaml

    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    targets = [{**cfg.get("defaults", {}), **t} for t in cfg["targets"]]
    app = yaml.safe_load((ROOT / "app_map.yaml").read_text(encoding="utf-8"))
    for t in targets:  # play_selector may name an app_map.yaml key: selectors live only there
        if isinstance(t.get("play_selector"), str) and t["play_selector"] in app:  # a list is not a key
            t["play_selector"] = app[t["play_selector"]]
    return sorted(targets, key=lambda t: not t.get("control"))
