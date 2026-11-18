# Decisions

Append only. Replaced decisions are marked "Superseded by D-n".

| # | Date | Decision | Why | Alternatives |
|---|---|---|---|---|
| D-1 | 2026-11-18 | POC = ~5 files, cut ~80 % of the PRD (no OpenQoE, AI, sweep, full state machine) | Prove it works on the platform and has no false alarms first | Build the full PRD (weeks, more risk) |
| D-2 | 2026-11-18 | Google Chrome stable, not bundled Chromium | Chromium has no Widevine, so DRM streams can't play | Chromium + DRM workarounds |
| D-3 | 2026-11-18 | Play public .m3u8 via a local hls.js page | Chrome has no native HLS; lets the POC run before platform access | Only test on the platform (blocked) |
| D-4 | 2026-11-18 | Alert after 2 failed runs in a row, retry once inside a run | Simplest way to avoid one-off false alarms | Full state machine (PRD-00), later |
| D-5 | 2026-11-18 | Manual login once, saved session; no OTP automation | OTP automation is risky and not needed to prove value | Gmail/SMS OTP automation (PRD-01), later |
| D-6 | 2026-11-18 | Windows dev falls back to Playwright video (no audio); real runs in Docker | Lets Claude/devs test locally; audio needs PulseAudio | Docker-only development |
| D-7 | 2026-11-18 | Local Playwright 1.65.2; Docker pinned to 1.49.1 | Python 3.15 can't build greenlet for 1.49.1 | Install an older Python locally |
| D-8 | 2026-11-18 | Commit author `navyasajjan` with GitHub's no-reply email | Keeps the personal email out of public commits | Personal email |
| D-9 | 2026-11-18 | gstack installed globally only, not in the project | User's choice | Team mode in the repo |
| D-10 | 2026-11-18 | Branch + pull request workflow; never commit to main; push after every change | User rules 7–9 | Direct pushes to main |
