---
name: tune-detector
description: Change an OTT monitor detection rule or threshold (decide() and the constants at the top of poc/check.py) without breaking fault detection or adding false alarms. Use for false alerts, missed incidents, "too sensitive", "didn't catch it", or new PRD-02 rules.
---

# Tune a detector

The POC succeeds only with **zero false alerts in 48 h** *and* **all 4 faults caught**. Every change has to keep both true.

1. **Start from evidence.** Get the run directory (`runs/<time>_<target>/`) for the false alert or the miss. Read `samples.json`, `result.json` and `ffmpeg.log`. State the exact numbers that caused the wrong verdict.
2. **Fix the narrowest thing.** In order of preference:
   - a per-target setting (`skip_s`, `expect_audio`, `dismiss_selectors`) when only one channel is affected
   - a rule bug in `decide()`
   - a global threshold constant (`START_TIMEOUT_S`, `STALL_MAX_S`, `STALL_MAX_RATIO`, `FROZEN_S`, `LIVE_FLAT_S`, `BLACK_S`, `SILENCE_S`) as the last resort, staying inside the PRD-02 ranges
3. **Test first.** Turn the real samples into a case in `tests/test_decide.py` that fails now. Then make the change and run `python -m pytest -q tests`.
4. **Re-prove the faults.** Run `python inject.py`. Every row must still say CAUGHT, and the `none` row must still PASS.
5. **Report** the before/after verdict for the real run, the pytest result and the inject table.

Out of scope for the POC: vision/LLM confirmation, Whisper and severity tiers. If a false alarm can only be fixed with one of those, say so and point to the PRD section rather than building it.
