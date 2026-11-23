# Decisions

Append only. Replaced decisions are marked "Superseded by D-n".

| # | Date | Decision | Why | Alternatives |
|---|---|---|---|---|
| D-1 | 2026-11-18 | POC = ~5 files, cut ~80 % of the PRD (no OpenQoE, AI, sweep, full state machine) | Prove it works on the platform and has no false alarms first | Build the full PRD (weeks, more risk) |
| D-2 | 2026-11-18 | Google Chrome stable, not bundled Chromium | Chromium has no Widevine, so DRM streams can't play | Chromium + DRM workarounds |
| D-3 | 2026-11-18 | Play public .m3u8 via a local hls.js page | Chrome has no native HLS; lets the POC run before platform access | Only test on the platform (blocked) |
| D-4 | 2026-11-18 | Alert after 2 failed runs in a row, retry once inside a run (retry part: Superseded by D-12) | Simplest way to avoid one-off false alarms | Full state machine (PRD-00), later |
| D-5 | 2026-11-18 | Manual login once, saved session; no OTP automation | OTP automation is risky and not needed to prove value | Gmail/SMS OTP automation (PRD-01), later |
| D-6 | 2026-11-18 | Windows dev falls back to Playwright video (no audio); real runs in Docker | Lets Claude/devs test locally; audio needs PulseAudio | Docker-only development |
| D-7 | 2026-11-18 | Local Playwright 1.65.2; Docker pinned to 1.49.1 | Python 3.15 can't build greenlet for 1.49.1 | Install an older Python locally |
| D-8 | 2026-11-18 | Commit author `navyasajjan` with GitHub's no-reply email | Keeps the personal email out of public commits | Personal email |
| D-9 | 2026-11-18 | gstack installed globally only, not in the project | User's choice | Team mode in the repo |
| D-10 | 2026-11-18 | Branch + pull request workflow; never commit to main; push after every change | User rules 7–9 | Direct pushes to main |
| D-11 | 2026-11-23 | Adopt PRD v2.0 and the 13-diagram architecture doc as the design of record | User supplied the updated versions; adds POC scope, PRD-12/13/14 | Keep v1 PRD (PRD-00..11) |
| D-12 | 2026-11-23 | No automatic retry against real platform targets; test/lab streams may retry once; alert still after 2 failed runs in a row (PRD BR-001) | Promised to Tech Ops; 2 consecutive runs give the same flake protection, just slower | Keep retry once for all targets (D-4) |
| D-13 | 2026-11-23 | POC build order set by the user: retry fix → DRM test stream → rVFC FROZEN → live_stalled → lab faults (Chaos Stream Proxy, video/audio-only, session expiry) → hard negatives → template alert summary → 20–30× runs; README keeps a results table after each step | Cheapest risk-reducing steps first; Docker/Slack/VM unblocked in parallel | Agent's earlier order (Docker/Slack earlier) |
| D-14 | 2026-11-23 | DRM test target = Google's public Shaka demo `angel-one-widevine` + its public test licence server, played in a local Shaka Player page (`kind: dash`); keep hls.js for `kind: hls`; remove Playwright's `--disable-component-update`; serve the local page over https; `skip_s: 10` for its dark intro | Proves Widevine in real Chrome with no platform access; Shaka is what the PRD lab uses; one-line Chrome fixes found by probe; keeping hls.js leaves existing faults untouched | Switch everything to Shaka; DASH-IF vectors; persistent Chrome profile |
| D-15 | 2026-11-23 | FROZEN = requestVideoFrameCallback presented frames (attached lazily by the 1 s sampler, re-attached if the <video> is replaced), fallback totalVideoFrames; ffmpeg `freezedetect=n=-60dB:d=1` in the same ffmpeg pass; freezedetect alone → `stats.suspect = [STATIC_SCENE]`, run still PASS | PRD BR-204; rVFC sees presented frames without reading pixels, so it works on DRM; no AI in the POC to confirm static scenes | Init script for rVFC; a new SUSPECT result type; FAIL on freezedetect |
| D-16 | 2026-11-23 | Live lab = ffmpeg testsrc2 + 440 Hz tone → rolling HLS (2 s segments, 6 in list, `omit_endlist`) in runs/lab-live/, served to the player via page.route (https://monitor.local/lab/); fresh source per run; `live_stalled` kills it at first frame; lab window 30 s | No web server or new dependency; killing without ENDLIST is what a dead live encoder looks like; 30 s leaves the 20 s LIVE_FLAT_S rule room (measured 26.3 s) | Local http.server; Chaos Stream Proxy (step 5); 25 s window (~21 s margin only) |
