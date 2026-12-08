"""B · Availability (PRD-15 TC-B1 missing vs unavailable, TC-B2 the app's own error message).

Observe: the page text and the text of an open error dialog (selector in app_map.yaml). Decide: pure.
Text patterns live in app_map.yaml `unavailable_patterns` (name -> regex, case-insensitive).
"""

from __future__ import annotations

import contextlib
import re
from typing import Any, TYPE_CHECKING

from monitor.playback.player_api import result

if TYPE_CHECKING:
    from playwright.async_api import Page


async def read_page(page: Page, app: dict[str, Any]) -> dict[str, str]:
    """Observe: {"page": visible body text (first 5000 chars), "dialog": text of an open dialog or ""}."""
    body, dialog = "", ""
    with contextlib.suppress(Exception):  # page closing: nothing to read
        body = (await page.locator("body").inner_text(timeout=3000))[:5000]
    with contextlib.suppress(Exception):  # no dialog open
        loc = page.locator(app["error_dialog"]).filter(visible=True).first
        if await loc.count():
            dialog = (await loc.inner_text(timeout=2000)).strip()[:500]
    return {"page": body, "dialog": dialog}


def unavailable(text: str, app: dict[str, Any]) -> str | None:
    """Name of the first unavailable pattern found in the text, e.g. 'not_released', else None."""
    return next((name for name, pat in app["unavailable_patterns"].items() if re.search(pat, text, re.I)), None)


def availability_result(play_found: bool, page_text: str, dialog_text: str, app: dict[str, Any]) -> dict[str, Any]:
    """TC-B1 (pure). A known 'not meant to play' text -> NOT_AVAILABLE:<name>; Play button there -> PASS;
    no Play button and no message -> FAIL PLAY_MISSING; an unknown message -> INCONCLUSIVE, so a pattern
    can be added (BR-1504)."""
    readings = {"play_found": play_found, "dialog": dialog_text}
    if name := unavailable(f"{dialog_text}\n{page_text}", app):
        return result("availability", "NOT_AVAILABLE", name, name.replace("_", " "), readings)
    if play_found:
        return result("availability", "PASS", None, "play button shown", readings)
    if dialog_text:
        return result("availability", "INCONCLUSIVE", None, f"unknown message: '{dialog_text[:120]}'", readings)
    return result("availability", "FAIL", "PLAY_MISSING", "listed, but no play button and no explanation", readings)


def app_error_result(dialog_text: str, app: dict[str, Any]) -> dict[str, Any]:
    """TC-B2 (pure). An open dialog that is not a known 'unavailable' notice is the app's own error:
    FAIL APP_ERROR:<code> with the app's words as the reason. No dialog -> PASS."""
    readings = {"dialog": dialog_text}
    if not dialog_text:
        return result("app_error", "PASS", None, "no error message shown", readings)
    if name := unavailable(dialog_text, app):
        return result("app_error", "NOT_AVAILABLE", name, name.replace("_", " "), readings)
    m = re.search(r"(?:error|code)\s*[:#]?\s*([A-Z0-9_.-]*\d[A-Z0-9_.-]*)", dialog_text, re.I)  # a code has a digit
    code = f"APP_ERROR:{m.group(1)}" if m else "APP_ERROR"
    return result("app_error", "FAIL", code, " ".join(dialog_text.split())[:200], readings)
