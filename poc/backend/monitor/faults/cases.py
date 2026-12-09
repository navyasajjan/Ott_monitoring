"""Fault cases: each hook breaks playback in our own browser or lab stream, with the reason the
monitor must report. Only lab / test targets are allowed (BR-1502)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from typing import Any, TYPE_CHECKING

from monitor.detection import rules
from monitor.faults.streams import LAB, SUBS_DIR, serve_lab, subs_cues
from monitor.playback import browser

if TYPE_CHECKING:
    from playwright.async_api import Page, Route


async def none(page: Page, phase: str) -> None:
    """Clean baseline: must PASS, or the other results mean nothing."""


async def block_playlist(page: Page, phase: str) -> None:
    """Every manifest request fails, like a CDN or origin outage."""
    if phase == "setup":
        await page.route(re.compile(r"\.(m3u8|mpd)(\?|$)"), lambda r: r.abort("connectionfailed"))


async def delay_segments(page: Page, phase: str) -> None:
    """After playback starts, every media segment arrives 10 s late: a slow CDN."""

    async def slow(route: Route) -> None:
        await asyncio.sleep(10)
        with contextlib.suppress(Exception):  # page may close while we wait
            await route.continue_()

    if phase == "playing":
        await page.route(browser.SEGMENT_URL, slow)


def hold_segments(hold_s: float, first: int = 1) -> Any:
    """A CDN blip at start-up: the first `first` media segments come at once, the next ones wait until hold_s after the
    first one held, once. The player shows its first frame, plays what it has, then stalls inside the start-up window.
    Short hold (hard negative): a ~1-2 s start-up stall, must PASS (D-85). Long hold: a real start-up stall, BUFFERING."""

    async def hook(page: Page, phase: str) -> None:
        if phase != "setup":
            return
        await serve_lab(page)
        seen: dict[str, float] = {}
        loop = asyncio.get_running_loop()

        async def held(route: Route) -> None:
            seen["n"] = seen.get("n", 0) + 1
            if seen["n"] > first:
                until = seen.setdefault("until", loop.time() + hold_s)
                if (wait := until - loop.time()) > 0:
                    await asyncio.sleep(wait)
            with contextlib.suppress(Exception):  # page may close while we wait
                await route.fallback()  # on to the lab's own handler (serve_lab), which serves the file

        await page.route(browser.SEGMENT_URL, held)
    return hook


async def mute_audio(page: Page, phase: str) -> None:
    """Audio track goes silent while the picture keeps playing."""
    if phase == "playing":
        await page.evaluate("document.querySelector('video').muted = true")


async def black_stream(page: Page, phase: str) -> None:
    """Picture goes black while the player still thinks it is playing."""
    if phase == "playing":
        await page.evaluate("document.querySelector('video').style.filter = 'brightness(0)'")


async def live_none(page: Page, phase: str) -> None:
    """Clean live baseline on the lab stream: must PASS (no false LIVE_STALLED)."""
    if phase == "setup":
        await serve_lab(page)


async def live_stalled(page: Page, phase: str) -> None:
    """The live encoder dies after playback starts: the playlist stops moving (no ENDLIST)."""
    if phase == "setup":
        await serve_lab(page)
    if phase == "playing":
        LAB["proc"].kill()


async def player_hidden(page: Page, phase: str) -> None:
    """The player hides its <video> (error overlay, element removed): the black check must still run."""
    if phase == "playing":
        await page.evaluate("document.querySelector('video').style.display = 'none'")


async def session_expired(page: Page, phase: str) -> None:
    """The login is revoked mid-playback: cookies gone, media requests now answer 401."""
    await live_none(page, phase)
    if phase == "playing":
        await page.context.clear_cookies()
        await page.route(re.compile(r"//monitor\.local/lab/"), lambda r: r.fulfill(status=401))  # newest route wins


async def subs_none(page: Page, phase: str) -> None:
    """Subtitle lab, clean: every subtitle check must PASS."""
    if phase == "setup":
        await serve_lab(page, "lab-subs", SUBS_DIR)


def subs_fault(body: str | None) -> Any:
    """Subtitle lab with the subtitle file replaced (None = HTTP 404). Our own lab files only (D-35)."""
    async def hook(page: Page, phase: str) -> None:
        await subs_none(page, phase)
        if phase == "setup":  # newest route wins
            await page.route(re.compile(r"//monitor\.local/lab-subs/subs\.vtt"),
                             lambda r: r.fulfill(status=404) if body is None
                             else r.fulfill(body=body.encode("utf-8"), content_type="text/vtt; charset=utf-8"))  # bytes: a str body reaches listeners mis-encoded
    return hook

# Fake ads in our own lab page (D-35): an "Advertisement" layer with the app_map ad class over the film, the
# film paused under it (like Google IMA / video.js ads), then the film plays on. cfg: at = seconds after the
# page loads (0 = pre-roll), ads in a row of len s with gap s between, after = play | none (film never comes
# back) | restart (film starts again from 0) | stuck (the first ad never ends).
AD_LAB_JS = """(() => {
  const cfg = __CFG__;
  const sleep = s => new Promise(r => setTimeout(r, s * 1000));
  const v = () => document.querySelector('video');
  window.__adHold = cfg.at === 0;
  document.addEventListener('play', e => { if (window.__adHold) e.target.pause(); }, true);
  const show = on => {
    let d = document.getElementById('lab-ad');
    if (!d) {
      d = document.createElement('div'); d.id = 'lab-ad'; d.className = cfg.cls; d.textContent = 'Advertisement';
      d.style.cssText = 'position:fixed;inset:0;background:#000;color:#fff;font:24px sans-serif;z-index:9';
      document.body.appendChild(d);
    }
    d.style.display = on ? 'block' : 'none';
  };
  const run = async () => {
    if (cfg.at > 0) { await sleep(cfg.at); window.__adHold = true; v().pause(); }
    for (let i = 0; i < cfg.ads; i++) {
      show(true);
      if (cfg.after === 'stuck') return;
      await sleep(cfg.len); show(false);
      if (i < cfg.ads - 1) await sleep(cfg.gap);
    }
    if (cfg.after === 'none') return;
    window.__adHold = false;
    if (cfg.after === 'restart') v().currentTime = 0;
    v().play().catch(() => {});
  };
  addEventListener('DOMContentLoaded', () => { run(); });
})();"""


def ad_lab(at: float, ads: int = 1, after: str = "play", length: float = 6, gap: float = 1) -> Any:
    """Subtitle-lab VOD (no subtitles checked) with fake ads injected into our own page only (D-35)."""
    cls = browser.APP["ad_playing"][0].lstrip(".")  # the lab's ad layer looks like the app's (app_map.yaml)
    cfg = json.dumps({"at": at, "ads": ads, "len": length, "gap": gap, "after": after, "cls": cls})

    async def hook(page: Page, phase: str) -> None:
        await subs_none(page, phase)
        if phase == "setup":
            await page.add_init_script(AD_LAB_JS.replace("__CFG__", cfg))
    return hook

TELUGU_LINE = "\u0c28\u0c47\u0c28\u0c41 \u0c2e\u0c40 \u0c15\u0c3e\u0c33\u0c4d\u0c33\u0c41 \u0c35\u0c3f\u0c30\u0c17\u0c4d\u0c17\u0c4a\u0c21\u0c24\u0c3e\u0c28\u0c41"  # Telugu text

# fault name -> (hook, reason the monitor must report or None = must PASS, lab stream variant or None)
FAULTS = {
    "none": (none, None, None),
    "block_playlist": (block_playlist, "NO_START", None),
    "delay_segments": (delay_segments, "BUFFERING", None),
    "mute_audio": (mute_audio, "AUDIO_SILENT", None),
    "black_stream": (black_stream, "BLACK", None),
    "player_hidden": (player_hidden, "BLACK", None),
    "live_none": (live_none, None, "normal"),
    "live_stalled": (live_stalled, "LIVE_STALLED", "normal"),
    "video_gap": (live_none, "BUFFERING", "video_gap"),      # Chrome waits for missing video = a stall
    "video_only": (live_none, "AUDIO_SILENT", "video_only"),  # no audio track: decoded audio stays 0
    "audio_only": (live_none, "BLACK", "audio_only"),        # no video track: nothing on screen
    "session_expired": (session_expired, "SESSION_EXPIRED", "normal"),
    # hard negatives: healthy streams that look like faults; any FAIL here is a false alarm
    "dark_scene": (live_none, None, "dark_scene"),        # night scene / starfield, not BLACK
    "static_scene": (live_none, None, "static_scene"),    # scoreboard / studio graphic, not FROZEN
    "silence_gap": (live_none, None, "silence_gap"),      # 8 s pause in a film, not AUDIO_SILENT
    "startup_blip": (hold_segments(5), None, "normal"),     # segment 2 held 5 s: a ~2 s start-up stall, not BUFFERING (D-85)
    "startup_stall": (hold_segments(8), "BUFFERING", "normal"),  # segment 2 held 8 s: a real start-up stall
    # subtitles (PRD-15 F): codes come from the shadow checks in result.json stats.checks
    "subs_none": (subs_none, None, "subs"),
    "subs_404": (subs_fault(None), "SUBS_NOT_LOADING", "subs"),
    "subs_empty": (subs_fault("WEBVTT\n\n"), "SUBS_EMPTY", "subs"),
    "subs_bad_timing": (subs_fault(subs_cues(shift=1000)), "SUBS_BAD_TIMING", "subs"),
    "subs_wrong_lang": (subs_fault(subs_cues(TELUGU_LINE)), "SUBS_WRONG_LANG", "subs"),  # 'en' track, Telugu text
    # ads (checks/ads.py): codes come from the shadow "ads" check
    "ads_preroll_pod": (ad_lab(0, ads=3), None, "ads"),          # 3 ads, 20 s before the film: not NO_START
    "ads_midroll": (ad_lab(14), None, "ads"),                    # film, ad, film on from where it stopped
    "ad_stuck": (ad_lab(0, after="stuck"), "AD_STUCK", "ads"),   # takes ~2.5 min (AD_BREAK_MAX_S)
    "ad_no_resume": (ad_lab(0, after="none"), "CONTENT_NOT_RESUMED", "ads"),
    "ad_restarts_film": (ad_lab(14, after="restart"), "CONTENT_WRONG_POSITION", "ads"),
}


def caught(v: rules.Verdict, expect: str | None) -> bool:
    """A fault row is caught when its code is in the verdict or in a shadow check (stats.checks, PRD-15).
    A clean row (expect None) must PASS with no shadow check FAIL."""
    shadow = v.stats.get("checks") or []
    if expect is None:
        return v.ok and not any(c["status"] == "FAIL" for c in shadow)
    return expect in v.reasons or expect in [c["code"] for c in shadow]

SAFE_SOURCES = ("lab", "test")  # BR-1502: never inject faults or repeat runs on a platform target


def allowed(target: dict[str, Any]) -> bool:
    """Allowlist (P0-3): only targets marked `source: lab` or `source: test` in targets.yaml.
    A target without a source (every platform page) is refused, so a new platform entry is safe by default."""
    return target.get("source") in SAFE_SOURCES


def pick_target(targets: list[dict[str, Any]], name: str | None) -> dict[str, Any]:
    """The stream faults run against (default: the control stream). Exits if it is not allowed."""
    target = next((t for t in targets if t["name"] == name), None) if name else targets[0]
    if target is None:
        raise SystemExit(f"Unknown target: {name}")
    if not allowed(target):
        raise SystemExit(f"Refused: {target['name']} is not a lab/test stream (source: lab or test). "
                         "inject.py never runs on platform targets (BR-1502).")
    if target.get("device", "web") != "web":
        raise SystemExit(f"Refused: {target['name']} plays on {target['device']}; these faults are for Chrome "
                         "(Android faults: python -m monitor.cli.inject_android).")
    return target
