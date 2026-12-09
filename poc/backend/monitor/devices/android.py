"""One check on Android (D-127): open the app on an emulator or phone, play, read the player once a second, record
the screen, then judge with the same decide() as web. Evidence goes to runs/<time>_<name>/ in the web layout
(log.txt, samples.json, result.json, shot.png; clip.mp4 kept on failure), so the dashboard shows it unchanged.

Readings come from Android itself (devices/readings.py): the media session (position, playing / buffering / error)
and SurfaceFlinger frame times (frames shown, also for DRM video). Sound is not measured yet: Android's screen
recorder has no audio, so silence is "not checked" here, never a pass or a fail."""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml

from monitor import config, streams
from monitor.detection.media import crop_area, detect
from monitor.detection.rules import Verdict, decide, summary
from monitor.devices import readings
from monitor.devices.adb import Adb, AdbError, devices
from monitor.evidence import sample_line, scrub, write_log

APP_MAP = config.ROOT / "config" / "app_map.android.yaml"
RECORD_MAX_S = 180  # Android's screenrecord limit
START_WAIT_S = 3  # after the launch, before the first reading counts toward the window
REMOTE_DIR = "/sdcard/Movies"

# A fault hook is called with phase "setup" (before the app opens) and "playing" (first frame seen); D-35: test only.
FaultHook = Callable[[Adb, str], Awaitable[None]]


def load_apps(path: Path = APP_MAP) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def pick_serial(target: dict[str, Any]) -> str:
    """The device to use: the target's `serial:`, else ANDROID_SERIAL, else the only device adb sees."""
    if want := target.get("serial") or os.getenv("ANDROID_SERIAL"):
        return str(want)
    found = devices()
    if len(found) != 1:
        raise AdbError("no Android device is connected" if not found else
                       f"{len(found)} Android devices are connected ({', '.join(found)}): set ANDROID_SERIAL")
    return found[0]


def launch_args(app: dict[str, Any], target: dict[str, Any]) -> list[str]:
    """`am start` arguments that open the app's player on the target's stream (app_map.android.yaml play_intent)."""
    it = app["play_intent"]
    args = ["am", "start", "-W", "-a", it["action"], "-d", target["url"], "-n", it["component"]]
    if target.get("license_url"):
        args += ["--es", it["drm_scheme_extra"], "widevine", "--es", it["drm_license_extra"], target["license_url"]]
    return args


def _new_run_folder(name: str) -> Path:
    """runs/<time>_<name>, never shared with another check (the same rule as the web check, D-108)."""
    while True:
        out = config.RUNS / f"{time.strftime('%Y%m%d-%H%M%S')}_{name}"
        try:
            out.mkdir(parents=True)
            return out
        except FileExistsError:
            time.sleep(1)


async def check_once(target: dict[str, Any], want: set[str] | None = None, fault: FaultHook | None = None,
                     lines: list[str] | None = None) -> tuple[Verdict, Path]:
    """Play one Android target for window_s and decide. Same contract as browser.check_once."""
    out = await asyncio.to_thread(_new_run_folder, target["name"])
    log: list[str] = []

    def say(msg: str) -> None:
        log.append(f"{time.strftime('%H:%M:%S')}  {scrub(msg)}")
        if lines is not None:
            lines.append(log[-1])
        write_log(out / "log.txt", log)

    say(f"check {target['name']} on Android ({target.get('app')}), watching {target['window_s']} s")
    try:
        v = await _watch(target, out, say, fault)
    except BaseException as e:  # a crash still leaves a log and a result, so the dashboard can show it
        say(f"monitor error: {type(e).__name__}: {e}")
        (out / "result.json").write_text(json.dumps(asdict(Verdict(False, [f"MONITOR_ERROR:{type(e).__name__}"]))),
                                         encoding="utf-8")
        try:
            e.run_folder = out  # type: ignore[attr-defined]
        except AttributeError:
            pass
        raise
    if want is not None:
        from monitor.playback.browser import split_reasons

        v.reasons, off = split_reasons(v.reasons, want)
        if off:
            v.ok, v.stats["not_selected"] = not v.reasons, off
    say(f"verdict: {'PASS' if v.ok else 'FAIL ' + ', '.join(v.reasons)}")
    if not v.ok:
        say(summary(v))
    return v, out


async def _watch(target: dict[str, Any], out: Path, say: Callable[[str], None], fault: FaultHook | None) -> Verdict:
    if why := streams.play_problem(target):  # the same guard as web, before every play (D-97)
        say(f"not played: {why} (D-97)")
        raise streams.NotAllowed(why)
    app = load_apps().get(target.get("app") or "")
    if not app:
        raise ValueError(f"app {target.get('app')!r} is not in app_map.android.yaml")
    adb = Adb(await asyncio.to_thread(pick_serial, target))
    pkg, window = app["package"], int(target["window_s"])
    remote = f"{REMOTE_DIR}/ott-{out.name}.mp4"
    say(f"device {adb.serial}, app {pkg}")

    await asyncio.to_thread(adb.shell, "am", "force-stop", pkg)  # a fresh player every check
    if fault:
        await fault(adb, "setup")
    if app.get("open_steps"):  # navigated like a viewer through Appium; the window starts when the last tap is done
        await asyncio.to_thread(_navigate, adb.serial, app, say)
    rec_s = min(RECORD_MAX_S, window + START_WAIT_S + 5)
    recorder = await asyncio.create_subprocess_exec(
        adb.exe, "-s", adb.serial, "shell", "screenrecord", "--time-limit", str(rec_s), remote,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    t0 = time.monotonic()
    if not app.get("open_steps"):
        await asyncio.to_thread(adb.shell, *launch_args(app, target))
        say("app opened on the stream")

    samples, counter, layer, played, fault_on = [], readings.FrameCounter(), None, False, False
    end = t0 + START_WAIT_S + window
    while time.monotonic() < end:
        tick = time.monotonic()
        s = await asyncio.to_thread(_read, adb, pkg, layer, counter, round(tick - t0, 2), played)
        layer = s.pop("layer")
        played = played or s.get("state") == readings.PLAYING
        samples.append(s)
        say(sample_line(s))
        if fault and not fault_on and (s.get("pf") or 0) > 0:
            fault_on = True
            await fault(adb, "playing")
        await asyncio.sleep(max(0.0, 1 - (time.monotonic() - tick)))

    video_area = await asyncio.to_thread(_video_area, adb, layer)  # while the player is still on screen
    await asyncio.to_thread(adb.screenshot, out / "shot.png")
    await asyncio.to_thread(adb.shell, "am", "force-stop", pkg)
    try:
        await asyncio.wait_for(recorder.wait(), timeout=rec_s + 15)
    except asyncio.TimeoutError:
        recorder.kill()
    clip = out / "clip.mp4"
    await asyncio.to_thread(adb.pull, remote, clip)
    await asyncio.to_thread(adb.shell, "rm", "-f", remote)

    started = next((s["ts"] for s in samples if (s.get("pf") or 0) > 0), 0.0)
    skip = started + target.get("skip_s", 0)  # black / still are judged from the first frame on, as on web
    size = await asyncio.to_thread(_screen_size, adb)
    rect = crop_area(video_area or {"x": 0, "y": 0, "w": 0, "h": 0}, size["w"], size["h"])  # no area: whole screen
    say(f"picture judged in the video area {rect['w']}x{rect['h']} at {rect['x']},{rect['y']}")
    black, _silence, still, dark = await detect(clip, rect, skip, has_audio=False)
    say(f"picture checks (ffmpeg): black {black:.1f} s, still picture {still:.1f} s, dark {dark:.1f} s; sound not checked on Android")
    v = decide(samples, black, None, live=target["live"], expect_audio=False, skip_s=target.get("skip_s", 0),
               freeze_s=still, dark_s=dark)
    v.stats.update(device="android", serial=adb.serial, app=target.get("app"), sound="not checked on Android",
                   **({"drm": "widevine"} if target.get("license_url") else {}))
    (out / "samples.json").write_text(json.dumps(samples, indent=1), encoding="utf-8")
    (out / "result.json").write_text(json.dumps(asdict(v), indent=1), encoding="utf-8")
    if v.ok:  # keep disk small: clips are only evidence for failures
        clip.unlink(missing_ok=True)
    return v


def _navigate(serial: str, app: dict[str, Any], say: Callable[[str], None]) -> None:
    """The app's viewer steps (app_map.android.yaml open_steps) through Appium, from its start screen."""
    from monitor.devices import appium

    with appium.Session(serial, app["package"], app.get("activity")) as s:
        say("Appium session open")
        appium.run_steps(s, app["open_steps"], say)


def _read(adb: Adb, pkg: str, layer: str | None, counter: readings.FrameCounter, ts: float,
          played: bool) -> dict[str, Any]:
    """One 1 s reading: media session + frames shown. The video layer is looked up until it exists."""
    st = readings.session_state(adb.shell("dumpsys", "media_session"), pkg)
    now = adb.uptime_ms()
    layer = layer or readings.video_layer(adb.shell("dumpsys", "SurfaceFlinger", "--list"), pkg)
    frames = counter.add(readings.frame_times(adb.shell("dumpsys", "SurfaceFlinger", "--latency", layer))) if layer else None
    return {**readings.sample(ts, st, now, frames, played, counter.clock_s), "layer": layer}


def _video_area(adb: Adb, layer: str | None) -> dict[str, int] | None:
    return readings.video_rect(adb.shell("dumpsys", "SurfaceFlinger"), layer) if layer else None


def _screen_size(adb: Adb) -> dict[str, int]:
    """Width and height of the screen recording (`wm size`), even numbers for ffmpeg."""
    size = adb.shell("wm", "size").strip().splitlines()[-1].split(":")[-1].strip()  # "Physical size: 1080x2424"
    w, h = (int(x) for x in size.split("x"))
    return {"w": w // 2 * 2, "h": h // 2 * 2}


async def check_target(target: dict[str, Any], want: set[str] | None = None) -> tuple[Verdict, Path]:
    """One Android check. Like web: a public test stream gets one immediate retry on FAIL, a platform app never
    does (BR-001)."""
    v, out = await check_once(target, want)
    if not v.ok and target.get("kind") in config.TEST_KINDS:
        print(f"  {target['name']}: FAIL {v.reasons}, retrying once")
        v, out = await check_once(target, want)
    return v, out
