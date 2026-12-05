# OTT Stream Monitor

A viewer-side monitor for an OTT platform. It plays channels in real Google Chrome (with DRM), watches each one for `window_s` seconds ([targets.yaml](poc/targets.yaml)), and alerts Slack when a channel won't start, buffers, freezes, goes black, goes silent, or the live stream stops.

**Status: POC.** Public test streams and aha staging (`myplex-stag`) are checked on Windows; Docker/Linux: test streams, Widevine and all fault rows proven 2026-12-04 (D-80), aha not yet run there (see [Status](#status)). Rules for Claude Code and the map of where each fact lives: [CLAUDE.md](CLAUDE.md).

## What it checks

Rules come from PRD-02 ([docs/PRD.md](docs/PRD.md)). The numbers are the constants at the top of [poc/check.py](poc/check.py); they are named here, not copied.

| Reason | Rule |
|---|---|
| `NO_START` | no `currentTime > 0` within `START_TIMEOUT_S`, or a player / hls.js fatal error. Platform pages wait up to `PLAY_WAIT_S` for the play button |
| `BUFFERING` | time stuck > `STALL_MAX_S` while not paused, or total stall > `STALL_MAX_RATIO` of the window. Every stall is logged with buffered end + the segment it waited for (asked / done / KB) + likely cause: network or player/our side (D-36) |
| `FROZEN` | presented-frame counter (requestVideoFrameCallback; fallback totalVideoFrames) flat ≥ `FROZEN_S` while time advances. A still picture alone (frame difference) → PASS with `suspect: STATIC_SCENE`, never FAIL |
| `LIVE_STALLED` | live only: seekable end flat ≥ `LIVE_FLAT_S` |
| `BLACK` | almost all pixels black (ffmpeg `blackdetect` settings in `monitor/detection/media.py`) **and** motionless (frame difference) for ≥ `BLACK_S` inside the video rectangle (whole page if the video is hidden or tiny). Black but moving → PASS, `suspect: DARK_SCENE` (D-19) |
| `AUDIO_SILENT` | ffmpeg silencedetect (level in `monitor/detection/media.py`) covering ≥ `SILENCE_RATIO` of the judged window and ≥ `SILENCE_S` (Linux/Docker only; shorter → PASS, `suspect: SILENT_SCENE`, D-20), or no audio decoded at all for ≥ `SILENCE_S` of playback (no audio track; works everywhere) |
| `SESSION_EXPIRED` | any 401/403 on manifest, segment or licence, only for targets with a login (`auth: required`; default for `kind: page`). Wins over every other reason; recorded as the `account` incident, remaining channels skipped (BR-003) |

**Ads** (`poc/checks/ads.py`, shadow mode, D-49; limits named there): a reading is an ad while an app_map `ad_playing` element is visible. Ads `AD_GAP_S` apart or closer are one break (a pod of several ads). An ad counts as started (no `NO_START` for a long pre-roll); during a break and `AD_GRACE_S` after it the film rules (stall, frozen, live edge, audio) wait; black/silence are judged only after the last ad. The watch runs on until `CONTENT_RESUME_S` after the last ad (cap `AD_BREAK_MAX_S` + that). Results: `AD_STUCK` (break > `AD_BREAK_MAX_S`), `CONTENT_NOT_RESUMED` (film not moving `CONTENT_RESUME_S` after the break), `CONTENT_WRONG_POSITION` (mid-roll: film back more than `RESUME_TOL_S` away from where it stopped), `ADS_ON_AD_FREE_PLAN` (target `ad_free: true`); INCONCLUSIVE if the watch ends mid-ad. Ad-server requests are logged (`stats.ad_requests`). Not covered: live ads stitched into the stream with no on-screen sign.

A FAIL is retried once only for public test streams (`kind: hls` / `dash`); platform pages are never retried (BR-001, D-12). A target alerts **DOWN** after 2 failed runs in a row, with one plain-English line per reason with its number and limit (`summary()`, e.g. `Stalled 7.4 s at once (limit 3 s), 9.0 s in total`) and the evidence folder, and **RESOLVED** on the next PASS. If the control stream fails, the monitor itself is broken, so channels aren't blamed.

DRM needs two Chrome settings that `monitor/playback/browser.py` sets: Playwright's `--disable-component-update` is removed (it blocks the Widevine module: SHAKA_6001) and the local player page is https. On Windows/macOS there is no Xvfb, so check.py falls back to Playwright's video recording (video only: the silence check is skipped). The real POC runs in Docker.

## Commands

Run from `poc/`. Install once: `pip install -r requirements.txt fastapi uvicorn httpx` (Python 3.13+: latest `playwright` instead of the pin, D-7; needs Google Chrome + ffmpeg). Database (D-52): Docker Desktop (needs WSL2) + `POSTGRES_PASSWORD` and `DATABASE_URL` in `.env` (see `.env.example`).

```bash
docker compose up -d                                      # Postgres (monitors, flows, run index); once per boot, Docker Desktop running
uvicorn dashboard.api:app --host 127.0.0.1 --port 8080   # dashboard on http://127.0.0.1:8080; start it before every test run
python worker.py                                          # runs the queued runs one at a time (B2), Chrome hidden by default (D-79; HEADLESS=0 shows it); Log in still opens its window
BROWSER_REUSE=0 python worker.py                          # fallback: a new Chrome for every item (default: one Chrome per run, fresh context per item, D-78)
python flow.py --run ID                                   # one queued test-flow run (the worker starts this; same lock, pause and no-retry rules)
python backup.py                                          # full database backup -> runs/backups/ (also: --restore FILE --yes, --rollback-005 / --rollback-006 / --rollback-007 --yes)
python runmonitor.py --run ID                             # one queued monitor run (the worker starts this; items in order, stop / carry on, D-63)
python check.py --target NAME --tests freeze-detection,black-screen --no-alert   # only these tests: other optional checks are skipped (D-63)
python convert.py                                         # check: every old package / pipeline has its monitor (D-62); --apply was run once 2026-12-01
python -m pytest -q tests                                 # decision rules + lab streams (needs ffmpeg); database tests use monitor_test and are skipped if Postgres is down
HEADLESS=1 python check.py --target control-apple-bipbop --no-alert   # smoke run of one target (no audio check on Windows)
HEADLESS=1 python check.py --no-alert                     # check every target
python inject.py                                          # fault table: every row must say CAUGHT
python inject.py --repeat 20 --healthy 15                 # PRD-07 eval (~3.5 h): catch rate, false alerts, detection time -> runs/eval/
python inject.py --healthy 25 --real 10                   # 100 clean local lab runs (gated) + public test streams (not gated) (D-36)
python sweep.py --limit 10                                # catalogue sweep; resumes by itself (batch rules: CLAUDE.md Safety 5)
python check.py --login <target>                          # login (rules: CLAUDE.md Safety 7); replaces the state file only when you finish, old one kept as .bak
cd dashboard/web && npm install && npm run build && cd ../..   # build the dashboard UI (after changing web/src)

docker build -t ott-monitor-poc .
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" -v "$PWD/secrets:/app/secrets" ott-monitor-poc
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" ott-monitor-poc python inject.py
```

Docker setup: `cp .env.example .env` and add the Slack webhook or bot token. Cron on the VM (every 15 min, one stream at a time; the lock in `runs/` stops overlaps):
`*/15 * * * * cd /opt/ott-monitor/poc && docker run --rm --shm-size=1g --env-file .env -v $PWD/runs:/app/runs -v $PWD/secrets:/app/secrets ott-monitor-poc >> runs/cron.log 2>&1`

**Kill switch:** `touch runs/PAUSE` (or remove the cron line): stops every project. **Project pause** (D-68): Project Settings → Pause project stops one project (Resume needs the project id typed again and a reason, logged, D-74) (scheduler, worker, API, terminal commands); aha was resumed from the dashboard on 2026-12-03 (reason "ok to test") and is not paused now.

## Dashboard (run tests, see every run)


**Overview** (D-71): monitor cards (Run once, Start schedule / continuous, Pause, Resume, Stop, Edit, Archive) and a setup panel: environment, test account, targets, test cases, test flows, playback seconds, Live TV and VOD minutes (never under the project minimum), alerts, carry on / stop after a failure; then the run in progress and recent runs. **Test Cases / Test Flows** (D-70) are cards with search, filters, select all and Run selected, each opening its journey (steps, expected vs actual, logs, evidence, history, configuration). Navigation (D-65..D-67): Overview, Test Cases (+ Detection rules), Test Flows (+ Action Library), Run History (Runs, Monitor runs, Catalogue sweep), Issues & Logs, App Discovery (read-only app map, Seen / Unverified), Logins & Test Accounts (session saved since when; **Log in** opens a visible Chrome where you type the OTP and close the window), Project Settings (minimum interval editable, audited, never under 5 min). Packages and pipelines are gone: old links open the monitor they became.

A small website showing **every check and run**: Overview, Live now, Runs, Run detail (verdict, charts, clip, labels), Incidents, Catalogue (sweep results); monitor health sits on the Overview and targets in Project Settings (D-60). Each run carries a **Source** badge: **Platform** (aha), **Catalogue sweep**, **Test stream** (public streams) or **Fault lab** (`inject.py`). The Runs page has a Source filter and a Title column with the real name (e.g. "#Viral Prapancham"). Only Platform + Catalogue sweep runs count in Overview, Health and Incidents; test-stream and fault-lab runs are shown but never counted. "Not released yet" shows as a grey **Not available** badge, not FAIL. Live now shows whatever is running, with its source (D-29, replaces D-25). The dashboard sends no Slack messages. Same look as `monitor-dashboard-reference.html` (light glass). It reads `runs/`, `runs/eval/` and `targets.yaml`; it never reads `.env` or login files. Buttons that write: **Pause/Resume** (the existing `runs/PAUSE` kill switch), **result labels** (`runs/labels.jsonl`), and on Live now a **Run a check** panel: **Check live TV**, **Sweep next N titles** (1-200) and **Stop** (D-48); the first two only in the project that owns the catalogue target (aha), refused for every other project (D-77). These are queued (B2, D-55) and `worker.py` runs them with the same `check.py` / `sweep.py` commands as the terminal, one at a time: a second run waits its turn (a waiting run can be cancelled), the worker waits while paused or while a cron/terminal check holds the lock, and the panel says when the worker is not running. Queuing is refused while paused, for the same run twice and for a second sweep batch. It shows the last 20 output lines and the sweep's progress, and Stop ends the whole run (Chrome too) and frees the lock. All writes are logged to `runs/audit.jsonl`. The worker must stay running during a sweep (the dashboard may restart); a stopped sweep continues where it left off. Login: Logins & Test Accounts page or `--login` in a terminal (same code, D-66).


Start and build commands: [Commands](#commands). Dev mode with hot reload: run the uvicorn line, then `npm run dev` in `dashboard/web` (proxies `/api` to :8080). On the VM, set `DASHBOARD_USER` / `DASHBOARD_PASSWORD` (one admin) and/or list people in `secrets/dashboard_users.json` with a role (viewer, operator for named projects, admin); without users only this machine may connect. Changes need the dashboard's own `X-Monitor-Request` header (D-84). Each run page has a **Check log**: every step the check took (page opened, play clicked, one plain line per second, refused requests named playlist / segment / licence, verdict), from the run's `log.txt` (max 200 lines, URLs without tokens, D-31); Live now shows its last 15 lines while a check runs. Not built yet: live screenshot, Playwright traces, network summary (no HAR saved).

## Catalogue sweep (aha staging)

Plays every movie, episode, trailer and short in `runs/catalog-myplex.json` (2,103 items) once, one at a time, ~28 s each (about 95 min per 200). Same rules as the monitor; no retry, no Slack.

Command: [Commands](#commands). Batch rules (all four types, at most 200 per batch, review before the next): [CLAUDE.md](CLAUDE.md) Safety 5, D-47.

| Result | Meaning |
|---|---|
| PASS | played |
| FAIL | won't start / buffering / frozen / black / no sound (Windows: "no sound" only when no audio is decoded at all) |
| NOT_AVAILABLE | the platform shows its "not available" notice (`not_available` in app_map.yaml): not a fault |
| ERROR | the monitor broke (e.g. no play button), not the item |

Results go to `runs/sweep/results.jsonl`; items already there are skipped, so a stopped sweep continues where it left off. It stops on `runs/PAUSE`. A refused stream (401/403) fails only that title ("stream refused (403 on licence)") if My Aha still shows the plan; if My Aha can't tell (slow page) the title is ERROR and retried next run; if the saved login is logged out it stops with "re-login needed", and 3 refused titles in a row also stop it (D-32, D-33). Clips are kept only for FAIL, up to `SWEEP_CLIP_CAP_MB` (default 2000 MB); past that it warns and keeps only the screenshot. At the end it prints PASS/FAIL/NOT_AVAILABLE/ERROR by type and every failed item. The dashboard's **Catalogue** page shows the same results. ERROR items are tried again on the next batch. "Not available" only counts if playback never started (a "Coming soon" label elsewhere on the page can't hide a real FAIL).

**While a batch runs, scheduled `check.py` runs are skipped** (one stream at a time: the sweep holds `runs/.lock`), so the live channel is not monitored for those ~95 min. Run batches outside the hours you need live monitoring.

## Monitoring the real platform

The goal is to watch the platform's movies, live channels and live sports the way a subscriber does. Which platforms are cleared, and the login and load rules, are in [CLAUDE.md](CLAUDE.md) (Safety). The build plan for everything not built yet is [docs/PRD-15-validations.md](docs/PRD-15-validations.md) §7.

**Login** (D-40): `python check.py --login <target>` opens a headed Chrome and fills in the email; the operator types the OTP in that window. Only the session is saved, to the target's `state:` file in `secrets/` (git-ignored, chmod 600), and every check reuses it.

| Check | Status | Spec |
|---|---|---|
| Black screen, buffering, frozen video, live stuck | ✅ Built | PRD-02 |
| No sound | ✅ Built (silence part needs Docker) | PRD-02 |
| Login issues | 🟡 Session expired during playback detected (401/403 → `SESSION_EXPIRED`, 1 account alert). Login lifetime, plan and premium-title checks built in shadow mode (D-42); premium title waits for Tech Ops; logout / paywall / OTP login BLOCKED (accounts) | PRD-01, PRD-15 A |
| Audio languages and subtitles | 🟡 Subtitles built in shadow mode (D-43): present, loads, shows on screen, off/seek, right language; lab 5/5 caught. Audio checks to build. Picture quality is out of scope (D-41) | PRD-03, PRD-15 E/F |
| Wrong title or length, app error text, Play missing, pause/seek | 🟡 Built in shadow mode (D-42): recorded on every check, no alerts yet | PRD-04, PRD-15 B/C/D |
| Movies (on demand) | 🟡 Catalogue sweep built (`sweep.py`) | PRD-05 |

## Layout

```
CLAUDE.md                      rules for Claude Code + where each fact lives
README.md                      this file: what it checks, commands, layout, status, changelog
.github/workflows/ci.yml       CI: tests on Postgres, UI build, ruff errors, pip-audit, gitleaks, forbidden files (D-88)
TODO.md                        open tasks
decisions.md                   decision log D-1, D-2, ... (append only)
worklog/                       one file per day: every request and what was done
docs/PRD.md / PRD.html         full PRD v2.0 (PRD-00..PRD-14): read the relevant PRD before building a feature
docs/PRD-15-validations.md     PRD-15: remaining validations, test cases, build phases, load budget
docs/architecture.md           Mermaid diagrams of the full system
docs/APP_DISCOVERY_GUIDE.md    aha staging as a viewer sees it (+ docs/app-discovery/ screenshots): read before any aha check
docs/dashboard-*.md            dashboard purpose and build brief
docs/ui.md, docs/pipeline-plan.md  Automated Testing Pipeline brief and its plan (D-54; packages / pipelines parts replaced by docs/product-plan-v2.md, D-62)
docs/product-plan-v2.md        plan v2: monitors replace packages and pipelines; build steps M1-M6
.claude/skills/                project skills: run-check, fault-test, add-target, tune-detector
poc/
  check.py, sweep.py, inject.py  launchers only (the commands stay the same); the code is in monitor/ (D-50)
  monitor/                     the Python package, one job per file:
    config.py                  paths, targets.yaml loading, login file per target
    detection/rules.py         thresholds + decide() + stall notes + plain-English summary (pure; thresholds live here)
    detection/media.py         ffmpeg black / dark / still / silence measuring
    playback/browser.py        one check in real Chrome: open -> play -> sample 1 s -> record -> decide; reuse(): one Chrome per run, fresh context per item (D-78)
    flow/engine.py             flow steps (P1, D-56, D-57): action registry + step runner (in order, when, on_fail, time limit, expected vs actual, first failure blocks the rest, no retry); browser.py's PLAY_TARGET is the built-in flow
    flow/actions.py            the Action Library for user flows (pages, elements, checks, login check, controls, subtitles); names from app_map.yaml only
    flow/validate.py           test definition schema + validator (never runs anything)
    flowstore.py               projects, flows + versions, flow runs, step results, logs (Postgres)
    monitors.py                monitors: Live TV / VOD groups, scheduler tick (min interval, no catch-up), run now, pause / resume / stop (D-63)
    scheduler.py               queues due slots every 15 s on its own thread, on the planned grid (D-86)
    search.py                  search monitors (D-76): find a typed name through the app's search like a viewer, pick the one matching card (never just the first), stage codes
    titles.py                  catalogue titles a monitor can pick (D-75): playable or not, series / season groups (own ids, else code names, marked inferred), MAX_TITLES
    convert.py                 plan v2 M1: packages, pipelines and their history copied into monitors, once (D-62)
    backup.py                  database backup / restore / 005 rollback, via the Postgres container (D-62)
    playback/player_api.py     the only code that reads the platform player: dash.js -> VHS -> player menus -> SELECTOR_BROKEN (D-38)
    evidence.py, alerts.py     log.txt and token-free URLs; Slack alerts
    state.py, login.py         DOWN/RESOLVED state + one-check lock; manual login (OTP typed by a human)
    db.py                      Postgres connection + migrations (D-52)
    jobqueue.py, worker.py     job queue in Postgres + the worker that runs queued runs one at a time (B2, D-55); `python worker.py`
    runner.py, sweep.py        check every target; catalogue sweep (every movie/episode/trailer/short once, resumable via runs/sweep/results.jsonl, D-28, D-32, D-33)
    cli/                       command-line options behind the three launchers
    faults/                    streams.py (local ffmpeg lab streams), cases.py (fault hooks + FAULTS + allowlist), scoring.py (PRD-07 numbers), runner.py; fault injection + eval: 12 fault rows + 3 hard negatives (dark_scene, static_scene, silence_gap: must PASS) + 5 subtitle rows on a local subtitle lab (subs_none must PASS; codes read from stats.checks), local ffmpeg lab streams, clean baselines; writes fault.json per run; only on `source: lab/test` targets (D-35)
    checks/                    PRD-15 checks, one file per area, shadow mode (results in result.json stats.checks, never change PASS/FAIL, D-42): content.py (right title, right length), availability.py (not available vs Play missing, app error text), account.py (login state, login lifetime, plan, premium title), controls.py (pause/resume/seek, `controls: true` targets), subtitles.py (present, loads, shows, off/seek, right language; `subtitles: [langs]` targets; standard-library WebVTT/TTML reader), ads.py (ad breaks, stuck ad, film back at the right point, ads on an ad-free plan)
  app_map.yaml                 aha selectors + text patterns + player facts; code and targets.yaml never hard-code them
  targets.yaml                 what to check; control stream first. kind: hls (hls.js), dash (Shaka + Widevine), page (platform; own login file via `state:`)
  tests/                       pytest: decide() + stall notes, ffmpeg log parser, eval scoring, inject allowlist, player_api, sweep, dashboard API (no browser needed)
    dashboard/                 FastAPI backend: app.py, routes/ (runs, control, jobs, flows, monitors, accounts, project), services/ (readers over runs/, runindex.py = finished runs in Postgres, the queued/running job); writes: Pause, labels, queue/stop/cancel runs (D-24, D-29, D-48, D-55)
  dashboard/api.py             launcher for `uvicorn dashboard.api:app`
  monitor/dashboard/security.py  login, CSRF guard and per-project roles for every request (D-84)
  dashboard/web/src/           React + TypeScript (Vite) UI, same look as the reference mockup: App.tsx (shell), pages/ (one per screen), components/, hooks/, api/ (client + types), utils/, constants/, styles/
  migrations/                  numbered SQL files, applied once each on first connect (D-52); rollback/ holds the undo files
  docker-compose.yml           Postgres 17 for the monitor, 127.0.0.1 only, password from .env
  Dockerfile, entrypoint.sh    Chrome stable + Xvfb + PulseAudio null sink + ffmpeg
  .env.example                 Slack + session settings (the real .env is never committed)
  runs/                        (generated) evidence per run: log.txt (≤ 200 lines, no tokens, D-31), result/samples/shot/clip; .lock, PAUSE
```

## Status

The four POC pass criteria are in [docs/PRD.md](docs/PRD.md#poc-pass-criteria).

| Criterion | Status |
|---|---|
| 1. DRM plays, real frames | 🟡 Widevine plays and real frames are recorded on Windows Chrome (2026-11-23) and in Docker (2026-12-04, D-80); VM still to prove |
| 2. Faults caught and alerted | 🟡 All 25 rows CAUGHT in Docker incl. mute_audio (2026-12-04, D-80); Slack not configured yet |
| 3. Zero false alerts in 48 h | ⏳ not started |
| 4. Every alert has a clip | 🟡 clips saved on FAIL; Slack upload not tested yet |

### Fault results (re-run `inject.py` after every build step)

Latest full run: **2026-12-05, Windows, after the start-up stall rule (D-85): all 26 run rows CAUGHT incl. the new startup_blip (PASS) and startup_stall (BUFFERING); mute_audio skipped (needs Docker)**. Before: **2026-12-04, Docker (first time, D-80), exit 0: all 25 rows CAUGHT incl. mute_audio** (before the D-80 fixes black_stream, player_hidden and audio_only were MISSED in Docker; a 1 s start-up stall sometimes makes a clean subtitle-lab row BUFFERING there, see TODO). Earlier: 2026-12-04, after one Chrome per run (D-78), Windows, exit 0: all 24 run rows CAUGHT, mute_audio skipped (before: 2026-12-01, after the engine became flow steps (D-56): all 25 rows CAUGHT) (the 14 below + 5 subtitle + 5 ad lab rows + clean; mute_audio skipped, needs Docker). First run of the 5 ad lab cases: all as expected (pre-roll pod and mid-roll PASS; AD_STUCK, CONTENT_NOT_RESUMED, CONTENT_WRONG_POSITION caught in shadow checks).

| Fault (expected result: `fault-test` skill) | Got |
|---|---|
| none (clean) | PASS ✅ |
| block_playlist | NO_START ✅ |
| delay_segments | BUFFERING ✅ |
| mute_audio | AUDIO_SILENT ✅ (Docker) |
| black_stream | BLACK ✅ |
| player_hidden | BLACK ✅ |
| live_none (lab) | PASS ✅ |
| live_stalled (lab) | LIVE_STALLED ✅ (+ BUFFERING) |
| video_gap (lab) | BUFFERING ✅ |
| video_only (lab) | AUDIO_SILENT ✅ |
| audio_only (lab) | BLACK ✅ (+ FROZEN) |
| session_expired (lab) | SESSION_EXPIRED ✅ |
| dark_scene (hard negative) | PASS ✅ (`DARK_SCENE`) |
| static_scene (hard negative) | PASS ✅ (`STATIC_SCENE`) |
| silence_gap (hard negative) | PASS ✅ (Docker) |
| startup_blip (hard negative) | PASS ✅ (2 s start-up stall, D-85) |
| startup_stall (lab) | BUFFERING ✅ (4 s at start-up) |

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
| 2026-12-04 | Docker image (D-80) | 25/25 | first Docker run; mute_audio proven; black / dark / still fixed for ffmpeg 6.1 and Chrome's bar |

## Contributing

Git, test and review rules: [CLAUDE.md](CLAUDE.md).

## Changelog
- **2026-12-05:** **A short hiccup right after the picture starts is no longer BUFFERING** (D-85). Stalls in the first 5 s after the first frame fail only when they last over 3 s (one or together); the 5 % rule now counts mid-playback time only. A real start-up stall is still caught and the alert says "at start-up". Re-judged 1,064 saved runs: 9 aha runs with a single 1-2 s start-up stall change from FAIL to PASS, none newly fail. Two new fault rows: `startup_blip` (PASS) and `startup_stall` (BUFFERING); inject.py 26/26 CAUGHT.
- **2026-12-05:** **CI** (D-88): every push and pull request runs the tests on a real Postgres, builds the dashboard UI, checks for real code errors (ruff), known-vulnerable packages (pip-audit), leaked secrets (gitleaks) and files that must never be committed. `.github/workflows/ci.yml`.
- **2026-12-05:** Small fixes (audit #28, #36): a refused form value now says what is wrong in plain words ("Minimum interval (minutes) must be at least 5") instead of the raw validator text; the Catalogue page shows the real play time per title (20 s, from `sweep.WINDOW_S`) instead of a fixed 15 s. tests/test_plain_errors.py (2).
- **2026-12-05:** **Failing test flows now alert** (D-87). A flow in a monitor counts failures like a check: DOWN after the monitor's "after N failures", RESOLVED when it passes again, silent when alerts are off. Each project, environment, flow and target has its own count; our own crash is a monitor error, not DOWN. tests/test_flow_alerts.py (4).
- **2026-12-05:** **Scheduled runs keep time** (D-86). The scheduler now runs on its own (a thread in worker.py, or `python -m monitor.scheduler`), so a slot is queued on time even while a long check plays. Slots stay on their planned grid (no drift), a slot waits for the previous run of its group and then runs once, and slots missed while the monitor was down are skipped, never caught up. Each run records its planned and queued time (migration 008). tests/test_scheduler.py (9).
- **2026-12-05:** **Only the dashboard itself, and only allowed people, can change things** (D-84). Another website open in the same browser can no longer press Run, Resume, Retry or Abort. On a VM every request needs a login; people can be viewers (look only), operators (their own projects) or admins (everything, incl. the kill switch). Users: `DASHBOARD_USER` / `DASHBOARD_PASSWORD` in .env, or `secrets/dashboard_users.json` (hash a password with `python -m monitor.dashboard.security`). tests/test_security.py (8).
- **2026-12-05:** **Review fixes for PRs #2-#5** (D-83). The worker no longer crashes on Stop or Abort and never leaves a job "running" with nothing behind it. Pausing a monitor no longer aborts a run that has just started. An expired login blocks the items after it and is one account incident, not a title failure. A dashboard check with alerts off no longer hides the next DOWN alert. Smaller: list-valued `play_selector`, a run folder deleted mid-read, a failed window close. tests/test_review_fixes.py (6); inject.py 24/24 CAUGHT.
- **2026-12-04:** **Review fixes for Phase 1 + 2** (D-81). An ad-hoc run keeps its own environment, account, length and alert rules; the shared "Run now" holder no longer shows as a card and its name is reserved. Crash and step error texts lose their query strings before they are stored (Safety 8). Our browser failing N checks in a row now sends one maintainer alert (never a DOWN). A failed live-view link no longer stops a check. tests +5.
- **2026-12-04:** **The Docker image builds and catches black screens** (D-80). First Docker run: the image did not build (no `playwright` command before pip, pydantic missing) and, once built, black, dark and frozen picture were never detected (ffmpeg 6.1 log without filter names; Chrome's 85-px bar pushed the page below the 720-px virtual screen). Fixed: one ffmpeg pass per picture detector, a 1280x1024 virtual screen recorded whole. inject.py in Docker: all 25 rows CAUGHT incl. mute_audio. One Chrome per run (D-78) in Docker: no window or sound carried into the next item, restarts every 20 items, 45-item run with flat memory and item time. Merged with Phase 1+2 (D-77, D-79). tests/test_decide.py +1.
- **2026-12-04:** **Runs queue up, flows show their steps live, alert settings work** (D-79, dashboard audit Phase 2). Run selected and a card's Run can be pressed again while a run waits or plays: each waits its turn, one stream at a time. A test flow run shows each step as Passed, Running or Waiting and its log while it plays. A monitor's *alert after N failures* and *recovery message* settings now work. The worker hides Chrome unless `HEADLESS=0` (a visible window closed by hand ended checks). Every page shows *Database down* or *Worker stopped* in the top bar. Failed flow items name the failed step. tests/test_phase2.py (10). Verified on test streams and a local mock OTT site: 5 typed names searched one after another, each with its own result and evidence.
- **2026-12-04:** **One Chrome per run, a fresh context per item** (D-78). Monitor runs, scheduled checks and the sweep keep Chrome open between items instead of starting it for every item; each item still starts clean (its own cookies, storage, window, login, video and run folder). A new Chrome starts after a crash (that item stays *Could not run*, no retry), when a window of the last item is still open, and every 20 items (`BROWSER_RESTART_EVERY`). `BROWSER_REUSE=0` brings back the old way. Single checks, fault runs and test flows are unchanged. Proven on test streams (incl. Widevine), a killed Chrome, and two aha Tv9 Telugu checks; not yet in Docker. tests/test_browser_reuse.py (9).
- **2026-12-04:** **Runs stay in their own project; a crash of our browser is never a pass** (D-77, dashboard audit Phase 1). Check live TV and Sweep next N show only in the project that owns the catalogue (aha) and the API, worker and monitor runner refuse them, or any item of another project, everywhere else. When our Chrome crashes or closes, the item says *Could not run* with the step and the error and keeps its evidence link; its tests show *Could not run* (not *No problem found*), stay out of the rate, and never count towards a DOWN alert; a run with only such errors is *Could not run*, not *Failed*. Failed checks and flows now say why in the run list. tests/test_phase1_safety.py (20).
- **2026-12-03:** **Monitors find content by search, like a viewer** (D-76). New monitor → What: paste names one per line, then set each row's type, language, season or episode, or remove it. Every round each name is searched for in the app from its home page (saved login, no content URLs), the one matching result is opened and played, and the selected tests run. Same-named results stop as *Several results match* until a hint tells them apart; nothing is picked just because it is first. Each failure says where it stopped: Search failed, Not found in search, Several results match, Not available, Needs a subscription, Could not open it, Login expired, Playback failed (tests Not run before playback). Run page: each name's last 10 results, what search picked and how (search or Live TV section). Selectors in app_map.yaml `search:` (result card and Live TV link unverified on aha). Old catalogue-title monitors still run. tests/test_search.py (27); fake-site browser run 10/10. Not yet run on aha (project paused).
- **2026-12-03:** **Pick channels and titles in a monitor and keep checking them** (D-75). New monitor → What → *Channels and titles*: all 2,320 aha titles from `runs/catalog-myplex.json` (discovery time shown, Reload re-reads the file), search, tabs (Live TV, Movies, Series, Episodes, Trailers, Shorts, Other) with counts, select all shown, clear all, show selected only, pages of 50. A series or season is never played itself: *Add episodes* picks its episodes (906 of 1,340 episodes are linked by code name and say so; the rest can be picked one by one). Saved as `title` items by stable id; the API refuses unknown, unplayable or duplicate ids, tests that apply to none, and more than `MONITOR_MAX_TITLES` (50) titles. Every round plays every title again (never skipped as "already checked", unlike the sweep), one at a time, no retry; a Live TV channel follows the Live TV interval. Tests have an `only: live / vod` flag: a Live-TV-only test on a movie is **Not applicable**, never Failed. The editor shows content × tests and the time per round before saving, and warns when a round is longer than the gap. Runs show done / left / passed / failed, what is playing now with its tests and step, and the next run; the run page has each title's last 10 results with evidence. An expired login blocks the remaining titles (BR-003); the runner keeps the lock fresh on long rounds. `POST /api/projects/{p}/content/reload`, `GET /api/projects/{p}/content`, `GET /api/monitors/{id}/titles`. tests/test_titles.py (19). Not yet run against aha (project paused).
- **2026-12-02:** Resuming a project now needs its id typed again and a reason (D-74), checked by the API, logged in `runs/audit.jsonl`; pausing is still one click. From the backend audit (worklog 2026-12-02 #14), which also verified cancel, abort, worker crash and reboot recovery live on public test streams.
- **2026-12-02:** No stale lock, orphan or stuck run can block the queue (D-73). The lock (`runs/.lock`) names its owner (process id + start time): it is held exactly while that process runs, however long, and free the moment it ends, so a long sweep never loses it and a crashed check never blocks. A restarted worker ends the runner of a cut-off job, with its own Chrome only, when both process id and start time match (never another program, never your own Chrome); the job shows Aborted "interrupted". A runner with no output for 30 min is aborted as stuck. Proven live on public test streams: worker killed mid-run, restart ended the orphan, 0 automation Chrome left, next run passed 30 s later. tests/test_orphans.py (6).
- **2026-12-02:** Scheduling and stopping runs (D-72). The Overview has the checkbox list back (tests and flows, Select all) with **Run now** and **Schedule…**; Schedule opens the full setup with your picks filled in. Schedules can be **every N minutes** (Live TV and VOD each keep their own frequency), **one time**, **daily**, **weekly** or **custom** (chosen days, several times a day), each in a timezone; the next three run times are shown before saving. Each schedule has Run now / Pause / Resume / Edit / **Duplicate** (made paused) / **Delete** (hidden, its runs and evidence stay). Every run shown on the Overview, Test Cases, Test Flows (flow and flow-run pages) and Run History has **Cancel** (waiting) or **Abort** (running): it reads *Aborting…* until the worker has closed Chrome and freed the lock, then *Aborted*; finished items keep their results, the item playing is Aborted, the rest Cancelled, and the schedule carries on. A run cut off by a worker crash or restart is marked Aborted ("interrupted"), never left Running, never re-run. No overlap: a schedule never queues a group that is still waiting or running, Run now refuses while any run of it waits, and a slot missed while the worker was down runs once, not in a burst. Migration 007 (backup first; rollback `backup.py --rollback-007 --yes`). tests/test_schedule.py (18).
- **2026-12-02:** Overview is the full monitor setup again (D-71): environment, account, targets, tests, flows, playback, Live TV / VOD minutes, alerts; Run once, Schedule, Continuous, Pause, Resume, Stop. The worker now runs Chrome hidden (`HEADLESS=1`).
- **2026-12-02:** Test Cases and Test Flows are cards (D-70): search, filters, select all, Run selected; real numbers from this project's runs ("No problem found" % for built-in tests, pass rate for flows, last 10 results). Clicking a card opens its journey: every step in order with expected vs actual, duration, status and failure reason, plus Execution Logs, Evidence, Run History and Configuration; Run, Edit, Duplicate (a built-in test becomes an editable flow). tests/test_catalog.py (6).
- **2026-12-02:** Environment and test account now change what runs (D-69): targets have `env:` in targets.yaml; a monitor only runs targets of its environment (and none in a blocked one), and checks and flows log in with the chosen account's session file; a missing login is reported, never swapped for another. tests/test_env_account.py (8).
- **2026-12-02:** Per-project pause (D-68): aha is paused; public test streams may run. Checked in the scheduler, worker, API, monitor runner and terminal commands; an unknown pause state counts as paused. The global kill switch still stops everything. Migration 006 (rollback: `backup.py --rollback-006 --yes`). tests/test_project_pause.py (8).
- **2026-12-02:** Plan v2 M5 + M6 (D-66, D-67): **Logins & Test Accounts** page (session saved and since when; Log in opens a visible Chrome through the worker, you type the OTP there and close the window), **App Discovery** page (read-only app map: pages, elements, player facts, Seen / Unverified), **Project Settings** minimum interval editable (audited, never under 5 min). Tests no longer see the real kill switch. tests/test_accounts.py (7), tests/test_project_settings.py (3).
- **2026-12-02:** Plan v2 M3 + M4 (D-64, D-65): the **Overview is now one simple screen**: tick test cases, **Run now** or **Schedule** (Live TV and VOD each with their own interval), then see schedules (pause / resume / remove each) and recent runs. Monitor API (`routes/monitors.py`) checks every rule again: targets of the project only, runnable tests only, published flows of the project only, catalogue 1-200, never under the minimum interval, nothing while paused or on a blocked project, never two runs of one monitor waiting. **Packages and Pipelines removed** front and back (routes, worker job kinds, `pipeline.py`, `store.py`, 5 pages and components); the old tables and their converted history stay until you approve dropping them; old `#package/N` / `#pipeline/N` links open the converted monitor. Test Cases split into runnable Test Cases and read-only Detection rules; Test Flows got their own menu item; Run History has a Monitor runs tab. Real runs on test streams: Run now with 33 tests PASSED; a monitor with a failing flow set to stop gave PASSED, FAILED, BLOCKED, BLOCKED. tests/test_monitor_api.py (19).
- **2026-12-01:** Plan v2 M2 (D-63): **monitors run and schedule themselves.** `worker.py` now also schedules: every running monitor queues its Live TV items and its VOD items at their own interval, never closer than the project's minimum (15 min), never twice at once, and a slot missed while the worker was down is skipped, not caught up. A catalogue sweep in a monitor runs only by hand (200, then review). Pause / stop a monitor cancels its waiting runs; the global Pause still holds everything. `python runmonitor.py --run ID` runs a monitor's items in order: an item set to stop blocks the rest (Blocked), carry on keeps going. **Selected tests decide what runs:** the optional checks (title, length, app error, subtitles, pause/seek) of unselected tests are skipped, the ffmpeg picture/sound pass is skipped when no black / freeze / silence test is selected, and a problem no selected test owns does not fail or alert (an expired login always does). Every check keeps its run folder (evidence, log) and each selected test its own result; each flow its flow run (steps, logs, screenshots). With no selection, checks run exactly as before. Restart `python worker.py` once to load this.
- **2026-12-01:** Plan v2 M1 (D-62): new tables for organizations, environments, test accounts (no secrets: a session file name only), monitors and monitor runs; projects get an organization and a minimum interval (15 min). The 10 packages, 1 pipeline and their 6 runs were copied into 12 monitors (plus the 15-min aha check as a stopped scheduled monitor); old tables unchanged. `python backup.py` (backup, restore, rollback) and `python convert.py` (dry run / apply). Backups in runs/backups/. Nothing changes on screen yet. 312 tests pass.
- **2026-12-01:** New palette (D-61): only Canvas, Mist, Cornflower, Pear and Black, solid fills (no gradients), rounded pill buttons and badges, Inter font. Pass = Cornflower, warning = Pear, failure = Black, each still with its icon and word.
- **2026-12-01:** Dashboard refresh (D-60): new colours (white pages, blue #4D6080 sidebar, cream #E9D9CA highlights, orange #F4721E buttons with dark text for contrast), look taken from the OTT Studio mock (breadcrumbs, project switcher in the sidebar, nav icons, stat cards, dark log panel). Fewer pages: Monitor health is now a row of cards on the Overview, Targets is a table in Project Settings, the unused "planned page" is gone (18 pages -> 15). Device picker kept. The word "POC" is gone from the UI; the top bar shows the project's environment. Real data only; 306 tests pass.
- **2026-12-01:** P3 (D-59): **Automated Pipeline**: stages of published flows and packages linked by "after", stop or carry on after a failure, a diagram drawn from the saved definition, run through the queue one stream at a time, progress per stage, a stage after a stopped failure is Blocked. Real run on test streams: launch passed, the failure stage failed, its follower was blocked, the independent branch still ran and passed. 306 tests pass.
- **2026-12-01:** P2 (D-58): the sidebar is now All projects + 7 items inside the chosen project (Overview, Test Packages, Test Cases, Automated Pipeline, Run History, Issues & Logs, Project Settings); older pages are tabs under them; Run History and Issues show only the chosen project's runs; new read-only Project Settings page.
- **2026-12-01:** P1 done (D-57): test flows made in the dashboard. **Projects** landing page (aha, Test streams, ManoramaMAX blocked), **Action Library** (16 actions), **Flow Builder** (steps, parameters from app-map names, checks, on-fail, run-only-if, time limits, reorder), validate -> trial run -> publish -> run or add to a package. Each run shows every step's expected vs actual, the step that failed, blocked steps, a screenshot of the failure and a log with categories, search and download. Flows run through the same engine as check.py (`flow.py`, started by the worker). Real runs on test streams: a passing flow (start 4.3 s, pause/resume/seek), a failing one (step 2 over its 3 s limit, 2 steps blocked, screenshot), and a package mixing a built-in check with a flow. 291 tests pass.
- **2026-12-01:** P1 step 1 (D-56): the check engine now runs as flow steps (`monitor/flow/engine.py`). check.py's playback is the built-in flow of 6 actions (open app, close popups, start playback, watch, shadow checks, screenshot), same code and order; every result.json gets `stats.steps` (one row per step). No verdict change: `inject.py` 25/25 CAUGHT, 261 tests pass.
- **2026-12-01:** Backend B2 (D-55): Postgres job queue + `python worker.py`. The Run panel and package runs now queue: a second run waits instead of being refused, waiting runs can be cancelled, Stop goes through the worker, and a dashboard restart loses nothing. Same commands, still one stream at a time, no automatic re-run. Pipeline plan for the ui.md brief approved (D-54, docs/pipeline-plan.md). 256 tests pass.
- **2026-12-01:** Backend B1 (D-52): Postgres 17 in Docker (`docker compose up -d`, driver `psycopg`). Packages and package runs move from SQLite `runs/monitor.db` (copied once, ids kept). New run index: each finished run folder becomes one row once it has settled (5 min), so Overview reads one table instead of every folder; folders stay the evidence, deleted folders leave the index, and without Postgres the dashboard reads the folders as before. One database connection per server thread; targets.yaml / app_map.yaml parsed again only when they change. **Overview 1.40 s → 27–78 ms** (first poll after start copies the 608 old runs once, ~18 s). Before/after API compare on real data: 592 runs, packages, executions, sweep identical. Engine, rules and `inject.py` unchanged. Tests use their own `monitor_test` database. 244 tests pass.
- **2026-11-30:** Product Phase 1 (D-51): test registry (`monitor/registry.py`, 47 tests, honest status + result codes, `GET /api/tests`); **Test Packages** (`runs/monitor.db`, SQLite): create, edit, duplicate, archive, run all / selected tests / selected targets, run history with each test's result; 7 ready-made packages. A package run is `check.py --target ... --no-alert` through the dashboard's one job slot. Workspace pickers (Aha; ManoramaMAX and TV/phone devices disabled). First real package run: Apple test stream PASS, 6 tests no problem found. 235 tests pass.
- **2026-11-30:** Dashboard theme: navy sidebar (#0B1F3A), navy accent, IBM Plex Sans / Mono, flat 8 px cards, square badges, no hover lift or gradients; sentence-case table headers. Look only.
- **2026-11-30:** Dashboard look and navigation follow the product mock ([docs/Dashboard.md](docs/Dashboard.md), plan in [docs/product-plan.md](docs/product-plan.md)): dark grouped sidebar (Overview, Test Studio, Journeys, Content Monitoring, Execution Center, Incidents, Intelligence, Administration), purple accent, workspace bar. Existing pages kept with the same links. New **Test Cases** page: the mock's 47 tests with their honest status (19 built, 5 shadow, 9 partly built, 14 not built or not possible). Pages not built yet are marked "soon" and say which phase builds them; they show no numbers. Frontend only, 218 tests pass.
- **2026-11-30:** Restructure, no behaviour change (D-50): Python code moved into the `poc/monitor/` package (config, detection, playback, checks, faults, dashboard, cli; one job per file); `check.py`, `sweep.py`, `inject.py` and `dashboard/api.py` stay as launchers so every command is the same. React UI split into pages/, components/, hooks/, api/, utils/. All 217 tests pass; all 8 dashboard pages render the same HTML before and after; Dockerfile now copies the whole package (it missed player_api.py, checks/ and sweep.py before).
- **2026-11-30:** Ads (D-49), shadow mode, test-first: `checks/ads.py` + ad-aware `decide()` (an ad is not NO_START / BUFFERING / FROZEN / BLACK), longer watch while an ad plays, ad-server requests logged; 5 fake-ad lab cases in inject.py (not run yet: the user chose to check on aha directly). 217 tests pass. The ad selector is unverified on aha.
- **2026-11-30:** Dashboard **Run a check** panel on Live now: Check live TV, Sweep next N titles (max 200), Stop; same commands as the terminal, one at a time, audited (D-48). First dashboard-started aha live check PASS (start 12.0 s, 0 s stall, audio 254 KB); Stop tested on a real 1-title sweep (lock freed, no Chrome left). Catalogue sweep now covers all four types, still 200 per batch (D-47). 193 tests pass.
- **2026-11-27:** Subtitles (D-43): `checks/subtitles.py` reads the subtitle file the app downloads (WebVTT / TTML, no new package), checks it is there, loads, shows on screen in time, turns off, follows a seek, and is in the right script for its language. Lab: inject.py subtitle stream + 4 faults, all caught.

- **2026-11-27:** PRD-15 phase 1 (D-42): new `poc/checks/` (title, length, availability, app error, login lifetime, plan, premium title, pause/resume/seek). They run inside every check in shadow mode: results go to `stats.checks` and the log, verdicts and alerts are unchanged.
- **2026-11-27:** PRD-15 scope (D-41): picture quality removed (TC-C1, TC-C2, BR-209). Lab faults stay in inject.py (no chaos-proxy), subtitles read without new packages (format checked on aha first).
- **2026-11-26:** Docs restructure (D-39): CLAUDE.md is now a short map of rules + where each fact lives (152 → 78 lines). PRD, PRD-15, architecture and dashboard briefs moved to `docs/`; old root `app-discovery-guide.md` deleted. Thresholds are named, not copied; aha selectors only in `app_map.yaml` (targets.yaml `play_selector: play_button` is looked up there). Manorama disabled in targets.yaml (blocked by Akamai). Login: the operator types the OTP in the browser, never in chat (D-40).
- **2026-11-26:** PRD-15 Phase 0. inject.py runs only on targets marked `source: lab/test`; platform targets are refused (D-35). Every stall now logs the video time, buffered end and the segment request the player waited for (asked / done / KB) with a likely cause; the eval scores the local lab stream (gated) apart from public test streams (`--real`, not gated) (D-36). Play-button wait 20 s (`PLAY_WAIT_S`, D-37). New `player_api.py` + `app_map.yaml` (aha live = video.js VHS, 5 levels 240–1080p) (D-38).
- **2026-11-25:** Review fixes (D-33): a sweep can no longer get stuck on 3 blocked titles in a row; a slow My Aha page is "can't tell" (ERROR, retried), not "logged out"; a sweep ERROR no longer crashes the dashboard (shown as Monitor error); a sweep result only relabels its own run. 131 tests pass; inject.py 14/14 (clean row 3/3 PASS on re-run after one network stall). PR #1 merged into `main`.
- **2026-11-24:** Every check writes a step log `log.txt` (≤ 200 lines, URLs without tokens; a crash is logged too) shown as **Check log** on the dashboard (D-31). Sweep: one title's refused stream is a FAIL naming the request (playlist / segment / licence) after a My Aha login check, not a stop; logged out or 3 refused in a row stops (D-32). 129 tests pass; inject.py 14/14 CAUGHT.
- **2026-11-24:** Review fixes before push: `--login` saves to a temp file and replaces the session file only at the end (old one kept as `.bak`), so a half-done login never wipes a good session and closing the window before Enter no longer crashes; sweep retries ERROR items and only calls an item "not available" if playback never started; dashboard: login-expired (BLOCKED) runs never open a channel incident, "Not available" runs show a neutral detail page. 114 tests pass.
- **2026-11-24:** Dashboard shows **all** runs with a Source badge (Platform / Catalogue sweep / Test stream / Fault lab), a Source filter and a Title column on Runs; counts (Overview, Health, Incidents) use Platform + sweep only; sweep "not released yet" = grey Not available; Live now shows any source. `inject.py` now writes `fault.json` into each fault run so the dashboard can tell it apart (older browser-side fault runs show as Test stream). aha target gets `title:`. 112 tests pass. D-29 replaces D-25.
- **2026-11-24:** Catalogue sweep `poc/sweep.py` + dashboard **Catalogue** page (`GET /api/sweep`): one item at a time, 20 s window, PASS / FAIL / NOT_AVAILABLE / ERROR, resumable, clips only for FAIL under a disk cap, summary by type. First run `--limit 10`: 1 PASS, 9 NOT_AVAILABLE, 0 FAIL. 7 new tests (110 pass). D-28.
- **2026-11-24:** `docs/APP_DISCOVERY_GUIDE.md`: aha staging explored by hand in real Chrome (read-only): site map, selectors, player (video.js + dash.js 5.1.1), audio/subtitle tracks, measured start times, error texts, what was not verified. Found: advertised audio languages differ from the stream; staging VOD uses a non-DRM sample stream. D-27.
- **2026-11-24:** aha (`myplex-stag`) play button now matches "Start Watching" or "Continue Watching" (the label changes after a first view). First real aha check: PASS (start 5.5 s, no black, no stall, audio decoded).
- **2026-11-23:** Dashboard shows only platform targets (`kind: page`) and their runs; test streams, fault-lab runs, the Fault lab and Design spec pages and all typed-in text removed (D-25). `--login` started without a terminal pre-fills `LOGIN_EMAIL`, saves the session every 2 s and stops when the browser window is closed (the OTP is still typed by hand).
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
