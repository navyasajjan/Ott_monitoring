"""One check in real Chrome: open the target, play, sample once a second, record, then decide. The steps are
flow actions (P1): PLAY_TARGET is the built-in flow, run by monitor/flow/engine.py."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import os
import re
import shutil
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, TYPE_CHECKING
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from monitor import config, streams
from monitor.checks import ads, availability, content, controls, subtitles
from monitor.config import TEST_KINDS, needs_login, state_path
from monitor.detection.media import crop_area, detect, linux_capture, run
from monitor.detection.rules import PLAY_WAIT_S, Verdict, decide, stall_line, stall_notes, summary
from monitor.evidence import clean_url, request_kind, sample_line, scrub, write_log
from monitor.flow import engine
from monitor.playback import player_api

if TYPE_CHECKING:
    from playwright.async_api import Browser, Page, Playwright


VIEW_W, VIEW_H = 1280, 720
SCREEN_W, SCREEN_H = 1280, 1024  # Docker's Xvfb screen (entrypoint.sh): the page sits below Chrome's bar, so record it all

HARNESS_URL = "https://monitor.local/player.html"  # https: Chrome only exposes DRM (EME) on secure pages

SEGMENT_URL = re.compile(r"\.(ts|m4s|mp4|aac|m4a|m4v|webm)(\?|$)", re.I)  # media segments (stall notes, faults)

# requests to known ad servers / ad files: logged so a look can learn how an app serves ads (checks/ads.py)
AD_URL = re.compile(r"doubleclick|imasdk|googlesyndication|googleads|pubads|adservice|/vast|/vmap|\bads?[./_-]", re.I)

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

# Start-up timeline (D-89): when the page asked for DRM, when the CDM (Chrome's DRM module) was ready, when the licence
# challenge was made and when the keys were loaded. Wall-clock seconds; turned into seconds since t0 after the watch.
EME_JS = """(() => {
  const T = window.__eme = {}, now = () => Date.now() / 1000;
  const ask = navigator.requestMediaKeySystemAccess && navigator.requestMediaKeySystemAccess.bind(navigator);
  if (ask) navigator.requestMediaKeySystemAccess = (...a) => {
    T.asked ??= now(); return ask(...a).then(x => { T.cdm_ready ??= now(); return x; }); };
  const A = window.MediaKeySystemAccess && MediaKeySystemAccess.prototype;
  if (A) { const mk = A.createMediaKeys;  // players that ask through mediaCapabilities still start the CDM here
    A.createMediaKeys = function (...a) { T.asked ??= now(); return mk.apply(this, a).then(x => { T.cdm_ready ??= now(); return x; }); }; }
  const S = window.MediaKeySession && MediaKeySession.prototype;
  if (S) {
    const gen = S.generateRequest, upd = S.update;
    S.generateRequest = function (...a) { T.challenge ??= now(); return gen.apply(this, a); };
    S.update = function (...a) { T.licence_given ??= now(); return upd.apply(this, a).then(x => { T.keys_loaded ??= now(); return x; }); };
  }
})();"""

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


async def check_once(pw: Playwright, target: dict[str, Any], fault: FaultHook | None = None,
                     flow: list[dict[str, Any]] | None = None, lines: list[str] | None = None,
                     want: set[str] | None = None, on_start: Callable[[Path], None] | None = None) -> tuple[Verdict, Path]:
    """Open one target, watch it for window_s, and decide. Evidence goes to runs/<time>_<name>/, with
    log.txt: one line per step, kept up to date while the check runs (the dashboard shows it).
    `flow`: a user-made flow's validated steps instead of the built-in PLAY_TARGET; its steps decide the
    result (a failed step is a FAIL, not a monitor error). `lines` receives every log line (log.txt is capped).
    `want`: the result codes of the tests a monitor selected (D-62). None = every test, exactly as before. Otherwise
    optional checks of other tests are not run, and a problem no selected test owns does not fail the check.
    `on_start` gets the run folder as soon as it exists (a flow run links it, so its steps show while it plays)."""
    while True:  # the folder name is the run id: never two checks in one folder (parallel lanes, D-108)
        out = config.RUNS / f"{time.strftime('%Y%m%d-%H%M%S')}_{target['name']}"
        try:
            out.mkdir(parents=True)
            break
        except FileExistsError:  # the same stream started this second in another lane: take the next second
            await asyncio.sleep(1)
    log: list[str] = []
    shadow: list[dict[str, Any]] = []  # PRD-15 check results: recorded, never change the verdict (BR-1503)
    steps: list[dict[str, Any]] = []  # one row per flow step (P1): which step ran, failed or was blocked

    def say(msg: str) -> None:
        log.append(f"{time.strftime('%H:%M:%S')}  {scrub(msg)}")
        if lines is not None:
            lines.append(log[-1])
        write_log(out / "log.txt", log)
        if steps:  # live step progress for the dashboard (steps.json), rewritten with every log line
            (out / "steps.json").write_text(json.dumps(steps), encoding="utf-8")

    say(f"check {target['name']} ({target['kind']}{', live' if target.get('live') else ''}), "
        + (f"flow of {len(flow)} steps" if flow is not None else f"watching {target['window_s']} s")
        + ("" if want is None else f", selected tests own {len(want)} result codes"))
    if on_start:
        try:
            on_start(out)
        except Exception as e:  # noqa: BLE001  # only the live view's link (e.g. a database blip): the check goes on
            say(f"could not link this run folder for the live view ({type(e).__name__}); the check goes on")
    try:
        v = await _watch(pw, target, fault, out, say, shadow, steps, flow, want)
    except LoggedOut:  # the login, not the stream and not our browser
        v = Verdict(False, ["SESSION_EXPIRED"], {"logged_out": True, "start_s": None, **({"steps": steps} if steps else {})})
        (out / "result.json").write_text(json.dumps(asdict(v)), encoding="utf-8")
    except BaseException as e:  # a crash still leaves a log and a result, so the dashboard can show it
        for line in (f"monitor error: {type(e).__name__}: {e}".splitlines() or [""])[:8]:
            say(line)
        crashed = Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"],
                          {**({"checks": shadow} if shadow else {}), **({"steps": steps} if steps else {})})
        (out / "result.json").write_text(json.dumps(asdict(crashed)), encoding="utf-8")
        try:
            e.run_folder = out  # type: ignore[attr-defined]  # callers keep the evidence link of a crashed check
        except AttributeError:  # an exception type without a __dict__: the caller falls back to the newest folder
            pass
        raise
    say(f"verdict: {'PASS' if v.ok else 'FAIL ' + ', '.join(v.reasons)}"
        + (f" (suspect: {', '.join(v.stats['suspect'])})" if v.stats.get("suspect") else ""))
    if not v.ok:
        say(summary(v))
    return v, out


LOGGED_OUT = "Login expired: the site shows its logged-out page instead of the video. Log in again (Logins & Test Accounts); the stream itself was not checked"


class LoggedOut(Exception):
    """The page shows the app's logged-out sign (app_map logged_out) where the play button should be: the saved login
    has expired. A SESSION_EXPIRED result (later items of a run are blocked, BR-003), never a 20 s monitor timeout."""


@dataclass
class Play:
    """What the steps of one check share: the page, the 1 s samples and what the listeners saw."""
    target: dict[str, Any]
    out: Path
    say: Callable[[str], None]
    fault: FaultHook | None
    shadow: list[dict[str, Any]]
    capture: bool
    steps: list[dict[str, Any]] = field(default_factory=list)  # one row per flow step
    page: Any = None
    t0: float = 0.0
    net_errors: list[str] = field(default_factory=list)
    segs: list[dict[str, Any]] = field(default_factory=list)  # segment requests the app made itself (listen only), for stall notes
    open_segs: dict[Any, dict[str, Any]] = field(default_factory=dict)
    ad_reqs: list[str] = field(default_factory=list)
    samples: list[dict[str, Any]] = field(default_factory=list)
    reads: list[dict[str, Any]] = field(default_factory=list)  # TC-D1 title bar, read after the first frame and at the end
    rec: asyncio.Task[str] | None = None
    rec_start: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)
    flow: bool = False  # a user-made flow (steps decide the result) rather than the built-in check
    want: set[str] | None = None  # result codes of the selected tests; None = all (D-62)
    step_id: str = ""  # set by the engine before each step
    search: dict[str, Any] = field(default_factory=dict)  # how a search monitor found the title (D-76)
    timeline: dict[str, float] = field(default_factory=dict)  # start-up: page, DRM and licence times since t0 (D-89)
    wall0: float = 0.0  # time.time() at t0, to place the page's own clock readings

    async def on_step_failed(self, sid: str) -> list[str] | None:
        """Flows only: a screenshot of the moment a step failed (ui.md §4: evidence)."""
        if not self.flow or self.page is None:
            return None
        name = f"fail-{sid}.png"
        await self.page.screenshot(path=str(self.out / name))
        self.say(f"step {sid} failed: screenshot {name}")
        return [name]


SAMPLE_CODES = ["NO_START", "PLAYER_ERROR", "BUFFERING", "FROZEN", "LIVE_STALLED", "LIVE_ENDED", "SESSION_EXPIRED",
                "BLACK", "AUDIO_SILENT"]  # what watch_playback can find; a flow may leave some out


class WatchParams(BaseModel):
    model_config = {"extra": "forbid"}
    window_s: int | None = Field(None, ge=5, le=300, description="Seconds to watch (empty: the target's window_s)")
    fail_on: list[Literal["NO_START", "PLAYER_ERROR", "BUFFERING", "FROZEN", "LIVE_STALLED", "LIVE_ENDED",
                          "SESSION_EXPIRED", "BLACK", "AUDIO_SILENT"]] = Field(
        default_factory=lambda: list(SAMPLE_CODES), description="Problems that fail this step")


MEDIA_CODES = {"BLACK", "AUDIO_SILENT", "FROZEN"}  # need the ffmpeg pass on the clip
ALWAYS = {"SESSION_EXPIRED", "MONITOR_ERROR"}  # never hidden by a selection: an expired login blocks every test


PLAYER_LIB = "https://cdn.jsdelivr.net/"  # where HARNESS_HTML and SHAKA_HTML load hls.js / Shaka from


async def _guard(say: Callable[[str], None], known: list[str]) -> Callable[[Any], Awaitable[None]]:
    """A test stream's browser fetches only from public, non-platform hosts (D-97): its manifest could name a private
    address (our network) or a platform CDN (Safety 3). One DNS check per host per run; the `known` URLs' hosts are
    checked before the page opens, so the start-up time does not include those lookups.
    shortcut: Chrome resolves the host again itself, so a host that changes its answer between the two lookups is
    not caught; pin Chrome's resolver (--host-resolver-rules) if test streams ever come from untrusted people."""
    seen: dict[str, str | None] = {}
    for h in {urlsplit(u).hostname for u in known if u} - {None}:
        seen[h] = await asyncio.to_thread(streams.host_problem, h)

    async def handle(route: Any) -> None:
        u = urlsplit(route.request.url)
        if u.scheme not in ("http", "https"):
            return await route.continue_()  # the harness page and data: never reach the network
        host = u.hostname or ""
        if host not in seen:
            seen[host] = await asyncio.to_thread(streams.host_problem, host)
            if seen[host]:
                say(f"blocked {host}: {seen[host]} (D-97)")
        await (route.abort("blockedbyclient") if seen[host] else route.continue_())
    return handle


def split_reasons(reasons: list[str], want: set[str]) -> tuple[list[str], list[str]]:
    """(kept, not selected): a reason counts only if a selected test owns its code (D-62). 'FROZEN:12' -> FROZEN."""
    keep = [r for r in reasons if r.split(":")[0] in want | ALWAYS]
    return keep, [r for r in reasons if r not in keep]


# The built-in flow: what every check.py / sweep / inject.py check runs, in this order.
PLAY_TARGET = [{"action": a} for a in ("open_app", "dismiss_popups", "start_playback", "watch_playback",
                                        "shadow_checks", "screenshot")]
# A search monitor (D-76): the viewer searches for the typed name and opens the match before pressing Play.
SEARCH_TARGET = PLAY_TARGET[:2] + [{"action": "find_content"}] + PLAY_TARGET[2:]


async def launch(pw: Playwright) -> Browser:
    return await pw.chromium.launch(
        channel=os.getenv("CHROME_CHANNEL", "chrome"),  # real Chrome: Widevine DRM; bundled Chromium has none
        headless=os.getenv("HEADLESS") == "1",
        # Playwright's --disable-component-update stops Chrome loading its Widevine CDM (SHAKA_6001); sound stays on: the
        # Live Run can be muted per player from Devices (D-129), never automatically
        ignore_default_args=["--mute-audio", "--disable-component-update"],
        args=["--autoplay-policy=no-user-gesture-required", "--disable-dev-shm-usage",
              "--kiosk", f"--window-size={VIEW_W},{VIEW_H}", "--window-position=0,0"],
    )


class Chrome:
    """One Chrome shared by the items of a run (D-78); every item still gets its own fresh context (cookies, storage,
    cache, window). A new Chrome starts after `every` items, after an item that crashed, if Chrome is gone, and if
    a window of the last item is still open (the Docker recording grabs the whole screen and sound)."""

    def __init__(self, every: int) -> None:
        self.every, self.used, self.pw, self.browser, self.why = max(1, every), 0, None, None, ""
        self.starts = 0

    async def get(self, say: Callable[[str], None]) -> Browser:
        b = self.browser
        why = self.why or ("Chrome has gone" if b and not b.is_connected() else
                           "a window of the last item is still open" if b and b.contexts else
                           f"{self.every} items done" if b and self.used >= self.every else "")
        if b and why:
            await self.close()
        if not self.browser:
            from playwright.async_api import async_playwright

            self.pw = self.pw or await async_playwright().start()
            self.browser, self.used, self.why = await launch(self.pw), 0, ""
            self.starts += 1
            say(f"shared Chrome #{self.starts} started" + (f" ({why})" if why else ""))
        self.used += 1
        say(f"shared Chrome #{self.starts}, item {self.used} of at most {self.every}, fresh context")
        return self.browser  # type: ignore[return-value]

    def release(self, ok: bool) -> None:
        if not ok:  # a crashed item may have broken Chrome: the next item gets a new one
            self.why = "the last item crashed"

    async def close(self) -> None:
        with contextlib.suppress(Exception):  # already dead
            await self.browser.close()  # type: ignore[union-attr]
        self.browser = None

    async def stop(self) -> None:
        await self.close()
        with contextlib.suppress(Exception):
            await self.pw.stop()  # type: ignore[union-attr]
        self.pw = None


SHARED: contextvars.ContextVar[Chrome | None] = contextvars.ContextVar("shared_chrome", default=None)
LANE: contextvars.ContextVar[int | None] = contextvars.ContextVar("lane", default=None)  # a run's Chrome number (Devices page picture)


def restart_every() -> int:
    try:
        return int(os.getenv("BROWSER_RESTART_EVERY") or 20)
    except ValueError:  # a typo in .env must not stop every run
        return 20


@contextlib.asynccontextmanager
async def reuse() -> AsyncIterator[None]:
    """Checks inside share one Chrome (D-78). BROWSER_REUSE=0: a fresh Chrome per check, as before. Nested: the
    outer run's Chrome is kept."""
    if SHARED.get() or os.getenv("BROWSER_REUSE", "1") == "0":
        yield
        return
    chrome = Chrome(restart_every())
    token = SHARED.set(chrome)
    try:
        yield
    finally:
        SHARED.reset(token)
        await chrome.stop()


def startup_split(tl: dict[str, float], first_frame: float | None) -> dict[str, Any]:
    """The start-up timeline cut into its parts (D-89), so a slow first frame can be blamed on the right one:
    page = opening the page; drm = from asking for DRM to keys loaded (CDM start + licence); licence = from the
    challenge to the answer handed to the CDM (the app's licence request, timed by the browser's own DRM calls, so no
    other POST is mistaken for it); player = from keys loaded (or page, without DRM) to the first frame. Seconds."""
    out: dict[str, Any] = {**tl, "first_frame_s": first_frame}
    keys = tl.get("keys_loaded_s")
    if keys is not None and tl.get("asked_s") is not None:
        out["drm_s"] = round(keys - tl["asked_s"], 2)
    if tl.get("licence_given_s") is not None and tl.get("challenge_s") is not None:
        out["licence_s"] = round(tl["licence_given_s"] - tl["challenge_s"], 2)
    base = keys if keys is not None else tl.get("page_s")
    if first_frame is not None and base is not None:
        out["player_s"] = round(first_frame - base, 2)
    return out


async def _watch(pw: Playwright, target: dict[str, Any], fault: FaultHook | None, out: Path,
                 say: Callable[[str], None], shadow: list[dict[str, Any]], steps: list[dict[str, Any]],
                 flow: list[dict[str, Any]] | None = None, want: set[str] | None = None) -> Verdict:
    """check_once's work: open one browser session, run the Play target flow (or a user flow), then judge."""
    if why := streams.play_problem(target):  # every path plays through here: check.py, worker, sweep, flows (D-97)
        say(f"not played: {why} (D-97)")
        raise streams.NotAllowed(why)
    p = Play(target, out, say, fault, shadow, capture=linux_capture(), steps=steps, flow=flow is not None, want=want)
    state = state_path(target)

    shared = SHARED.get()
    browser = await shared.get(say) if shared else await launch(pw)
    ok = False
    try:
        ctx = await browser.new_context(
            viewport={"width": VIEW_W, "height": VIEW_H},
            storage_state=str(state) if target["kind"] == "page" and state.exists() else None,
            record_video_dir=None if p.capture else str(out / "pwvideo"),
            record_video_size={"width": VIEW_W, "height": VIEW_H},
        )
        await ctx.add_init_script(EME_JS)
        if target.get("source") == "test":
            await ctx.route("**/*", await _guard(say, [target["url"], target.get("license_url") or "", PLAYER_LIB]))
        page = p.page = await ctx.new_page()
    except BaseException:
        if shared:
            shared.release(False)
        else:
            await browser.close()
        raise
    p.t0, p.wall0 = time.monotonic(), time.time()
    if target.get("search") and flow is None:
        from monitor import search  # registers find_content

        flow_steps = SEARCH_TARGET
    else:
        flow_steps = flow or PLAY_TARGET
    stopped: engine.JourneyFailed | None = None

    def on_request(r: Any) -> None:
        if AD_URL.search(r.url) and len(p.ad_reqs) < 20:
            p.ad_reqs.append(f"{round(time.monotonic() - p.t0, 1)} s {clean_url(r.url)}")
            say(f"ad request: {clean_url(r.url)}")
        if SEGMENT_URL.search(r.url):
            seg = {"file": clean_url(r.url).rsplit("/", 1)[-1], "start": round(time.monotonic() - p.t0, 2),
                   "end": None, "bytes": None}
            p.open_segs[r] = seg
            p.segs.append(seg)

    async def on_done(r: Any) -> None:
        if seg := p.open_segs.pop(r, None):
            seg["end"] = round(time.monotonic() - p.t0, 2)
            with contextlib.suppress(Exception):  # failed request or browser already closing: size unknown
                seg["bytes"] = (await r.sizes())["responseBodySize"]

    def on_response(r: Any) -> None:
        if r.status >= 400 and MEDIA_URL.search(r.url):
            p.net_errors.append(f"{r.status} {request_kind(r.url)} {clean_url(r.url)}")
            say(f"HTTP {r.status} on {request_kind(r.url)}: {r.url}")
    page.on("response", on_response)
    page.on("request", on_request)
    page.on("requestfinished", on_done)
    page.on("requestfailed", on_done)

    try:
        if fault:
            await fault(page, "setup")
        err = await engine.run_steps(p, flow_steps, steps, lambda: round(time.monotonic() - p.t0, 2))
        if isinstance(err, engine.JourneyFailed) and not p.flow:  # never got to playback: a result, not a crash
            stopped = err
        elif err and not p.flow:  # the built-in check: a failed step is a monitor error, as before
            raise err
        if p.flow and p.samples and not p.raw:  # the screenshot step was blocked or left out: still crop the clip
            with contextlib.suppress(Exception):
                p.raw = await page.evaluate(RECT_JS)
            p.raw = p.raw or {"x": 0, "y": 0, "w": VIEW_W, "h": VIEW_H, "ox": 0, "oy": 0}  # whole page
        ok = True
    finally:
        if shared:
            try:
                await ctx.close()  # closes this item's window and saves its page video
            except Exception as e:  # e.g. the video could not be saved: only a dead Chrome voids the item
                say(f"closing this item's window failed: {type(e).__name__}: {scrub(str(e))[:200]}")
            gone = not browser.is_connected()
            shared.release(ok and not gone)
            if ok and gone:  # Chrome died after the last step: a monitor error, never judged (D-77)
                raise RuntimeError("Chrome closed before this item's window could be closed")
        else:
            await ctx.close()
            await browser.close()
    if stopped:
        return _stopped(p, stopped)
    return await _finish_flow(p, flow) if p.flow else await _judge(p)


def _stopped(p: Play, e: engine.JourneyFailed) -> Verdict:
    """The journey stopped before playback (D-76): its code is the reason; the page video is kept as evidence."""
    v = Verdict(False, [e.code], {"journey": str(e), "search": p.search, "steps": p.steps,
                                  **({"checks": p.shadow} if p.shadow else {})})
    video = next((p.out / "pwvideo").glob("*.webm"), None) if (p.out / "pwvideo").exists() else None
    if video:
        shutil.move(str(video), p.out / "clip.webm")
    shutil.rmtree(p.out / "pwvideo", ignore_errors=True)
    (p.out / "result.json").write_text(json.dumps(asdict(v), indent=1), encoding="utf-8")
    return v


@engine.action("open_app", title="Open the app", group="App and pages", gives=("page",), public=True)
async def open_app(p: Play, params: dict[str, Any]) -> None:
    """The local test player for a test stream, else the target's page (with its saved login)."""
    target, page, say = p.target, p.page, p.say
    if target["kind"] in TEST_KINDS:
        html = (HARNESS_HTML.replace("__SRC__", json.dumps(target["url"])) if target["kind"] == "hls" else
                SHAKA_HTML.replace("__CFG__", json.dumps({"url": target["url"],
                                                          "license_url": target.get("license_url")})))
        await page.route(HARNESS_URL, lambda r: r.fulfill(content_type="text/html", body=html))
        say(f"open local test player for {target['url']}")
        await page.goto(HARNESS_URL)
        p.timeline["page_s"] = round(time.monotonic() - p.t0, 2)
    else:
        say(f"open {target['url']}" + (" (saved login)" if needs_login(target) else ""))
        await page.goto(target["url"], wait_until="domcontentloaded")
        p.timeline["page_s"] = round(time.monotonic() - p.t0, 2)
        say("page loaded")


@engine.action("dismiss_popups", title="Close pop-ups", group="App and pages", kinds=("page",), needs=("page",),
               public=True)
async def dismiss_popups(p: Play, params: dict[str, Any]) -> None:
    """Close the target's known pop-ups (dismiss_selectors) if they show."""
    if p.target["kind"] in TEST_KINDS:
        return
    for sel in p.target.get("dismiss_selectors", []):
        if await p.page.locator(sel).is_visible():
            await p.page.locator(sel).click()
            p.say(f"closed popup {sel}")


@engine.action("start_playback", title="Press Play", group="Playback", needs=("page",), public=True,
               note="Clicks the play button (play_button in the app map); test streams start by themselves.")
async def start_playback(p: Play, params: dict[str, Any]) -> None:
    """Click the target's play button, if it has one; no button within PLAY_WAIT_S -> say why, then fail."""
    if p.target["kind"] in TEST_KINDS or not p.target.get("play_selector"):
        return
    p.say("click the play button")
    try:
        await p.page.locator(p.target["play_selector"]).click(timeout=PLAY_WAIT_S * 1000)
    except Exception:  # TC-B1: say why there was no play button, then fail as before
        if APP.get("logged_out") and APP["logged_out"] in await p.page.locator("body").inner_text():
            p.say(f"no play button: the page shows '{APP['logged_out']}' (logged out)")
            raise LoggedOut(LOGGED_OUT) from None
        seen = await availability.read_page(p.page, APP)
        p.shadow.append(availability.availability_result(False, seen["page"], seen["dialog"], APP))
        p.say(f"no play button: {p.shadow[-1]['status']} {p.shadow[-1]['reason']}")
        raise
    p.say("play button clicked")


@engine.action("watch_playback", title="Watch playback and check it", group="Playback", params=WatchParams,
               needs=("page",), gives=("playing",), asserts=True, public=True, evidence=("samples", "clip"),
               note="Plays for the window and checks start, buffering, frozen, black, silence, live edge, login.")
async def watch_playback(p: Play, params: dict[str, Any]) -> dict[str, str] | None:
    """Record, and sample the player once a second for window_s (longer while an ad plays)."""
    target, page, say, out = p.target, p.page, p.say, p.out
    window = int(params.get("window_s") or target["window_s"])
    say("recording screen + audio (ffmpeg)" if p.capture else "recording video only (Playwright, no audio check)")
    # shortcut: the Linux clip covers window_s only, so film after a long ad gets no black/silence check;
    # record longer once ads are seen on the platform (Windows' Playwright video covers the whole watch)
    if p.capture:  # screen + audio, the whole Xvfb screen Chrome draws on (page below its bar)
        p.rec = asyncio.create_task(run(
            "ffmpeg", "-y", "-hide_banner", "-f", "x11grab", "-video_size", f"{SCREEN_W}x{SCREEN_H}",
            "-framerate", "15", "-i", os.environ["DISPLAY"], "-f", "pulse", "-i",
            os.getenv("PULSE_SOURCE", "default"), "-t", str(window),
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(out / "clip.mp4")))
    p.rec_start = time.monotonic() - p.t0

    fired = False
    samples = p.samples
    ad_sel = APP.get("ad_playing") or []
    while len(samples) < ads.watch_until(samples, window):  # longer while an ad plays
        s = await page.evaluate(SAMPLE_JS, ad_sel) or {}
        s["ts"] = round(time.monotonic() - p.t0, 2)
        samples.append(s)
        say(sample_line(s))
        if LANE.get() and len(samples) % 5 == 1:  # Devices page: this Chrome's picture every 5 s; never breaks the check
            with contextlib.suppress(Exception):
                pic = config.RUNS / "devices" / f"web-{LANE.get()}.jpg"
                pic.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.wait_for(page.screenshot(path=str(pic.with_suffix(".tmp.jpg")), type="jpeg", quality=50), 3)
                pic.with_suffix(".tmp.jpg").replace(pic)
                (pic.parent / f"web-{LANE.get()}.txt").write_text(target.get("expected", {}).get("title") or target.get("title") or target["name"], encoding="utf-8")
        if not fired and (s.get("t") or 0) > 0:
            fired = True
            with contextlib.suppress(Exception):  # shadow check: a failed read must not break the check
                p.reads.append(await content.read_content(page, APP))
            if p.fault:
                await p.fault(page, "playing")
        await asyncio.sleep(max(0.0, 1 - (time.monotonic() - p.t0 - s["ts"])))  # sampling interval

    with contextlib.suppress(Exception):  # timeline only: a failed read never breaks the check
        eme = await page.evaluate("window.__eme || {}")
        p.timeline.update({f"{k}_s": round(t - p.wall0, 2) for k, t in eme.items() if isinstance(t, (int, float))})
    if ad := ads.ads_result(samples, bool(target.get("ad_free"))):
        p.shadow.append(ad)
    if (fail_on := params.get("fail_on")) is not None:  # flows: judge what the samples show now
        return _assert_playback(p, list(fail_on))
    return None


def _assert_playback(p: Play, fail_on: list[str]) -> dict[str, str]:
    """The 1 s sample rules (start, buffering, frozen, live edge, player error, login) on this watch.
    Black and silence need the clip, so they are judged after the browser closes (_finish_flow)."""
    v = decide(p.samples, 0, None, live=p.target["live"], expect_audio=p.target["expect_audio"],
               skip_s=p.target.get("skip_s", 0), auth_errors=_auth_errors(p))
    bad = [r for r in v.reasons if r.split(":")[0] in fail_on]
    expected = "no " + ", ".join(fail_on) if fail_on else "nothing checked"
    if bad:
        raise engine.StepFailed(f"playback problem: {', '.join(bad)}", expected, summary(v))
    start = v.stats.get("start_s")
    return {"expected": expected, "actual": f"played (start {start} s)" if start is not None else "played"}


def _auth_errors(p: Play) -> int:
    return sum(e.split()[0] in ("401", "403") for e in p.net_errors) if needs_login(p.target) else 0


@engine.action("shadow_checks", needs=("page",))
async def shadow_checks(p: Play, params: dict[str, Any]) -> None:
    """PRD-15 checks in shadow mode: recorded, never change the verdict (BR-1503)."""
    try:
        p.shadow.extend(await extra_checks(p.page, p.target, p.samples, p.reads, p.want))
    except Exception as e:  # a new check must never break the playback check (shadow mode)
        p.shadow.append(player_api.result("extra_checks", "INCONCLUSIVE", "MONITOR_ERROR",
                                          f"{type(e).__name__}: {e}"[:200], {}))
    for r in p.shadow:
        p.say(f"check {r['check_type']}: {r['status']}{' ' + r['code'] if r['code'] else ''} - {r['reason']}")


@engine.action("screenshot", title="Take a screenshot", group="Evidence", needs=("page",), public=True,
               evidence=("screenshot",))
async def screenshot(p: Play, params: dict[str, Any]) -> dict[str, str] | None:
    """Save what the page shows now."""
    await p.page.screenshot(path=str(p.out / "shot.png"))
    p.raw = await p.page.evaluate(RECT_JS)
    if p.flow:  # several screenshots in one flow: each step keeps its own file
        name = f"shot-{p.step_id}.png"
        shutil.copyfile(p.out / "shot.png", p.out / name)
        p.say(f"screenshot {name}")
        return {"expected": "screenshot", "actual": name}
    p.say("screenshot saved, browser closing")
    return None


async def _finish_flow(p: Play, flow: list[dict[str, Any]]) -> Verdict:
    """A user flow's result: its steps. If it watched playback, the clip checks (black, silence) run as for a
    check and count against that watch step's fail_on. result.json is written again with the steps."""
    watch = next((s for s in flow if s["action"] == "watch_playback"), None)
    if p.samples:
        v = await _judge(p)
        fail_on = set((watch or {}).get("params", {}).get("fail_on") or [])
        late = [r for r in v.reasons if r.split(":")[0] in fail_on]
        rec = next((r for r in p.steps if watch and r["id"] == watch.get("id")), None)
        if late and rec and rec.get("status") == "PASSED":  # found only now, in the clip
            rec.update(status="FAILED", error=f"playback problem: {', '.join(late)}", actual=summary(v))
        v.reasons = late
    else:  # no playback: only the Playwright video, kept as evidence when something failed
        v = Verdict(True, [], {})
    failed = [r for r in p.steps if r.get("status") == "FAILED"]
    v.reasons = list(dict.fromkeys(v.reasons + [f"STEP_FAILED:{r['id']}" for r in failed]))
    v.ok = not failed
    v.stats["steps"] = p.steps
    if p.shadow:
        v.stats["checks"] = p.shadow
    if not p.samples:
        video = next((p.out / "pwvideo").glob("*.webm"), None) if (p.out / "pwvideo").exists() else None
        if video and not v.ok:
            shutil.move(str(video), p.out / "clip.webm")
        shutil.rmtree(p.out / "pwvideo", ignore_errors=True)
    (p.out / "result.json").write_text(json.dumps(asdict(v), indent=1), encoding="utf-8")
    return v


async def _judge(p: Play) -> Verdict:
    """After the browser closed: ffmpeg black/silence on the clip, then decide() on everything seen."""
    target, out, say, samples, net_errors = p.target, p.out, p.say, p.samples, p.net_errors
    raw, rec = p.raw, p.rec
    rect = crop_area(raw, VIEW_W, VIEW_H)
    if rec:  # ffmpeg clip starts at rec_start
        await rec
        clip, clip_t0, has_audio = out / "clip.mp4", p.rec_start, True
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
    if p.want is None or p.want & MEDIA_CODES:
        black, silence, still, dark = await detect(clip, rect, skip, has_audio)
    else:  # no picture or sound test selected (D-62): the ffmpeg pass does not run
        black, silence, still, dark = 0.0, None, 0.0, 0.0
        say("picture/sound checks (ffmpeg) skipped: no black screen, freeze or silence test selected")
    def secs(x: Any) -> str:  # noqa: E306
        return f"{x:.1f} s" if isinstance(x, (int, float)) else "not checked"
    say(f"picture/sound checks (ffmpeg): black {secs(black)}, silence {secs(silence)}, "
        f"still picture {secs(still)}, dark {secs(dark)}")
    v = decide(samples, black, silence, live=target["live"], expect_audio=target["expect_audio"],
               skip_s=target.get("skip_s", 0), freeze_s=still, dark_s=dark,
               auth_errors=_auth_errors(p))
    if p.want is not None:
        v.reasons, off = split_reasons(v.reasons, p.want)
        if off:
            v.ok = not v.reasons
            v.stats["not_selected"] = off
            say(f"found but not selected (no fail, no alert): {', '.join(off)}")
    stalls = stall_notes(samples, p.segs)
    for n in stalls:
        say(stall_line(n))
    if stalls:
        v.stats["stalls"] = stalls[:5]
    if net_errors:
        v.stats["net_errors"] = net_errors[:5]
    refused = sorted({f"{e.split()[0]} on {e.split()[1]}" for e in net_errors if e.split()[0] in ("401", "403")})
    if refused:
        v.stats["refused"] = refused  # e.g. ["403 on licence"]: which request the server refused
    if p.ad_reqs:
        v.stats["ad_requests"] = p.ad_reqs
    if drm := next((s["drm"] for s in reversed(samples) if s.get("drm")), None):
        v.stats["drm"] = drm  # e.g. com.widevine.alpha: proof the licence path ran
    if p.timeline:
        seg = p.segs[0] if p.segs else {}
        v.stats["startup"] = startup_split({**p.timeline, **({"first_segment_sent_s": seg["start"]} if seg else {}),
                                            **({"first_segment_done_s": seg["end"]} if seg.get("end") is not None else {})},
                                           v.stats.get("start_s"))
    if p.shadow:
        v.stats["checks"] = p.shadow
    v.stats["steps"] = p.steps
    if p.search:
        v.stats["search"] = p.search
    (out / "samples.json").write_text(json.dumps(samples, indent=1), encoding="utf-8")
    (out / "result.json").write_text(json.dumps(asdict(v), indent=1), encoding="utf-8")
    if v.ok:  # keep disk small: clips are only evidence for failures
        shutil.rmtree(out / "pwvideo", ignore_errors=True)
        (out / "clip.mp4").unlink(missing_ok=True)
    elif not rec:
        shutil.move(str(clip), out / "clip.webm")
    return v


async def extra_checks(page: Page, target: dict[str, Any], samples: list[dict[str, Any]],
                       reads: list[dict[str, Any]], want: set[str] | None = None) -> list[dict[str, Any]]:
    """PRD-15 checks that need no extra playback (title, length, app error) plus pause/seek when the
    target has `controls: true` and subtitles when it lists `subtitles: [langs]`. Shadow mode (BR-1503).
    `want` (D-62): only the checks of selected tests run; None runs all, as before."""
    def on(*codes: str) -> bool:
        return want is None or any(c in want for c in codes)

    reads.append(await content.read_content(page, APP))
    expected = target.get("expected") or {}
    meta_len = next((content.parse_length(r["meta"]) for r in reversed(reads) if r.get("meta")), None)
    edges = {s.get("seek_end") for s in samples if s.get("seek_end") is not None}
    out = []
    if on("WRONG_CONTENT"):
        out.append(content.title_result([r["title"] for r in reads], expected.get("title")))
    if on("DURATION_MISMATCH"):
        out.append(content.duration_result(reads[-1]["duration"], expected.get("duration_s") or meta_len,
                                           live=target["live"], edge_moved=len(edges) > 1))
    if on("APP_ERROR"):
        seen = await availability.read_page(page, APP)
        out.append(availability.app_error_result(seen["dialog"], APP))
    if target.get("subtitles") and (want is None or any(w.startswith("SUBS_") for w in want)):  # expected languages, e.g. [en]
        out += await subtitles.run_subtitles(page, APP, target["subtitles"])
    if target.get("controls") and on("PAUSE_BROKEN", "RESUME_BROKEN", "SEEK_BROKEN"):  # last: it pauses and seeks
        r = await controls.run_controls(page, target["live"], APP.get("player_container"))
        out.append(controls.controls_result(r, target["live"]))
    return out


async def check_target(pw: Playwright, target: dict[str, Any], want: set[str] | None = None) -> tuple[Verdict, Path]:
    """One check. Public test streams (kind: hls/dash) get one immediate retry on FAIL; platform
    pages never do (BR-001, D-12): they alert only after 2 failed scheduled runs in a row."""
    v, out = await check_once(pw, target, want=want)
    if not v.ok and target.get("kind") in TEST_KINDS:
        print(f"  {target['name']}: FAIL {v.reasons}, retrying once")
        v, out = await check_once(pw, target, want=want)
    return v, out
