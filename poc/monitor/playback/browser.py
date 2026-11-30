"""One check in real Chrome: open the target, play, sample once a second, record, then decide."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any, TYPE_CHECKING

from monitor import config
from monitor.checks import ads, availability, content, controls, subtitles
from monitor.config import TEST_KINDS, needs_login, state_path
from monitor.detection.media import crop_area, detect, linux_capture, run
from monitor.detection.rules import PLAY_WAIT_S, Verdict, decide, stall_line, stall_notes, summary
from monitor.evidence import clean_url, request_kind, sample_line, scrub, write_log
from monitor.playback import player_api

if TYPE_CHECKING:
    from playwright.async_api import Page, Playwright


VIEW_W, VIEW_H = 1280, 720

HARNESS_URL = "https://monitor.local/player.html"  # https: Chrome only exposes DRM (EME) on secure pages

SEGMENT_URL = re.compile(r"\.(ts|m4s|mp4|aac|m4a|m4v)(\?|$)", re.I)  # media segments (stall notes, faults)

# requests to known ad servers / ad files: logged so a look can learn how an app serves ads (checks/ads.py)
AD_URL = re.compile(r"doubleclick|imasdk|googlesyndication|googleads|pubads|adservice|/vast|/vmap|ads?[./_-]", re.I)

MEDIA_URL = re.compile(r"\.(m3u8|mpd|ts|m4s|aac|m4a)(\?|$)|licen[cs]e|widevine", re.I)  # errors worth keeping

APP = player_api.load_app_map()  # selectors and texts (app_map.yaml)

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


async def check_once(pw: Playwright, target: dict[str, Any], fault: FaultHook | None = None) -> tuple[Verdict, Path]:
    """Open one target, watch it for window_s, and decide. Evidence goes to runs/<time>_<name>/, with
    log.txt: one line per step, kept up to date while the check runs (the dashboard shows it)."""
    out = config.RUNS / f"{time.strftime('%Y%m%d-%H%M%S')}_{target['name']}"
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
