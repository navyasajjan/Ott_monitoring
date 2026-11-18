---
name: run-check
description: Run the OTT monitor's playback check (poc/check.py) locally or in Docker and read the result and evidence. Use when asked to run a check, test a channel, smoke-test the monitor, or see why a target failed.
---

# Run a check

Work from `poc/`.

1. **Pick the mode.**
   - Unit rules only: `python -m pytest -q tests`
   - Local (Windows/macOS, video only, no silence check): `HEADLESS=1 python check.py --target <name> --no-alert`. HEADLESS only works for public streams; DRM needs a visible Chrome.
   - Full (DRM, audio, ffmpeg): build and run the Docker image (see the Commands section in CLAUDE.md).
2. **Use `--no-alert`** unless the user asked for Slack messages. Check one target with `--target`. Never loop it fast: 1 stream at a time.
3. **Read the result.** Each run prints `PASS/FAIL [reasons] {stats}` and writes `runs/<time>_<target>/`:
   - `result.json` holds the verdict and stats (start_s, stall_max_s, frozen_s, black_s, silence_s, net_errors)
   - `samples.json` holds the 1 s player samples (t, rs = readyState, frames, seek_end, err)
   - `shot.png` and `clip.mp4`/`clip.webm` (kept only on FAIL), plus `ffmpeg.log`
4. **Explain the verdict** with numbers from stats/samples (for example "currentTime stuck at 9.0 for 9 s, readyState 2 → BUFFERING"). Don't guess.
5. **If it says "Another check is running"**, a run is in progress. A lock older than 30 min clears itself, so don't delete `runs/.lock` by hand while a run is in progress. **If it says "Paused"**, `runs/PAUSE` exists. Only remove that if the user says so.

Prerequisites: `pip install -r requirements.txt` (on Python 3.13+ use the latest `playwright` instead of the pin), Google Chrome installed, and ffmpeg on PATH for the detectors.
