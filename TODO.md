# TODO

## Now
- [ ] **User:** install WSL2 (`wsl --install --no-distribution` in admin PowerShell) → restart → open Docker Desktop once
- [ ] Build the Docker image and run `inject.py` in Docker (proves mute_audio + DRM frames on Linux) → tag v0.2
- [x] Install GitHub CLI (`gh` 2.104.0)
- [ ] **User:** sign gh in once: `gh auth login` (GitHub.com → HTTPS → login with a web browser)
- [ ] Open the PR for `docs/rules-and-records` → user reviews and merges → tag v0.1 on main

## Dashboard (D-24)
- [x] Read-only dashboard: 9 pages, real runs/ data, Pause/Resume, labels, tests
- [ ] User reviews the look against the reference; PR `feat/dashboard`
- [ ] Step events + live screenshot from check.py (Live now page) → re-run inject.py, results must match
- [ ] "Run now" button (same lock + kill switch; never on platform targets without the 2-run rule)
- [ ] Playwright trace on FAIL + network summary (sanitised, no cookies)

## Real platform (README "Monitoring the real platform")
- [x] **User:** platform OK confirmed (D-23): myplex staging + Manorama, OTP login
- [ ] **User:** `python check.py --login myplex-stag` and `--login manorama` (type email + OTP, open a channel, press Enter)
- [ ] Put the printed channel URLs in targets.yaml; add play_selector if needed; one check each
- [ ] Shared (non-personal) monitoring account before cron / 48 h run
- [ ] Login check (PRD-01): expired session / logged out → 1 alert
- [ ] Audio-language + subtitle check (PRD-03)
- [ ] Wrong channel/match check from page title + match details (PRD-04, no AI)
- [ ] 1 live channel + 1 sports + 1 movie in targets.yaml (only after the written OK)

## POC (5-day plan)
- [x] Day 2: check.py (open → play → sample → PASS/FAIL), manual-login session reuse
- [x] Day 3: ffmpeg detectors, live-stuck rule, Slack alert code, cron line
- [x] Day 4 (Windows): fault injection, 4/5 caught; mute_audio needs Docker
- [ ] Day 1: VM + Docker + Chrome/Xvfb/ffmpeg; play 1 DRM channel; confirm the recording isn't black
- [ ] Slack: add webhook or bot token to `.env`; run `inject.py --alert` → tag v0.3
- [x] Platform team OK (written, D-23)
- [ ] Non-personal account
- [ ] Add 3–5 real channels to targets.yaml (rule 18: only after the OK)
- [ ] Cron every 15 min on the VM
- [ ] Day 5: 48 h clean run, zero false alerts → tag v1.0
- [ ] 10-minute demo with live fault injection

## POC build order (user, 2026-11-23, D-13). Re-run inject.py after each step; results table in README
- [x] 1. Retry once only for test streams (`kind: hls`), never platform pages (BR-001, D-12) + test
- [x] 2. Widevine DRM test stream (Shaka / DASH-IF) via a local Shaka player; prove playback on Windows Chrome (recording proven later in Docker)
- [x] 3. requestVideoFrameCallback frame counter = primary FROZEN signal; totalVideoFrames fallback; freezedetect alone → SUSPECT, not FAIL (BR-204)
- [x] 4. Local ffmpeg live source + live_stalled fault
- [x] 5a. (done 2026-11-23, no Docker) video_gap, video_only, audio_only, player_hidden, session_expired; no-audio-decoded rule; SESSION_EXPIRED rule; hidden-video black fix
- [ ] 5b. Needs Docker: Chaos Stream Proxy faults (segment 404, slow segments). Original item: Chaos Stream Proxy (Docker) for segment 404 + delays; ffmpeg video-only, audio-only and **held-frame (FROZEN)** streams; session expired mid-playback → SESSION_EXPIRED/BLOCKED, not a channel failure
- [x] 6. Hard negatives (Angel One intro now PASSes without skip_s): dark scene, static scoreboard/graphic, intentional silence
- [x] 7. Template summary line in every alert (rule fired + key numbers), no AI
- [ ] 8. Every fault 20–30× + separate healthy set → catch rate, false alerts per 100 checks, detection time per class
- [ ] Then (unchanged): Docker, Slack, VM, 48 h run. **User is unblocking WSL/VM and the Slack webhook today.**

## Watch
- [ ] BUFFERING on healthy apple-bipbop-16x9 (eval smoke, 2026-11-23): real 2.0 s rebuffer = 10.5 % of a 19 s window > 5 % (BR-203). Decide from the step 8 numbers whether the 5 % ratio is too sensitive for 25 s windows
- [ ] silence_gap + mute_audio on Linux: prove the 80 % silence rule in Docker (only unit-tested on Windows)
- [ ] Find a working public **live** HLS stream to replace akamai-live-test (disabled, upstream 404, D-18)
- [ ] tests/test_lab.py failed once on a cold first run (then 3/3 passes); watch for flakiness
- [ ] audio_only also reports FROZEN (no frames at all); fine for now, maybe a clearer NO_VIDEO reason later
- [ ] DRM test stream start time varies 5–15 s (public licence proxy), close to the 15 s NO_START limit; watch for false NO_START
- [ ] Public stream start time varies: control took 16.45 s once on 2026-11-23 (NO_START, re-run fine) vs the 15 s limit; recheck on the VM before the 48 h run (risk for zero false alerts)
- [ ] FROZEN reached 3.0 s of 4 s during delay_segments; make sure stalls don't also show as FROZEN
- [ ] bipbop audio: make sure there's no gap ≥ 5 s that would false-alarm AUDIO_SILENT
