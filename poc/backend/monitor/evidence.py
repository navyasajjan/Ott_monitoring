"""Evidence and logs: token-free URLs, the step log (log.txt), one line per reading."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


LOG_MAX_LINES = 200  # log.txt per run


def clean_url(url: str) -> str:
    """URL for evidence, logs and alerts: no query string or fragment (signed tokens live there, BR-1101),
    path parts that look like tokens (contain = or ~, or 40+ token characters) replaced by *, max 120 chars."""
    path = url.split("?", 1)[0].split("#", 1)[0]
    return re.sub(r"(?<=/)(?:[^/]*[=~][^/]*|[A-Za-z0-9_\-]{40,})(?=/|$)", "*", path)[:120]


def scrub(text: str) -> str:
    """Every URL in a free-text line (log, error message) made safe with clean_url."""
    return re.sub(r"https?://[^\s'\"<>)]+", lambda m: clean_url(m.group()), text)


def request_kind(url: str) -> str:
    """Which media request it was: licence (DRM), playlist (manifest) or segment."""
    path = url.split("?", 1)[0]
    if re.search(r"licen[cs]e|widevine|drm", path, re.I):
        return "licence"
    return "playlist" if re.search(r"\.(m3u8|mpd)$", path, re.I) else "segment"


def sample_line(s: dict[str, Any]) -> str:
    """One once-a-second reading in plain words, for log.txt."""
    if s.get("t") is None:
        return f"{s.get('ts', 0):5.1f} s  " + ("AD on screen, no film video yet" if s.get("ad") else "no video on the page yet")
    frames = s.get("pf") if s.get("pf") is not None else s.get("frames")
    bits = [f"video at {s['t']:.1f} s", f"frames shown {frames}", f"ready {s.get('rs')}"]
    if s.get("ab") is not None:
        bits.append(f"audio {s['ab'] // 1000} KB")
    if s.get("paused"):
        bits.append("paused")
    if s.get("ad"):
        bits.append("AD on screen")
    if s.get("err"):
        bits.append(f"error {s['err']}")
    return f"{s.get('ts', 0):5.1f} s  " + ", ".join(bits)


def write_log(path: Path, lines: list[str], cap: int = LOG_MAX_LINES) -> None:
    """log.txt, at most cap lines: the start and the last 20 lines (the verdict) are always kept."""
    if len(lines) > cap:
        lines = lines[:cap - 21] + [f"... {len(lines) - cap + 1} lines cut (log cap {cap}) ..."] + lines[-20:]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
