"""Run the fault cases (and the eval sets) one at a time and print a table."""

from __future__ import annotations

import json
import shutil
import time
from typing import Any, TYPE_CHECKING

from monitor import alerts, config
from monitor.detection import media, rules
from monitor.devices import device_of
from monitor.faults import streams
from monitor.faults.cases import FAULTS, allowed, caught, pick_target
from monitor.faults.scoring import score
from monitor.faults.streams import LAB_URL, LAB_WINDOW_S, SUBS_LAB_URL, subs_source
from monitor.playback import browser

if TYPE_CHECKING:
    from playwright.async_api import Page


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

    targets = config.load_targets()
    target = pick_target(targets, target_name)
    lab = {**target, "name": "lab-live", "kind": "hls", "live": True, "url": LAB_URL, "auth": "required",
           "window_s": LAB_WINDOW_S, "skip_s": 0, "source": "lab"}
    subs_lab = {**target, "name": "lab-subs", "kind": "hls", "live": False, "url": SUBS_LAB_URL, "auth": "none",
                "window_s": 8, "skip_s": 0, "source": "lab", "subtitles": ["en"]}
    ads_lab = {**subs_lab, "name": "lab-ads", "window_s": 20, "subtitles": None}
    evaluating = repeat > 1 or healthy > 0 or real > 0
    plan = [n for _ in range(repeat) for n in names]
    plan += [n for _ in range(healthy) for n, (_, e, variant) in FAULTS.items() if e is None and variant]
    plan += [n for _ in range(real) for n in (f"target:{t['name']}" for t in targets if allowed(t) and device_of(t) == "web")]
    report = config.RUNS / "eval" / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    rows: list[dict[str, Any]] = []
    missed = 0
    async with async_playwright() as pw:
        for i, name in enumerate(plan, 1):
            if name == "mute_audio" and not media.linux_capture():  # muted audio still decodes: needs silencedetect
                print(f"{name:24} SKIPPED  needs Xvfb + PulseAudio (run inside Docker)")
                continue
            t_fault: list[float] = []
            if name.startswith("target:"):
                expect, tgt = None, next(t for t in targets if t["name"] == name[7:])
                ran_on = tgt["name"]
                v, out = await browser.check_once(pw, tgt)
            else:
                hook, expect, variant = FAULTS[name]

                async def timed(page: Page, phase: str, hook: Any = hook) -> None:
                    t_fault.append(time.monotonic())  # setup, then first frame: the fault is live from the last
                    await hook(page, phase)

                vod = {"subs": subs_lab, "ads": ads_lab}.get(variant or "")
                ran_on = vod["name"] if vod else lab["name"] if variant else target["name"]
                if vod:
                    with subs_source():
                        v, out = await browser.check_once(pw, vod, timed)
                elif variant:  # fresh local lab stream per run
                    with streams.live_source(variant):
                        v, out = await browser.check_once(pw, lab, timed)
                else:
                    v, out = await browser.check_once(pw, target, timed)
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
                alerts.slack(f"[FAULT TEST] `{name}` on `{ran_on}`: {'caught' if ok else 'MISSED'} "
                            f"(expected {expect or 'PASS'}, got {got})" + ("" if v.ok else "\n" + rules.summary(v)),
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
