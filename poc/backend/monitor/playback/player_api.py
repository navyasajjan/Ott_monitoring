"""The one place that reads the platform player: audio tracks, subtitle tracks and quality levels (P0-4).

aha's player is video.js 8 with a private engine inside: dash.js for VOD (player._dashPlayer) and video.js
VHS for live (player.tech().vhs). Private fields can change in any app release, so:
  1. player API (dash.js or VHS)   -> readings with via = "dash.js" / "vhs"
  2. else the player's own menus   -> readings with via = "ui_menu"
  3. else nothing                  -> via = None, and tracks_result() says INCONCLUSIVE / SELECTOR_BROKEN

Readings: {"via", "audio": [{"lang", "label"}], "text": [{"lang", "label"}], "heights": [int], "active_height"}.
Selectors and menu texts come from app_map.yaml. Reading only: menus are opened and closed, nothing is selected.
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.async_api import Page

APP_MAP = Path(__file__).resolve().parents[2] / "config" / "app_map.yaml"  # poc/backend/config/app_map.yaml
MENU_WAIT_S = 5  # a player button that doesn't respond in 5 s is treated as missing

# Returns null when the page has no video.js player, neither engine is reachable, or a private method changed.
API_JS = """(sel) => { try {
  const el = document.querySelector(sel); const p = el && el.player;
  if (!p) return null;
  const track = t => ({lang: t.lang || t.language || null,
                       label: (t.labels && t.labels[0] && t.labels[0].text) || t.label || null});
  const d = p._dashPlayer;
  if (d) {  // dash.js 5 names first, dash.js 4 names as fallback
    const reps = (d.getRepresentationsByType ? d.getRepresentationsByType('video')
                                             : d.getBitrateInfoListFor('video')) || [];
    const cur = d.getCurrentRepresentationForType ? d.getCurrentRepresentationForType('video') : null;
    return {via: 'dash.js', audio: d.getTracksFor('audio').map(track), text: d.getTracksFor('text').map(track),
            heights: reps.map(r => r.height), active_height: cur ? cur.height : null};
  }
  const vhs = p.tech({IWillNotUseThisInPlugins: true}).vhs;
  const main = vhs && vhs.playlists && (vhs.playlists.main || vhs.playlists.master);
  if (!main) return null;
  const groups = main.mediaGroups || {};
  const tracks = g => Object.values(g || {}).flatMap(x => Object.entries(x).map(([name, t]) =>
                        ({lang: t.language || null, label: name})));
  const height = x => x && x.attributes && x.attributes.RESOLUTION ? x.attributes.RESOLUTION.height : null;
  return {via: 'vhs', audio: tracks(groups.AUDIO), text: tracks(groups.SUBTITLES),
          heights: (main.playlists || []).map(height), active_height: height(vhs.playlists.media())};
} catch (e) { return null; } }"""  # a renamed private method = "API missing", never a crash (BR-1504)


def load_app_map(path: Path = APP_MAP) -> dict[str, Any]:
    """Selectors and text patterns for the app (app_map.yaml)."""
    import yaml

    return yaml.safe_load(path.read_text(encoding="utf-8"))


async def read_tracks(page: Page, app: dict[str, Any]) -> dict[str, Any]:
    """Observe: tracks and quality levels from the player API, else from the player's menus."""
    api = await page.evaluate(API_JS, app["player_container"])
    if api:
        api["heights"] = [h for h in api["heights"] if h]
        return api
    return await read_menus(page, app) or {"via": None}


async def read_menus(page: Page, app: dict[str, Any]) -> dict[str, Any] | None:
    """Observe: open the Audio & Subtitles and Quality menus, read their lines, close them.
    None if neither button is there. Playback is resumed if opening a menu paused it (BR-1505)."""
    was_paused = await page.evaluate("() => { const v = document.querySelector('video'); return !v || v.paused; }")
    audio_subs = await panel_lines(page, app, app["audio_subs_button"], [app["audio_panel"], app["subs_panel"]])
    quality = await panel_lines(page, app, app["quality_button"], [app["quality_panel"]])
    if not was_paused:
        await page.evaluate("() => { const v = document.querySelector('video'); if (v && v.paused) v.play(); }")
    if audio_subs is None and quality is None:
        return None
    audio, subs = audio_subs or ([], [])
    return {"via": "ui_menu", **menu_readings(audio, subs, quality[0] if quality else [], app)}


async def panel_lines(page: Page, app: dict[str, Any], button: str,
                      panels: list[str]) -> list[list[str]] | None:
    """Click a player button, return the text lines of each panel (empty if not shown), close it.
    None if the button isn't there."""
    await page.mouse.move(640, 360)  # controls only show while the mouse is over the player
    try:
        await page.get_by_role("button", name=button).first.click(timeout=MENU_WAIT_S * 1000)
    except Exception:  # Playwright timeout: the button is missing or hidden
        return None
    out = []
    for sel in panels:
        text = ""
        with contextlib.suppress(Exception):  # panel not shown within MENU_WAIT_S (or re-rendered): no lines
            text = await page.locator(sel).last.inner_text(timeout=MENU_WAIT_S * 1000)
        out.append(text.splitlines())
    with contextlib.suppress(Exception):  # a panel that closes by itself is fine
        await page.locator(app["panel_close"]).first.click(timeout=MENU_WAIT_S * 1000)
    return out


def menu_readings(audio: list[str], subs: list[str], quality: list[str], app: dict[str, Any]) -> dict[str, Any]:
    """Decide-side helper (pure): menu text lines -> readings. The first line of each panel is its heading."""
    skip = set(app["menu_empty_texts"])

    def items(lines: list[str]) -> list[dict[str, Any]]:
        return [{"lang": None, "label": x.strip()} for x in lines[1:] if x.strip() and x.strip() not in skip]

    heights = [int(m.group(1)) for x in quality if (m := re.search(app["quality_height"], x))]
    return {"audio": items(audio), "text": items(subs), "heights": heights, "active_height": None}


def tracks_result(readings: dict[str, Any]) -> dict[str, Any]:
    """Decide (pure): the standard result for "could the player be read at all".
    PASS when the API or the menus answered; otherwise INCONCLUSIVE / SELECTOR_BROKEN, never FAIL (BR-1504)."""
    if readings.get("via"):
        return result("player_api", "PASS", None, f"read via {readings['via']}", readings)
    return result("player_api", "INCONCLUSIVE", "SELECTOR_BROKEN",
                  "player API and player menus both missing: update app_map.yaml / player_api.py", readings)


def result(check_type: str, status: str, code: str | None, reason: str, readings: dict[str, Any],
           evidence: list[str] | None = None) -> dict[str, Any]:
    """The one result shape every check returns (PRD-15 section 8)."""
    return {"check_type": check_type, "status": status, "code": code, "reason": reason,
            "evidence": evidence or [], "readings": readings}
