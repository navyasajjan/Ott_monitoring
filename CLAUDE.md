# OTT Stream Monitor

## Standing rules (always, every chat)

1. **Worklog:** log every request in `worklog/YYYY-MM-DD.md` (one file per day, append numbered entries). Each entry records what was **asked**, what was **done** (with results and numbers), and anything **blocked** or left for the user. Write the entry before ending the turn, including for questions that changed nothing.
2. **Docs follow changes:** after any change (code, config, tools, status, test results), update **README.md** (status table, layout, changelog line) and **this CLAUDE.md** (layout, commands, rules) in the same turn, so neither is ever out of date.

A viewer-side monitor for an OTT platform. It plays channels in real Chrome (with DRM), watches them, and alerts Slack when one fails (won't start, buffers, freezes, goes black or silent, or the live stream stops).

We are in the **POC phase**: 1 week, 1 person. The POC has to prove two things: it works on our platform, and it catches real problems with no false alarms. The full design is in [ott-monitor-prd.md](ott-monitor-prd.md) and [ott-monitor-architecture.md](ott-monitor-architecture.md). Most of it waits until after the POC.

## Layout

```
README.md                     what it is, status table, quick start, changelog (keep current)
worklog/                      YYYY-MM-DD.md per day: every request and what was done
ott-monitor-prd.md            full PRD (PRD-00..PRD-11): read the relevant PRD before building a feature
ott-monitor-architecture.md   Mermaid diagrams of the full system
poc/
  check.py        open -> play -> sample 1 s -> ffmpeg detectors -> decide() -> Slack. Also --login.
  inject.py       4 browser-side faults + a clean baseline; proves every detector fires
  targets.yaml    what to check; the control stream comes first
  tests/          pytest for decide() and the ffmpeg log parser (no browser needed)
  Dockerfile, entrypoint.sh   Chrome stable + Xvfb + PulseAudio null sink + ffmpeg
  .env.example    Slack + session settings. The real .env is never committed.
  runs/           (generated) evidence per run, state.json, .lock, PAUSE
```

## Commands (run from poc/)

```bash
python -m pytest -q tests                           # decision rules, ~0.1 s, works on Windows
HEADLESS=1 python check.py --target control-apple-bipbop --no-alert   # local smoke run (no audio check)
python inject.py                                     # fault table: every row must say CAUGHT
python check.py --login <target>                     # one-time manual login, saves secrets/state.json

docker build -t ott-monitor-poc .
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" -v "$PWD/secrets:/app/secrets" ott-monitor-poc
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" ott-monitor-poc python inject.py
```

Cron on the VM (every 15 min, one stream at a time; the lock in runs/ stops overlaps):
`*/15 * * * * cd /opt/ott-monitor/poc && docker run --rm --shm-size=1g --env-file .env -v $PWD/runs:/app/runs -v $PWD/secrets:/app/secrets ott-monitor-poc >> runs/cron.log 2>&1`

Kill switch: `touch runs/PAUSE` (or remove the cron line).

## How a check decides (PRD-02 rules, thresholds at the top of check.py)

| Reason | Rule |
|---|---|
| NO_START | no `currentTime > 0` within 15 s, or a player/hls.js fatal error |
| BUFFERING | time stuck > 3 s while not paused, or total stall > 5 % of the window |
| FROZEN | frame counter flat ≥ 4 s while time advances |
| LIVE_STALLED | live only: seekable end flat ≥ 20 s |
| BLACK | ffmpeg blackdetect ≥ 4 s inside the video rectangle |
| AUDIO_SILENT | ffmpeg silencedetect ≥ 5 s at −50 dB (Linux/Docker only, needs PulseAudio) |

A FAIL is retried once. A target alerts **DOWN** after 2 failed runs in a row, and **RESOLVED** on the next PASS. If the control stream fails, the monitor itself is broken: channel checks are skipped.

On Windows/macOS there is no Xvfb, so check.py falls back to Playwright's video recording (video only, so the silence check is skipped). The real POC runs in Docker.

## POC success criteria

1. DRM content plays and records real frames on the VM (not black).
2. All 4 injected faults are detected and alerted in Slack within 15 min.
3. **Zero false alerts** over 48 h on 5 healthy channels.
4. Each alert has a clip someone can understand without reproducing the problem.

## Out of scope for the POC (don't build these unless asked)

OpenQoE/Grafana, cheap probe tier, load budgets, AI (Whisper/vision), audio-language and subtitle checks, catalog sweep, full state machine/grouping/severity tiers, heartbeat, runbooks, secret manager, the full evaluation set. Each one is in the PRD for after the POC.

## Rules

- **Safety (it's still production):** 1 stream at a time, 1 retry, no load tests against the platform. A platform team OK and a non-personal account come before any platform URL goes in targets.yaml.
- **Credentials:** only in `.env` and `secrets/state.json` (chmod 600). Never in code, targets.yaml, logs, Slack messages or evidence. No HAR files or cookies in `runs/`.
- **Login:** manual, once (`--login`). No OTP automation in the POC, and never bypass a captcha.
- **Faults:** inject them only in our browser (page.route / page.evaluate). Never touch the platform itself.
- **Thresholds:** change a threshold or rule only together with `tests/test_decide.py`, then re-run `inject.py` to check every fault is still CAUGHT and the clean row still PASSes.
- **Keep it small:** the POC is ~5 files. Use the stdlib first and add no new dependencies or abstractions unless a success criterion needs them.
- **Verify before claiming done:** run pytest. For browser changes, also run a smoke check or inject.py, and show the output.

## Skills to use on this project

Use these installed skills when the task fits:

| Task | Skill |
|---|---|
| Any Python in poc/ | `python-pro` (typed, docstrings), held back by `ponytail` (simplest working version, YAGNI) |
| Browser automation, selectors, page.route faults | `playwright-expert`, `playwright-skill` |
| Detector rules, alerts, false-alarm tuning | `monitoring-expert` |
| SLOs, retry/alert policy, kill switch, on-call | `sre-engineer` |
| Tests for decide() and fault coverage | `test-master`, superpowers `test-driven-development` |
| A check fails or behaves oddly | `debugging-wizard`, superpowers `systematic-debugging` |
| Dockerfile, VM, cron, deployment | `devops-engineer` |
| Turning a PRD section into rules/edge cases | `business-logic-dev` |
| Planning a multi-step change | superpowers `writing-plans` / `brainstorming` |
| Before saying a task is done | superpowers `verification-before-completion` |

Project skills in `.claude/skills/`: `run-check`, `fault-test`, `add-target`, `tune-detector`.
