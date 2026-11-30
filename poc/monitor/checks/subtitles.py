"""F · Subtitles (PRD-15 TC-F1 present, F2 load, F3 show on screen, F4 off & seek) + right language.

aha sends subtitles as a separate WebVTT file (dash.js text/vtt, live look 2026-11-27). Format rule (D-41):
.vtt -> parse_vtt (standard library), TTML/XML -> parse_ttml (xml.etree), cues inside media segments or an
unknown format -> no file to parse: F3/F4 use the player's decoded cues only, and F2 says INCONCLUSIVE.

Observe: run_subtitles() for each expected track: select it (the player's own menu, else the <video>
text track), catch the subtitle file the app itself downloads (listen only), seek to just before a cue,
sample the active cue and the on-screen text for SAMPLE_S, turn off, turn on + seek, then turn off again
(the default, BR-1505). Decide: the pure *_result() functions. Runs for targets with `subtitles: [langs]`.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import statistics
import time
import xml.etree.ElementTree as ET
from typing import Any, TYPE_CHECKING

from monitor.checks.controls import PLAYER_JS
from monitor.playback.player_api import read_tracks, result

if TYPE_CHECKING:
    from playwright.async_api import Page, Response

REQUEST_WAIT_S = 10   # F2: the subtitle file must be asked for within 10 s of selecting the track
SAMPLE_S = 12         # F3: watch this long from just before a cue
OFF_WAIT_S = 3        # F4: overlay empty within 3 s of turning off
SEEK_JUMP_S = 60      # F4: seek this far after turning back on
SYNC_TOL_S = 1.0      # F3/F4: shown text must be a cue within ±1 s of the video time
SYNC_BAD_SAMPLES = 3  # F3: this many off-cue samples = out of sync
SCRIPT_SHARE = 0.6    # right language: share of letters in the language's script
MAX_TRACKS = 2        # tracks tested per run (load budget)

SUBS_URL = re.compile(r"\.(vtt|webvtt|ttml|dfxp|srt)$", re.I)
SCRIPTS = {  # language -> Unicode range of its script (Latin = basic + Latin-1 letters)
    "latin": r"A-Za-zÀ-ɏ", "telugu": r"ఀ-౿", "tamil": r"஀-௿",
    "kannada": r"ಀ-೿", "malayalam": r"ഀ-ൿ", "devanagari": r"ऀ-ॿ",
    "bengali": r"ঀ-৿",
}
LANG_SCRIPT = {"en": "latin", "eng": "latin", "english": "latin", "te": "telugu", "tel": "telugu",
               "telugu": "telugu", "ta": "tamil", "tam": "tamil", "tamil": "tamil", "kn": "kannada",
               "kan": "kannada", "kannada": "kannada", "ml": "malayalam", "mal": "malayalam",
               "malayalam": "malayalam", "hi": "devanagari", "hin": "devanagari", "hindi": "devanagari",
               "mr": "devanagari", "marathi": "devanagari", "bn": "bengali", "bengali": "bengali"}
LANG_CODE = {"english": "en", "eng": "en", "telugu": "te", "tel": "te", "tamil": "ta", "tam": "ta",
             "kannada": "kn", "kan": "kn", "malayalam": "ml", "mal": "ml", "hindi": "hi", "hin": "hi",
             "marathi": "mr", "bengali": "bn"}


# --------------------------------------------------------------------------- parsing (pure)


def lang_code(x: str | None) -> str | None:
    """'en', 'eng', 'English', 'English (CC)' -> 'en'. None stays None."""
    if not x:
        return None
    w = re.split(r"[\s(\-_]", x.strip().lower())[0]
    return LANG_CODE.get(w, w)


def clean(text: str) -> str:
    """Cue text without tags (<i>, <c.yellow>, <v Bob>) and extra spaces."""
    return " ".join(re.sub(r"<[^>]+>", "", text).split())


def secs(ts: str) -> float:
    """'01:02:03.500', '02:03.5' or '00:00:01,000' -> seconds."""
    parts = ts.strip().replace(",", ".").split(":")
    return sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts)))


def parse_vtt(body: str) -> list[dict[str, Any]]:
    """WebVTT (or SRT) -> [{"start", "end", "text"}]. Cues with no text are dropped. Not a WebVTT
    validator: enough to count cues, read their times and text."""
    cues = []
    for block in re.split(r"\n\s*\n", body.replace("\r\n", "\n").replace("\r", "\n")):
        lines = [x for x in block.strip().split("\n") if x.strip()]
        for i, line in enumerate(lines):
            m = re.match(r"\s*([\d:.,]+)\s*-->\s*([\d:.,]+)", line)
            if m:
                text = clean(" ".join(lines[i + 1:]))
                if text:
                    cues.append({"start": secs(m.group(1)), "end": secs(m.group(2)), "text": text})
                break
    return cues


def ttml_time(v: str | None) -> float | None:
    if not v:
        return None
    m = re.fullmatch(r"([\d.]+)(h|m|s|ms)", v.strip())
    if m:
        return float(m.group(1)) * {"h": 3600, "m": 60, "s": 1, "ms": 0.001}[m.group(2)]
    return secs(v) if re.fullmatch(r"[\d:.,]+", v.strip()) else None


def parse_ttml(body: str) -> list[dict[str, Any]]:
    """TTML / DFXP (xml.etree) -> cues from every <p begin= end=>. Bad XML -> []."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    cues = []
    for p in root.iter():
        if p.tag.rsplit("}", 1)[-1] != "p":
            continue
        start, end = ttml_time(p.get("begin")), ttml_time(p.get("end"))
        text = clean(" ".join(p.itertext()))
        if start is not None and end is not None and text:
            cues.append({"start": start, "end": end, "text": text})
    return cues


def file_format(url: str, content_type: str | None, body: str) -> str | None:
    """'vtt' / 'ttml' / None (unknown)."""
    ct, head = (content_type or "").lower(), body.lstrip()[:200]
    if "vtt" in ct or head.startswith("WEBVTT") or url.lower().endswith((".vtt", ".webvtt", ".srt")):
        return "vtt"
    if "ttml" in ct or "xml" in ct or head.startswith("<?xml") or "<tt" in head:
        return "ttml"
    return None


def parse(fmt: str | None, body: str) -> list[dict[str, Any]] | None:
    """Cues for a known format, None for an unknown one."""
    return parse_vtt(body) if fmt == "vtt" else parse_ttml(body) if fmt == "ttml" else None


def cues_at(cues: list[dict[str, Any]], t: float, tol: float = SYNC_TOL_S) -> set[str]:
    """Texts of the cues showing at video time t, ±tol."""
    return {c["text"] for c in cues if c["start"] - tol <= t <= c["end"] + tol}


# --------------------------------------------------------------------------- decide (pure)


def present_result(found: list[dict[str, Any]], menu: list[dict[str, Any]] | None,
                   expected: list[str]) -> dict[str, Any]:
    """TC-F1. found = the player's text tracks (API or <video>), menu = the player menu's subtitle lines
    (None if the menu couldn't be read). Missing expected language -> FAIL SUBS_MISSING:<lang>. The menu
    and the player disagree on the number of tracks -> FAIL SUBS_MENU_MISMATCH."""
    langs = {lang_code(t.get("lang") or t.get("label")) for t in found}
    readings = {"found": sorted(x for x in langs if x), "menu": [m["label"] for m in menu or []],
                "expected": expected}
    missing = [x for x in expected if lang_code(x) not in langs]
    if missing:
        return result("subs_present", "FAIL", f"SUBS_MISSING:{lang_code(missing[0])}",
                      f"no {', '.join(missing)} subtitles (player has: {', '.join(readings['found']) or 'none'})",
                      readings)
    if menu is not None and len(menu) != len(found):
        return result("subs_present", "FAIL", "SUBS_MENU_MISMATCH",
                      f"menu lists {len(menu)} subtitle tracks, player has {len(found)}", readings)
    return result("subs_present", "PASS", None, f"subtitles: {', '.join(readings['found'])}", readings)


def load_result(files: list[dict[str, Any]], duration: float | None, in_player: int) -> dict[str, Any]:
    """TC-F2 for one track. files = subtitle files the app fetched after selecting it: {"status", "format",
    "cues": list | None}. in_player = cues the player has decoded (when there's no file: inside segments)."""
    readings: dict[str, Any] = {"files": [{k: f[k] for k in ("file", "status", "format") if k in f}
                                          | {"cues": None if f["cues"] is None else len(f["cues"])} for f in files],
                                "player_cues": in_player, "duration_s": duration}
    if not files:
        if in_player:  # nothing separate to fetch: cues come inside the media segments
            return result("subs_load", "INCONCLUSIVE", None, f"no subtitle file; the player has {in_player} cues "
                          "(subtitles inside the video segments?)", readings)
        return result("subs_load", "FAIL", "SUBS_NOT_REQUESTED", f"no subtitle file asked for within "
                      f"{REQUEST_WAIT_S} s of selecting the track", readings)
    bad = [f for f in files if f["status"] >= 400]
    if bad and len(bad) == len(files):
        return result("subs_load", "FAIL", "SUBS_NOT_LOADING", f"subtitle file answered HTTP {bad[0]['status']}",
                      readings)
    good = [f for f in files if f["status"] < 400]
    if all(f["cues"] is None for f in good):
        return result("subs_load", "INCONCLUSIVE", None, "subtitle file format unknown: not judged", readings)
    cues = [c for f in good for c in f["cues"] or []]
    if not cues:
        return result("subs_load", "FAIL", "SUBS_EMPTY", "subtitle file has 0 cues", readings)
    outside = [c for c in cues if c["start"] < 0 or c["end"] < c["start"]
               or (duration and c["end"] > duration + SYNC_TOL_S)]
    if outside:
        return result("subs_load", "FAIL", "SUBS_BAD_TIMING", f"{len(outside)} of {len(cues)} cues are outside the "
                      f"video (first at {outside[0]['start']:.0f} s, video {duration or 0:.0f} s)", readings)
    return result("subs_load", "PASS", None, f"{len(cues)} cues loaded", readings)


def shown(s: dict[str, Any]) -> str | None:
    """What the viewer sees: the overlay text if the player has an overlay element, else the active cue."""
    return s["overlay"] if s.get("overlay") is not None else " ".join(s.get("active") or [])


def render_result(samples: list[dict[str, Any]], cues: list[dict[str, Any]] | None) -> dict[str, Any]:
    """TC-F3. samples (1 s apart, from just before a cue): {"t", "active": [text], "overlay": text | None}.
    - no cue ever active -> SUBS_NOT_RENDERED
    - a cue active but the overlay element empty every time -> SUBS_NOT_RENDERED
    - text unchanged while the video moved > 2 cue lengths, though the file says it should change -> SUBS_FROZEN
    - ≥ 3 samples whose text is not a cue at that time ±1 s -> SUBS_OUT_OF_SYNC (only with a parsed file)."""
    readings = {"samples": [{"t": round(s["t"], 1), "text": (shown(s) or "")[:60]} for s in samples]}
    active = [s for s in samples if s.get("active")]
    if not active:
        return result("subs_render", "FAIL", "SUBS_NOT_RENDERED", "no subtitle became active while playing",
                      readings)
    if all(s.get("overlay") is not None for s in active) and not any(clean(s["overlay"]) for s in active):
        return result("subs_render", "FAIL", "SUBS_NOT_RENDERED", "a cue is active but nothing shows on screen",
                      readings)
    if cues:
        cue_len = statistics.median(c["end"] - c["start"] for c in cues)
        run_start = samples[0]
        for prev, s in zip(samples, samples[1:]):
            if clean(shown(s) or "") != clean(shown(prev) or "") or not shown(s):
                run_start = s
            elif (s["t"] - run_start["t"] > 2 * cue_len
                  and any(run_start["t"] < c["start"] <= s["t"] and c["text"] != clean(shown(s))
                          for c in cues)):  # a new, different cue began but the text didn't change
                return result("subs_render", "FAIL", "SUBS_FROZEN",
                              f"'{clean(shown(s))[:40]}' stayed {s['t'] - run_start['t']:.0f} s "
                              f"while the cues changed", readings)
        off = [s for s in samples if shown(s) and clean(shown(s)) not in cues_at(cues, s["t"])]
        if len(off) >= SYNC_BAD_SAMPLES:
            return result("subs_render", "FAIL", "SUBS_OUT_OF_SYNC", f"{len(off)} samples show text that isn't "
                          f"a cue at that time (first at {off[0]['t']:.0f} s)", readings)
    return result("subs_render", "PASS", None, f"{len({clean(shown(s)) for s in active})} different lines shown",
                  readings)


def off_seek_result(off: dict[str, Any], after_seek: dict[str, Any],
                    cues: list[dict[str, Any]] | None) -> dict[str, Any]:
    """TC-F4. off = a sample 3 s after turning subtitles off; after_seek = a sample after turning them back
    on and seeking +60 s (None if the seek wasn't possible). Text still showing after off -> SUBS_STUCK_ON;
    text after the seek that isn't a cue at the new time -> SUBS_STUCK_AFTER_SEEK."""
    readings = {"off_text": shown(off), "after_seek": after_seek and {"t": after_seek["t"], "text": shown(after_seek)}}
    if clean(shown(off) or ""):
        return result("subs_off_seek", "FAIL", "SUBS_STUCK_ON", f"'{clean(shown(off))[:40]}' still shown after "
                      "turning subtitles off", readings)
    if after_seek and cues and shown(after_seek) and clean(shown(after_seek)) not in cues_at(cues, after_seek["t"]):
        return result("subs_off_seek", "FAIL", "SUBS_STUCK_AFTER_SEEK", f"after seeking to {after_seek['t']:.0f} s "
                      f"it shows '{clean(shown(after_seek))[:40]}', not the cue for that time", readings)
    return result("subs_off_seek", "PASS", None, "off hides them; after a seek they follow the video", readings)


def language_result(lang: str | None, texts: list[str]) -> dict[str, Any]:
    """Right language: the text of the track labelled `lang` is written in that language's script
    (Telugu subtitles in Telugu letters, English in Latin letters). < 60 % of letters in the script ->
    FAIL SUBS_WRONG_LANG. Unknown language or no text -> INCONCLUSIVE. Two languages with the same script
    (English / French) can't be told apart this way."""
    script = LANG_SCRIPT.get(lang_code(lang) or "")
    joined = " ".join(texts)
    letters = re.findall(r"[^\W\d_]", joined)
    readings: dict[str, Any] = {"lang": lang, "script": script, "letters": len(letters)}
    if not script or len(letters) < 20:
        return result("subs_language", "INCONCLUSIVE", None,
                      "language script unknown" if not script else "too little text to tell", readings)
    share = len(re.findall(f"[{SCRIPTS[script]}]", joined)) / len(letters)
    readings["share"] = round(share, 2)
    found = max(SCRIPTS, key=lambda k: len(re.findall(f"[{SCRIPTS[k]}]", joined)))
    if share < SCRIPT_SHARE:
        return result("subs_language", "FAIL", "SUBS_WRONG_LANG",
                      f"'{lang}' subtitles are written in {found} letters ({share:.0%} {script})", readings)
    return result("subs_language", "PASS", None, f"'{lang}' subtitles are in {script} letters", readings)


# --------------------------------------------------------------------------- observe

TRACKS_JS = """() => { const v = document.querySelector('video'); if (!v) return [];
  return [...v.textTracks].filter(t => t.kind === 'subtitles' || t.kind === 'captions')
    .map(t => ({lang: t.language || null, label: t.label || null, mode: t.mode})); }"""

SAMPLE_JS = """([sel]) => { const v = document.querySelector('video'); if (!v) return null;
  const tr = [...v.textTracks].find(t => t.mode === 'showing');
  const el = sel ? document.querySelector(sel) : null;
  return {t: v.currentTime, duration: isFinite(v.duration) ? v.duration : null,
          active: tr && tr.activeCues ? [...tr.activeCues].map(c => c.text) : [],
          player_cues: tr && tr.cues ? tr.cues.length : 0,
          overlay: el ? el.innerText : null}; }"""

MODE_JS = """([lang, label, mode]) => { const v = document.querySelector('video'); if (!v) return false;
  const tracks = [...v.textTracks].filter(t => t.kind === 'subtitles' || t.kind === 'captions');
  let hit = false;
  for (const t of tracks) {
    const me = (lang && t.language === lang) || (label && t.label === label);
    if (me && !hit) { t.mode = mode; hit = true; } else if (mode === 'showing') t.mode = 'disabled';
  }
  return hit; }"""


async def select(page: Page, app: dict[str, Any], track: dict[str, Any], on: bool) -> str:
    """Turn a track on or off: the player's own menu first (what a viewer does), else the <video> track.
    Returns how it was done."""
    label = "Off" if not on else (track.get("menu_label") or track.get("label"))
    opened = False
    try:  # no menu (local test player) or a different layout: use the <video> below
        await page.mouse.move(640, 360)
        await page.get_by_role("button", name=app["audio_subs_button"]).first.click(timeout=3000)
        opened = True
        await page.locator(app["subs_panel"]).last.get_by_text(label, exact=True).first.click(timeout=3000)
        return "menu"
    except Exception:
        pass
    finally:
        if opened:  # never leave the panel open: on aha an open panel keeps the video paused
            with contextlib.suppress(Exception):
                await page.locator(app["panel_close"]).first.click(timeout=2000)
    await page.evaluate(MODE_JS, [track.get("lang"), track.get("label"), "showing" if on else "disabled"])
    return "video"


SEEK_JS = """([t, container]) => {""" + PLAYER_JS + """ if (v) { seek(t); play(); } }"""
PLAY_JS = """([container]) => {""" + PLAYER_JS + """ if (v && v.paused) play(); }"""


async def seek(page: Page, app: dict[str, Any], t: float) -> None:
    """Seek and keep playing, through the player's own API when it has one."""
    await page.evaluate(SEEK_JS, [t, app.get("player_container")])


async def sample(page: Page, app: dict[str, Any]) -> dict[str, Any]:
    return await page.evaluate(SAMPLE_JS, [app.get("subs_display")]) or {"t": 0, "active": [], "overlay": None}


async def run_subtitles(page: Page, app: dict[str, Any], expected: list[str]) -> list[dict[str, Any]]:
    """Observe + decide for TC-F1..F4 and the language check. Returns result dicts."""
    files: list[dict[str, Any]] = []
    pending: list[asyncio.Task[None]] = []
    t0 = time.monotonic()

    async def grab(r: Response) -> None:
        body = ""
        with contextlib.suppress(Exception):  # failed request: no body
            # WebVTT is always UTF-8 (TTML says so in its XML header): a server that leaves out the charset
            # must not turn Telugu text into Latin-looking letters
            body = (await r.body()).decode("utf-8", errors="replace") if r.status < 400 else ""
        fmt = file_format(r.url.split("?")[0], r.headers.get("content-type"), body) if body else None
        files.append({"file": r.url.split("?")[0].rsplit("/", 1)[-1], "status": r.status, "format": fmt,
                      "cues": parse(fmt, body) if body else [], "at": round(time.monotonic() - t0, 1)})

    def on_response(r: Response) -> None:  # the app's own requests, listened to only
        ct = (r.headers.get("content-type") or "").lower()
        if SUBS_URL.search(r.url.split("?")[0]) or "vtt" in ct or "ttml" in ct:
            pending.append(asyncio.create_task(grab(r)))

    page.on("response", on_response)
    start = (await sample(page, app)).get("t") or 0
    try:
        await page.evaluate(PLAY_JS, [app.get("player_container")])  # opening a menu can pause the player
        api = await read_tracks(page, app)
        native = await page.evaluate(TRACKS_JS)
        found = api.get("text") if api.get("via") in ("dash.js", "vhs") and api.get("text") else native
        menu = api.get("text") if api.get("via") == "ui_menu" else None
        out = [present_result(found, menu, expected)]
        tests = [t for t in native if lang_code(t["lang"] or t["label"]) in {lang_code(x) for x in expected}]
        for track in tests[:MAX_TRACKS]:
            out += await one_track(page, app, track, files, pending)
        return out
    finally:
        with contextlib.suppress(Exception):  # back where it was (BR-1505)
            await seek(page, app, start)
        page.remove_listener("response", on_response)
        for t in pending:
            t.cancel()


async def one_track(page: Page, app: dict[str, Any], track: dict[str, Any], files: list[dict[str, Any]],
                    pending: list[asyncio.Task[None]]) -> list[dict[str, Any]]:
    """F2, F3, F4 and the language check for one text track."""
    lang = track.get("lang") or track.get("label")
    before = len(files)
    await select(page, app, track, on=True)
    await page.evaluate(PLAY_JS, [app.get("player_container")])  # the menu may have paused it
    s: dict[str, Any] = {}
    for _ in range(REQUEST_WAIT_S):  # wait for the file, or for cues the player decoded itself
        await asyncio.sleep(1)
        s = await sample(page, app)
        if len(files) > before or s.get("player_cues"):
            break
    await asyncio.gather(*pending, return_exceptions=True)
    mine = files[before:] or [f for f in files if f["status"] < 400][-1:]  # fetched before selection (preload)
    duration = s.get("duration")
    cues = next((f["cues"] for f in mine if f["status"] < 400 and f["cues"]), None)
    res = [load_result(mine, duration, s.get("player_cues") or 0)]
    for r in res:
        r["readings"]["lang"] = lang

    # F3: from 1 s before a cue in the first part of the video (from the file if we have it)
    first = next((c for c in cues or [] if c["start"] >= 5), None)
    if first:
        await seek(page, app, max(0, first["start"] - 1))
    samples = []
    for _ in range(SAMPLE_S):
        await asyncio.sleep(1)
        samples.append(await sample(page, app))
    res.append(render_result(samples, cues))
    texts = [c["text"] for c in cues or []][:50] or [clean(shown(x) or "") for x in samples]
    res.append(language_result(lang, texts))

    # F4: off, then on + seek
    await select(page, app, track, on=False)
    await asyncio.sleep(OFF_WAIT_S)
    off = await sample(page, app)
    off["active"] = []  # turned off: the track's own cues no longer count, only what's on screen
    if off.get("overlay") is None:
        off["overlay"] = ""  # no overlay element to read: nothing proves it stuck on
    after = None
    await select(page, app, track, on=True)
    cur = await sample(page, app)
    if cur.get("duration") and cur["t"] + SEEK_JUMP_S < cur["duration"] - 5:
        await seek(page, app, cur["t"] + SEEK_JUMP_S)
        await asyncio.sleep(OFF_WAIT_S)
        after = await sample(page, app)
    res.append(off_seek_result(off, after, cues))
    await select(page, app, track, on=False)  # back to the default (BR-1505)
    for r in res:
        r["readings"].setdefault("lang", lang)
    return res
