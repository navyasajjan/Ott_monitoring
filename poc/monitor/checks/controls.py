"""C · Playback controls (PRD-15 TC-C3: pause, resume, seek). Picture quality (TC-C1/C2) is out of scope (D-41).

Observe: run_controls() drives the <video> element the way a viewer's Space key and seek bar do, after the
normal watch window, and returns plain readings. Runs only for targets with `controls: true` in targets.yaml.
Decide: controls_result() (pure). Live: pause + resume only (no seek; "jump to live" is allowed).
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from monitor.playback.player_api import result

if TYPE_CHECKING:
    from playwright.async_api import Page

PAUSE_S = 3        # paused this long, time must not move
RESUME_S = 3       # after play, time must move within this
SEEK_WAIT_S = 8    # after a seek, frames must move within this
SEEK_TOL_S = 5     # landed within ±5 s of the target
MOVED_S = 0.5      # "time moved" = more than this

# The player's own public API when there is one (video.js player.play/pause/currentTime: what its buttons do);
# a bare <video> otherwise. aha's video.js did not resume after a direct <video>.pause()/play() (2026-11-27).
PLAYER_JS = """
  const v = document.querySelector('video');
  const box = container && document.querySelector(container); const p = box && box.player;
  const pause = () => p ? p.pause() : v.pause();
  const play = () => { try { const r = p ? p.play() : v.play(); if (r && r.catch) r.catch(() => {}); } catch (e) {} };
  const seek = t => p ? p.currentTime(t) : (v.currentTime = t);
"""

CONTROLS_JS = """async ([live, pauseMs, resumeMs, seekMs, container]) => {""" + PLAYER_JS + """
  if (!v) return null;
  const w = ms => new Promise(r => setTimeout(r, ms));
  const frames = () => v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality().totalVideoFrames : null;
  const out = {}, start = v.currentTime;
  pause(); await w(500); const a = v.currentTime; await w(pauseMs);
  out.paused = v.paused; out.moved_while_paused = v.currentTime - a;
  const b = v.currentTime; play(); await w(resumeMs);
  out.moved_after_play = v.currentTime - b;
  if (!live && isFinite(v.duration)) {
    out.seek_target = v.duration / 2; seek(out.seek_target); await w(1000);
    out.landed = v.currentTime; const f = frames(); await w(seekMs - 1000);
    out.moved_after_seek = v.currentTime - out.landed; out.frames_after_seek = f === null ? null : frames() - f;
    seek(start);  // put it back where it was (BR-1505), not to 0: keeps the account's "Continue Watching"
  }
  return out;
}"""


async def run_controls(page: Page, live: bool, container: str | None = None) -> dict[str, Any] | None:
    """Observe: pause 3 s, resume, and (VOD) seek to 50 %. None if there is no <video>.
    container = app_map player_container (the element holding the video.js player), if any."""
    return await page.evaluate(CONTROLS_JS, [live, PAUSE_S * 1000, RESUME_S * 1000, SEEK_WAIT_S * 1000, container])


def controls_result(r: dict[str, Any] | None, live: bool) -> dict[str, Any]:
    """TC-C3 (pure). First broken step wins: PAUSE_BROKEN, RESUME_BROKEN, SEEK_BROKEN."""
    if not r:
        return result("controls", "INCONCLUSIVE", None, "no video element to control", {})
    rr = {k: round(v, 2) if isinstance(v, float) else v for k, v in r.items()}
    if not r["paused"] or r["moved_while_paused"] > MOVED_S:
        return result("controls", "FAIL", "PAUSE_BROKEN",
                      f"video kept playing while paused (moved {r['moved_while_paused']:.1f} s)", rr)
    if r["moved_after_play"] <= MOVED_S:
        return result("controls", "FAIL", "RESUME_BROKEN", f"video did not move within {RESUME_S} s of play", rr)
    if live or "seek_target" not in r:
        return result("controls", "PASS", None, "pause and resume work" + ("" if live else "; seek not possible"), rr)
    if abs(r["landed"] - r["seek_target"]) > SEEK_TOL_S:
        return result("controls", "FAIL", "SEEK_BROKEN",
                      f"seek to {r['seek_target']:.0f} s landed at {r['landed']:.0f} s", rr)
    if r["moved_after_seek"] <= MOVED_S:
        return result("controls", "FAIL", "SEEK_BROKEN",
                      f"video did not play within {SEEK_WAIT_S} s after seeking to {r['seek_target']:.0f} s", rr)
    return result("controls", "PASS", None, "pause, resume and seek work", rr)
