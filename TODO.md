# TODO

## Now
- [ ] Dashboard audit 2026-12-04 ([docs/dashboard-audit-2026-12-04.md](docs/dashboard-audit-2026-12-04.md)), fixes waiting for OK:
  - [x] High: Active Runs shows Check live TV / Sweep next N (both aha) on every project, Test streams included (#37): bound to the project in UI, API, worker and runner (D-77)
  - [x] High: a monitor-error item loses its evidence link and reason, and its tests are saved as CLEAR (#4, #5): kept, ERROR (Could not run), no alert count (D-77)
  - [ ] Medium: a second Run now / Run selected / card Run is refused while one waits or plays (shared "Run now" monitor) (#9)
  - [ ] Medium: checks open a visible Chrome on Windows; closing it ends the run (#6)
  - [ ] Low: worker-down warning only on Active Runs (#39); raw error text on min interval (#28); catalogue says 15 s, README 20 s (#36); no false alarm on incidents (#30)
  - [ ] Decide: aha is resumed since 2026-12-03 14:53 ("ok to test"); README still says paused
  - [ ] Blocked: no Slack webhook in .env (#45); reports page not built (#49)
- [ ] D-76 search monitors: first real run on aha (Tv9 Telugu, one movie, one episode) once you OK resuming: confirm the result card selector, what cards show (type, language, episode), whether Tv9 is in search, and whether a header Subscribe button gives false NOT_ENTITLED
- [ ] D-76: alerts for a search entry that is Not found / Several results match: same 2-in-a-row rule as playback; decide if these should alert at all
- [ ] D-75 title monitors: first real run on aha (one movie, one episode, Tv9) once you OK resuming the project; check "not released yet" titles and micro dramas play as expected
- [ ] D-75: real catalogue refresh from aha (carousel + contentDetail API, browse only, records each episode's series / season ids): needs your OK for a browse run on staging
- [ ] D-75: alerts for titles use the per-title 2-in-a-row count; decide whether 50 titles may send 50 Slack alerts or one grouped one
- [ ] Backend audit 2026-12-02 (worklog entry 14), fixes waiting for OK:
  - [x] High: resuming aha needs only one POST, with no approval step: fixed, typed id + reason (D-74)
  - [ ] Medium: monitor alert settings "after N failures" / "recovery" are saved but never used (always 2, always recovery); flow items never alert
  - [ ] Medium: body-less POSTs (kill-switch resume, Run now, Abort) can be fired by any web page open in the same browser (no Origin check)
  - [ ] Medium: scheduler does not tick while a job plays: interval slots drift (seen: 1.6 min); Live TV waits behind VOD
  - [ ] Low: worker crashes if taskkill leaves the tree up >15 s (TimeoutExpired not caught); a DB error at job end leaves the job "running" until restart
  - [ ] Low: lock file left behind after an orphan is ended (harmless: owner check frees it); lock replace has a tiny two-process race
  - [ ] Low: stale `__pycache__` for removed pipeline.py / store.py; old packages/pipelines tables still in DB (drop only on your OK)
- [x] Pipeline plan approved (D-54); B2 worker + queue built (D-55)
- [x] P1 step 1: engine as flow steps, built-in Play target flow, `stats.steps` (D-56); inject.py 25/25
- [x] P1 steps 2-4: schema + validator, Action Library, flows run by the worker, step results + logs, Projects, Flow Builder, flow pages, flows in packages (D-57)
- [ ] First aha flow (e.g. Movies page shows cards, no error) as a trial run: needs your OK (one platform page load, no playback)
- [ ] aha `elements:` marked unverified in app_map.yaml (row_title) to confirm on the first aha flow
- [ ] Flow logs are stored when a run ends; live log lines while it runs come later
- [x] P2: 7-item project navigation (D-58)
- [x] P3: Automated Pipeline (D-59)
- [x] Dashboard refresh: palette, OTT Studio look, Health + Targets folded in (D-60)
- [x] Palette 2: Canvas / Mist / Cornflower / Pear / Black, solid only (D-61)
- [x] Plan v2 approved (D-62); M1: tables, backup / rollback, packages + pipelines converted into monitors
- [x] M2: monitor runner + scheduler + test selection controls what runs (D-63)
- [x] Worker restarted with M2 code (2026-12-02; it had stopped while Postgres was down)
- [ ] Remove the cron line on the VM and start the `Live TV` monitor instead (needs your OK)
- [ ] Incidents per monitor (today per target: two monitors on one target share the 2-in-a-row count)
- [x] M3: Overview = tick test cases → Run now / Schedule (Live TV + VOD intervals), schedules, recent runs, live progress (D-64, simplified on request)
- [x] M4: navigation; Test Cases vs Detection rules; Test Flows item; Monitor runs history; old links redirect; package / pipeline code removed (D-65)
- [x] Per-project pause: aha paused, test streams allowed, kill switch on top (D-68)
- [ ] **User:** OK to lift the global kill switch for test-stream verification (aha stays paused)
- [x] Cards for Test Cases / Test Flows with real numbers, journey page with 6 tabs (D-70)
- [x] Overview full monitor setup: environment, account, targets, tests, flows, playback, Live TV / VOD, alerts, run once / schedule / continuous (D-71)
- [x] Checkbox selection back on the Overview; once / daily / weekly / custom schedules with timezone and next-run preview; Duplicate (paused), Delete (history kept); Cancel / Abort on every execution; crash-safe run states (D-72, migration 007)
- [x] Real Abort / Cancel on test-stream runs, real daily / custom / interval slots, edit / duplicate / delete / pause / resume, worker crash recovery (2026-12-02, D-72/D-73)
- [x] Lock names its owner; orphaned runners ended on worker restart; stuck runner aborted after 30 min without output (D-73)
- [ ] Live TV interval fired for real: test-streams has no live target (covered by unit tests only)
- [ ] Real runs per mode on test streams (run once, schedule, continuous, pause / resume / stop, Run selected, flow run): needs the kill switch lifted
- [x] Environment and test account change what actually runs (D-69)
- [ ] inject.py full table after M2-M4 (rule 13: check.py `--tests` changed); paused today at your request, run before the push
- [x] M5: Logins & Test Accounts page (D-66)
- [ ] **User:** try Log in on aha from the Logins page once (window opens; you type the OTP)
- [x] M6: App Discovery (read-only), minimum interval editable in Project Settings (D-67)
- [ ] Drop old tables packages, executions, pipelines, pipeline_runs: only after migration + regression tests pass and you approve
- [ ] ~~P4: onboarding wizard~~ folded into plan v2 (M5, M6)
- [ ] Start the 48 h clean run (Docker/VM) alongside P1 (D-54)
- [ ] Docker: the image runs check.py only; add `worker.py` when the dashboard moves to the VM
- [x] WSL2 + Docker Desktop running; B1 on Postgres verified (244 tests, Overview 27–78 ms, API identical before/after)
- [ ] PR for `feat/backend-b1-postgres` → user reviews and merges
- [ ] Build the Docker image and run `inject.py` in Docker now that WSL2 works (mute_audio, v0.2)
- [ ] Backend B3 (users + audit), B4 (incidents + labels) per docs/backend-plan.md, each after review of the one before
- [ ] Commit the docs restructure (D-39, D-40) as its own commit after the Phase 0 commit lands on `feat/prd15-phase0`; push; PR
- [ ] **User:** install WSL2 (`wsl --install --no-distribution` in admin PowerShell) → restart → open Docker Desktop once
- [ ] Build the Docker image and run `inject.py` in Docker (proves mute_audio + DRM frames on Linux) → tag v0.2
- [x] Install GitHub CLI (`gh` 2.104.0)
- [ ] **User:** sign gh in once: `gh auth login` (GitHub.com → HTTPS → login with a web browser)
- [ ] Open the PR for `docs/rules-and-records` → user reviews and merges → tag v0.1 on main

## PRD-15 Phase 0 (2026-11-26)
- [x] P0-3 inject.py allowlist (`source: lab/test`) + test (D-35)
- [x] P0-1 stall notes in log.txt + result.json (segment asked/done/bytes, buffered end, current time, likely cause); eval scored as lab (gated) vs real world (D-36)
- [ ] (skipped for now, D-41) P0-1 run `inject.py --healthy 25` (100 clean lab runs) and `--real 10`; gate ≤ 1 false FAIL / 100
- [x] P0-2 sweep ERRORs classified (16/16 at the play button: 15 timeout at 10 s, 1 browser closed); `PLAY_WAIT_S = 20` (D-37)
- [ ] P0-2 re-run the 16 ERROR titles (`sweep.py` picks them up first) and see how many now play
- [x] P0-4 `player_api.py` (dash.js → VHS → menus → SELECTOR_BROKEN) + `app_map.yaml`; aha live = video.js VHS, 5 levels 240–1080p, no subtitles (D-38)
- [ ] P0-4 try `read_tracks()` on one aha VOD title (dash.js path untested on aha: dash.js 5 method names)
- [ ] **User → Tech Ops:** P0-5 multi-audio / subtitle / premium titles, P0-6 free account, P0-7 fixed-OTP account
- [ ] P0-8 Docker/Linux run (blocked on WSL2, see Now)

## PRD-15 build (D-41: no picture quality, faults in inject.py, no new installs)
- [x] Phase 1 code + tests in shadow mode (D-42): A1, A3, A4, B1, B2, D1, D2, C3 (`poc/checks/`)
- [ ] Phase 1 proof: one aha check with `controls: true` on a VOD title (pause/seek), and see stats.checks on the Tv9 run
- [ ] Phase 1: dashboard shows stats.checks (status, reason) on the run page
- [ ] Phase 1: A1 lab case (cookie-stripped copy of the session) needs your OK: it loads My Aha on the platform with a broken login
- [ ] Phase 1: switch a check from shadow to alerting only after its lab case passes (BR-1503)
- [ ] aha staging plays one 15-min sample for every film, so D2 "right length" FAILs every staging film (shadow only)
- [x] Phase 3 subtitles: aha format = separate WebVTT file; F1–F4 + right language in shadow mode, lab 5/5 (D-43)
- [ ] Subtitles on aha: 2 runs on Aadi Shambhala (2026-11-27): title PASS, pause/resume/seek PASS (after switching to the player's own API), subtitles not proven: the film sat paused, and the "Subtitles" menu selector (`subs_panel`) is still unverified. Needs one look with the subtitle menu open
- [ ] aha look 3 (2026-11-27, 1 playback): Continue Watching left the film paused at 8:34 even after the player's own play(); only "Go Ad-Free" and the "Telugu" language pill were visible (no "Audio & Subtitles" button); English track disabled, no subtitle file fetched. Next try: a film with no saved position (starts from 0, plays by itself), and the language pill as the menu opener
- [ ] (user 2026-11-27: leave for now) false PASS: aha "Continue Watching" opens a film paused at its saved position; the start rule (time > 0) calls that PASS although nothing played (2026-11-27, Aadi Shambhala at 8:34, paused for the whole window). Sweep PASSes checked: all 12 really played
- [x] Ads in shadow mode (D-49): checks/ads.py, ad-aware decide(), 217 tests
- [ ] Ads on aha: one episode run (`sweep.py --limit 1 --type tvEpisode`) to see how aha shows ads (on-screen class/text, ad-server requests); then fix `ad_playing` in app_map.yaml. Blocked 2026-11-30: kill switch on (runs/PAUSE, 10:55)
- [x] Ads lab: the 5 ad cases ran in inject.py 2026-12-01, all as expected (D-56 run)
- [ ] Ads on live TV: find whether aha marks ad breaks in the live stream (stream markers or ad requests); none = can't tell an ad from the programme
- [ ] Phase 3 audio: E1/E2 audio tracks + switching (lab multi-audio stream first; aha needs P0-5 titles)
- [ ] Phase 2: new inject.py faults (audio rendition 404, subtitle 404, frozen live playlist, segment 404 at seek point)
- [ ] Blocked: E3 spoken language (faster-whisper + Docker audio), A2/A5/A6 (accounts), C4 playlist probe (Tech Ops OK)

## Dashboard (D-24)
- [x] Look + navigation as the product mock; Test Cases page with honest status (2026-11-30)
- [x] Phase 1: test registry, packages, real package runs, history (2026-11-30, D-51)
- [ ] **User:** first Run now on aha from the Overview (a few tests, 1 target), then review
- [ ] Phase 2 plan: action library + test builder (docs/product-plan.md)
- [x] Read-only dashboard: 9 pages, real runs/ data, Pause/Resume, labels, tests
- [x] Platform-only view, no typed-in values (D-25)
- [ ] User reviews the look against the reference; PR `feat/dashboard`
- [ ] Step events + live screenshot from check.py (Live now page) → re-run inject.py, results must match
- [x] "Run now" button (same lock + kill switch; never on platform targets without the 2-run rule). Done 2026-11-30 as the Run a check panel (D-48): runs use --no-alert, so no Slack alert from a single run
- [ ] Playwright trace on FAIL + network summary (sanitised, no cookies)

## Tomorrow (2026-11-24)
- [ ] Fix start rule: "started" = first frame shown (pf/readyState), not currentTime > 0 (Tv9 Telugu false BUFFERING) → test first, inject.py, re-check Tv9
- [ ] Run inject.py (check.py --login changed), then commit + push the open changes on `feat/dashboard`
- [x] sweep.py: all 2,103 aha movies/episodes/trailers/shorts, one at a time, no retry, no Slack, resumable, stops on PAUSE; Catalogue page on the dashboard (2026-11-24, D-28)
- [x] First sweep run `--limit 10` (1 PASS, 9 NOT_AVAILABLE, 0 FAIL)
- [ ] **User:** review the 10 results (dashboard → Catalogue)
- [x] Tech Ops OK for the sweep (D-30). Next: `python sweep.py --limit 200 --type movie` (one batch), then user review before the next
- [x] Dashboard shows all runs with a Source badge + filter + Title column; counts = platform + sweep (2026-11-24, D-29)
- [ ] **User:** decide whether cron `check.py` should stop sending Slack DOWN alerts for public test streams (today it still alerts for them and for the control stream; dashboard and inject.py without `--alert` send nothing)
- [x] inject.py guard: allowlist `source: lab/test`; platform targets refused, `--healthy` = local lab only (2026-11-26, D-35)
- [ ] Sweep holds the lock for a whole batch, so cron live checks skip for ~95 min per 200 items: run batches outside live-monitoring hours, or later let cron checks run between items
- [ ] Sweep: FAIL path and clip cap only tested in unit tests (no real FAIL yet); check the first real FAIL's clip
- [x] Investigate healthy-set false FAILs (5 / 100): 4 real Apple CDN stalls at the 10 s segment boundary + 2 slow starts (> 15 s); not slow start as BUFFERING (2026-11-26, D-36)
- [x] Step log `log.txt` per check, shown on the dashboard (D-31)
- [x] Sweep: a refused stream fails one title after a login check, no longer stops the batch (D-32)
- [ ] Movie batch 1 (D-30): finish, report every movie by name, **user reviews** before batch 2
- [x] Re-run `inject.py` after the log-format tweak, then commit + push the D-30–D-32 work (2026-11-25, D-33 review fixes too)
- [ ] Review nits left: `scrub()` can miss a token after a `)` in a URL; `request_kind()` treats any `drm` in a path as licence; Ctrl-C writes a MONITOR_ERROR result; sweep notes can push log.txt to 201 lines

## Real platform (README "Monitoring the real platform")
- [x] **User:** platform OK confirmed (D-23): myplex staging + Manorama, OTP login
- [x] myplex-stag logged in (2026-11-23, OTP given by the user, D-26); catalogue listed: 2,320 items
- [ ] **Blocked (D-39, D-46):** 2026-11-30 retry after the user's OK still hit Akamai "Access Denied" at login (ref 18.de543f17.1796012900.b495ebd6). Manorama is blocked by Akamai; target disabled in targets.yaml. Waiting for an allowlist or stream URLs via Kondal; then re-enable, log in (D-40: user types the OTP in the browser) and set a channel page as `url`)
- [ ] **User:** send Kondal the Akamai reference above; ask whether the allowlist covers our IP and automated Chrome
  - 2026-11-25: automated Continue on the OTP page hit Akamai "Access Denied" (D-34). no runs until the allowlist/URLs arrive
- [ ] **User:** Manorama staging site URL, then Manorama discovery guide (`docs/MANORAMA_DISCOVERY_GUIDE.md`, like the aha one)
- [x] First real aha (`myplex-stag`) check: PASS (2026-11-24, after the "Continue Watching" selector fix)
- [x] aha staging app discovery: `docs/APP_DISCOVERY_GUIDE.md` (2026-11-24, D-27)
- [ ] **User:** ask the platform team for a staging title with Widevine DRM and one with 2+ audio tracks (none found; guide §11)
- [ ] Language check (PRD-03, after POC): aha "Aadi Shambhala" advertises Tamil/Kannada/Malayalam but the stream has only "Telugu Stereo"; use it as the first real test case
- [ ] aha targets: point `url` straight at `/player/...` pages (they autoplay; no play-button click needed)
- [ ] Re-run `python inject.py` (check.py has uncommitted changes; the 2026-11-24 run was stopped)
- [ ] Put the printed channel URLs in targets.yaml; add play_selector if needed; one check each
- [ ] Shared (non-personal) monitoring account before cron / 48 h run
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
- [x] Platform team OK (written, D-23)
- [ ] Non-personal account
- [ ] Add 3–5 real channels to targets.yaml (rule 18: only after the OK)
- [ ] Cron every 15 min on the VM
- [ ] Day 5: 48 h clean run, zero false alerts → tag v1.0
- [ ] 10-minute demo with live fault injection

## POC build order (user, 2026-11-23, D-13). Re-run inject.py after each step; results table in README
- [x] 1. Retry once only for test streams (`kind: hls`), never platform pages (BR-001, D-12) + test
- [x] 2. Widevine DRM test stream (Shaka / DASH-IF) via a local Shaka player; prove playback on Windows Chrome (recording proven later in Docker)
- [x] 3. requestVideoFrameCallback frame counter = primary FROZEN signal; totalVideoFrames fallback; freezedetect alone → SUSPECT, not FAIL (BR-204)
- [x] 4. Local ffmpeg live source + live_stalled fault
- [x] 5a. (done 2026-11-23, no Docker) video_gap, video_only, audio_only, player_hidden, session_expired; no-audio-decoded rule; SESSION_EXPIRED rule; hidden-video black fix
- [ ] 5b. Needs Docker: Chaos Stream Proxy faults (segment 404, slow segments). Original item: Chaos Stream Proxy (Docker) for segment 404 + delays; ffmpeg video-only, audio-only and **held-frame (FROZEN)** streams; session expired mid-playback → SESSION_EXPIRED/BLOCKED, not a channel failure
- [x] 6. Hard negatives (Angel One intro now PASSes without skip_s): dark scene, static scoreboard/graphic, intentional silence
- [x] 7. Template summary line in every alert (rule fired + key numbers), no AI
- [ ] 8. Every fault 20–30× + separate healthy set → catch rate, false alerts per 100 checks, detection time per class
- [ ] Then (unchanged): Docker, Slack, VM, 48 h run. **User is unblocking WSL/VM and the Slack webhook today.**

## Watch
- [ ] BUFFERING on healthy apple-bipbop-16x9 (eval smoke, 2026-11-23): real 2.0 s rebuffer = 10.5 % of a 19 s window > 5 % (BR-203). Decide from the step 8 numbers whether the 5 % ratio is too sensitive for 25 s windows
- [ ] silence_gap + mute_audio on Linux: prove the 80 % silence rule in Docker (only unit-tested on Windows)
- [ ] Find a working public **live** HLS stream to replace akamai-live-test (disabled, upstream 404, D-18)
- [ ] tests/test_lab.py failed once on a cold first run (then 3/3 passes); watch for flakiness
- [ ] audio_only also reports FROZEN (no frames at all); fine for now, maybe a clearer NO_VIDEO reason later
- [ ] DRM test stream start time varies 5–15 s (public licence proxy), close to the 15 s NO_START limit; watch for false NO_START
- [ ] Public stream start time varies: control took 16.45 s once on 2026-11-23 (NO_START, re-run fine) vs the 15 s limit; recheck on the VM before the 48 h run (risk for zero false alerts)
- [ ] FROZEN reached 3.0 s of 4 s during delay_segments; make sure stalls don't also show as FROZEN
- [ ] bipbop audio: make sure there's no gap ≥ 5 s that would false-alarm AUDIO_SILENT
- [x] 2026-11-30: dashboard **Run a check** panel (Check live TV / Sweep next N / Stop), D-48
- [ ] Sweep batch 2 (all types, D-47) from the dashboard, then user review
- [x] 2026-11-30: restructure (D-50): Python into poc/monitor/ package, React UI into pages/components/hooks; commands unchanged
- [ ] Update docs/APP_DISCOVERY_GUIDE.md and docs/scale.md paths to monitor/ (both had uncommitted edits during D-50, left alone)
