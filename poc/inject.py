"""Fault injection: prove each detector catches its fault, and a clean run passes.

Usage:
    python inject.py                       # all faults against the control stream
    python inject.py --fault black_stream  # one fault
    python inject.py --alert               # also post each result to Slack, tagged [FAULT TEST]
    python inject.py --repeat 20 --healthy 15   # PRD-07 eval: catch rate, false alerts, detection time
    python inject.py --healthy 25               # 100 clean runs on the local lab stream (4 cases x 25)
    python inject.py --real 10                  # public test streams (Apple, Shaka) as a real-world check
    (with --healthy / --real, every fault row also runs once first, unless --fault picks some)

Only targets marked source: lab / test are ever used; platform targets are refused (P0-3, BR-1502).

Faults are injected in the browser only (page.route / page.evaluate), or in our own
local lab stream (live_*: ffmpeg writes a rolling live HLS into runs/lab-live/, served to
the player by page.route). Nothing is changed on the platform. Exit code 1 if any fault is missed.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import check

if TYPE_CHECKING:
    from playwright.async_api import Page, Route

# --------------------------------------------------------------------------- local live lab

LAB_DIR = check.RUNS / "lab-live"
LAB_URL = "https://monitor.local/lab/live.m3u8"
LAB_WINDOW_S = 30  # the stall starts at first frame, so give LIVE_FLAT_S (20 s) room to show
LAB: dict[str, subprocess.Popen[bytes]] = {}  # the running source, so a hook can kill it
LAB_TYPES = {".m3u8": "application/vnd.apple.mpegurl", ".ts": "video/mp2t", ".vtt": "text/vtt"}
SUBS_DIR = check.RUNS / "lab-subs"  # a 90 s VOD with one English WebVTT track (PRD-15 TC-F lab)
SUBS_LAB_URL = "https://monitor.local/lab-subs/master.m3u8"
SUBS_LEN_S = 90  # long enough for the F4 seek of +60 s
LAB_READ_WAIT_S = 0.5  # ffmpeg swaps live.m3u8 by temp file + rename: on Windows it is briefly missing or locked


VIDEO = ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25"]
AUDIO = ["-f", "lavfi", "-i", "sine=frequency=440"]
V_ENC = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "50", "-sc_threshold", "0"]
# variant -> ffmpeg inputs + encoding. video_gap: no video frames from 8 s to 18 s while audio and
# time carry on, so the player presents no new frames (FROZEN) even though it keeps "playing".
LAB_VARIANTS = {
    "normal": VIDEO + AUDIO + V_ENC + ["-c:a", "aac"],
    "video_only": VIDEO + V_ENC + ["-an"],
    "audio_only": AUDIO + ["-vn", "-c:a", "aac"],
    "video_gap": VIDEO + AUDIO + V_ENC + ["-vf", "select='not(between(t,8,18))'", "-fps_mode", "passthrough",
                                          "-c:a", "aac"],
    # Hard negatives (PRD-07): healthy streams that look like faults. All must PASS.
    "dark_scene": ["-f", "lavfi", "-i", "color=black:size=640x360:rate=25"] + AUDIO + [  # starfield: 4 moving dots
        "-filter_complex", "color=white:size=6x6:rate=25,split=4[a][b][c][d];"
        "[0:v][a]overlay=x='mod(t*40,W)':y=60[v1];[v1][b]overlay=x='mod(t*90,W)':y=170[v2];"
        "[v2][c]overlay=x='mod(t*25,W)':y=250[v3];[v3][d]overlay=x='mod(t*65,W)':y=320[v]",
        "-map", "[v]", "-map", "1:a"] + V_ENC + ["-c:a", "aac"],
    "static_scene": VIDEO + AUDIO + V_ENC + ["-vf", "loop=loop=-1:size=1:start=50,realtime",  # scoreboard: frame 50 repeats, at real-time speed
                                             "-c:a", "aac"],
    "silence_gap": VIDEO + AUDIO + V_ENC + ["-af", "volume=enable='between(t,8,16)':volume=0",  # pause in a film
                                            "-c:a", "aac"],
}


@contextlib.contextmanager
def live_source(variant: str = "normal") -> Iterator[subprocess.Popen[bytes]]:
    """Run a rolling live HLS lab stream (LAB_VARIANTS, 2 s segments) until the block ends."""
    shutil.rmtree(LAB_DIR, ignore_errors=True)
    LAB_DIR.mkdir(parents=True)
    proc = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-re", *LAB_VARIANTS[variant],
         "-f", "hls", "-hls_time", "2", "-hls_list_size", "6",
         # omit_endlist: a killed source must look like a stall, not a stream that ended normally
         "-hls_flags", "delete_segments+temp_file+omit_endlist", str(LAB_DIR / "live.m3u8")],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    LAB["proc"] = proc
    try:
        playlist, deadline = LAB_DIR / "live.m3u8", time.monotonic() + 30
        while not (playlist.exists() and playlist.read_text().count("#EXTINF") >= 3):
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("lab live source did not start (is ffmpeg installed?)")
            time.sleep(0.5)
        yield proc
    finally:
        proc.kill()
        proc.wait()
        LAB.pop("proc", None)


def subs_cues(text: str = "the quick brown fox jumps over the lazy dog", shift: float = 0) -> str:
    """WebVTT for the subtitle lab: a 2.5 s cue every 3 s, numbered so each line differs."""
    out = ["WEBVTT", "X-TIMESTAMP-MAP=MPEGTS:0,LOCAL:00:00:00.000", ""]
    for i, start in enumerate(range(1, SUBS_LEN_S - 2, 3)):
        a, b = start + shift, start + 2.5 + shift
        out += [f"{int(a // 60):02d}:{a % 60:06.3f} --> {int(b // 60):02d}:{b % 60:06.3f}", f"Line {i + 1}: {text}", ""]
    return "\n".join(out)


@contextlib.contextmanager
def subs_source() -> Iterator[None]:
    """Write the subtitle lab: ffmpeg VOD HLS (2 s segments) + an English WebVTT rendition."""
    shutil.rmtree(SUBS_DIR, ignore_errors=True)
    SUBS_DIR.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *VIDEO, *AUDIO, "-t", str(SUBS_LEN_S), *V_ENC,
                    "-c:a", "aac", "-muxdelay", "0", "-muxpreload", "0", "-f", "hls", "-hls_time", "2",
                    "-hls_playlist_type", "vod", str(SUBS_DIR / "video.m3u8")],
                   check=True, stdin=subprocess.DEVNULL, timeout=120)
    (SUBS_DIR / "subs.vtt").write_text(subs_cues(), encoding="utf-8")
    (SUBS_DIR / "subs.m3u8").write_text(
        f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:{SUBS_LEN_S}\n#EXT-X-PLAYLIST-TYPE:VOD\n"
        f"#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:{SUBS_LEN_S}.0,\nsubs.vtt\n#EXT-X-ENDLIST\n", encoding="utf-8")
    (SUBS_DIR / "master.m3u8").write_text(
        '#EXTM3U\n#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="English",LANGUAGE="en",DEFAULT=NO,'
        'AUTOSELECT=NO,URI="subs.m3u8"\n#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360,SUBTITLES="subs"\n'
        "video.m3u8\n", encoding="utf-8")
    yield


async def read_lab_file(f: Path) -> bytes | None:
    """One of our own lab files, waiting out ffmpeg's playlist swap. None if it is really gone (an old
    segment ffmpeg deleted). Without the wait the player got a 404 on its own playlist (false FAIL)."""
    for _ in range(10):
        with contextlib.suppress(OSError):
            return f.read_bytes()
        await asyncio.sleep(LAB_READ_WAIT_S / 10)
    return None


async def serve_lab(page: Page, prefix: str = "lab", folder: Path = LAB_DIR) -> None:
    """Answer the player's requests for https://monitor.local/<prefix>/... from our own lab folder."""

    async def handler(route: Route) -> None:
        f = folder / route.request.url.split("?")[0].rsplit("/", 1)[-1]
        body = await read_lab_file(f)
        if body is None:
            await route.fulfill(status=404)
        else:
            await route.fulfill(body=body, content_type=LAB_TYPES.get(f.suffix, "application/octet-stream"),
                                headers={"Cache-Control": "no-store"})

    await page.route(re.compile(rf"//monitor\.local/{prefix}/"), handler)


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
        await page.route(check.SEGMENT_URL, slow)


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
    cls = check.APP["ad_playing"][0].lstrip(".")  # the lab's ad layer looks like the app's (app_map.yaml)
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


def caught(v: check.Verdict, expect: str | None) -> bool:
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
    return target


def healthy_rate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Raw false FAILs per 100 checks, and false alerts = a case failing 2 runs in a row (DOWN after 2)."""
    false_fails = sum(not r["caught"] for r in rows)
    false_alerts, streak = 0, {}
    for r in rows:  # rows are in run order; a case's runs are one round apart, like cron runs
        streak[r["case"]] = 0 if r["caught"] else streak.get(r["case"], 0) + 1
        false_alerts += streak[r["case"]] == 2
    per_100 = round(100 * false_fails / len(rows), 2) if rows else None
    return {"checks": len(rows), "false_fails": false_fails, "per_100": per_100, "false_alerts": false_alerts,
            "gate": None if per_100 is None else per_100 <= 1}  # None = not measured in this run


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """PRD-07 numbers from eval rows (pure, unit tested).

    Fault rows (expect set): runs, caught, catch rate, p95 detection seconds, gate rate >= 0.90.
    Healthy rows (expect None) are scored in two groups: "healthy" = our local lab stream (the clean
    control, gated), and "real_world" = public internet test streams (shown, not gated: their CDN hiccups
    are real stalls, not monitor bugs).
    """
    faults: dict[str, dict[str, Any]] = {}
    for name in dict.fromkeys(r["case"] for r in rows if r["expect"]):
        mine = [r for r in rows if r["case"] == name]
        caught = sum(r["caught"] for r in mine)
        hits = sorted(r["detect_s"] for r in mine if r["caught"] and r["detect_s"] is not None)
        p95 = hits[max(0, math.ceil(0.95 * len(hits)) - 1)] if hits else None  # nearest rank
        rate = round(caught / len(mine), 3)
        faults[name] = {"runs": len(mine), "caught": caught, "rate": rate, "p95_detect_s": p95,
                        "gate": rate >= 0.90}
    ok_rows = [r for r in rows if not r["expect"]]
    return {"faults": faults, "healthy": healthy_rate([r for r in ok_rows if r["lab"]]),
            "real_world": healthy_rate([r for r in ok_rows if not r["lab"]])}


async def main(names: list[str], target_name: str | None, alert: bool, repeat: int = 1, healthy: int = 0,
               real: int = 0) -> int:
    """Run each fault `repeat` times (no retry), then the healthy set `healthy` times, round-robin:
    the local lab stream cases (clean control + hard negatives). `real` runs the public test streams
    (source: test) that many times as a separate real-world check.

    One run prints one line. With --repeat > 1 or --healthy, every run is also saved to
    runs/eval/<time>.json as it finishes, the PRD-07 score is printed at the end, and run folders
    whose result was as expected are deleted (clips kept only for misses and false FAILs).
    """
    from playwright.async_api import async_playwright

    targets = check.load_targets()
    target = pick_target(targets, target_name)
    lab = {**target, "name": "lab-live", "kind": "hls", "live": True, "url": LAB_URL, "auth": "required",
           "window_s": LAB_WINDOW_S, "skip_s": 0, "source": "lab"}
    subs_lab = {**target, "name": "lab-subs", "kind": "hls", "live": False, "url": SUBS_LAB_URL, "auth": "none",
                "window_s": 8, "skip_s": 0, "source": "lab", "subtitles": ["en"]}
    ads_lab = {**subs_lab, "name": "lab-ads", "window_s": 20, "subtitles": None}
    evaluating = repeat > 1 or healthy > 0 or real > 0
    plan = [n for _ in range(repeat) for n in names]
    plan += [n for _ in range(healthy) for n, (_, e, variant) in FAULTS.items() if e is None and variant]
    plan += [n for _ in range(real) for n in (f"target:{t['name']}" for t in targets if allowed(t))]
    report = check.RUNS / "eval" / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    rows: list[dict[str, Any]] = []
    missed = 0
    async with async_playwright() as pw:
        for i, name in enumerate(plan, 1):
            if name == "mute_audio" and not check.linux_capture():  # muted audio still decodes: needs silencedetect
                print(f"{name:24} SKIPPED  needs Xvfb + PulseAudio (run inside Docker)")
                continue
            t_fault: list[float] = []
            if name.startswith("target:"):
                expect, tgt = None, next(t for t in targets if t["name"] == name[7:])
                ran_on = tgt["name"]
                v, out = await check.check_once(pw, tgt)
            else:
                hook, expect, variant = FAULTS[name]

                async def timed(page: Page, phase: str, hook: Any = hook) -> None:
                    t_fault.append(time.monotonic())  # setup, then first frame: the fault is live from the last
                    await hook(page, phase)

                vod = {"subs": subs_lab, "ads": ads_lab}.get(variant or "")
                ran_on = vod["name"] if vod else lab["name"] if variant else target["name"]
                if vod:
                    with subs_source():
                        v, out = await check.check_once(pw, vod, timed)
                elif variant:  # fresh local lab stream per run
                    with live_source(variant):
                        v, out = await check.check_once(pw, lab, timed)
                else:
                    v, out = await check.check_once(pw, target, timed)
            ok = caught(v, expect)
            missed += not ok
            if not name.startswith("target:") and out.is_dir():  # tells the dashboard this run is a fault test
                (out / "fault.json").write_text(json.dumps({"case": name, "expect": expect}), encoding="utf-8")
            got = "PASS" if v.ok else ",".join(v.reasons)
            if shadow_fails := [c["code"] for c in v.stats.get("checks") or [] if c["status"] == "FAIL"]:
                got += " +checks:" + ",".join(shadow_fails)  # PRD-15 shadow results
            detect = round(time.monotonic() - t_fault[-1], 1) if t_fault and expect and ok else None
            print(f"{name:24} {'CAUGHT ' if ok else 'MISSED '} expected={expect or 'PASS'} got={got}"
                  + (f"  [{i}/{len(plan)}]" if evaluating else f"  {out}"))
            rows.append({"case": name, "expect": expect, "got": got, "caught": ok, "detect_s": detect,
                         "lab": ran_on in (lab["name"], subs_lab["name"], ads_lab["name"]),
                         "stats": v.stats, "evidence": None if ok and evaluating else str(out)})
            if alert:  # before the clean-up below, so the clip is still there to upload
                check.slack(f"[FAULT TEST] `{name}` on `{ran_on}`: {'caught' if ok else 'MISSED'} "
                            f"(expected {expect or 'PASS'}, got {got})" + ("" if v.ok else "\n" + check.summary(v)),
                            None if v.ok else out)
            if evaluating:
                report.parent.mkdir(parents=True, exist_ok=True)
                report.write_text(json.dumps({"rows": rows, "score": score(rows)}, indent=1), encoding="utf-8")
                if ok:
                    shutil.rmtree(out, ignore_errors=True)  # our own run output; misses keep their clip
    if evaluating:
        print(json.dumps(score(rows), indent=1))
        print(f"Saved: {report}")
    return missed


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(check.ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fault", action="append", choices=list(FAULTS), help="run only this fault (repeatable)")
    ap.add_argument("--target", help="target name (default: the control stream)")
    ap.add_argument("--alert", action="store_true", help="post results to Slack")
    ap.add_argument("--repeat", type=int, default=1, help="run each fault N times (PRD-07: 20-30)")
    ap.add_argument("--healthy", type=int, default=0,
                    help="also run the local lab healthy set N times (clean control + hard negatives)")
    ap.add_argument("--real", type=int, default=0, help="also run the public test streams N times (real world)")
    a = ap.parse_args()
    if not check.acquire_lock():
        sys.exit("A check is running. Try again in a minute.")
    try:
        names = a.fault or [n for n, (_, e, _) in FAULTS.items() if e or not (a.healthy or a.real)]
        sys.exit(1 if asyncio.run(main(names, a.target, a.alert, a.repeat, a.healthy, a.real)) else 0)
    finally:
        check.LOCK_FILE.unlink(missing_ok=True)
