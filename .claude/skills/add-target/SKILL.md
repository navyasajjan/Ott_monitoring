---
name: add-target
description: Add or change a channel/stream in the OTT monitor's poc/backend/config/targets.yaml safely, including platform pages that need a play button, dismiss selectors, pre-roll skip and a saved login. Use when asked to add a channel, add a stream, monitor a new URL, or set up the platform's real channels.
---

# Add a target

## Before adding a platform URL

Follow CLAUDE.md Safety 3 (written platform OK + non-personal account; which platforms are cleared or blocked). If it isn't met, add only public test streams (`source: test`).

## Fields (`poc/backend/config/targets.yaml`)

```yaml
- name: news-24x7          # short, unique, kebab-case: appears in alerts
  kind: page               # page = platform web player; hls = raw .m3u8 played via hls.js
  live: true               # turns on LIVE_STALLED / LIVE_ENDED
  url: https://...
  play_selector: play_button   # app_map.yaml key (or a raw selector); only if autoplay doesn't start it
  dismiss_selectors: ["button:has-text('Continue watching')"]
  skip_s: 0                # seconds of pre-roll/intro excluded from stall/black/silence
  expect_audio: true       # false for channels that are legitimately silent
  login_url: https://...   # optional, for --login
```

## Steps

1. Find selectors with the `playwright-expert` approach: prefer role/aria/text selectors over CSS classes. Use gstack `/browse` to look at the page. Put them in `poc/backend/config/app_map.yaml` and refer to the key.
2. If the page needs login: `python -m monitor.cli.check --login <name>` once, following CLAUDE.md Safety 7 (the user types the OTP in the browser). Never ask for or store the password.
3. Smoke-test only that target: `python -m monitor.cli.check --target <name> --no-alert`. Show the PASS line.
4. Keep the total at **3–5 channels + 1 control** for the POC. The control stream stays first.
5. If a healthy channel fails, find out why (ads, intro, dialog) and fix the target config (`skip_s`, `dismiss_selectors`). Don't loosen a global threshold to make one channel pass.
