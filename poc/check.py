"""OTT stream monitor POC: open a stream, watch it, decide PASS/FAIL, alert Slack.

Usage:
    python check.py                    # check every target, control stream first
    python check.py --target NAME      # check one target
    python check.py --no-alert         # dry run, print only
    python check.py --login NAME       # log in by hand once, save the session

Kill switch: create runs/PAUSE (or stop the cron job).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import shutil
import sys
import time
import urllib.request
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import player_api
from checks import account, ads, availability, content, controls, subtitles

if TYPE_CHECKING:
    from playwright.async_api import Page, Playwright

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
STATE_FILE = RUNS / "state.json"
LOCK_FILE = RUNS / ".lock"
PAUSE_FILE = RUNS / "PAUSE"
VIEW_W, VIEW_H = 1280, 720
HARNESS_URL = "https://monitor.local/player.html"  # https: Chrome only exposes DRM (EME) on secure pages
SEGMENT_URL = re.compile(r"\.(ts|m4s|mp4|aac|m4a|m4v)(\?|$)", re.I)  # media segments (stall notes, faults)
# requests to known ad servers / ad files: logged so a look can learn how an app serves ads (checks/ads.py)
AD_URL = re.compile(r"doubleclick|imasdk|googlesyndication|googleads|pubads|adservice|/vast|/vmap|ads?[./_-]", re.I)
MEDIA_URL = re.compile(r"\.(m3u8|mpd|ts|m4s|aac|m4a)(\?|$)|licen[cs]e|widevine", re.I)  # errors worth keeping
TEST_KINDS = ("hls", "dash")  # public test streams played in our local page; anything else is a platform page
LOG_MAX_LINES = 200  # log.txt per run
APP = player_api.load_app_map()  # selectors and texts (app_map.yaml)

# Thresholds (PRD-02). Change them only together with tests/test_decide.py.
START_TIMEOUT_S = 15
PLAY_WAIT_S = 20  # aha play button: 16 of 210 sweep titles timed out at 10 s (P0-2, PRD-15)
STALL_MAX_S = 3
STALL_MAX_RATIO = 0.05
MOVING_S = 0.05  # currentTime must advance more than this between 1 s samples to count as playing
LOW_BUFFER_S = 0.5  # stall note: less buffered ahead than this = the player is waiting for data
FROZEN_S = 4
LIVE_FLAT_S = 20
BLACK_S = 4
SILENCE_S = 5
SILENCE_RATIO = 0.8  # silence must cover most of the window: a pause in a film is not an outage (BR-301)

# Plays a raw .m3u8 in Chrome (which has no native HLS) for public test streams.
HARNESS_HTML = """<!doctype html><html><body style="margin:0;background:#000">
<video id="v" autoplay playsinline style="width:100vw;height:100vh;display:block"></video>
<script src="https://cdn.jsdelivr.net/npm/hls.js@1.5.17/dist/hls.min.js"></script>
<script>
const v = document.getElementById('v');
const hls = new Hls({liveDurationInfinity: true});
hls.on(Hls.Events.ERROR, (e, d) => { if (d.fatal) window.__fatal = d.details; });
hls.loadSource(__SRC__); hls.attachMedia(v); v.play().catch(() => {});
</script></body></html>"""

# Plays a DASH/HLS test stream in Shaka Player, with a Widevine licence server if set (PRD POC criterion 1).
SHAKA_HTML = """<!doctype html><html><body style="margin:0;background:#000">
<video id="v" autoplay playsinline style="width:100vw;height:100vh;display:block"></video>
<script src="https://cdn.jsdelivr.net/npm/shaka-player@4.12.6/dist/shaka-player.compiled.js"></script>
<script>
const v = document.getElementById('v'), cfg = __CFG__;
shaka.polyfill.installAll();
const p = new shaka.Player();
p.addEventListener('error', e => { window.__fatal = 'SHAKA_' + e.detail.code; });
if (cfg.license_url) p.configure({drm: {servers: {'com.widevine.alpha': cfg.license_url}}});
p.attach(v).then(() => p.load(cfg.url))
  .then(() => { window.__drm = p.keySystem() || 'none'; v.play().catch(() => {}); })
  .catch(e => { window.__fatal = 'SHAKA_' + (e.code || e); });
</script></body></html>"""

SAMPLE_JS = """(adSel) => {
  // an ad is on screen while any app_map ad_playing element is visible (checks/ads.py)
  const ad = adSel.some(q => { const e = document.querySelector(q); return !!e && e.getClientRects().length > 0; });
  const v = document.querySelector('video');
  if (!v) return ad ? {ad} : null;
  // rVFC counts frames actually presented, without reading pixels, so it works on DRM (BR-204).
  // Attached on first sight and again if the player replaces the <video> element.
  if (!v.__rvfc && 'requestVideoFrameCallback' in v) {
    v.__rvfc = {n: 0};
    const tick = (now, m) => { v.__rvfc.n = m.presentedFrames; v.requestVideoFrameCallback(tick); };
    v.requestVideoFrameCallback(tick);
  }
  const q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality() : {};
  return {
    t: v.currentTime, paused: v.paused, ended: v.ended, rs: v.readyState, ad,
    err: v.error ? 'MEDIA_ERR_' + v.error.code : (window.__fatal || null),
    seek_end: v.seekable.length ? v.seekable.end(v.seekable.length - 1) : null,
    frames: q.totalVideoFrames ?? null, pf: v.__rvfc ? v.__rvfc.n : null,
    ab: v.webkitAudioDecodedByteCount ?? null,
    h: v.videoHeight, drm: window.__drm || null,
    // end of the buffered range the video is in (a later range past a gap doesn't help it play)
    be: v.buffered.length ? [...Array(v.buffered.length).keys()].map(i => [v.buffered.start(i), v.buffered.end(i)])
          .filter(([a, b]) => a <= v.currentTime + 0.1 && v.currentTime <= b).map(([, b]) => b)[0] ?? v.currentTime
        : null,
  };
}"""

RECT_JS = """() => {
  const v = document.querySelector('video');
  const r = v ? v.getBoundingClientRect() : {x: 0, y: 0, width: innerWidth, height: innerHeight};
  return {x: r.x, y: r.y, w: r.width, h: r.height,
          ox: screenX, oy: screenY + (outerHeight - innerHeight)};
}"""

# A fault hook is called with phase "setup" (before load) and "playing" (first frame seen).
FaultHook = Callable[["Page", str], Awaitable[None]]


@dataclass
class Verdict:
    """Outcome of one check."""

    ok: bool
    reasons: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- rules


def crop_area(rect: dict[str, float], page_w: int, page_h: int) -> dict[str, int]:
    """Video area to judge for black, with even sizes for ffmpeg. A hidden or 0x0 <video>
    (player error overlay, element removed) falls back to the whole page, never to no check."""
    if rect["w"] < 16 or rect["h"] < 16:
        return {"x": 0, "y": 0, "w": page_w, "h": page_h}
    return {"x": int(rect["x"]), "y": int(rect["y"]), "w": int(rect["w"]) // 2 * 2, "h": int(rect["h"]) // 2 * 2}


def state_path(target: dict[str, Any]) -> Path:
    """Saved login session for a target: its own `state:` file (one per site, D-23), else STATE_PATH."""
    return Path(target.get("state") or os.getenv("STATE_PATH", "secrets/state.json"))


def needs_login(target: dict[str, Any]) -> bool:
    """auth: required | none (PRD BR-1108). Default: platform pages need a login, public test streams don't,
    so a 401/403 from a public CDN (geo-block) is never read as an expired session."""
    return target.get("auth", "none" if target.get("kind") in TEST_KINDS else "required") == "required"


def frame_count(s: dict[str, Any]) -> int | None:
    """rVFC presented frames if the browser supports it, else decoded totalVideoFrames."""
    return s["pf"] if s.get("pf") is not None else s.get("frames")


def stall_notes(samples: list[dict[str, Any]], segs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One note per stall (video time stuck after it had started, not paused): where the video was, how
    far it was buffered, and the segment request the player was waiting for (asked at / done at / bytes),
    so a network stall can be told apart from a player or our-side stall (P0-1). Pure function.

    segs: media segment requests in order, {"file", "start", "end", "bytes"}, times in seconds like ts.
    """
    notes: list[dict[str, Any]] = []
    stalled = False
    for prev, s in zip(samples, samples[1:]):
        flat = ((prev.get("t") or 0) > 0 and s.get("t") is not None and not s.get("paused")
                and not s.get("ended") and s["t"] - prev["t"] <= MOVING_S)
        if flat and not stalled:
            ts = s["ts"]
            loading = [r for r in segs if r["start"] <= ts and (r["end"] is None or r["end"] > ts)]
            seg = loading[-1] if loading else next((r for r in segs if r["start"] > ts), None)  # newest open
            ahead = round(s["be"] - s["t"], 2) if s.get("be") is not None else None
            if ahead is not None and ahead >= LOW_BUFFER_S:
                cause = "player or our side (video buffered but not playing)"
            elif loading:
                cause = "network (buffer empty, segment still downloading)"
            else:
                cause = ("player or source (buffer empty, no segment request in flight: the player did not ask, "
                         "or a live playlist had nothing new)")
            notes.append({"ts": ts, "t": round(s["t"], 2), "buffered_end": s.get("be"), "ahead_s": ahead,
                          "segment": dict(seg) if seg else None, "cause": cause})
        stalled = flat
    return notes


def stall_line(n: dict[str, Any]) -> str:
    """A stall note in plain words, for log.txt."""
    seg = n["segment"]
    asked = (f"segment {seg['file']} asked at {seg['start']:.1f} s, "
             + (f"done at {seg['end']:.1f} s" if seg["end"] is not None else "never finished")
             + (f", {seg['bytes'] // 1000} KB" if seg.get("bytes") else "")) if seg else "no segment request"
    buffered = f"buffered to {n['buffered_end']:.1f} s" if n["buffered_end"] is not None else "buffer unknown"
    return f"stall at {n['ts']:.1f} s: video at {n['t']:.1f} s, {buffered}; {asked} -> {n['cause']}"


def decide(
    samples: list[dict[str, Any]],
    black_s: float,
    silence_s: float | None,
    *,
    live: bool = False,
    expect_audio: bool = True,
    skip_s: float = 0,
    freeze_s: float = 0,
    auth_errors: int = 0,
    dark_s: float = 0,
) -> Verdict:
    """Turn 1 s player samples and ffmpeg detector output into PASS/FAIL.

    Each sample is the SAMPLE_JS result plus "ts" (seconds since load), or
    {"ts": ...} alone when no <video> exists yet. FROZEN uses the rVFC presented-frame
    count ("pf"), falling back to totalVideoFrames ("frames"). A still picture
    (freeze_s, from frame differences) alone only marks stats["suspect"] = ["STATIC_SCENE"], never FAIL (BR-204). black_s is
    black AND motionless; dark_s (black pixels but moving) alone only marks "DARK_SCENE" (D-19).
    auth_errors (401/403 on media or licence) means the login expired: SESSION_EXPIRED and
    stats["blocked"], never a channel failure (PRD BR-003). Samples with "ad": True are an ad on screen:
    it counts as started, and the film rules wait during it and ads.AD_GRACE_S after (checks/ads.py judges
    the ad). Pure function: unit tested.
    """
    reasons: list[str] = []
    errs = [s["err"] for s in samples if s.get("err")]
    brks = ads.breaks(samples)
    started = next((s["ts"] for s in samples if (s.get("t") or 0) > 0 or s.get("ad")), None)
    stats: dict[str, Any] = {"start_s": started, "black_s": black_s, "dark_s": dark_s, "silence_s": silence_s,
                             "still_s": freeze_s}

    if auth_errors:  # stalls / errors that follow are symptoms of the expired session
        stats["blocked"] = True
        return Verdict(False, ["SESSION_EXPIRED"], stats)

    if errs:
        reasons.append(f"PLAYER_ERROR:{errs[0]}")
    if started is None or started > START_TIMEOUT_S:
        reasons.append("NO_START")
        return Verdict(False, reasons, stats)

    watched = [s for s in samples if s["ts"] >= started + skip_s and "t" in s]
    stall_max = stall_total = frozen_max = flat_max = 0.0
    if watched:
        prev = watched[0]
        last_move = last_frame = last_edge = prev["ts"]
        for s in watched[1:]:
            if ads.in_ad(s["ts"], brks):  # the ad has the screen: film clocks restart after it
                last_move = last_frame = last_edge = s["ts"]
                prev = s
                continue
            dt = s["ts"] - prev["ts"]
            moving = s["t"] - prev["t"] > MOVING_S
            if moving or s["paused"] or s["ended"]:
                last_move = s["ts"]
            else:
                stall_total += dt
            fc, prev_fc = frame_count(s), frame_count(prev)
            if fc is None or fc != prev_fc or not moving:
                last_frame = s["ts"]  # frames only "freeze" while time still advances
            if s["seek_end"] is None or s["seek_end"] != prev["seek_end"]:
                last_edge = s["ts"]
            stall_max = max(stall_max, s["ts"] - last_move)
            frozen_max = max(frozen_max, s["ts"] - last_frame)
            flat_max = max(flat_max, s["ts"] - last_edge)
            prev = s
        span = watched[-1]["ts"] - watched[0]["ts"]
        stats.update(stall_max_s=stall_max, stall_total_s=stall_total, frozen_s=frozen_max)
        if live:
            stats["live_flat_s"] = round(flat_max, 1)
        if stall_max > STALL_MAX_S or (span and stall_total / span > STALL_MAX_RATIO and stall_total > 1):
            reasons.append("BUFFERING")
        if frozen_max >= FROZEN_S:
            reasons.append("FROZEN")
        if live and flat_max >= LIVE_FLAT_S:
            reasons.append("LIVE_STALLED")
        if live and watched[-1]["ended"]:
            reasons.append("LIVE_ENDED")

    if black_s >= BLACK_S:
        reasons.append("BLACK")
    audio = [s["ab"] for s in watched if s.get("ab") is not None and not ads.in_ad(s["ts"], brks)]
    if audio:
        stats["audio_bytes"] = audio[-1]
    # nothing decoded for the whole (long enough) window: no audio track
    no_audio_track = len(audio) >= SILENCE_S and max(audio) == 0
    span = watched[-1]["ts"] - watched[0]["ts"] if watched else 0.0
    silent = silence_s is not None and silence_s >= max(SILENCE_S, SILENCE_RATIO * span)
    if expect_audio and (no_audio_track or silent):
        reasons.append("AUDIO_SILENT")
    # Hard negatives (step 6): look like faults to one detector, but the picture is alive. PASS runs only.
    suspects = [name for name, secs, limit in (("STATIC_SCENE", freeze_s, FROZEN_S), ("DARK_SCENE", dark_s, BLACK_S),
                                               ("SILENT_SCENE", silence_s or 0, SILENCE_S)) if secs >= limit]
    if suspects and not reasons:
        stats["suspect"] = suspects
    return Verdict(not reasons, reasons, stats)


# --------------------------------------------------------------------------- ffmpeg


def linux_capture() -> bool:
    """True inside the Docker image: Xvfb + PulseAudio, so ffmpeg records screen + sound."""
    return sys.platform.startswith("linux") and bool(os.getenv("DISPLAY")) and bool(shutil.which("ffmpeg"))


async def run(*cmd: str) -> str:
    """Run a command and return its stderr (ffmpeg writes everything there)."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
    )
    _, err = await proc.communicate()
    return err.decode(errors="replace")


def longest(log: str, kind: str, total: float) -> float:
    """Longest black/silence period in an ffmpeg detector log (an open period runs to the end)."""
    best, start = 0.0, None
    for key, val in re.findall(rf"{kind}_(start|end|duration):\s*(-?[\d.]+)", log):
        if key == "start":
            start = float(val)
        elif key == "duration":
            best, start = max(best, float(val)), None
    if start is not None:
        best = max(best, total - start)
    return best


def intervals(log: str, name: str) -> list[tuple[float, float]]:
    """(start, end) periods printed by the ffmpeg filter instance blackdetect@<name>."""
    pat = rf"\[blackdetect@{name} @[^\]]*\] black_start:([\d.]+) black_end:([\d.]+)"
    return [(float(a), float(b)) for a, b in re.findall(pat, log)]


def longest_overlap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    """Longest time that is inside a period of `a` and a period of `b` at once."""
    return max((max(0.0, min(e1, e2) - max(s1, s2)) for s1, e1 in a for s2, e2 in b), default=0.0)


async def detect(clip: Path, rect: dict[str, float], skip: float,
                 has_audio: bool) -> tuple[float, float | None, float, float]:
    """Return longest (black, silence or None, still, dark) seconds inside the video area.

    dark  = blackdetect@pic: ≥ 98 % of pixels black (a night scene or starfield also counts).
    still = blackdetect@still on frame differences: no pixel changed by more than 10 %
            (pixel-max, so a few moving stars are motion; mean-based freezedetect missed them).
    black = dark AND still at the same time: a dead screen (D-19).
    """
    crop = f"crop={rect['w']}:{rect['h']}:{rect['x']}:{rect['y']}"  # already even ints (crop_area)
    cmd = ["ffmpeg", "-hide_banner", "-ss", f"{skip:.2f}", "-i", str(clip),
           "-vf", f"{crop},split[a][b];[a]blackdetect@pic=d=1:pic_th=0.98,nullsink;"
                  "[b]tblend=all_mode=difference,blackdetect@still=d=1:pix_th=0.10:pic_th=1.0"]
    cmd += ["-af", "silencedetect=n=-50dB:d=1"] if has_audio else ["-an"]
    log = await run(*cmd, "-f", "null", "-")
    (clip.parent / "ffmpeg.log").write_text(log, encoding="utf-8")
    times = re.findall(r"time=(\d+):(\d+):([\d.]+)", log)  # last progress line = clip length
    total = int(times[-1][0]) * 3600 + int(times[-1][1]) * 60 + float(times[-1][2]) if times else 0.0
    silence = longest(log, "silence", total) if has_audio else None
    dark, still = intervals(log, "pic"), intervals(log, "still")
    longest_of = lambda ps: max((e - s for s, e in ps), default=0.0)  # noqa: E731
    return longest_overlap(dark, still), silence, longest_of(still), longest_of(dark)


# --------------------------------------------------------------------------- one check


async def check_once(pw: Playwright, target: dict[str, Any], fault: FaultHook | None = None) -> tuple[Verdict, Path]:
    """Open one target, watch it for window_s, and decide. Evidence goes to runs/<time>_<name>/, with
    log.txt: one line per step, kept up to date while the check runs (the dashboard shows it)."""
    out = RUNS / f"{time.strftime('%Y%m%d-%H%M%S')}_{target['name']}"
    out.mkdir(parents=True, exist_ok=True)
    log: list[str] = []

    def say(msg: str) -> None:
        log.append(f"{time.strftime('%H:%M:%S')}  {scrub(msg)}")
        write_log(out / "log.txt", log)

    say(f"check {target['name']} ({target['kind']}{', live' if target.get('live') else ''}), "
        f"watching {target['window_s']} s")
    shadow: list[dict[str, Any]] = []  # PRD-15 check results: recorded, never change the verdict (BR-1503)
    try:
        v = await _watch(pw, target, fault, out, say, shadow)
    except BaseException as e:  # a crash still leaves a log and a result, so the dashboard can show it
        for line in (f"monitor error: {type(e).__name__}: {e}".splitlines() or [""])[:8]:
            say(line)
        crashed = Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"], {"checks": shadow} if shadow else {})
        (out / "result.json").write_text(json.dumps(asdict(crashed)), encoding="utf-8")
        raise
    say(f"verdict: {'PASS' if v.ok else 'FAIL ' + ', '.join(v.reasons)}"
        + (f" (suspect: {', '.join(v.stats['suspect'])})" if v.stats.get("suspect") else ""))
    if not v.ok:
        say(summary(v))
    return v, out


async def _watch(pw: Playwright, target: dict[str, Any], fault: FaultHook | None, out: Path,
                 say: Callable[[str], None], shadow: list[dict[str, Any]]) -> Verdict:
    """check_once's work: play, sample once a second, run the detectors, decide."""
    capture = linux_capture()
    state = state_path(target)

    browser = await pw.chromium.launch(
        channel=os.getenv("CHROME_CHANNEL", "chrome"),  # real Chrome: Widevine DRM; bundled Chromium has none
        headless=os.getenv("HEADLESS") == "1",
        # Playwright's --disable-component-update stops Chrome loading its Widevine CDM (SHAKA_6001)
        ignore_default_args=["--mute-audio", "--disable-component-update"],
        args=["--autoplay-policy=no-user-gesture-required", "--disable-dev-shm-usage",
              "--kiosk", f"--window-size={VIEW_W},{VIEW_H}", "--window-position=0,0"],
    )
    ctx = await browser.new_context(
        viewport={"width": VIEW_W, "height": VIEW_H},
        storage_state=str(state) if target["kind"] == "page" and state.exists() else None,
        record_video_dir=None if capture else str(out / "pwvideo"),
        record_video_size={"width": VIEW_W, "height": VIEW_H},
    )
    page = await ctx.new_page()
    t0 = time.monotonic()
    net_errors: list[str] = []
    segs: list[dict[str, Any]] = []  # segment requests the app made itself (listen only), for stall notes
    open_segs: dict[Any, dict[str, Any]] = {}

    ad_reqs: list[str] = []

    def on_request(r: Any) -> None:
        if AD_URL.search(r.url) and len(ad_reqs) < 20:
            ad_reqs.append(f"{round(time.monotonic() - t0, 1)} s {clean_url(r.url)}")
            say(f"ad request: {clean_url(r.url)}")
        if SEGMENT_URL.search(r.url):
            seg = {"file": clean_url(r.url).rsplit("/", 1)[-1], "start": round(time.monotonic() - t0, 2),
                   "end": None, "bytes": None}
            open_segs[r] = seg
            segs.append(seg)

    async def on_done(r: Any) -> None:
        if seg := open_segs.pop(r, None):
            seg["end"] = round(time.monotonic() - t0, 2)
            with contextlib.suppress(Exception):  # failed request or browser already closing: size unknown
                seg["bytes"] = (await r.sizes())["responseBodySize"]

    def on_response(r: Any) -> None:
        if r.status >= 400 and MEDIA_URL.search(r.url):
            net_errors.append(f"{r.status} {request_kind(r.url)} {clean_url(r.url)}")
            say(f"HTTP {r.status} on {request_kind(r.url)}: {r.url}")
    page.on("response", on_response)
    page.on("request", on_request)
    page.on("requestfinished", on_done)
    page.on("requestfailed", on_done)

    samples: list[dict[str, Any]] = []
    rec: asyncio.Task[str] | None = None
    try:
        if fault:
            await fault(page, "setup")
        if target["kind"] in TEST_KINDS:
            html = (HARNESS_HTML.replace("__SRC__", json.dumps(target["url"])) if target["kind"] == "hls" else
                    SHAKA_HTML.replace("__CFG__", json.dumps({"url": target["url"],
                                                              "license_url": target.get("license_url")})))
            await page.route(HARNESS_URL, lambda r: r.fulfill(content_type="text/html", body=html))
            say(f"open local test player for {target['url']}")
            await page.goto(HARNESS_URL)
        else:
            say(f"open {target['url']}" + (" (saved login)" if needs_login(target) else ""))
            await page.goto(target["url"], wait_until="domcontentloaded")
            say("page loaded")
            for sel in target.get("dismiss_selectors", []):
                if await page.locator(sel).is_visible():
                    await page.locator(sel).click()
                    say(f"closed popup {sel}")
            if target.get("play_selector"):
                say("click the play button")
                try:
                    await page.locator(target["play_selector"]).click(timeout=PLAY_WAIT_S * 1000)
                except Exception:  # TC-B1: say why there was no play button, then fail as before
                    seen = await availability.read_page(page, APP)
                    shadow.append(availability.availability_result(False, seen["page"], seen["dialog"], APP))
                    say(f"no play button: {shadow[-1]['status']} {shadow[-1]['reason']}")
                    raise
                say("play button clicked")

        say("recording screen + audio (ffmpeg)" if capture else "recording video only (Playwright, no audio check)")
        # shortcut: the Linux clip covers window_s only, so film after a long ad gets no black/silence check;
        # record longer once ads are seen on the platform (Windows' Playwright video covers the whole watch)
        if capture:  # screen + audio, same 1280x720 Xvfb display Chrome is drawing on
            rec = asyncio.create_task(run(
                "ffmpeg", "-y", "-hide_banner", "-f", "x11grab", "-video_size", f"{VIEW_W}x{VIEW_H}",
                "-framerate", "15", "-i", os.environ["DISPLAY"], "-f", "pulse", "-i",
                os.getenv("PULSE_SOURCE", "default"), "-t", str(target["window_s"]),
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(out / "clip.mp4")))
        rec_start = time.monotonic() - t0

        fired = False
        reads: list[dict[str, Any]] = []  # TC-D1 title bar, read after the first frame and at the end
        ad_sel = APP.get("ad_playing") or []
        while len(samples) < ads.watch_until(samples, int(target["window_s"])):  # longer while an ad plays
            s = await page.evaluate(SAMPLE_JS, ad_sel) or {}
            s["ts"] = round(time.monotonic() - t0, 2)
            samples.append(s)
            say(sample_line(s))
            if not fired and (s.get("t") or 0) > 0:
                fired = True
                with contextlib.suppress(Exception):  # shadow check: a failed read must not break the check
                    reads.append(await content.read_content(page, APP))
                if fault:
                    await fault(page, "playing")
            await asyncio.sleep(max(0.0, 1 - (time.monotonic() - t0 - s["ts"])))  # sampling interval

        if ad := ads.ads_result(samples, bool(target.get("ad_free"))):
            shadow.append(ad)
        try:
            shadow.extend(await extra_checks(page, target, samples, reads))
        except Exception as e:  # a new check must never break the playback check (shadow mode)
            shadow.append(player_api.result("extra_checks", "INCONCLUSIVE", "MONITOR_ERROR",
                                            f"{type(e).__name__}: {e}"[:200], {}))
        for r in shadow:
            say(f"check {r['check_type']}: {r['status']}{' ' + r['code'] if r['code'] else ''} - {r['reason']}")

        await page.screenshot(path=str(out / "shot.png"))
        say("screenshot saved, browser closing")
        raw = await page.evaluate(RECT_JS)
    finally:
        await ctx.close()
        await browser.close()

    rect = crop_area(raw, VIEW_W, VIEW_H)
    if rec:  # ffmpeg clip starts at rec_start
        await rec
        clip, clip_t0, has_audio = out / "clip.mp4", rec_start, True
        rect = {**rect, "x": rect["x"] + int(raw["ox"]), "y": rect["y"] + int(raw["oy"])}
    else:  # Windows/macOS dev box: Playwright video, no audio, starts at page creation (~t0)
        clip = next((out / "pwvideo").glob("*.webm"))
        clip_t0, has_audio = 0.0, False

    # Only judge black/silence from the first frame on (loading spinners are not outages).
    started = next((s["ts"] for s in samples if (s.get("t") or 0) > 0), clip_t0)
    skip = max(0.0, started - clip_t0 + target.get("skip_s", 0))
    if brks := ads.breaks(samples):  # shortcut: black/silence only after the last ad (a dark ad is not BLACK);
        skip = max(skip, brks[-1]["end"] + ads.AD_GRACE_S - clip_t0)  # judge the film before an ad too, later
    say(f"playback started at {started:.1f} s" if any((s.get("t") or 0) > 0 for s in samples)
        else "playback never started")
    black, silence, still, dark = await detect(clip, rect, skip, has_audio)
    def secs(x: Any) -> str:
        return f"{x:.1f} s" if isinstance(x, (int, float)) else "not checked"
    say(f"picture/sound checks (ffmpeg): black {secs(black)}, silence {secs(silence)}, "
        f"still picture {secs(still)}, dark {secs(dark)}")
    v = decide(samples, black, silence, live=target["live"], expect_audio=target["expect_audio"],
               skip_s=target.get("skip_s", 0), freeze_s=still, dark_s=dark,
               auth_errors=sum(e.split()[0] in ("401", "403") for e in net_errors) if needs_login(target) else 0)
    stalls = stall_notes(samples, segs)
    for n in stalls:
        say(stall_line(n))
    if stalls:
        v.stats["stalls"] = stalls[:5]
    if net_errors:
        v.stats["net_errors"] = net_errors[:5]
    refused = sorted({f"{e.split()[0]} on {e.split()[1]}" for e in net_errors if e.split()[0] in ("401", "403")})
    if refused:
        v.stats["refused"] = refused  # e.g. ["403 on licence"]: which request the server refused
    if ad_reqs:
        v.stats["ad_requests"] = ad_reqs
    if drm := next((s["drm"] for s in reversed(samples) if s.get("drm")), None):
        v.stats["drm"] = drm  # e.g. com.widevine.alpha: proof the licence path ran
    if shadow:
        v.stats["checks"] = shadow
    (out / "samples.json").write_text(json.dumps(samples, indent=1), encoding="utf-8")
    (out / "result.json").write_text(json.dumps(asdict(v), indent=1), encoding="utf-8")
    if v.ok:  # keep disk small: clips are only evidence for failures
        shutil.rmtree(out / "pwvideo", ignore_errors=True)
        (out / "clip.mp4").unlink(missing_ok=True)
    elif not rec:
        shutil.move(str(clip), out / "clip.webm")
    return v


async def extra_checks(page: Page, target: dict[str, Any], samples: list[dict[str, Any]],
                       reads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """PRD-15 checks that need no extra playback (title, length, app error) plus pause/seek when the
    target has `controls: true` and subtitles when it lists `subtitles: [langs]`. Shadow mode (BR-1503)."""
    reads.append(await content.read_content(page, APP))
    expected = target.get("expected") or {}
    meta_len = next((content.parse_length(r["meta"]) for r in reversed(reads) if r.get("meta")), None)
    edges = {s.get("seek_end") for s in samples if s.get("seek_end") is not None}
    out = [content.title_result([r["title"] for r in reads], expected.get("title")),
           content.duration_result(reads[-1]["duration"], expected.get("duration_s") or meta_len,
                                   live=target["live"], edge_moved=len(edges) > 1)]
    seen = await availability.read_page(page, APP)
    out.append(availability.app_error_result(seen["dialog"], APP))
    if target.get("subtitles"):  # expected languages, e.g. [en]
        out += await subtitles.run_subtitles(page, APP, target["subtitles"])
    if target.get("controls"):  # last: it pauses and seeks
        r = await controls.run_controls(page, target["live"], APP.get("player_container"))
        out.append(controls.controls_result(r, target["live"]))
    return out


async def check_target(pw: Playwright, target: dict[str, Any]) -> tuple[Verdict, Path]:
    """One check. Public test streams (kind: hls/dash) get one immediate retry on FAIL; platform
    pages never do (BR-001, D-12): they alert only after 2 failed scheduled runs in a row."""
    v, out = await check_once(pw, target)
    if not v.ok and target.get("kind") in TEST_KINDS:
        print(f"  {target['name']}: FAIL {v.reasons}, retrying once")
        v, out = await check_once(pw, target)
    return v, out


# --------------------------------------------------------------------------- alerts


def slack(text: str, evidence: Path | None = None) -> None:
    """Post to Slack. With a bot token, also upload the screenshot and clip; else text only."""
    token, channel = os.getenv("SLACK_BOT_TOKEN"), os.getenv("SLACK_CHANNEL_ID")
    files = [p for p in (evidence.glob("*") if evidence else []) if p.suffix in (".png", ".mp4", ".webm")]
    if token and channel and files:
        ids = []
        for p in files:
            data = p.read_bytes()
            r = _slack_api("files.getUploadURLExternal", token, {"filename": p.name, "length": len(data)}, form=True)
            urllib.request.urlopen(urllib.request.Request(r["upload_url"], data=data, method="POST"), timeout=60)
            ids.append({"id": r["file_id"], "title": p.name})
        _slack_api("files.completeUploadExternal", token,
                   {"files": ids, "channel_id": channel, "initial_comment": text})
        return
    hook = os.getenv("SLACK_WEBHOOK_URL")
    if not hook:
        print("  (no Slack configured) " + text)
        return
    body = json.dumps({"text": text + (f"\nEvidence on VM: `{evidence}`" if evidence else "")}).encode()
    urllib.request.urlopen(urllib.request.Request(hook, body, {"Content-Type": "application/json"}), timeout=30)


def _slack_api(method: str, token: str, payload: dict[str, Any], form: bool = False) -> dict[str, Any]:
    from urllib.parse import urlencode

    body = urlencode(payload).encode() if form else json.dumps(payload).encode()
    ctype = "application/x-www-form-urlencoded" if form else "application/json; charset=utf-8"
    req = urllib.request.Request(f"https://slack.com/api/{method}", body,
                                 {"Authorization": f"Bearer {token}", "Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=30) as resp:
        r: dict[str, Any] = json.load(resp)
    if not r.get("ok"):
        raise RuntimeError(f"Slack {method}: {r.get('error')}")
    return r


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


def summary(v: Verdict) -> str:
    """One plain-English line per failure reason with its key number and limit (step 7, no AI)."""
    st = v.stats
    lines = {
        "NO_START": lambda: f"Did not start within {START_TIMEOUT_S} s",
        "BUFFERING": lambda: f"Stalled {st.get('stall_max_s', 0):.1f} s at once (limit {STALL_MAX_S} s), "
                             f"{st.get('stall_total_s', 0):.1f} s in total",
        "FROZEN": lambda: f"No new frames for {st.get('frozen_s', 0):.1f} s while time ran (limit {FROZEN_S} s)",
        "LIVE_STALLED": lambda: f"Live edge did not move for {st.get('live_flat_s', 0):.1f} s (limit {LIVE_FLAT_S} s)",
        "LIVE_ENDED": lambda: "Live stream ended",
        "BLACK": lambda: f"Black and not moving for {st.get('black_s', 0):.1f} s (limit {BLACK_S} s)",
        "AUDIO_SILENT": lambda: ("No audio decoded: the stream has no audio track" if st.get("audio_bytes") == 0
                                 else f"Silent for {st.get('silence_s') or 0:.1f} s of the window"),
        "SESSION_EXPIRED": lambda: "Media requests refused (401/403): the login may have expired (re-run check.py --login) or this stream is blocked",
    }
    out = []
    for r in v.reasons:
        name, _, detail = r.partition(":")
        if name == "PLAYER_ERROR":
            out.append(f"Player error: {detail}")
        elif name == "MONITOR_ERROR":
            out.append(f"Monitor error ({detail}), not a channel problem")
        else:
            out.append(lines[name]() if name in lines else r)
    text = "; ".join(out)
    if st.get("net_errors"):
        text += f". First network error: {st['net_errors'][0]}"
    return text


def update_state(name: str, v: Verdict, out: Path, alert: bool) -> None:
    """Fail twice in a row -> DOWN alert. First PASS after DOWN -> RESOLVED alert."""
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    s = state.setdefault(name, {"fails": 0, "down": False})
    msg = None
    if v.ok:
        if s["down"]:
            msg = f":white_check_mark: RESOLVED `{name}` is playing again"
        s.update(fails=0, down=False)
    else:
        s["fails"] += 1
        if s["fails"] >= 2 and not s["down"]:
            s["down"] = True
            msg = (f":red_circle: DOWN `{name}`: {', '.join(v.reasons)}\n{summary(v)}\n"
                   f"Failed 2 checks in a row. Evidence: `{out}`")
    STATE_FILE.write_text(json.dumps(state, indent=1))
    if msg and alert:
        slack(msg, None if v.ok else out)


# --------------------------------------------------------------------------- main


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


def acquire_lock() -> bool:
    """One check at a time (BR-002). A lock older than 30 min is stale and is replaced."""
    RUNS.mkdir(exist_ok=True)
    if LOCK_FILE.exists() and time.time() - LOCK_FILE.stat().st_mtime > 1800:
        LOCK_FILE.unlink()
    try:
        os.close(os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL))
        return True
    except FileExistsError:
        return False


async def login(name: str) -> None:
    """Open the target's page in a visible Chrome; a human logs in; the session is saved."""
    from playwright.async_api import async_playwright

    target = next(t for t in load_targets() if t["name"] == name)
    state = state_path(target)
    state.parent.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.getenv("CHROME_CHANNEL", "chrome"), headless=False)
        ctx = await browser.new_context()
        page = await ctx.new_page()
        await page.goto(target.get("login_url", target["url"]))
        email = os.getenv("LOGIN_EMAIL")
        if email:  # convenience only: the human still clicks "send OTP" and types the code (no OTP automation)
            box = page.locator("input[type=email], input[name*=mail i], input[placeholder*=mail i]").first
            with contextlib.suppress(Exception):
                await box.fill(email, timeout=5000)
        # Saves go to a temp file; the real session file is replaced only at the end, so a half-done
        # login never overwrites a good session while the window is still open.
        tmp = state.with_name(state.name + ".tmp")
        tmp.unlink(missing_ok=True)
        url = page.url

        async def keep_saving() -> None:
            nonlocal url
            while ctx.pages:  # the newest tab is the channel page
                with contextlib.suppress(Exception):
                    url = ctx.pages[-1].url
                    await ctx.storage_state(path=str(tmp))
                    tmp.chmod(0o600)
                await asyncio.sleep(2)

        saver = asyncio.create_task(keep_saving())
        try:
            await asyncio.to_thread(input, "Log in, open the channel to monitor, then press Enter here... ")
        except EOFError:  # no terminal (e.g. started from Claude Code): finish when the window is closed
            print("Log in (type the OTP), open the channel to monitor, then close the browser window.", flush=True)
            await saver
        with contextlib.suppress(Exception):  # last save; if the window is already closed the 2-s save stands
            url = ctx.pages[-1].url if ctx.pages else url
            await ctx.storage_state(path=str(tmp))
        saver.cancel()
        with contextlib.suppress(Exception):
            await browser.close()
    if not swap_state(tmp, state):
        print("Nothing saved (the window closed before the page loaded). The old session file is unchanged.")
        return
    account.mark_login(state)  # TC-A3: when this login started
    print(f"Channel page: {clean_url(url)}  (put this in targets.yaml as url)")
    print(f"Session saved to {state} (previous one kept as {state.name}.bak). Never commit or share these files.")


def swap_state(tmp: Path, state: Path) -> bool:
    """Make the new login the session file (chmod 600); keep the old one as .bak. False if nothing was saved."""
    if not tmp.exists():
        return False
    tmp.chmod(0o600)
    if state.exists():
        shutil.copy2(state, state.with_name(state.name + ".bak"))
    os.replace(tmp, state)
    return True


async def main(names: list[str] | None, alert: bool) -> int:
    """Check targets one by one. Returns the number of failing targets."""
    from playwright.async_api import async_playwright

    targets = [t for t in load_targets() if not names or t["name"] in names]
    failed = 0
    async with async_playwright() as pw:
        for t in targets:
            print(f"{t['name']} ...")
            try:
                v, out = await check_target(pw, t)
            except Exception as e:  # monitor-side crash: report, never count as a channel failure
                print(f"  MONITOR_ERROR {type(e).__name__}: {e}")
                v, out = Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"]), RUNS
            print(f"  {'PASS' if v.ok else 'FAIL'} {v.reasons} {v.stats}  -> {out}")
            if "SESSION_EXPIRED" in v.reasons:  # BR-003: one account incident, channels BLOCKED, not DOWN
                print("  login expired: skipping channel checks (re-run --login)")
                if life := account.record_expiry(state_path(t), RUNS / "session_lifetimes.jsonl"):
                    print(f"  session lifetime: {life['status']} {life['reason']}")  # TC-A3, shadow
                update_state("account", v, out, alert)
                failed += 1
                break
            update_state(t["name"], v, out, alert)
            failed += not v.ok
            if t.get("control") and not v.ok:
                print("  control stream failing: monitor problem, skipping channel checks")
                break
    return failed


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", action="append", help="check only this target (repeatable)")
    ap.add_argument("--no-alert", action="store_true", help="print results, send nothing to Slack")
    ap.add_argument("--login", metavar="NAME", help="log in by hand for this target and save the session")
    a = ap.parse_args()
    if a.login:
        asyncio.run(login(a.login))
        sys.exit(0)
    if PAUSE_FILE.exists() or os.getenv("MONITOR_PAUSED") == "1":
        print("Paused (runs/PAUSE exists). Nothing checked.")
        sys.exit(0)
    if not acquire_lock():
        print("Another check is running. Exiting.")
        sys.exit(0)
    try:
        sys.exit(1 if asyncio.run(main(a.target, not a.no_alert)) else 0)
    finally:
        LOCK_FILE.unlink(missing_ok=True)
