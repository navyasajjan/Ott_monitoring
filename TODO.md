# TODO

## Now
- [ ] **User:** install WSL2 (`wsl --install --no-distribution` in admin PowerShell) → restart → open Docker Desktop once
- [ ] Build the Docker image and run `inject.py` in Docker (proves mute_audio + DRM frames on Linux) → tag v0.2
- [x] Install GitHub CLI (`gh` 2.104.0)
- [ ] **User:** sign gh in once: `gh auth login` (GitHub.com → HTTPS → login with a web browser)
- [ ] Open the PR for `docs/rules-and-records` → user reviews and merges → tag v0.1 on main

## Real platform (README "Monitoring the real platform")
- [ ] **User:** answer the 4 open questions (platform, OK, login type, account)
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
- [ ] Platform team OK (written) + non-personal account
- [ ] Add 3–5 real channels to targets.yaml (rule 18: only after the OK)
- [ ] Cron every 15 min on the VM
- [ ] Day 5: 48 h clean run, zero false alerts → tag v1.0
- [ ] 10-minute demo with live fault injection

## POC build order (user, 2026-11-23, D-13). Re-run inject.py after each step; results table in README
- [x] 1. Retry once only for test streams (`kind: hls`), never platform pages (BR-001, D-12) + test
- [x] 2. Widevine DRM test stream (Shaka / DASH-IF) via a local Shaka player; prove playback on Windows Chrome (recording proven later in Docker)
- [x] 3. requestVideoFrameCallback frame counter = primary FROZEN signal; totalVideoFrames fallback; freezedetect alone → SUSPECT, not FAIL (BR-204)
- [ ] 4. Local ffmpeg live source + live_stalled fault
- [ ] 5. Lab faults: Chaos Stream Proxy (Docker) for segment 404 + delays; ffmpeg video-only, audio-only and **held-frame (FROZEN)** streams; session expired mid-playback → SESSION_EXPIRED/BLOCKED, not a channel failure
- [ ] 6. Hard negatives (use the Angel One dark starfield intro, now hidden with skip_s: 10): dark scene, static scoreboard/graphic, intentional silence
- [ ] 7. Template summary line in every alert (rule fired + key numbers), no AI
- [ ] 8. Every fault 20–30× + separate healthy set → catch rate, false alerts per 100 checks, detection time per class
- [ ] Then (unchanged): Docker, Slack, VM, 48 h run. **User is unblocking WSL/VM and the Slack webhook today.**

## Watch
- [ ] DRM test stream start time varies 5–15 s (public licence proxy), close to the 15 s NO_START limit; watch for false NO_START
- [ ] Clean start took 9.0 s vs the 15 s NO_START limit; recheck on the VM
- [ ] FROZEN reached 3.0 s of 4 s during delay_segments; make sure stalls don't also show as FROZEN
- [ ] Check that the Akamai live test URL still works
- [ ] bipbop audio: make sure there's no gap ≥ 5 s that would false-alarm AUDIO_SILENT
