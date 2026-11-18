# OTT Stream Monitor

A viewer-side monitor for an OTT platform. It plays channels in real Google Chrome (with DRM), watches each one for 25 seconds, and alerts Slack when a channel won't start, buffers, freezes, goes black, goes silent, or the live stream stops.

**Status: POC.** It works against public test streams on Windows. Docker/Linux and real platform channels are still to come (see [Status](#status)).

## What it checks

| Problem | Rule |
|---|---|
| Won't start | No video within 15 s, or a player error |
| Buffering | Video stuck > 3 s (or > 5 % of the window) |
| Frozen picture | Frames stop changing for ≥ 4 s while time advances |
| Live stream stuck | Live edge doesn't move for 20 s |
| Black screen | Black for ≥ 4 s inside the video area |
| No sound | Silence for ≥ 5 s (Docker/Linux only) |

A failed check is retried once. A channel alerts **DOWN** after 2 failed runs in a row and **RESOLVED** on the next pass. If the control stream fails, the monitor itself is broken, so channels aren't blamed.

## Quick start (Windows/macOS, public test streams)

```bash
cd poc
pip install playwright PyYAML python-dotenv pytest   # needs Google Chrome + ffmpeg installed
python -m pytest -q tests                            # decision rules
HEADLESS=1 python check.py --no-alert                # check every target
HEADLESS=1 python inject.py                          # fault table: every row must say CAUGHT
```

## Docker (the real POC setup: DRM + audio)

```bash
cd poc
cp .env.example .env        # add the Slack webhook or bot token
docker build -t ott-monitor-poc .
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" -v "$PWD/secrets:/app/secrets" ott-monitor-poc
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" ott-monitor-poc python inject.py
```

Run it from cron every 15 min. Create `runs/PAUSE` to stop all checks.

## Layout

```
ott-monitor-prd.md / .html     full PRD (PRD-00..PRD-11)
ott-monitor-architecture.md    Mermaid architecture diagrams
CLAUDE.md                      instructions + 22 standing rules for Claude Code on this project
TODO.md                        open tasks
decisions.md                   decision log (why things are the way they are)
.claude/skills/                project skills: run-check, fault-test, add-target, tune-detector
worklog/                       one file per day: every request and what was done
poc/
  check.py                     the monitor
  inject.py                    fault injection (4 faults + clean baseline)
  targets.yaml                 what to check (control stream first)
  tests/test_decide.py         unit tests for the decision rules
  Dockerfile, entrypoint.sh    Chrome + Xvfb + PulseAudio + ffmpeg
  .env.example                 Slack + session settings (real .env is never committed)
```

## Status

| POC success criterion | Status |
|---|---|
| 1. DRM content plays and records real frames on the VM | ⏳ waiting for Docker (WSL2) |
| 2. All 4 injected faults detected and alerted | 🟡 3 of 4 caught on Windows; mute_audio needs Docker; Slack not configured yet |
| 3. Zero false alerts over 48 h on 5 healthy channels | ⏳ not started |
| 4. Each alert has an understandable clip | 🟡 clips saved on FAIL; Slack upload not tested yet |

Latest fault run (2026-11-18, Windows, Apple test stream): none PASS · block_playlist NO_START · delay_segments BUFFERING · black_stream BLACK · mute_audio skipped.

## Contributing

Work on a branch and open a pull request into `main`. Don't commit to `main` directly. Run `python -m pytest -q tests` (and `python inject.py` for detector changes) before pushing.

## Changelog

- **2026-11-18:** 22 standing rules in CLAUDE.md (records, git/PR workflow, testing, safety); added TODO.md and decisions.md.
- **2026-11-18:** Added the worklog and standing rules (log every chat; update README + CLAUDE.md after every change).
- **2026-11-18:** Pushed to GitHub; LF line endings for shell scripts.
- **2026-11-18:** Fault tests on Windows: 4/5 run, all caught.
- **2026-11-18:** POC code, CLAUDE.md and project skills created.
