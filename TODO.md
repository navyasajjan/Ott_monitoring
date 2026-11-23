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

## From PRD v2.0 (2026-11-23)
- [ ] Retry once only for test/lab streams, never platform targets (BR-001, D-12): check.py + test
- [ ] inject.py: run each fault 20–30× and report the catch rate (POC criterion 2)
- [ ] Hard negatives: dark scene, static scoreboard, intentional silence (POC criterion 3)
- [ ] requestVideoFrameCallback frame counter for FROZEN (BR-204)
- [ ] Widevine DRM test target (Shaka / DASH-IF)

## Watch
- [ ] Clean start took 9.0 s vs the 15 s NO_START limit; recheck on the VM
- [ ] FROZEN reached 3.0 s of 4 s during delay_segments; make sure stalls don't also show as FROZEN
- [ ] Check that the Akamai live test URL still works
- [ ] bipbop audio: make sure there's no gap ≥ 5 s that would false-alarm AUDIO_SILENT
