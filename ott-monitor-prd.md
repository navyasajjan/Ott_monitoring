# OTT Stream Monitor — PRDs & Implementation Plan

Viewer-side automated monitoring for movies, live TV channels and live sports, using **one subscription (user-level) account**. Stack: Playwright + Chrome + ffmpeg + AI + OpenQoE (Grafana).

**Contents**
- [0. Is the process right?](#0-is-the-process-right)
- [PRD-00 · Master PRD](#prd-00--master-prd--viewer-side-stream-monitor)
- [PRD-01 · Auth, OTP & Session](#prd-01--auth-otp--session-monitor)
- [PRD-02 · Playback Health & Live](#prd-02--playback-health--live-stream-probe)
- [PRD-03 · Audio & Subtitles](#prd-03--audio-languages--subtitle-verification)
- [PRD-04 · Content Correctness (AI)](#prd-04--content-correctness--wrong-title--channel--match)
- [PRD-05 · Catalog Sweep](#prd-05--catalog-sweep-movies--vod)
- [PRD-06 · Evidence, Alerts, Dashboard](#prd-06--evidence-alerting--dashboard)
- [PRD-07 · Evaluation Harness](#prd-07--evaluation-harness--detector-qa)
- [PRD-08 · QoE Telemetry via OpenQoE Injection](#prd-08--qoe-telemetry-via-openqoe-injection)
- [PRD-09 · Operational Hardening (Senior Design Review)](#prd-09--operational-hardening-senior-design-review)
- [PRD-10 · Tiered Probing & Load Budget](#prd-10--tiered-probing--load-budget)
- [PRD-11 · Credentials & Account Management](#prd-11--credentials--account-management)
- [Stack](#stack)
- [Implementation Plan](#implementation-plan)
- [Skills](#skills)

---

## 0. Is the process right?

The direction is right, but the order isn't. Fix these four things before writing code.

| # | Problem | Why it matters | Fix |
|---|---|---|---|
| 1 | **PRDs come before a feasibility spike** | Three unknowns can kill the design: (a) whether Widevine plays in Chrome on a Linux VM, (b) whether ffmpeg screen capture records DRM video or black frames, (c) whether bot detection or OTP blocks a cloud VM. | **Phase 0: a 2-day spike first.** These PRDs are drafts until it passes. |
| 2 | **Approval treated as optional** | Without a whitelisted, analytics-excluded account, the account gets flagged or locked and viewership numbers get polluted. | Written sign-off is a **Phase 0 exit gate**. |
| 3 | **Evaluation planned after building** | Without labelled good and broken streams you can't tell if a detector works. Teams ignore noisy alerts. | **Build PRD-07 in Week 2, before the AI detectors.** |
| 4 | **"Evaluation skills" ≠ evaluation** | A skill can encode a rubric and QA procedure, but it can't tell you whether detectors are accurate. Only labelled data can. | Upload evaluation skills for the rubric and procedure. The core is still the **golden dataset + metrics** (PRD-07). |

### Corrected process
1. **Phase 0 (Day 1–2):** spike + approval request + ask whether they already use Conviva/NPAW/Mux.
2. **Lock the PRDs** using what the spike found.
3. **Week 1:** Auth (PRD-01) + basic playback probe (PRD-02) + alerts (PRD-06).
4. **Week 2:** Eval harness (PRD-07) + full playback/live + OpenQoE injection (PRD-08).
5. **Week 3:** Audio/subtitles (PRD-03) + AI content checks (PRD-04). Each one only goes live after passing eval.
6. **Week 4:** Catalog sweep (PRD-05), threshold tuning, handover.

### Assumptions (change these if wrong)
- The web player is the target; the mobile and TV apps are out of scope for v1.
- Content is Widevine DRM over HLS or DASH.
- The plan allows ≥ 2 concurrent screens; the monitor uses at most `screens − 1`.
- One VM in an Indian cloud region; around 30 priority channels + a full movie catalog.
- Login is OTP-based (phone or email); a saved session lasts ≥ 24 h.

---

## PRD-00 · Master PRD — Viewer-Side Stream Monitor

`Owner: Yuktha` · `Status: Draft until Phase 0 spike passes`

### 📋 Feature Overview
```
Feature Name: OTT Viewer-Side Stream Monitor
Feature Type: Scheduled workflow + alerting
Trigger:      cron schedule per target (channel / title / live event)
Summary:      Automatically plays content as a real subscriber would, detects
              playback, audio, subtitle, auth and content-correctness failures,
              captures evidence, records QoE telemetry, and alerts the team
              before users complain.
```

### Problem
Nobody knows a channel is black, silent, stuck or showing the wrong match until users complain or someone checks by hand. Manual checking doesn't scale.

### Goals & success metrics
| Goal | Metric | Target |
|---|---|---|
| Detect outages fast | Failure start → alert (p95) | ≤ 15 min for priority channels |
| Alerts are trusted | False alerts per day | ≤ 1 (precision ≥ 95%) |
| Real issues aren't missed | Recall on PRD-07 golden set, per class | ≥ 90% |
| Coverage | Priority channels checked / interval | 30 channels every 10 min |
| Actionable evidence | Alerts with clip + HAR + screenshot | 100% |
| QoE trends visible | Targets reporting TTFF / rebuffer / bitrate to Grafana | 100% of checked targets |

### Non-goals (v1)
- Root-cause analysis (no access to the encoder, CDN or DRM server)
- Mobile and TV apps
- Testing from multiple regions or ISPs
- Load testing
- Replacing real-user telemetry (see PRD-08 §"Phase 2 proposal")

### 👥 Actors & Roles
```
Role: Monitor (system)
- Can:    log in with the dedicated account, play content, record, store results,
          emit QoE telemetry, send alerts
- Cannot: use more than (plan_screens - 1) concurrent streams; run while the account is locked
Role: On-call / Ops viewer
- Can:    receive alerts, view Grafana dashboards + evidence, acknowledge, mute a target
- Cannot: edit detector thresholds (config change via PR only)
Role: Maintainer (Yuktha)
- Can:    edit targets.yaml and thresholds, run eval, rotate credentials
```

### 🔄 Incident State Machine (every target)
```
States: OK, SUSPECT, DOWN, RECOVERING, MUTED
Initial: OK      Terminal: none (long-lived per target)

OK → SUSPECT        Trigger: check FAIL (after 1 immediate retry also FAILs)
                    Side effects: store run + evidence, no alert
SUSPECT → OK        Trigger: next scheduled check PASS
SUSPECT → DOWN      Trigger: 2nd consecutive FAIL
                    Side effects: open incident, send DOWN alert with evidence
DOWN → DOWN         Trigger: FAIL → re-alert only every 60 min
DOWN → RECOVERING   Trigger: PASS
RECOVERING → OK     Trigger: 2nd consecutive PASS → close incident, RESOLVED alert with duration
RECOVERING → DOWN   Trigger: FAIL → incident stays open, no new alert
ANY → MUTED         Actor: Ops (manual, max 24 h) → checks run, alerts suppressed
MUTED → previous    Trigger: mute expiry
```

### 📐 Global Business Rules
- **BR-001** Every FAIL gets one immediate retry (fresh page) before it counts. *Rationale:* most single failures are flaky.
- **BR-002** Concurrent streams ≤ `plan_screens − 1`, enforced by a file lock / semaphore. *Edge:* "too many devices" → all checks in that run are `BLOCKED` (not FAIL) + one AUTH alert.
- **BR-003** If the account check fails (login / subscription), **all** content checks pause as `BLOCKED`. Prevents 30 false "channel down" alerts.
- **BR-004** If a known-good public test stream also fails → `MONITOR_ERROR`, alert the maintainer only.
- **BR-005** Evidence retention: PASS 14 days (screenshot only); FAIL 90 days (clip + HAR + screenshot + console + QoE events).
- **BR-006** Strip `Authorization` headers, cookies and licence request bodies from HAR files.
- **BR-007** A detector can't send alerts until it passes PRD-07 gates; until then it runs in `shadow` mode.
- **BR-008** A target in a maintenance window (from `targets.yaml`) is skipped.

### Phase 0 exit gate
- Dedicated subscription account (not personal, not shared).
- Written approval: account whitelisted, excluded from analytics and ads.
- Spike passes: Widevine plays on the VM · the ffmpeg clip shows real frames · storageState survives 24 h · the OpenQoE SDK can be injected and events reach the worker.

---

## PRD-01 · Auth, OTP & Session Monitor

`Week 1` · `Blocks every other check`

### 📋 Overview
```
Feature Type: Workflow + scheduled check
Trigger:      (a) every 30 min: session-health check
              (b) 3x/day: full login-with-OTP check
              (c) on demand: content check hits a login redirect / 401
Summary:      Keeps a valid logged-in session for all checks and alerts if login,
              OTP delivery, session lifetime or subscription status breaks.
```

### Checks
| Check | Pass condition | Fail type |
|---|---|---|
| Session health | Load home with saved `storageState` → profile element visible, no login redirect | `SESSION_EXPIRED` |
| Full login | Fresh context → identifier → OTP arrives ≤ 90 s → submit → home ≤ 15 s | `LOGIN_FAILED` / `OTP_NOT_RECEIVED` / `OTP_REJECTED` |
| Subscription | Account page shows active plan; a known premium title shows Play, not Subscribe | `ENTITLEMENT_BROKEN` |
| Paywall (optional free acct) | The same premium title shows Subscribe | `PAYWALL_OPEN` |
| Session lifetime | Alert if the lifetime drops > 50% versus the 7-day median | `SESSION_LIFETIME_DROP` (warn) |

### OTP retrieval (decision)
- **Email OTP:** Gmail API polls a dedicated inbox every 5 s for up to 90 s; regex `\b\d{4,6}\b` on the newest message from the platform's sender.
- **Phone OTP:** dedicated SIM in an Android phone + "SMS Forwarder" → HTTPS webhook → a small Flask endpoint stores the OTP + timestamp in SQLite. Login reads only OTPs newer than the request time.

### 📐 Business Rules
- **BR-101** Full login runs only 3×/day; otherwise the saved state is reused. Frequent OTPs look like fraud.
- **BR-102** 3 consecutive `LOGIN_FAILED` → stop login attempts for 6 h and page the maintainer (avoid account lockout).
- **BR-103** Captcha → `BLOCKED_CAPTCHA`, alert. **Never solve or bypass it.**
- **BR-104** Save `storageState` after every successful login, chmod 600, never committed.
- **BR-105** Credentials come from env / secret manager. Login screenshots use Playwright `mask` on the identifier and OTP fields.

### Acceptance criteria
- A session expired by hand is detected within 30 min and re-established automatically.
- An unreachable OTP inbox triggers `OTP_NOT_RECEIVED` within 2 min.
- No credential or OTP in any log, HAR or screenshot (grep check in CI).

### Implement
```python
# auth.py — core idea
ctx = browser.new_context(storage_state="state.json" if exists else None)
page.goto(HOME)
if page.url.startswith(LOGIN_URL):
    login(page)                       # fill id → request OTP → fetch_otp(since=t0) → submit
    ctx.storage_state(path="state.json")
assert page.locator(PROFILE_SELECTOR).is_visible(timeout=15000)
```

---

## PRD-02 · Playback Health & Live Stream Probe

`Week 1 basic · Week 2 full` · `Core detector`

### 📋 Overview
```
Feature Type: Scheduled check
Trigger:      cron per target (priority channels: 10 min; others: 30–60 min)
Summary:      Opens the target, starts playback, watches 25 s while recording
              screen+audio and emitting OpenQoE telemetry, and decides PASS/FAIL
              from player state, network responses and ffmpeg detectors.
```

### Run workflow
1. Acquire a concurrency slot (BR-002). Check that account health is OK (BR-003).
2. Create a context with the saved session and `bypass_csp=True`; **inject the OpenQoE SDK (PRD-08)**; attach `page.on("response")` and console listeners.
3. Open the target, click Play. Start ffmpeg recording (Xvfb + PulseAudio) for 25 s.
4. Sample the player state every 1 s via `page.evaluate`.
5. Stop recording → run `blackdetect`, `freezedetect`, `silencedetect` on the clip.
6. Flush OpenQoE events (PRD-08, BR-806).
7. Apply the decision rules → write result → update the incident state machine.

### Signals collected
```js
// injected each second
const v = document.querySelector('video');
return {
  t: v.currentTime, paused: v.paused, ended: v.ended,
  readyState: v.readyState, err: v.error && v.error.code,
  buffered: v.buffered.length ? v.buffered.end(v.buffered.length-1) - v.currentTime : 0,
  seekEnd: v.seekable.length ? v.seekable.end(v.seekable.length-1) : null,
  dropped: v.getVideoPlaybackQuality?.().droppedVideoFrames,
  total:   v.getVideoPlaybackQuality?.().totalVideoFrames,
  w: v.videoWidth, h: v.videoHeight
};
```
Network: status and latency for manifest (`.m3u8/.mpd`), segment (`.ts/.m4s/.mp4`) and licence requests. For live HLS, parse `#EXT-X-MEDIA-SEQUENCE` on each refresh.

### 📐 Decision rules (thresholds are decisions; tune via PRD-07)
| Rule | Condition | Result |
|---|---|---|
| BR-201 Start failure | No `currentTime > 0` within 15 s, OR `video.error`, OR manifest/licence 4xx/5xx | FAIL `NO_START` (+ `MANIFEST_4XX` / `LICENSE_FAIL` / `PLAYER_ERROR`) |
| BR-202 Slow start | Time to first frame 8–15 s | WARN `SLOW_START` (trend only) |
| BR-203 Stall | Any single stall > 3 s, OR total stall > 5% of window | FAIL `BUFFERING` |
| BR-204 Freeze | ffmpeg `freezedetect=n=-60dB:d=4` fires, OR `totalVideoFrames` flat for 4 s while not paused | FAIL `FROZEN` |
| BR-205 Black | `blackdetect=d=4:pic_th=0.98` for ≥ 4 s while playing | SUSPECT `BLACK` → vision LLM confirm (PRD-04). If the spike shows DRM always captures black, disable and rely on BR-204's frame counter. |
| BR-206 Live stopped | Media sequence unchanged ≥ 3 × target duration, OR `seekEnd` flat for 20 s | FAIL `LIVE_STALLED` |
| BR-207 Live latency | `seekEnd − currentTime` > 60 s | WARN `LIVE_BEHIND` |
| BR-208 Unexpected end | Live target fires `ended` | FAIL `LIVE_ENDED` (unless the EPG says it ended) |
| BR-209 Low resolution | `videoHeight` < 360 for the whole window | WARN `LOW_BITRATE` |

**OpenQoE cross-check:** the SDK's `stallstart/stallend` and startup-time events are stored alongside but are **not** the source of truth for PASS/FAIL. Disagreements between them and BR-201/203 are logged and reviewed in PRD-07.

### Edge cases
- **Pre-roll ad / intro:** `skip_s` per target, or click Skip if the selector exists.
- **Autoplay blocked:** Chrome flag `--autoplay-policy=no-user-gesture-required`.
- **Resume / "still watching?" dialog:** configurable selector list to dismiss.
- **Legitimately dark scene:** vision LLM confirm + 2-consecutive-fail rule.
- **Geo-block page:** `MONITOR_ERROR`, not a channel failure.

### Acceptance criteria
- Recall ≥ 90%, precision ≥ 95% per class on the PRD-07 golden set.
- A 25 s check finishes in ≤ 60 s wall time.
- 3 parallel checks on 4 vCPU / 8 GB with CPU < 85%.

---

## PRD-03 · Audio Languages & Subtitle Verification

`Week 3`

### 📋 Overview
```
Trigger:  priority channels hourly; each catalog title once/day (rotation)
Summary:  List audio + subtitle tracks, switch to each one, verify it plays,
          is audible, and is the right language.
```

### Workflow
1. Start playback (PRD-02 steps 1–3).
2. Read tracks from the player API (`shaka.getAudioLanguages()`, `hls.audioTracks`, `videojs.audioTracks()`); fallback: read the UI language menu.
3. Compare with `expected.audio` / `expected.subs` → missing = FAIL `TRACK_MISSING`.
4. Per audio track: select → wait 3 s → record 8 s → `silencedetect=noise=-50dB:d=5` → if not silent, `faster-whisper` language ID on 5 s.
5. Per subtitle track: select → subtitle file request returns 200 → over 20 s, distinct `activeCues` texts ≥ 1 → optional OCR.

### 📐 Business Rules
- **BR-301** Silence ≥ 5 s of an 8 s sample on 2 consecutive samples → FAIL `AUDIO_SILENT`.
- **BR-302** Whisper's top language ≠ expected with p ≥ 0.7 on 2 samples → FAIL `AUDIO_WRONG_LANG`. p < 0.7 → `INCONCLUSIVE`. Code-mixed content: `allowed_langs: [hi, en]`.
- **BR-303** No speech segments (music) → re-sample 60 s later before deciding.
- **BR-304** Subtitle 4xx/5xx → FAIL `SUBS_NOT_LOADING`. 0 cues in a known dialogue scene → FAIL `SUBS_EMPTY`. Live with no dialogue → `INCONCLUSIVE`.
- **BR-305** Restore the default track afterwards.

### Shortcut (if the platform agrees)
A hidden **canary title** with a different tone per language track (440 Hz Hindi, 880 Hz English, 1320 Hz Telugu) and fixed subtitle text. The language check becomes an FFT peak check: reliable, no Whisper needed.

### Acceptance criteria
- A muted track (fault injected) is detected 10/10 times.
- Language ID ≥ 95% accuracy on the golden set for the top 5 languages.

---

## PRD-04 · Content Correctness — Wrong Title / Channel / Match

`Week 3` · `AI · shadow mode until eval passes`

### 📋 Overview
```
Trigger:  (a) priority-channel runs, sampled 1 in 3
          (b) any SUSPECT BLACK from PRD-02
          (c) live sports targets: every run during the event window
Summary:  Cheap deterministic checks first; vision LLM only when needed.
```

### Layered checks (stop at first decisive)
| Layer | Check | Cost |
|---|---|---|
| L1 Deterministic | The manifest URL / content ID requested contains `expected.content_id` | Free |
| L2 Page metadata | Player overlay title matches `expected.title` (fuzzy ≥ 0.85) | Free |
| L3 Vision LLM | Frame at t=10 s + expected channel/EPG/match → JSON verdict | ~1 API call |

### Vision prompt contract
```
System: You verify OTT playback. Answer only JSON.
User:   [image] Expected: channel="Star Sports 1", programme="IND vs AUS, 2nd ODI",
        sport="cricket". Is the frame consistent with this?
Output: {"verdict":"match|mismatch|unclear",
         "seen_channel":str|null, "seen_teams":[str], "sport":str|null,
         "is_black_or_blank":bool, "confidence":0-1, "reason":str}
```

### 📐 Business Rules
- **BR-401** FAIL `WRONG_CONTENT` only if L1/L2 mismatches, OR L3 says `mismatch` with confidence ≥ 0.8 on **2 frames 10 s apart**.
- **BR-402** `unclear` (ads, replays, studio, crowd) → `INCONCLUSIVE`, re-sample next run.
- **BR-403** Expected live event comes from the EPG / schedule feed. With no schedule, L3 checks only "is this live sport X".
- **BR-404** LLM budget cap: 300 calls/day; over the cap → L3 skipped and logged.
- **BR-405** Frames downscaled to 768 px JPEG; never send login or account pages.

---

## PRD-05 · Catalog Sweep (Movies / VOD)

`Week 4`

```
Trigger:  nightly 01:00–06:00 IST
Summary:  Rotates through the full VOD catalog so every title is played for
          15 s at least once every N days.
```

### Workflow
1. Title list: CSV from the content team (preferred) or crawl category pages → upsert `targets` with `type=vod`.
2. Each night pick `ceil(total / rotation_days)` titles, oldest-checked first; titles first seen < 7 days ago are always checked.
3. Per title: detail page (title, poster, Play button) → play 15 s (BR-201/203/204) → track list (PRD-03 step 3). OpenQoE injected as in PRD-02.

### 📐 Business Rules
- **BR-501** Throughput: 3 slots × ~45 s × 5 h ≈ **1,200 titles/night**. Keep the batch ≤ 1,000.
- **BR-502** VOD failures go into **one 09:00 IST digest**. Exception: > 10% of the night's titles fail → immediate alert.
- **BR-503** 404 on the detail page / absent from 2 crawls → `retired`, not a failure.
- **BR-504** 2 s between navigations (polite crawling).

---

## PRD-06 · Evidence, Alerting & Dashboard

`Week 1 (Kuma) → Week 2 (Grafana via OpenQoE)`

### Evidence bundle (per FAIL)
| Artifact | Source | Notes |
|---|---|---|
| 25 s clip (mp4, 720p, CRF 30) | ffmpeg recording | Main evidence |
| Screenshot | `page.screenshot()` | May be black on DRM |
| HAR (sanitised, BR-006) | `record_har_path` | Manifest/licence/segment errors |
| Console log + player samples JSON | listeners | Player error codes |
| QoE event trace | OpenQoE → Loki/Tempo, filtered by `run_id` | Link in alert |
| Verdict JSON | decision engine | Rule IDs fired, thresholds, AI output |

Path: `evidence/YYYY-MM-DD/<target>/<run_id>/` (optional S3 sync, 7-day pre-signed links).

### Alert format
```
🔴 DOWN · Star Sports 1 (live) · BUFFERING
Since 14:20 IST (2 checks) · stall 7.4 s in 25 s window · segment p95 4.1 s
Rules: BR-203 · Evidence: <clip link> · <HAR link> · <Grafana run trace>
Account: OK · Monitor network: OK
```
```
🟢 RESOLVED · Star Sports 1 · was down 38 min (14:20–14:58 IST)
```

### Dashboard (decision)
- **Week 1:** Uptime Kuma push monitors (one per target): `GET {kuma}/api/push/{token}?status=up|down&msg=...&ping=ttff_ms`. Takes 2 minutes to set up.
- **Week 2 onward:** **Grafana from the OpenQoE stack** (PRD-08) becomes the main dashboard: Video Performance / QoE / QoS dashboards per target, plus our own panel for PASS/FAIL state from SQLite (Grafana SQLite datasource plugin, or Postgres).
- **Alert authority:** our state machine (PRD-00) sends **incident** alerts (DOWN/RESOLVED). OpenQoE's Grafana alert rules are used **only for trend alerts** (e.g. TTFF p95 regression, rebuffer ratio rising) and go to a separate `#ott-qoe-trends` channel. Never both for the same condition.
- Kuma is removed after Grafana has run for 1 week without gaps.

### 🗄️ Database schema (SQLite → Postgres later, same DDL)
```sql
CREATE TABLE targets (
  id TEXT PRIMARY KEY,              -- 'star-sports-1'
  type TEXT NOT NULL CHECK (type IN ('live','vod','sports_event')),
  url TEXT NOT NULL,
  expected JSON NOT NULL,           -- title, content_id, audio[], subs[], epg_ref
  interval_min INTEGER NOT NULL DEFAULT 30,
  priority INTEGER NOT NULL DEFAULT 2,
  state TEXT NOT NULL DEFAULT 'OK', -- PRD-00 state machine
  muted_until TEXT, retired INTEGER NOT NULL DEFAULT 0,
  last_checked_at TEXT
);
CREATE TABLE runs (
  id TEXT PRIMARY KEY,              -- uuid, also sent to OpenQoE as run_id
  target_id TEXT NOT NULL REFERENCES targets(id),
  started_at TEXT NOT NULL, duration_ms INTEGER,
  result TEXT NOT NULL CHECK (result IN ('PASS','WARN','FAIL','INCONCLUSIVE','BLOCKED','MONITOR_ERROR')),
  reasons JSON,                     -- ["BUFFERING","BR-203"]
  metrics JSON,                     -- ttff_ms, stall_ms, dropped, lang, qoe_events, ...
  evidence_path TEXT
);
CREATE INDEX runs_target_time ON runs(target_id, started_at DESC);
CREATE TABLE incidents (
  id INTEGER PRIMARY KEY,
  target_id TEXT NOT NULL REFERENCES targets(id),
  opened_at TEXT NOT NULL, closed_at TEXT,
  reason TEXT NOT NULL, last_alert_at TEXT
);
-- Retention: delete PASS runs older than 30 d; evidence per BR-005. Hard delete.
```

---

## PRD-07 · Evaluation Harness & Detector QA

`Week 2 — before AI detectors` · `Gate for every alerting detector`

> This is the "evaluation" in the process. It answers **"can we trust this alert?"** with numbers. Uploaded evaluation skills plug in here as the LLM-judge rubric and the QA sign-off procedure.

### Golden dataset
| Class | How to produce it (no prod impact) | Min samples |
|---|---|---|
| Healthy (negative) | Real PASS runs, hand-verified | 100 |
| NO_START | `page.route("**/*.m3u8", abort)` or fulfil 404; block licence URL | 30 |
| BUFFERING | `page.route` on segments with a 6–10 s delay | 30 |
| FROZEN | Locally served HLS generated by ffmpeg with a 10 s held frame while audio continues | 30 |
| BLACK | ffmpeg `color=black` test stream served locally | 30 |
| AUDIO_SILENT | Abort audio segment requests / test stream with a silent track | 30 |
| AUDIO_WRONG_LANG | Labelled 5 s clips from real tracks | 30 per lang |
| WRONG_CONTENT | Swap expectations: point channel A's config at channel B | 30 |
| Hard negatives | Night scenes, fades, ads, studio shows, music-only, replays | 50 |

Stored as `eval/golden/<class>/<id>/` → clip + `samples.json` + `qoe_events.json` + `label.json`. Public sources: Apple HLS bipbop, DASH-IF test vectors, Shaka demo assets.

### Metrics & gates
| Metric | Gate (shadow → alerting) |
|---|---|
| Precision per class | ≥ 0.95 |
| Recall per class | ≥ 0.90 |
| False alerts on hard negatives | ≤ 2% |
| Shadow mode in prod | 7 days, ≤ 1 false alert/day |
| OpenQoE vs our probe agreement (stall / startup) | Reported, not gated. Large disagreements are investigated. |

### Implement
```bash
python eval/run_eval.py --detectors all
# replays each golden sample through decide(samples, clip, expected) offline,
# prints confusion matrix + precision/recall per class, exits non-zero on gate failure.
```

### 📐 Business Rules
- **BR-701** Detection is a pure function `decide(samples, clip_path, expected) → verdict`, with no browser calls inside, so it replays offline.
- **BR-702** Every confirmed false alert becomes a hard negative within 24 h.
- **BR-703** Every missed real incident becomes a positive sample.
- **BR-704** Prompt or model changes need a full eval run; results pinned in `eval/results/<date>.json`.

---

## PRD-08 · QoE Telemetry via OpenQoE Injection

`Week 2` · `User-level access only` · Repo: https://github.com/openqoe/openqoe-dev (Apache-2.0)

### 📋 Feature Overview
```
Feature Name: Synthetic QoE telemetry (OpenQoE injected into the monitor's browser)
Feature Type: Integration
Trigger:      every PRD-02 / PRD-03 / PRD-05 check run
Summary:      Playwright injects the OpenQoE TypeScript SDK into the platform's
              page inside OUR monitoring browser only, attaches it to the
              <video> element, and streams player QoE events (startup time,
              stalls, errors, bitrate/quality changes, watch time) to a
              self-hosted OpenQoE worker → Grafana Alloy → Mimir/Loki/Tempo →
              Grafana dashboards. Needs no change to the platform's code.
```

### Why
- Gives standard QoE metrics and dashboards (Video Performance / QoE / QoS) without building them ourselves.
- Long-term trends per channel: TTFF, rebuffer ratio, bitrate ladder behaviour, error rates.
- Uses the same SDK the platform team could later add to their real player (see Phase 2 proposal).

### Architecture
```
Playwright context (bypass_csp=True)
  └─ add_init_script: openqoe-sdk bundle + attach shim
       └─ <video> on platform page ──events──▶ OpenQoE Go worker :8788 /v2/events
                                                 └─ OTLP ─▶ Grafana Alloy
                                                              ├─▶ Mimir (metrics)
                                                              ├─▶ Loki  (logs)
                                                              └─▶ Tempo (traces)
                                                                     └─▶ Grafana :3000
```

### 👥 Actors
```
Role: Monitor (system) — injects SDK, tags events, flushes before close
Role: Ops — reads Grafana dashboards, receives trend alerts in #ott-qoe-trends
Role: Maintainer — pins SDK commit, maintains worker + Grafana stack
```

### Workflow (per check run)
1. Create the context with `bypass_csp=True`. The platform's CSP (`connect-src`) would otherwise block POSTs to our worker.
2. `add_init_script(path="vendor/openqoe-sdk.js")`: the SDK bundle built from the pinned commit.
3. `add_init_script(script=shim)`: wait for `<video>` → create the OpenQoE instance with `endpointUrl` = our worker → `attachPlayer` (HTML5 mode) → tag with `target_id`, `run_id`, `source=synthetic`.
4. Run the PRD-02 check as normal.
5. Before closing the page: flush the SDK queue (or wait 3 s if no flush API), then close.
6. Store the `run_id` in `runs`; alerts link to Grafana filtered by `run_id`.

### Injection shim (verify method names against `sdk/README` at the pinned commit)
```python
# qoe.py
QOE_SHIM = """
(() => {
  const cfg = window.__QOE_CFG;
  const attach = (v) => {
    if (!v || v.__qoe) return;
    // ponytail: HTML5 integration only; switch to hls.js/dash.js integration if the
    // platform exposes that player object and HTML5 misses bitrate events.
    const q = new OpenQoE({ endpointUrl: cfg.endpointUrl,
                            /* custom metadata → */ metadata: { target_id: cfg.target, run_id: cfg.run, source: 'synthetic' } });
    q.attachPlayer('html5', v);          // VERIFY exact signature in sdk README
    v.__qoe = q; window.__qoe = q;
  };
  attach(document.querySelector('video'));
  new MutationObserver(() => attach(document.querySelector('video')))
    .observe(document.documentElement, { childList: true, subtree: true });
})();
"""

def instrument(ctx, target_id, run_id, worker_url):
    ctx.add_init_script(path="vendor/openqoe-sdk.js")
    ctx.add_init_script(script=f"window.__QOE_CFG={{endpointUrl:'{worker_url}',target:'{target_id}',run:'{run_id}'}};")
    ctx.add_init_script(script=QOE_SHIM)

def flush(page):
    page.evaluate("window.__qoe && (window.__qoe.flush ? window.__qoe.flush() : null)")
    page.wait_for_timeout(3000)
```
```python
# in check.py
ctx = browser.new_context(storage_state="state.json", bypass_csp=True, record_har_path=har)
instrument(ctx, target.id, run_id, os.environ["OPENQOE_WORKER_URL"])
```

### 📐 Business Rules
- **BR-801** Every event carries `target_id`, `run_id`, `source=synthetic`. *Edge:* if the SDK has no custom metadata field, run one worker per environment and use the content title/URL for the target; `run_id` goes to logs only.
- **BR-802** **Cardinality:** `target_id` may be a metric label (≤ a few thousand values). `run_id` must **never** be a metric label, only in logs/traces. Use OpenQoE's cardinality governance config to enforce this.
- **BR-803** **Non-blocking:** SDK load or send failures must never fail a check. If no QoE events arrive for a run, mark `metrics.qoe="missing"` and count it. Alert the maintainer if > 20% of runs in 1 h have no QoE.
- **BR-804** **Pinned version:** vendor the SDK bundle from a specific commit SHA, recorded in `vendor/OPENQOE_VERSION`. The project has no releases yet, so upgrades are manual and must pass PRD-07 eval.
- **BR-805** `bypass_csp=True` is used **only** in monitor contexts. It's our own browser and no platform code is changed.
- **BR-806** Flush before page close; otherwise the last batch (often the failure moment) is lost.
- **BR-807** **Video element replaced** (players often recreate `<video>` on channel or quality switch) → the MutationObserver re-attaches; a guard flag prevents double attachment.
- **BR-808** The worker accepts events only from the monitor VM (firewall allowlist / shared secret header). It is not internet-exposed.
- **BR-809** **Source of truth:** PASS/FAIL comes from PRD-02 `decide()`. OpenQoE metrics are used for dashboards, trend alerts and cross-checks only.
- **BR-810** Grafana trend alerts (from OpenQoE's alert rules) route to `#ott-qoe-trends`, never to the incident channel. Tune or disable rules that duplicate PRD-02 incident conditions.

### ❌ Error states
| Scenario | Detection | Result | Recovery |
|---|---|---|---|
| SDK bundle fails to load | `window.OpenQoE` undefined after page load | `metrics.qoe="sdk_load_failed"`, check continues | Check bundle path / pinned build |
| CSP still blocks POST | Console `Refused to connect` | `qoe="csp_blocked"` | Confirm `bypass_csp=True` on the context |
| Worker down | No 2xx from `/v2/events` in HAR | `qoe="worker_unreachable"`; maintainer alert if sustained 15 min | `docker compose ps`, restart worker |
| Player not HTML5-observable (e.g. MSE in a shadow DOM) | No `<video>` found in 15 s | `qoe="no_video_element"` | Adjust selector to pierce shadow DOM or use the player-specific integration |
| Platform blocks injected script / bot detection | Page errors after injection only | Disable injection for that target (`qoe: false` in targets.yaml) | Report to platform team |

### Infrastructure
- OpenQoE stack (worker + Alloy + Mimir + Loki + Tempo + Grafana) via its `docker compose`. Needs about **4–6 GB RAM** by itself.
- **Decision:** run it on a **second small VM (2 vCPU / 8 GB)** in the same region, or move the monitor VM to **8 vCPU / 16 GB** and co-host. Don't squeeze it onto the 8 GB monitor VM.
- Retention: Mimir 30 days, Loki/Tempo 14 days (same as PASS evidence).

### Acceptance criteria
- ≥ 95% of check runs have QoE events in Grafana, filterable by `target_id`.
- Startup time from OpenQoE is within ±500 ms of our probe's TTFF on ≥ 90% of runs. Larger gaps are investigated.
- Killing the worker does not change any check's PASS/FAIL result (BR-803).
- No `run_id` appears as a Mimir label (verified via `/api/v1/labels`).

### Known risks
- **Early-stage project** (few stars, no releases). Mitigation: pinned commit, own fork, upgrades only through eval.
- **Player coverage:** HTML5 integration works for any player, but bitrate/quality events may be missing compared with the hls.js/dash.js integrations. Shaka and Video.js integrations are listed as roadmap/WIP.
- **Synthetic sample size:** QoE from one VM and one account shows *your* monitor's experience, not all viewers'. Don't present it as real-user metrics.

### Phase 2 proposal (needs the platform team)
Pitch the platform team to add the same SDK to their **production player**. That gives telemetry from every real viewer (Netflix-style "layer 1"), self-hosted and Apache-2.0, without paying for Conviva or NPAW. The synthetic monitor then covers the gaps telemetry can't (3 a.m. with no viewers, black/silent/wrong-content that the player reports as "playing", login failures).

---

## PRD-09 · Operational Hardening (Senior Design Review)

`Week 1 (heartbeat, severity) · Week 2 (selectors, correlation) · Week 4 (runbooks, SLOs)` · `Applies to all PRDs`

### 📋 Feature Overview
```
Feature Name: Operational hardening — trust, alert hygiene, day-2 operations
Feature Type: Cross-cutting (reliability of the monitor itself)
Trigger:      every run (heartbeat, selector health, correlation), platform releases,
              weekly review
Summary:      Makes the monitor trustworthy before it is clever: it pages when it
              stops running, tells "platform broken" apart from "monitor broken" and
              "UI changed", groups mass failures into one incident, ranks coverage
              by user impact, and has runbooks + SLOs so it survives handover.
```

### Why (gaps found in the senior design review)
| # | Gap | Risk if ignored |
|---|---|---|
| G1 | No heartbeat on the monitor itself | Cron dies or the disk fills → zero alerts → silence looks like health. **Most serious gap.** |
| G2 | UI drift looks like an outage | A platform release moves a button → 30 false "channel down" pages → alerts get muted |
| G3 | No grouping across channels | A CDN outage → 30 separate pages instead of 1 |
| G4 | Coverage not ranked by impact | A dead P0 live match gets the same treatment as a P3 long-tail movie |
| G5 | No build-vs-buy record | Can't justify the build to management; may duplicate a tool the platform already pays for |
| G6 | No runbooks | On-call can't act on alerts; knowledge stays with one person |
| G7 | No SLO for the monitor | No objective way to tell whether the monitor is good enough |
| G8 | Not linked to platform releases | Every platform deploy silently invalidates selectors and thresholds |

### 1 · Heartbeat — monitor the monitor (G1)
```
Mechanism:  each completed scheduler cycle pings a dead-man's switch
            (healthchecks.io free tier, or Grafana alert on absent(monitor_heartbeat[20m]))
Channels:   ping goes OUTSIDE the monitor VM, so a dead VM still triggers the page
```
- **BR-901** Every `check.py` cycle (any priority) ends with `GET {heartbeat_url}`, including when all checks were `BLOCKED`. Only a crashed or absent scheduler stops the ping.
- **BR-902** No ping for **20 min** → page the maintainer: `🔴 MONITOR SILENT — no checks completed since HH:MM`.
- **BR-903** Separate heartbeat for the nightly sweep (expected once per 24 h, grace 2 h) and for the OpenQoE worker (Grafana `absent()` on worker metrics).
- **BR-904** Disk-space guard: evidence partition > 85% → delete the oldest PASS evidence first, then alert the maintainer. Never block checks for disk.
- **BR-905** Clock: NTP (`chrony`) enabled; clock drift > 2 s → `MONITOR_ERROR` (timestamps decide incident durations and live latency).

### 2 · Selector health — UI drift vs real outage (G2)
```
Mechanism:  all selectors live in ONE page-object file (pages.py). Every interaction
            goes through it. A missing selector raises SelectorMissing, not a timeout.
New class:  SELECTOR_BROKEN (routed to maintainer only, never ops)
```
- **BR-911** Page loads with HTTP 200 **but** an expected selector (Play button, profile avatar, language menu) isn't found in 10 s → `SELECTOR_BROKEN`, not `NO_START`.
- **BR-912** `SELECTOR_BROKEN` on ≥ 2 targets in one cycle → classify as `UI_CHANGED`, alert the maintainer once with a screenshot of the page, and pause the affected check type (e.g. all audio-track checks) until fixed.
- **BR-913** Each selector has a fallback chain: `data-testid` → ARIA role/name → visible text → CSS. Track which fallback level was used; if level ≥ 3 is in use for 24 h → warn the maintainer (UI changing).
- **BR-914** Playback checks don't depend on UI selectors where avoidable: prefer the direct player URL + autoplay, and use `document.querySelector('video')`, which survives most redesigns.

### 3 · Cross-target correlation (G3)
- **BR-921** In any rolling **5-min window**, if ≥ **30%** of checked targets (minimum 5) move to FAIL with the same reason family → open one `PLATFORM_WIDE` incident and suppress the individual DOWN alerts it covers.
- **BR-922** Reason families: `delivery` (NO_START, BUFFERING, LIVE_STALLED, MANIFEST_4XX), `drm` (LICENSE_FAIL), `content` (BLACK, FROZEN, WRONG_CONTENT), `audio` (AUDIO_*), `auth` (handled by BR-003).
- **BR-923** The PLATFORM_WIDE alert lists affected targets, first-failure time, dominant reason and sample evidence from 3 targets.
- **BR-924** Individual incidents resume only for targets still failing **10 min after** the platform-wide incident resolves.
- **BR-925** If the control stream (BR-004) also fails in the window → `MONITOR_ERROR`, not PLATFORM_WIDE.

### 4 · Severity tiers drive coverage and routing (G4)
| Tier | What | Check interval | Detectors | Alert route |
|---|---|---|---|---|
| **P0** | Live sports during an event window, top 5 channels | 5 min | All + content (L3 every run) | Page on-call (phone push) + #ott-incidents |
| **P1** | Top 30 channels, new releases (< 7 days) | 10 min | All; L3 sampled 1 in 3 | #ott-incidents |
| **P2** | Other live channels | 30 min | Playback + audio | #ott-incidents (business hours mention) |
| **P3** | VOD long tail | Nightly sweep | Playback + track list | Morning digest |

- **BR-931** Severity is a required field in `targets.yaml`. A live sports target is auto-promoted to P0 from 30 min before to 30 min after its EPG window, then reverts to its base tier.
- **BR-932** Concurrency slots are allocated by tier: P0 never waits behind P2/P3. If slots are full, P3 work is deferred to the next cycle.

### 5 · SLOs for the monitor itself (G7)
| SLI | SLO | Measured from |
|---|---|---|
| Detection latency (failure start → DOWN alert), P0/P1 | p95 ≤ 10 min | Fault-injection drills + real incidents |
| False pages per week (alerts needing no action) | ≤ 2 | Ops tag each alert `actionable / not` in Slack |
| Monitor availability (cycles completed / scheduled) | ≥ 99% | Heartbeat |
| Missed incidents (reported by users first) | 0 per month for P0 | Incident review |
| Evidence attached to alerts | 100% | `runs.evidence_path` not null |

- **BR-941** These are shown on a Grafana "Monitor Health" panel. If the false-page SLO is breached for 2 consecutive weeks → **freeze new detectors** and fix precision first.
- **BR-942** Monthly **fault-injection drill**: inject one fault per family on a canary target (PRD-07 scripts) and confirm alerts arrive within SLO.

### 6 · Platform release coupling (G8)
- **BR-951** Subscribe to the platform's release calendar or deploy webhook. After every platform web release, automatically run: (a) a selector smoke test across 5 targets, (b) the PRD-07 eval on the latest live samples.
- **BR-952** If no release feed is available: detect a release by a hash change of the main JS bundle URL on the home page, then trigger the same smoke test.

### 7 · Runbooks & ownership (G6)
- **BR-961** `runbook.md` has one section per failure class: *meaning · likely causes · first 3 checks · who to escalate to · how to mute*. Every alert links to its section (`#buffering`, `#license_fail`, …).
- **BR-962** Ownership is named in the README: **maintainer** (selectors, thresholds, targets.yaml), **on-call** (responds to alerts), **platform contact** (escalation for DRM/CDN/encoder).
- **BR-963** Weekly 15-min review: false pages, missed incidents, SLO panel, top flaky targets → tickets.

### 8 · Decisions on record (G5)
`docs/adr/` with one short file per decision: *context · decision · alternatives · reversible?*

| ADR | Decision | Reversible |
|---|---|---|
| 001 | Build a custom synthetic monitor vs buy (Witbe / Touchstream / Telestream iQ / HeadSpin), with pricing quotes attached | Medium |
| 002 | Real-user telemetry: OpenQoE in the platform's player vs Conviva / NPAW / Mux | Medium |
| 003 | ffmpeg screen capture vs `<video>` stats for black/freeze (decided by the Phase 0 spike) | Easy |
| 004 | Uptime Kuma → Grafana | Easy |
| 005 | Dedicated subscription account + whitelisting agreement | **Hard**: depends on the platform relationship |

### Acceptance criteria
- Stopping cron → maintainer paged within 20 min.
- Renaming the Play button's selector on a test page → `SELECTOR_BROKEN` to the maintainer, **zero** ops alerts.
- Blocking manifests for 10 targets at once → exactly **one** PLATFORM_WIDE alert.
- A P0 target fault is detected and alerted within 10 min in the monthly drill.
- Every alert message contains a working runbook link.

---

## PRD-10 · Tiered Probing & Load Budget

`Week 2 (T0 probe, blocking, safety) · Week 3 (surf sessions, adaptive intervals)` · `Changes how PRD-02/03/04/05 are scheduled`

### 📋 Feature Overview
```
Feature Name: Tiered probing — cheap probe first, full check on demand — with a hard load budget
Feature Type: Scheduling + rate limiting (cross-cutting)
Trigger:      scheduler cycles; T0 anomalies escalate to T1 immediately
Summary:      Replaces "full browser playback for every target every 10 min" with a
              cheap no-browser stream probe every 2 min plus fewer, smarter full
              checks. Cuts requests ~80%, bandwidth ~90%, DRM licence requests ~65%,
              and makes delivery failures visible in 2 min instead of 10. Enforces
              hard limits so the monitor can never overload the platform or look
              like abuse.
```

### Why
| Per day (30 channels) | Before (full playback / 10 min) | After (tiered) |
|---|---|---|
| Full playback checks | ~4,300 | ~1,400 |
| HTTP requests | ~650,000 | ~125,000 |
| **DRM licence requests from one account** | **~4,300** 🚩 | ~1,400 |
| Bandwidth | ~40 GB | ~4 GB |
| Delivery-failure detection | ≤ 10 min | **≤ 2 min** |
| Black / silent / wrong-content detection | ≤ 10 min | ≤ 30 min (P0: ≤ 5 min) |

The trade-off is deliberate: delivery failures (stream down, stalled, CDN errors) are the most common and get faster. Picture and audio problems are found at the T1 cadence, or sooner when T0 escalates.

### Tiers
| Tier | What | Browser? | Cadence | Detects | Cost per run |
|---|---|---|---|---|---|
| **T0 Stream probe** | HTTP GET playlist(s) + HEAD newest segment, using tokens harvested by T1 | No | Every 2 min (live); every 30 min (VOD P0/P1) | Manifest 4xx/5xx, live stalled (sequence flat), segment missing/empty, playlist lag | ~3 requests, ~10 KB, **no licence** |
| **T1 Playback check** | PRD-02 in a long-running surf session | Yes | P0: 5 min · P1: 30 min · P2: 60 min · **or immediately on T0 anomaly** | Everything in PRD-02 + token refresh for T0 | ~40 requests (after blocking), ~2.5 MB, 1 licence |
| **T2 Deep check** | PRD-03 audio/subs + PRD-04 content (L1→L2→L3) | Yes (same session) | P0: every T1 · P1: hourly · P2: daily | Silent/wrong audio, subs, wrong content | T1 + track switches; vision AI only if L1/L2 inconclusive |
| **T3 Catalog sweep** | PRD-05 | Yes | Nightly | Dead VOD titles | per PRD-05 |

### T0 · Stream probe (no browser)

**Token harvesting:** during every T1 run, `page.on("request")` records the playlist URL plus the headers/cookies the player used (signed query params, `Authorization`, CDN cookies) into `probe_tokens` with the capture time. T0 reuses them from the **same VM IP** with plain `requests`.

**Checks (HLS):**
1. GET master playlist → 200, contains `#EXTM3U`.
2. GET lowest-bandwidth media playlist → 200.
3. Live: `#EXT-X-MEDIA-SEQUENCE` greater than last probe's value (if ≥ 1 target duration has passed). If present, `#EXT-X-PROGRAM-DATE-TIME` of the last segment is within `3 × target duration + 30 s` of now.
4. HEAD (or ranged GET 0–1023) newest segment → 200/206, `Content-Length > 0`.

**Checks (DASH):** GET MPD → 200; `publishTime` advancing for dynamic MPDs; HEAD the latest `SegmentTimeline` segment.

**T0 results:** `T0_OK`, `T0_MANIFEST_ERR`, `T0_LIVE_STALLED`, `T0_SEGMENT_ERR`, `T0_TOKEN_EXPIRED` (401/403 → schedule T1 to refresh; **not** a failure).

```python
# probe.py — core idea
r = s.get(tok.master_url, headers=tok.headers, timeout=5)
media = lowest_variant(r.text, base=tok.master_url)
pl = s.get(media, headers=tok.headers, timeout=5).text
seq = int(re.search(r"#EXT-X-MEDIA-SEQUENCE:(\d+)", pl).group(1))
seg = last_segment_url(pl, base=media)
h = s.head(seg, headers=tok.headers, timeout=5)
```

### T1 · Long-running channel-surf sessions
- **Slots:** `plan_screens − 1` persistent browser pages (default 3), each with its own recording display (`:99`, `:100`, `:101`) and PulseAudio sink.
- **Switching:** navigate to the next target's URL **inside the already-loaded app** (SPA navigation via player URL or channel guide), with no full reload or login. The app shell and JS stay cached.
- **Recycle:** full page reload every 2 h, or after any `MONITOR_ERROR`, or when Chrome memory > 1.5 GB (leak guard).
- **Queue:** a priority queue feeds slots. Order: escalations from T0 → P0 → P1 → P2 → P3. P0 is never blocked by lower tiers (BR-932).

### Request blocking (applies to every browser page)
```python
BLOCK = re.compile(r"(google-analytics|googletagmanager|doubleclick|facebook\.net|"
                   r"segment\.io|mixpanel|amplitude|clevertap|moengage|appsflyer|"
                   r"conviva|npaw|youbora|/ads?/|/beacon|/telemetry)", re.I)
def route(r):
    if r.request.resource_type in ("image", "font") or BLOCK.search(r.request.url):
        return r.abort()
    return r.continue_()
ctx.route("**/*", route)
```
- **Never block:** manifests, segments, licence, the player JS, auth/session APIs, subtitles. The per-platform allowlist overrides the blocklist.
- Blocking the platform's own analytics also keeps the monitor out of viewership numbers.
- Blocking the platform's QoE vendor (Conviva/NPAW) keeps synthetic plays out of their real-user data. Our OpenQoE (PRD-08) goes to our own worker and is not blocked.

### Forced low rendition
- `ctx.route("**/*.m3u8")`: on the **master** playlist, keep only the lowest-bandwidth `#EXT-X-STREAM-INF` variant plus all audio/subtitle renditions. For DASH, keep the lowest video `Representation`.
- **HD sample:** once a day per P0/P1 target, run one T1 **without** the rewrite (catches failures that only affect high-bitrate renditions).

### Adaptive intervals & jitter
- After **6 consecutive PASS** at T1, the interval doubles, up to the cap (P1: 60 min, P2: 120 min). Any non-PASS (or any T0 anomaly) resets it to the base interval.
- Every scheduled run gets **0–60 s random jitter**. No synchronized bursts at :00.

### AI-call reduction
- **Logo template match** (OpenCV `matchTemplate` against `refs/<channel>.png`, threshold 0.8) as layer L2.5 before vision AI. Free; handles most "wrong channel" cases.
- **Verdict cache:** one L3 vision verdict per `(target, EPG programme)`. Reuse it until the programme changes or a later check fails.
- Budget cap stays at 300 calls/day (BR-404); expected real usage is under 50/day.

### 🛡️ Load safety
| Guard | Rule |
|---|---|
| **Concurrency cap** | **BR-1001** Never more than `plan_screens − 1` browser streams. T0 probes count separately: ≤ 2 in flight. |
| **Request-rate cap** | **BR-1002** Global token bucket: ≤ **2 req/s average, 10 burst** across all tiers toward the platform's domains. Over budget → requests wait, never drop silently. |
| **Daily budget** | **BR-1003** Daily caps: 2,000 T1 plays, 2,000 licence requests, 10 GB. At 80% → P3/P2 deferred; at 100% → only P0 runs, maintainer alerted. |
| **Retry limit** | **BR-1004** Max 1 immediate retry per check (BR-001). Max **12 runs per target per hour**, all tiers combined. |
| **Circuit breaker** | **BR-1005** On HTTP 429/503, or ≥ 5 connection errors in 1 min to a platform domain → **open** for 5 min (no requests to it), then 10 → 20 → 40 min (cap). One half-open trial request closes it on success. Runs during an open breaker are `BLOCKED_BACKOFF`, not FAIL. *Edge:* the incident still opens if T0 saw failures **before** the breaker tripped. |
| **Overlap lock** | **BR-1006** One lock file per tier/slot; a new cycle skips (and logs `SKIPPED_OVERLAP`) if the previous one is still running. |
| **Kill switch** | **BR-1007** `paused: true` in `control.yaml`, or Slack `/ottmon pause [minutes]`, stops all tiers within 1 cycle. The platform team gets the instruction in the approval email. |
| **Catalog politeness** | **BR-1008** Sweep: ≥ 2 s between page loads (BR-504); prefer the content team's CSV. |
| **Login cap** | **BR-1009** Full logins ≤ 3/day; lockout per BR-102. |
| **Transparency** | **BR-1010** All requests carry the same browser UA (no spoofing beyond the real Chrome). The monitor's VM IP and account ID are given to the platform team in writing. |

### 📐 Other business rules
- **BR-1011** A T0 anomaly on a target triggers T1 for that target **within 1 min**, ahead of the queue. Two consecutive T0 anomalies with no T1 confirmation (e.g. slots busy) still count toward SUSPECT → DOWN.
- **BR-1012** A T0 token older than its expiry (from URL `exp=` param if present, else 25 min) → refresh via the next T1 on that target. Probing with known-expired tokens is not allowed.
- **BR-1013** If the platform doesn't allow direct playlist probing in the approval, set `t0: false` globally. T1 cadence for P1 then falls back to 10 min and the daily budget is re-checked.

### Acceptance criteria
- 30 P1 channels for 24 h stay under every BR-1003 cap (verified from the budget counters).
- Killing the CDN for one test target (fault injection) is detected by T0 within 2 min and escalated to T1 within 1 min.
- Simulated 503s trip the breaker, and request volume to that domain drops to ≤ 1 per 5 min.
- `/ottmon pause` stops all traffic within one cycle (verified in the HAR/network log).

---

## PRD-11 · Credentials & Account Management

`Phase 0 (decision + approval ask) · Week 1 (storage)` · `Security-critical`

### 📋 Feature Overview
```
Feature Name: Credential custody, account provisioning and session handling
Feature Type: Security / ops
Trigger:      account setup, every login, credential rotation, suspected leak
Summary:      Defines who owns the monitoring account, where secrets live, how the
              monitor logs in without a human, and how to work with no credentials
              at all while waiting for access.
```

### Options (ranked; decision = Option 1, fallback = Option 2)
| # | Option | Who holds secrets | OTP handling | Pros | Cons |
|---|---|---|---|---|---|
| **1** ✅ | **Platform-provisioned monitoring account**: free subscription, fixed-OTP test number (or OTP off for this account), flagged internal | Platform team, in **their** secret manager, injected into our VM | Fixed OTP: no SMS automation | No personal or card data; analytics and fraud exclusion built in; clean audit trail | Needs the platform team |
| **2** | **Session-only**: a human logs in once; only the saved session (`storageState`) is stored | Session file on the VM | Human enters OTP at bootstrap and on each expiry | No password or OTP stored anywhere | Human needed every few days/weeks |
| **3** | **Monitoring token / signed playback URLs** from the platform for chosen targets | Platform-issued token | None | No user login at all | Misses login, home and entitlement flows |
| **4** | **Free/unauthenticated content only** | None | None | Start today | No paid content, no DRM entitlement, no login checks |
| **5** | **Platform runs the monitor** on its own infra | Platform | Platform | Credentials never leave them | We lose direct operational control |
| ❌ | Personal or shared staff account; credentials in code, chat, Slack, `targets.yaml` | — | — | — | Never |

**Phasing:** start building with **Option 4** (no credentials: public test streams + free content). Request **Option 1** in the approval email. Use **Option 2** if Option 1 is refused or slow.

### Storage
| Level | How | When |
|---|---|---|
| ✅ Production | Cloud secret manager (AWS Secrets Manager / GCP Secret Manager / Azure Key Vault) read at runtime through the VM's IAM role. Nothing on disk; every read is audit-logged. | From Week 1 |
| ⚠️ Spike only | `.env` on the VM, `chmod 600`, owned by the `monitor` user, passed with `env_file`. Never in git, never baked into the image. | Phase 0 only |

```python
# secrets.py — GCP example (AWS: boto3 secretsmanager.get_secret_value)
from google.cloud import secretmanager
def secret(name):
    c = secretmanager.SecretManagerServiceClient()
    return c.access_secret_version(name=f"projects/{PROJECT}/secrets/{name}/versions/latest").payload.data.decode()
```

### Session handling (Options 1 and 2)
- The session file `state.json` is the **most sensitive artifact** (equivalent to a logged-in device). Store it on the VM's encrypted disk (cloud default), `chmod 600`, never copied into evidence, logs or backups.
- **Manual bootstrap (Option 2):** `x11vnc` on the Xvfb display + noVNC, reachable **only via SSH tunnel** (`ssh -L 6080:localhost:6080 vm`). A human opens Chrome in the monitor's own profile, logs in, and the monitor saves `storageState`. noVNC stops after bootstrap.
- `SESSION_EXPIRED` in Option 2 → alert the maintainer with the one-line re-bootstrap command. Content checks are `BLOCKED` until done (BR-003).

### 👥 Permissions matrix
```
Action                        | Platform team | Maintainer | On-call | Monitor (system)
------------------------------|---------------|------------|---------|-----------------
Create/own monitoring account |      ✅       |     ❌     |   ❌    |       ❌
Read password / OTP secret    |      ✅       |  ❌ (Opt 1)|   ❌    | ✅ runtime only
Bootstrap session (Opt 2)     |      ✅       |     ✅     |   ❌    |       ❌
Read state.json               |      ❌       |  ✅ (VM)   |   ❌    |       ✅
Revoke all sessions           |      ✅       |     ✅     |   ❌    |       ❌
Pause monitor (kill switch)   |      ✅       |     ✅     |   ✅    |       ❌
```

### 📐 Business Rules
- **BR-1101** Credentials, OTPs and session tokens never appear in code, config files, chat, Slack, tickets, screenshots, HAR files or logs. A CI grep check blocks any commit containing the account identifier or token patterns.
- **BR-1102** The monitoring account is dedicated: no human watches on it and it is shared with no other tool. Concurrent-stream conflicts then always mean a monitor bug or a compromise.
- **BR-1103** No payment instrument tied to a person. Option 1: comped by the platform. Otherwise: company card, with the billing contact in the README.
- **BR-1104** **Rotation:** rotate the password/test-number OTP, and re-bootstrap the session, when anyone with access leaves, and at least every 90 days.
- **BR-1105** **Leak response** (runbook `#credential-leak`): (1) "Sign out of all devices" on the account; (2) rotate secrets; (3) delete `state.json` and HAR evidence from the window; (4) re-bootstrap; (5) tell the platform team. Target: done within 1 h.
- **BR-1106** Unexpected **"too many devices"** or a login from an unknown location (if the platform shows it) → treat as a possible compromise → BR-1105.
- **BR-1107** T0 probe tokens (PRD-10) are short-lived and memory/SQLite only, purged after expiry; never exported in alerts.
- **BR-1108** Every target has `auth: required | none`. With no account configured, only `auth: none` targets run, so the system is useful from day 1 (Option 4).

### Asks for the platform approval email
1. Written approval for automated monitoring, including **direct playlist probing (T0)**.
2. **Monitoring account** (Option 1): comped subscription, fixed-OTP test number or OTP off, flagged internal.
3. **Whitelist** the VM IP + account in bot/fraud detection; **exclude from analytics and ads**.
4. Read access to any **real-user analytics** (Conviva / NPAW / Mux), or interest in OpenQoE in the production player (PRD-08 Phase 2).
5. A named **escalation contact** for DRM/CDN/encoder issues and the **release calendar / deploy webhook** (PRD-09 §6).
6. Our load commitments (PRD-10): **max 3 concurrent streams, < 2 req/s, automatic back-off on errors, a kill switch they can trigger**, VM IP and account ID disclosed.

### Acceptance criteria
- `grep -r` across the repo, evidence folder and logs finds no account identifier, password, OTP or token.
- Rotating the secret in the secret manager takes effect on the next login with no redeploy.
- Leak drill: BR-1105 completed end-to-end in ≤ 1 h.
- With no account configured, `auth: none` targets run and alert normally.

---

## Stack

| Layer | Pick |
|---|---|
| Language | Python 3.12 |
| Browser | Playwright (Python) + Google Chrome (`channel="chrome"`, for Widevine) |
| Display / audio | Xvfb + PulseAudio null sink |
| Recording + detection | ffmpeg `x11grab` + `pulse` → `blackdetect`, `freezedetect`, `silencedetect` |
| Player state | `page.evaluate` on `<video>` + `page.on("response")` |
| QoE telemetry | **OpenQoE SDK (injected) → Go worker → Alloy → Mimir/Loki/Tempo → Grafana** |
| Audio language | faster-whisper (small, CPU) |
| Content check | Vision LLM API, anomalies/samples only |
| Scheduling | cron + priority queue feeding persistent surf sessions (PRD-10) |
| Cheap probe (T0) | `requests` against playlists with tokens harvested from the browser (PRD-10) |
| Rate limiting | Token bucket + circuit breaker + daily budget counters in SQLite (PRD-10) |
| Secrets | Cloud secret manager via VM IAM role; `.env` only for the spike (PRD-11) |
| Session bootstrap | x11vnc + noVNC over SSH tunnel (PRD-11, Option 2) |
| Heartbeat | healthchecks.io (PRD-09) |
| Storage | SQLite (→ Postgres with multiple workers) |
| Incident alerts | Slack / Telegram webhook from our state machine |
| Dashboard | Uptime Kuma (Week 1) → Grafana (Week 2+) |
| OTP | Gmail API or SMS Forwarder → webhook |
| Packaging | Docker + docker compose |
| Infra | Monitor VM: 4 vCPU / 8 GB, Mumbai · OpenQoE VM: 2 vCPU / 8 GB (or one 8 vCPU / 16 GB VM) |

---

## Implementation Plan

### Phase 0 · Day 1–2 · Spike & approvals
- [ ] Email the platform team with all 6 asks from PRD-11 (approval incl. T0 probing, monitoring account with fixed OTP, whitelist + analytics/ads exclusion, analytics access, escalation contact + release feed, load commitments + kill switch)
- [ ] Build with **no credentials** first: `auth: none` targets (public test streams + free content) (BR-1108)
- [ ] Ask: do you use Conviva / NPAW / Mux / Bitmovin analytics? Request read access
- [ ] Dedicated subscription account + note the screen limit
- [ ] VM in Mumbai region, Docker installed
- [ ] Chrome (`channel="chrome"`) on Xvfb plays one DRM title
- [ ] ffmpeg x11grab clip shows real frames (not black) → decides BR-205
- [ ] Saved storageState survives 24 h
- [ ] Identify the player library (Shaka / hls.js / Video.js / custom)
- [ ] **OpenQoE spike:** `docker compose up` the stack, inject the SDK into one platform page with `bypass_csp=True`, see events in Grafana

### Week 1 · Auth + basic probe + alerts
- [ ] Repo + Dockerfile + docker-compose (monitor + uptime-kuma)
- [ ] `targets.yaml` with 10 priority channels
- [ ] `auth.py`: session check, login + OTP fetch (PRD-01)
- [ ] `check.py`: open → play → JS samples → BR-201/203
- [ ] `store.py`: SQLite schema (PRD-06)
- [ ] State machine + Slack alert + Kuma push
- [ ] Evidence bundle with HAR sanitising
- [ ] cron live on 10 channels (shadow mode)
- [ ] **Heartbeat to healthchecks.io + disk guard + NTP (PRD-09 §1)**
- [ ] **Secrets via cloud secret manager; CI grep check (PRD-11)**
- [ ] **Load safety: concurrency cap, token bucket, retry cap, overlap lock, kill switch (PRD-10 BR-1001…1007)**
- [ ] **`severity` in targets.yaml; slot allocation by tier (PRD-09 §4)**
- [ ] **ADR-001 build-vs-buy and ADR-005 account agreement written**

### Week 2 · Eval harness + full playback + OpenQoE
- [ ] ffmpeg recording + black/freeze/silence detectors
- [ ] Live rules BR-206/207/208
- [ ] Refactor to pure `decide()` (BR-701)
- [ ] Fault-injection scripts → golden set v1
- [ ] `run_eval.py` with gates
- [ ] **`qoe.py`: vendor the SDK at a pinned commit, injection shim, flush (PRD-08)**
- [ ] **OpenQoE stack on its own VM; worker firewall allowlist (BR-808)**
- [ ] **Grafana: target filter, run_id trace link in alerts, trend alerts → #ott-qoe-trends**
- [ ] PRD-02 detectors pass eval → alerting
- [ ] **`pages.py` page objects + fallback chains + `SELECTOR_BROKEN` (PRD-09 §2)**
- [ ] **Cross-target correlation → `PLATFORM_WIDE` (PRD-09 §3)**
- [ ] **T0 stream probe + token harvesting + escalation to T1 (PRD-10)**
- [ ] **Request blocking + forced low rendition + daily HD sample (PRD-10)**
- [ ] **Circuit breaker + daily budget counters (PRD-10 BR-1003/1005)**
- [ ] Scale to 30 priority channels

### Week 3 · Audio, subtitles, AI
- [ ] Track listing via player API + UI fallback
- [ ] Silence per track + faster-whisper language ID
- [ ] Subtitle load + activeCues checks
- [ ] Content check L1/L2
- [ ] Vision LLM L3 + JSON contract + budget cap
- [ ] Golden set v2 (lang + wrong content + hard negatives)
- [ ] **Persistent channel-surf sessions + priority queue (PRD-10 T1)**
- [ ] **Adaptive intervals + jitter; logo template match + verdict cache (PRD-10)**
- [ ] PRD-03/04 pass eval → alerting

### Week 4 · Catalog + hardening + handover
- [ ] Catalog import/crawl + nightly rotation
- [ ] Morning digest (BR-502)
- [ ] 7-day shadow review → threshold tuning
- [ ] Remove Uptime Kuma once Grafana has run 1 week without gaps
- [ ] **`runbook.md` per failure class, linked from every alert (PRD-09 §7)**
- [ ] **Monitor Health SLO panel + first fault-injection drill (PRD-09 §5)**
- [ ] **Release coupling: smoke test + eval on platform deploy (PRD-09 §6)**
- [ ] Ownership named in README; weekly review scheduled
- [ ] **Leak drill (BR-1105) + pause drill (BR-1007) + 24 h budget verification (BR-1003)**
- [ ] Handover demo with live fault injection
- [ ] Present the PRD-08 Phase 2 proposal (SDK in the production player)

### Repo layout
```
ott-monitor/
├── Dockerfile              # playwright/python base + chrome + xvfb + pulseaudio + ffmpeg
├── docker-compose.yml      # monitor (+ uptime-kuma in week 1)
├── openqoe/                # git submodule of openqoe-dev at pinned SHA (stack compose lives here)
├── vendor/
│   ├── openqoe-sdk.js      # built SDK bundle from the pinned SHA
│   └── OPENQOE_VERSION
├── crontab
├── targets.yaml
├── .env.example            # creds, webhooks, OPENQOE_WORKER_URL (real .env never committed)
├── check.py                # entry: python check.py --target star-sports-1
├── auth.py                 # PRD-01
├── record.py               # ffmpeg + detectors (PRD-02/03)
├── decide.py               # pure decision rules — eval replays this
├── ai.py                   # whisper + vision LLM (PRD-03/04)
├── qoe.py                  # OpenQoE injection + flush (PRD-08)
├── store.py                # sqlite + state machine + alerts (PRD-00/06)
├── correlate.py            # PLATFORM_WIDE grouping (PRD-09 §3)
├── probe.py                # T0 no-browser stream probe (PRD-10)
├── surf.py                 # persistent T1 sessions + priority queue (PRD-10)
├── budget.py               # token bucket, circuit breaker, daily caps, kill switch (PRD-10)
├── secrets.py              # secret-manager reads (PRD-11)
├── control.yaml            # paused: false  ← kill switch (BR-1007)
├── refs/                   # channel logo templates (PRD-10 AI reduction)
├── pages.py                # ALL selectors + fallback chains (PRD-09 §2)
├── sweep.py                # PRD-05
├── runbook.md              # one section per failure class (PRD-09 §7)
├── docs/adr/               # 001-build-vs-buy.md ... (PRD-09 §8)
└── eval/
    ├── inject/             # fault-injection scripts
    ├── golden/
    └── run_eval.py         # PRD-07
```

### `targets.yaml` example
```yaml
account:
  plan_screens: 4
  licence_url_pattern: "**/widevine/**"
heartbeat_url: https://hc-ping.com/<uuid>
load:                           # PRD-10
  t0: true                      # false if direct playlist probing isn't approved (BR-1013)
  req_per_s: 2
  burst: 10
  daily: { t1_plays: 2000, licences: 2000, gb: 10 }
  force_low_rendition: true
defaults: { interval_min: 30, watch_s: 25, skip_s: 0, qoe: true, severity: P2, auth: required }
targets:
  - id: star-sports-1
    type: live
    url: https://platform.example/live/star-sports-1
    severity: P1                # auto-promoted to P0 during EPG event windows (BR-931)
    interval_min: 10
    priority: 1
    expected:
      content_id: "ch_1021"
      channel_name: "Star Sports 1"
      audio: [hi, en]
      allowed_langs: [hi, en]
      subs: []
      epg_ref: "star-sports-1"
  - id: movie-pushpa-2
    type: vod
    url: https://platform.example/movie/pushpa-2
    severity: P3
    skip_s: 10
    expected: { title: "Pushpa 2", audio: [te, hi, ta], subs: [en] }
  - id: control-bipbop          # control stream (BR-004), no credentials (BR-1108)
    type: live
    auth: none
    url: https://devstreaming-cdn.apple.com/videos/streaming/examples/img_bipbop_adv_example_ts/master.m3u8
    severity: P1
```

### Dockerfile essentials
```dockerfile
FROM mcr.microsoft.com/playwright/python:v1.49.0-jammy
RUN apt-get update && apt-get install -y xvfb pulseaudio ffmpeg && rm -rf /var/lib/apt/lists/*
RUN playwright install chrome
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt   # playwright, faster-whisper, pyyaml, requests, rapidfuzz
COPY . .
CMD ["sh","-c","Xvfb :99 -screen 0 1280x720x24 & pulseaudio -D --exit-idle-time=-1 && pactl load-module module-null-sink sink_name=mon && cron -f"]
```

### Building the vendored SDK
```bash
git submodule add https://github.com/openqoe/openqoe-dev openqoe
cd openqoe && git checkout <PINNED_SHA>
cd sdk && npm install && npm run build && npm test
cp dist/<browser-bundle>.js ../../vendor/openqoe-sdk.js     # pick the browser/UMD build
echo <PINNED_SHA> > ../../vendor/OPENQOE_VERSION
cd .. && docker compose up -d                                # worker + Alloy + Mimir/Loki/Tempo + Grafana
```

### Crontab
```
*/10 * * * *    cd /app && python check.py --priority 1
*/30 * * * *    cd /app && python check.py --priority 2 && python auth.py --session-check
0 6,14,22 * * * cd /app && python auth.py --full-login
0 1 * * *       cd /app && python sweep.py
0 9 * * *       cd /app && python store.py --digest
```

---

## Skills

**Found in the catalog:** `business-logic-dev` (used to structure these PRDs). There's no skill specific to OTT monitoring, video QA or detector evaluation.

**Installed and used during build:** `playwright-expert` · `python-pro` · `monitoring-expert` · `sre-engineer` · `test-master` · `debugging-wizard` · `devops-engineer`.

**Please upload:**
- **Evaluation skills:** the scoring rubric and QA sign-off steps → plug into PRD-07.
- **Past incident list / QA test cases** for the platform → day-1 golden-set positives.
- **Platform specifics:** player library, login method, screen limit, channel list / EPG source.
