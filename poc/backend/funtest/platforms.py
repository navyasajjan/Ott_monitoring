"""Platform adapters (D-134): one YAML file per OTT platform in config/platforms/. Adding a platform = adding a file:
its address, where to start, how to search, what never to click, how many pages at once, and whether it is approved."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from urllib.parse import urlsplit

from monitor import config

PLATFORM_DIR = config.ROOT / "config" / "platforms"
DEFAULTS: dict[str, Any] = {
    "start": ["/"], "approved": False, "parallel": 1, "max_pages": 80, "max_depth": 3, "forms": False,
    "per_template": 5,
    "video_failures": True,  # keep a short video of each failed test (D-140); passed tests' videos are deleted
    # Discover's budget (D-138): controls pressed in all, per screen, and minutes
    "max_actions": 300, "max_screen_actions": 40, "max_minutes": 30,  # Discover opens at most this many pages of one page type (/movie/*), so every type gets covered
    "slow_s": 10,       # a page that takes longer to open fails its health check
    # buttons not worth a test anywhere (they only tidy the screen)
    "skip_click": "tooltip|^close$|^dismiss$|^×$|^x$|cookie|^got it$|^ok$",
    # generic checks every platform gets; a platform file can switch one off (checks: {a11y: false})
    "checks": {"health": True, "template": True, "menu": True, "mobile": True, "a11y": True, "back": True},
    "allow_playback": False, "error_text": "404|not found|something went wrong", "search": {}, "redirects": [], "flows": [],
    # never pressed or opened anywhere (Safety): money, account changes, logging out
    "block_click": "pay|purchase|buy|rent|subscribe|upgrade|renew|log ?out|sign ?out|delete|remove",
    "block_url": "logout|signout|payment|checkout",
    "player": {}, "session_target": None,
    # Android apps (D-144): device: android, package (+ activity), the devices to use (serials; empty = every emulator
    # adb sees), the Appium server, the APK, and the app-only checks' limits
    "device": "web", "package": "", "activity": "", "devices": [], "appium_url": "", "apk": "",
    "real_devices": False,   # only emulators unless a person allows real phones for this platform
    "staging_only": False,   # Install only an APK a person marked "staging build" in the dashboard (production: never tests)
    "launch_s": 5, "min_touch_dp": 48,
}
ANDROID_CHECKS = {"launch": True, "rotation": True, "back": True, "a11y": True, "health": True}
MAX_PARALLEL = 8  # whatever a file says: at most this many browser contexts on one computer


def load(name: str) -> dict[str, Any] | None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", name or ""):
        return None
    f = PLATFORM_DIR / f"{name}.yaml"
    if not f.is_file():
        return None
    raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    p = {**DEFAULTS, **raw, "name": name}
    p["parallel"] = max(1, min(int(p.get("parallel") or 1), MAX_PARALLEL))
    if p["device"] == "android":  # an app has no address: its screens are app://<package>/<screen>/<id> (D-144)
        p["base_url"] = f"app://{p['package']}"
        p["checks"] = {**ANDROID_CHECKS, **(raw.get("checks") or {})}
        p["demo"] = False
        return p
    p["base_url"] = str(p.get("base_url") or "").rstrip("/")
    p["checks"] = {**DEFAULTS["checks"], **(raw.get("checks") or {})}
    p["demo"] = p["base_url"].endswith(".funtest.local")  # served by the engine itself, no network
    return p


def all_platforms(project: str | None = None) -> list[dict[str, Any]]:
    out = [p for f in sorted(PLATFORM_DIR.glob("*.yaml")) if (p := load(f.stem))]
    return [p for p in out if project is None or p.get("project") == project]


def session_file(p: dict[str, Any]) -> Path | None:
    """The platform's saved login (its targets.yaml target's state file), read only; None if it needs none."""
    if not p.get("session_target"):
        return None
    t = next((t for t in config.load_targets() if t["name"] == p["session_target"]), None)
    return (config.ROOT / config.state_path(t)) if t else None


def why_not(p: dict[str, Any] | None) -> str | None:
    """Why this platform may not be explored or tested now (Safety 3); None if it may."""
    if not p:
        return "no such platform (config/platforms/<name>.yaml)"
    if p["device"] == "android":
        if not re.fullmatch(r"[A-Za-z][\w]*(\.[A-Za-z][\w]*)+", p["package"] or ""):
            return "package must be the app's Android package name (e.g. com.example.app)"
        if not p.get("approved"):
            return (f"{p.get('title') or p['name']} is not approved for functional testing: it opens every screen of the app and "
                    "presses buttons, so it needs the platform team's written OK first (then approved: true in its settings file)")
        return None
    if p["device"] != "web":
        return f"device {p['device']!r} is not supported yet (web, android)"
    if not p["base_url"].startswith("https://"):
        return "base_url must be an https address"
    if not p.get("approved"):
        return (f"{p.get('title') or p['name']} is not approved for functional testing: it opens every page and presses "
                "buttons, so it needs the platform team's written OK first (then approved: true in its settings file)")
    if p.get("session_target"):
        f = session_file(p)
        if not f or not f.is_file():
            return f"no saved login for {p['session_target']}: log in first (Logins & Test Accounts)"
    return None


def blocked(p: dict[str, Any], words: str) -> bool:
    """A button or link whose words match block_click: never pressed (payment, subscribe, logout, delete ...)."""
    return bool(words) and bool(re.search(p["block_click"], words, re.I))


def blocked_url(p: dict[str, Any], url: str) -> bool:
    return bool(re.search(p["block_url"], url, re.I))


def template(url: str) -> str:
    """The page type: the first part of the path, the rest as * (/movie/deewana -> /movie/*, /genre/drama -> /genre/*)."""
    parts = [x for x in urlsplit(url).path.split("/") if x]
    return "/" + "/".join(parts[:1] + ["*"] * (len(parts) - 1)) if parts else "/"


def own(p: dict[str, Any], url: str) -> bool:
    """The platform's own servers (its domain and sub-domains), not ads or analytics."""
    host, base = urlsplit(url).hostname or "", urlsplit(p["base_url"]).hostname or ""
    dom = ".".join(base.split(".")[-2:])
    return host == base or host == dom or host.endswith("." + dom)


def skipped(p: dict[str, Any], words: str) -> bool:
    return bool(words and re.search(p["skip_click"], words.strip(), re.I))
