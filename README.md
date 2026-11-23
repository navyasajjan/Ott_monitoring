# OTT Stream Monitor

A viewer-side monitor for an OTT platform. It plays channels in real Google Chrome (with DRM), watches each one for 25 seconds, and alerts Slack when a channel won't start, buffers, freezes, goes black, goes silent, or the live stream stops.

**Status: POC.** It works against public test streams on Windows. Docker/Linux and real platform channels are still to come (see [Status](#status)).

## What it checks

| Problem | Rule |
|---|---|
| Won't start | No video within 15 s, or a player error |
| Buffering | Video stuck > 3 s (or > 5 % of the window) |
| Frozen picture | No new frames shown for ≥ 4 s while time advances (browser frame counter, works on DRM). A still picture with frames still arriving (scoreboard) is only marked "suspect" |
| Live stream stuck | Live edge doesn't move for 20 s |
| Black screen | Black and not moving for ≥ 4 s inside the video area (a dark scene with movement passes) |
| No sound | No audio track at all, or silence over most of the window (Docker/Linux); a short pause passes |

A failed check on a public test stream is retried once; platform channels are never retried (PRD BR-001). A channel alerts **DOWN** after 2 failed runs in a row, with one line per problem, e.g. `Stalled 7.4 s at once (limit 3 s), 9.0 s in total`, and **RESOLVED** on the next pass. If the control stream fails, the monitor itself is broken, so channels aren't blamed.

## Quick start (Windows/macOS, public test streams)

```bash
cd poc
pip install playwright PyYAML python-dotenv pytest   # needs Google Chrome + ffmpeg installed
python -m pytest -q tests                            # decision rules
HEADLESS=1 python check.py --no-alert                # check every target
HEADLESS=1 python inject.py                          # fault table: every row must say CAUGHT
```

## Dashboard (read-only window into the monitor)

A small website showing what the monitor did and found: Overview, Live now, Runs, Run detail (verdict, charts, clip, labels), Incidents, Fault lab, Health, Targets. Same look as `monitor-dashboard-reference.html` (light glass). It reads `runs/`, `runs/eval/` and `targets.yaml`; it never reads `.env` or login files. Only two buttons write: **Pause/Resume** (the existing `runs/PAUSE` kill switch) and **result labels** (`runs/labels.jsonl`), both logged to `runs/audit.jsonl`.

```bash
cd poc
pip install fastapi uvicorn httpx                    # httpx only for the tests
cd dashboard/web && npm install && npm run build && cd ../..
uvicorn dashboard.api:app --host 127.0.0.1 --port 8080   # open http://127.0.0.1:8080
```

Dev mode with hot reload: run the uvicorn line, then `npm run dev` in `dashboard/web` (proxies `/api` to :8080). On the VM, set `DASHBOARD_USER` / `DASHBOARD_PASSWORD` for basic auth and keep it behind the VM login. Not built yet: live step events + live screenshot (needs check.py changes), "Run now", Playwright traces, network summary (no HAR saved).

## Docker (the real POC setup: DRM + audio)

```bash
cd poc
cp .env.example .env        # add the Slack webhook or bot token
docker build -t ott-monitor-poc .
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" -v "$PWD/secrets:/app/secrets" ott-monitor-poc
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" ott-monitor-poc python inject.py
```

Run it from cron every 15 min. Create `runs/PAUSE` to stop all checks.

## Monitoring the real platform

The goal is to watch the platform's movies, live channels and live sports the way a subscriber does. That means catching black screens, buffering, frozen video, missing audio languages or subtitles, the wrong channel or match, and login problems.

### Login: the password never reaches the code, git or Claude

Never put the password in chat, code, `targets.yaml` or git. Log in by hand once:

```powershell
cd poc
python check.py --login <channel-name>
```
1. Chrome opens on the platform's login page.
2. The operator logs in themselves, including the OTP.
3. Press Enter. Only the session file is saved, to `secrets/state.json` (git-ignored, chmod 600).

Every check then reuses that session.

### Needed before any platform URL goes in `targets.yaml`

- **The platform team's OK in writing** (a Slack message or email is enough). Without it, automated viewing can break the subscription terms and get the account blocked.
- **A non-personal account,** so a ban or lockout doesn't hit anyone's own subscription.

### Coverage: built vs. still to build

| Check | Status | PRD |
|---|---|---|
| Black screen | ✅ Built | PRD-02 |
| Buffering | ✅ Built | PRD-02 |
| Frozen video | ✅ Built | PRD-02 |
| Live channel stuck | ✅ Built | PRD-02 |
| No sound | ✅ Built (Docker) | PRD-02 |
| Login issues (session expired, logged out, lost subscription) | 🟡 Session expired during playback detected (401/403 → SESSION_EXPIRED, 1 account alert); logged-out page and lost subscription still to build | PRD-01 |
| Missing audio languages or subtitles | ❌ To build: about 1–2 days | PRD-03 |
| Wrong channel or match | ❌ To build: about 2 days; checks the title and match details shown | PRD-04 (AI part later) |
| Movies (on-demand) | 🟡 Same checks work; full catalogue sweep not built | PRD-05 |

### Plan

1. **After the platform OK:** log in once with `--login`; find the page elements for 1 live channel, 1 sports stream and 1 movie; add them to `targets.yaml`; run checks.
2. **Login check:** detect an expired session or a logged-out page and send 1 alert instead of one false alarm per channel.
3. **Language and subtitle check:** compare the audio and subtitle tracks the player reports against the expected list per title.
4. **Wrong content check:** compare the title and match details on the page against what `targets.yaml` says should be playing.
5. **Each step:** tests, fault tests, then a pull request for review.

Steps 2–4 can be built against public test streams while waiting for the platform OK.

### Open questions

1. Which platform is it?
2. Does the platform team know about this, and has it given its OK?
3. How does login work: password, OTP by SMS, or OTP by email?
4. Is the account personal or a separate test account?

## Layout

```
ott-monitor-prd.md / .html     full PRD v2.0 (PRD-00..PRD-14)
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
  tests/test_dashboard.py      dashboard API: secrets never served, kill switch, labels, incidents
  dashboard/api.py             FastAPI: JSON over runs/ + safe evidence files + serves the built UI
  dashboard/web/               React + TypeScript (Vite) UI, same look as the reference mockup
  Dockerfile, entrypoint.sh    Chrome + Xvfb + PulseAudio + ffmpeg
  .env.example                 Slack + session settings (real .env is never committed)
```

## Status

| POC success criterion | Status |
|---|---|
| 1. DRM content plays and records real frames on the VM | 🟡 Widevine plays and real frames are recorded on Windows Chrome (`shaka-angel-one-widevine`, 2026-11-23); VM/Docker still to prove |
| 2. All 4 injected faults detected and alerted | 🟡 3 of 4 caught on Windows; mute_audio needs Docker; Slack not configured yet |
| 3. Zero false alerts over 48 h on 5 healthy channels | ⏳ not started |
| 4. Each alert has an understandable clip | 🟡 clips saved on FAIL; Slack upload not tested yet |

### Fault results (re-run `inject.py` after every build step)

Latest full run: **2026-11-23, step 6, Windows, exit 0: all 15 rows as expected** (mute_audio skipped, needs Docker).

| Fault | Must report | Got |
|---|---|---|
| none (clean) | PASS | PASS ✅ |
| block_playlist | NO_START | NO_START ✅ |
| delay_segments | BUFFERING | BUFFERING ✅ |
| mute_audio | AUDIO_SILENT | skipped: needs Docker |
| black_stream | BLACK | BLACK ✅ |
| player_hidden | BLACK | BLACK ✅ |
| live_none (lab) | PASS | PASS ✅ |
| live_stalled (lab) | LIVE_STALLED | LIVE_STALLED ✅ (+ BUFFERING) |
| video_gap (lab) | BUFFERING | BUFFERING ✅ |
| video_only (lab) | AUDIO_SILENT | AUDIO_SILENT ✅ |
| audio_only (lab) | BLACK | BLACK ✅ (+ FROZEN) |
| session_expired (lab) | SESSION_EXPIRED | SESSION_EXPIRED ✅ |
| dark_scene (hard negative) | PASS | PASS ✅ (`DARK_SCENE`) |
| static_scene (hard negative) | PASS | PASS ✅ (`STATIC_SCENE`) |
| silence_gap (hard negative) | PASS | PASS ✅ (silence rule unit-tested; Linux proof needs Docker) |

Real hard negative: the Angel One DRM intro (7 s dark starfield) now PASSes with no `skip_s` (was BLACK).

History:

| Date | Step | Faults caught | Notes |
|---|---|---|---|
| 2026-11-18 | POC code | 3/3 run (+ clean PASS) | mute_audio skipped |
| 2026-11-23 | 1. Retry only on test streams | 3/3 | |
| 2026-11-23 | 2. Widevine DRM test stream | 3/3 | DRM target PASS headed + headless, `drm: com.widevine.alpha` |
| 2026-11-23 | 3. Frame counter for FROZEN | 3/3 | no FROZEN fault (see D-17) |
| 2026-11-23 | 4. Local live lab | 4/4 (+ 2 clean PASS) | live edge flat 26.3 s / 20 s |
| 2026-11-23 | 5a. Lab faults (no Docker) | 9/9 (+ 2 clean PASS) | Chaos Stream Proxy faults wait for Docker |
| 2026-11-23 | 6. Hard negatives | 9/9 + 3/3 hard negatives PASS (+ 2 clean PASS) | BLACK needs black + motionless; silence needs 80 % of the window |

## Contributing

Work on a branch and open a pull request into `main`. Don't commit to `main` directly. Run `python -m pytest -q tests` (and `python inject.py` for detector changes) before pushing.

## Changelog

- **2026-11-23:** Monitor dashboard (`poc/dashboard/`): React + TypeScript UI with the reference glass design, FastAPI read-only API over `runs/`; Pause/Resume uses `runs/PAUSE`; labels saved to `runs/labels.jsonl`; 23 new tests (101 total pass). D-24.
- **2026-11-23:** Per-site login file (`state:` per target, D-23) now goes through one helper, `state_path()`, with a test.
- **2026-11-23:** Platform OK given (D-23): targets `myplex-stag` and `manorama` added (`kind: page`). Each target can keep its own login session (`state:`); `--login` prints the channel page URL.

- **2026-11-23:** Step 7 alert text: every DOWN alert (and `inject.py --alert`) has one plain-English line per reason with the key number and its limit, plus the evidence folder, instead of raw JSON. Failing URLs are stored without query strings so signed tokens never reach Slack. Live checks now record `live_flat_s`.
- **2026-11-23:** Step 6 hard negatives: `dark_scene`, `static_scene`, `silence_gap` lab streams must PASS. BLACK now needs black **and** motionless (frame difference), so dark scenes pass as `DARK_SCENE`; still-picture detection uses the same frame difference (replaces freezedetect); silence must cover 80 % of the window (`SILENT_SCENE` otherwise). Angel One `skip_s` removed. PRD BR-205/BR-301 notes (D-19, D-20).
- **2026-11-23:** Step 5a lab faults: `player_hidden`, `video_gap`, `video_only`, `audio_only`, `session_expired`. New rules: no audio decoded → AUDIO_SILENT (works on Windows); 401/403 on media/licence → SESSION_EXPIRED (one `account` incident, channels skipped); hidden video → black judged on the whole page (fixes a silent skip). `akamai-live-test` disabled (dead upstream). PRD-07 FROZEN row corrected (D-17).
- **2026-11-23:** Local live lab: inject.py runs ffmpeg as a rolling live HLS source (served to the player by page.route, no server). New faults `live_none` (must PASS) and `live_stalled` (encoder killed at first frame → LIVE_STALLED). New `tests/test_lab.py` (needs ffmpeg, ~7 s).
- **2026-11-23:** FROZEN now uses the browser's presented-frame counter (requestVideoFrameCallback, works on DRM), falling back to totalVideoFrames; ffmpeg freezedetect runs too but alone only marks `suspect: STATIC_SCENE`. 5 new tests (29).
- **2026-11-23:** Widevine DRM test stream (`kind: dash`, local Shaka Player 4.12.6 + public test licence server). Chrome now keeps component updates on (Playwright's default blocked the Widevine module) and the local player page is served over https (DRM needs a secure page). Results show `stats.drm`.
- **2026-11-23:** Retry once only for public test streams (`kind: hls`); platform pages never retry (BR-001). 3 new tests (23 total). Fault results table added.
- **2026-11-23:** PRD v2.0 and architecture (13 diagrams) saved: YuppTV context, POC scope, no retry on production (BR-001), rVFC frame counter, OCR, PRD-12 app health, PRD-13 AI layer, PRD-14 probe interface.
- **2026-11-18:** Added "Monitoring the real platform": safe login, prerequisites, coverage table, plan, open questions.
- **2026-11-18:** 22 standing rules in CLAUDE.md (records, git/PR workflow, testing, safety); added TODO.md and decisions.md.
- **2026-11-18:** Added the worklog and standing rules (log every chat; update README + CLAUDE.md after every change).
- **2026-11-18:** Pushed to GitHub; LF line endings for shell scripts.
- **2026-11-18:** Fault tests on Windows: 4/5 run, all caught.
- **2026-11-18:** POC code, CLAUDE.md and project skills created.
