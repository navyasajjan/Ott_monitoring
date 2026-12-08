---
name: fault-test
description: Run or extend the OTT monitor's fault injection (`python -m monitor.cli.inject` in poc/backend) to prove every detector catches its fault and a clean stream passes. Use for "run the fault tests", "prove detection works", demo prep, adding a new fault, or after changing any rule or threshold.
---

# Fault test

Work from `poc/`.

## Run

- All faults: `python -m monitor.cli.inject` (Docker for `mute_audio`; outside Linux it prints SKIPPED)
- One fault: `python -m monitor.cli.inject --fault black_stream`
- Demo / success criterion 2: `python -m monitor.cli.inject --alert` posts each result to Slack tagged `[FAULT TEST]`

Pass bar: every row says **CAUGHT**, including `none` (the clean baseline must PASS). Report the full table. A MISSED row is a failure, and so is a SKIPPED row that should have run.

| Fault | How (our browser or our local lab only) | Must report |
|---|---|---|
| none | nothing | PASS |
| block_playlist | `page.route` aborts .m3u8/.mpd | NO_START |
| delay_segments | after first frame, every segment delayed 10 s | BUFFERING |
| mute_audio | `video.muted = true` after first frame | AUDIO_SILENT |
| black_stream | `filter: brightness(0)` on the video | BLACK |
| live_none | local ffmpeg live HLS (`runs/lab-live/`, served by `page.route`), 30 s window | PASS |
| live_stalled | same lab; the ffmpeg source is killed at first frame (no ENDLIST) | LIVE_STALLED |
| player_hidden | `display: none` on the video after first frame | BLACK (whole page judged) |
| video_gap | lab stream with no video 8–18 s; Chrome stalls the clock | BUFFERING |
| video_only | lab stream without an audio track (decoded audio stays 0) | AUDIO_SILENT |
| audio_only | lab stream without a video track | BLACK |
| session_expired | lab stream; at first frame cookies cleared and media answers 401 | SESSION_EXPIRED |
| dark_scene (hard negative) | lab starfield: black with 4 moving dots | PASS (`suspect: DARK_SCENE`) |
| static_scene (hard negative) | lab picture held from 2 s, audio on | PASS (`suspect: STATIC_SCENE`) |
| silence_gap (hard negative) | lab audio silent 8–16 s | PASS (Linux: `suspect: SILENT_SCENE`) |

Chaos Stream Proxy faults (segment 404, slow segments at the proxy) wait for Docker. There is no FROZEN fault: Chrome turns every lab attempt into BUFFERING or a static scene (D-17).

`live_*` faults start a fresh local live source per run (`monitor/faults/streams.py` `live_source()`), so they need ffmpeg but no network.

## Add a fault

1. Write `async def name(page, phase)` in `poc/backend/monitor/faults/cases.py`. Use `phase == "setup"` for routes before load and `phase == "playing"` for changes after the first frame.
2. Add it to `FAULTS` as `(hook, reason it must produce or None, lab variant or None)`. A lab variant (`LAB_VARIANTS` in `monitor/faults/streams.py`) runs a fresh local ffmpeg stream for that fault.
3. Inject it only in our browser. Never change anything on the platform.
4. Run it **and** `none` to show the fault is caught and the clean stream still passes.

## When a fault is MISSED

Open `runs/<run>/samples.json` and `ffmpeg.log` before touching thresholds. Usually the fault didn't take effect (for example a segment regex that doesn't match the platform's URLs). If a threshold really is wrong, use the `tune-detector` skill.
