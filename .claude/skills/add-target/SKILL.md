---
name: add-target
description: Add or change a channel/stream in the OTT monitor's poc/targets.yaml safely, including platform pages that need a play button, dismiss selectors, pre-roll skip and a saved login. Use when asked to add a channel, add a stream, monitor a new URL, or set up the platform's real channels.
---

# Add a target

## Before adding a platform URL

Confirm both of these with the user (CLAUDE.md, Safety): (1) the platform team gave an OK, and (2) a non-personal account exists. If either is missing, add only public test streams.

## Fields (`poc/targets.yaml`)

```yaml
- name: news-24x7          # short, unique, kebab-case: appears in alerts
  kind: page               # page = platform web player; hls = raw .m3u8 played via hls.js
  live: true               # turns on LIVE_STALLED / LIVE_ENDED
  url: https://...
  play_selector: "button[aria-label='Play']"   # only if autoplay doesn't start it
  dismiss_selectors: ["button:has-text('Continue watching')"]
  skip_s: 0                # seconds of pre-roll/intro excluded from stall/black/silence
  expect_audio: true       # false for channels that are legitimately silent
  login_url: https://...   # optional, for --login
```

## Steps

1. Find selectors with the `playwright-expert` approach: prefer role/aria/text selectors over CSS classes. Use gstack `/browse` to look at the page.
2. If the page needs login, the user runs `python check.py --login <name>` once and logs in by hand. Never ask for or store the password. No OTP automation.
3. Smoke-test only that target: `python check.py --target <name> --no-alert`. Show the PASS line.
4. Keep the total at **3–5 channels + 1 control** for the POC. The control stream stays first.
5. If a healthy channel fails, find out why (ads, intro, dialog) and fix the target config (`skip_s`, `dismiss_selectors`). Don't loosen a global threshold to make one channel pass.
