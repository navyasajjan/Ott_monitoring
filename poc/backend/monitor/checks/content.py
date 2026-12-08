"""D · Content correctness (PRD-15 TC-D1 right title, TC-D2 right length).

Observe: the player's title bar (title + "Genre • HD • 2h 24m" line, selectors in app_map.yaml) and
video.duration. Decide: pure functions below. Expected values come from config (BR-1507):
targets.yaml `expected: {title, duration_s}`, or the catalogue title in the sweep, or the length the
app itself shows in its title bar.
"""

from __future__ import annotations

import math
import re
from difflib import SequenceMatcher
from typing import Any, TYPE_CHECKING

from monitor.playback.player_api import result

if TYPE_CHECKING:
    from playwright.async_api import Page

TITLE_MATCH = 0.85          # TC-D1: fuzzy title match
DURATION_TOL_S = 120        # TC-D2: a VOD may differ by max(2 min, 3 %)
DURATION_TOL_RATIO = 0.03
TRAILER_MAX_S = 600         # TC-D2: under 10 min while the catalogue says over 60 = likely a trailer
FEATURE_MIN_S = 3600

READ_JS = """([titleSel, metaSel]) => {
  const v = document.querySelector('video');
  const text = s => { const e = s && document.querySelector(s); return e ? e.textContent.trim() : null; };
  return {title: text(titleSel), meta: text(metaSel),
          duration: v ? (isFinite(v.duration) ? v.duration : (Number.isNaN(v.duration) ? null : 'Infinity')) : null};
}"""  # Infinity is sent as a string: JSON has no Infinity


async def read_content(page: Page, app: dict[str, Any]) -> dict[str, Any]:
    """Observe: {"title", "meta", "duration"} from the player page; missing parts are None."""
    r = await page.evaluate(READ_JS, [app.get("player_title"), app.get("player_meta")])
    if r["duration"] == "Infinity":
        r["duration"] = math.inf
    return r


def norm(s: str) -> str:
    return re.sub(r"\W+", " ", s).strip().casefold()


def same_title(a: str, b: str) -> bool:
    return SequenceMatcher(None, norm(a), norm(b)).ratio() >= TITLE_MATCH


def title_result(reads: list[str | None], expected: str | None) -> dict[str, Any]:
    """TC-D1 (pure). FAIL only on a positive mismatch: a different title on 2 reads. No title shown, or
    nothing to compare with -> INCONCLUSIVE (BR-1504)."""
    seen = [r for r in reads if r]
    readings = {"shown": seen, "expected": expected}
    if not expected:
        return result("title", "INCONCLUSIVE", None, "no expected title configured", readings)
    if not seen:
        return result("title", "INCONCLUSIVE", None, "no title shown on the player", readings)
    if any(same_title(r, expected) for r in seen):
        return result("title", "PASS", None, f"shows '{seen[-1]}'", readings)
    if len(seen) >= 2:
        return result("title", "FAIL", "WRONG_CONTENT", f"shows '{seen[-1]}', expected '{expected}'", readings)
    return result("title", "INCONCLUSIVE", None, f"one read shows '{seen[-1]}': needs a second read", readings)


def parse_length(meta: str | None) -> int | None:
    """Seconds from the app's own length text, e.g. 'Action • HD • 2h 24m' -> 8640, '38m' -> 2280.
    None if no length is shown (live shows 'News • Live')."""
    m = re.search(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m(?:in)?)?\s*$", (meta or "").strip())
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60


def duration_result(duration: float | None, expected_s: float | None, *, live: bool = False,
                    edge_moved: bool = False) -> dict[str, Any]:
    """TC-D2 (pure). VOD: |stream - expected| > max(2 min, 3 %) -> FAIL DURATION_MISMATCH (a short stream
    for a feature film is called a likely trailer). No expected length -> INCONCLUSIVE, the length is still
    recorded as a baseline. Live: duration Infinity, or the seekable end moved -> PASS, else WARN LIVE_NOT_LIVE.
    The app's title-bar length is shown in minutes, so it is never more exact than 1 min (inside the 2 min)."""
    readings = {"duration_s": None if duration is None or math.isinf(duration) else round(duration, 1),
                "expected_s": expected_s}
    if live:
        if (duration is not None and math.isinf(duration)) or edge_moved:
            return result("duration", "PASS", None, "live: the live edge moves", readings)
        return result("duration", "WARN", "LIVE_NOT_LIVE", "live target, but the stream has a fixed end", readings)
    if duration is None or math.isinf(duration):
        return result("duration", "INCONCLUSIVE", None, "stream length not known", readings)
    if not expected_s:
        return result("duration", "INCONCLUSIVE", None, f"no expected length; stream is {mins(duration)}", readings)
    if abs(duration - expected_s) <= max(DURATION_TOL_S, DURATION_TOL_RATIO * expected_s):
        return result("duration", "PASS", None, f"{mins(duration)} as expected", readings)
    trailer = duration < TRAILER_MAX_S and expected_s > FEATURE_MIN_S
    return result("duration", "FAIL", "DURATION_MISMATCH",
                  f"stream is {mins(duration)}, expected {mins(expected_s)}" + (": likely a trailer" if trailer else ""),
                  readings)


def mins(s: float) -> str:
    return f"{s / 60:.0f} min"
