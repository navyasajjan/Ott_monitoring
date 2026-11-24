# Build prompt: Monitor Dashboard (paste into Claude Code)

> Read `docs/dashboard-purpose.md` first for who uses this and why. Then build the dashboard below for the OTT Stream Monitor POC.

---

## Goal
Build a small internal website that shows **what the Playwright monitor is doing right now, what it checked, what it found, and the evidence**, so the monitoring team, the maintainer and stakeholders can watch and trust the bot.

## Constraints (follow these)
- **Don't change detection logic.** `decide.py` rules and thresholds stay as they are. Only add instrumentation (events, status, traces) and the website.
- **Minimal dependencies:** Python backend with **FastAPI + uvicorn** (plus `jinja2` if you use server templates). Frontend is **plain HTML + CSS + vanilla JS** (one small charting library from a CDN is OK, e.g. Chart.js). No React/Node build step.
- Reads from the monitor's existing outputs (results store, evidence folder) plus the new event and status files below. **One source of truth:** don't duplicate verdict logic in the UI.
- **Security:**
  - Binds to `127.0.0.1` by default; optional HTTP basic auth from `.env` (`DASHBOARD_USER`, `DASHBOARD_PASSWORD`) when exposed on the VM.
  - Never read, show or serve `.env`, `state.json`, cookies or tokens.
  - Serve evidence only from the evidence folder, with path-traversal protection.
- **Respect monitor safety rules:** "Run now" and "Pause" go through the same locks, kill switch and limits as cron (one playback at a time, overlap lock, no retries on staging/production targets).
- Works on desktop and phone, light and dark mode, and every status has text + icon, not colour only.

---

## Part 1: Instrument the monitor (data the UI needs)

### 1a. Step events: what Playwright did
During every run, `check.py` appends events to `data/events/<run_id>.jsonl`:
```json
{"ts":"2026-11-23T10:15:02.120+05:30","run_id":"…","target":"live-xyz","step":"open_target","status":"ok","detail":"200 in 1.8 s"}
```
Steps, in order (add others if the code has them):
`start` · `load_session` · `open_target` · `dismiss_popups` · `play` · `first_frame` · `sampling` (one event per second with `currentTime`, `presentedFrames`, `buffered`, `readyState`, `paused`) · `record_start` · `record_stop` · `ffmpeg_detect` · `decide` · `alert` · `end`.
Each event has `status`: `ok` | `warn` | `fail` | `skipped`, and a short human `detail`.

### 1b. Live status: what's happening now
`data/status/current.json`, overwritten every second while a run is active:
```json
{"state":"running|idle|paused","run_id":"…","target":"live-xyz","step":"sampling","step_index":7,
 "started_at":"…","elapsed_s":14,"next_run_at":"…","latest_screenshot":"data/status/latest.jpg"}
```
During `sampling`, save a downscaled screenshot (`latest.jpg`, ≤ 640 px wide, JPEG quality 60) every 2 s. **Live view only:** overwrite it, don't keep history. It may be black on DRM content; that's expected and must be labelled in the UI.

### 1c. Run record
If not already stored, write one record per run (SQLite table `runs` or `data/runs.jsonl`):
`run_id, target, env, started_at, duration_ms, result, reasons[], summary (plain text template), metrics {ttff_ms, stall_ms, frames_presented, black_s, silence_s, …}, evidence_path, alert_sent (bool)`.

### 1d. Playwright trace (what Playwright did, in full)
Start `context.tracing.start(screenshots=True, snapshots=True)` for every run. **Save** `trace.zip` into the run's evidence folder **on FAIL / WARN / MONITOR_ERROR, and for 1 in 10 PASS runs**; otherwise discard. The UI offers a download plus the command `npx playwright show-trace <path>`. **Don't** link to the online trace viewer: traces may contain session data.

### 1e. Monitor health
`data/status/health.json`, updated each cycle: `last_cycle_at`, `cycles_today`, `runs_last_hour`, `heartbeat_ok`, `session_state` (`ok` | `expired`), `paused` (kill switch), `disk_used_pct`, `last_error`.

---

## Part 2: The website

### Pages

**1. Overview** (`/`)
- **Top banner** with the monitor's state: Running / Idle / Paused / Session expired / Monitor silent (no cycle in 30 min). Text + icon + colour.
- **Target tiles:** one per target. Name, type (live/vod/sports), current state (OK / Suspect / Down / Blocked), last result with plain summary ("Played fine, started in 3.2 s"), last checked ("4 min ago"), next check, and a strip of the last 12 results as small coloured squares with tooltips.
- **Counters:** checks today, failures today, open incidents, false alerts (from labels, see Run detail).
- Auto-refresh every 10 s without a full page reload.

**2. Live now** (`/live`)
- If running: target name, run id, elapsed time, and a **step timeline** (the steps from 1a) showing done ✓ / current ● / pending ○ / failed ✗, each with its detail text.
- **Live screenshot** (`latest.jpg`), refreshed every 2 s, with the note "may appear black for DRM content; playback is measured from the frame counter".
- **Live gauges/sparklines:** `currentTime`, frames presented per second, buffer ahead (seconds). Updated every second from events.
- If idle: "Idle: next check <target> at <time>" plus the most recent run's summary.
- Poll `GET /api/status` every 1–2 s (no WebSockets needed for the POC).

**3. Run history** (`/runs`)
- Table: time, target, env, result, plain summary, duration, alert sent.
- Filters: target, result, date range. Pagination (50 per page). Newest first.
- Each row opens Run detail.

**4. Run detail** (`/runs/<run_id>`)
- **Verdict card:** result, plain summary, rules fired with plain explanations (e.g. `BR-204` → "Frames stopped for 6 s while the clock kept moving").
- **What Playwright did:** the step timeline from the events file, with timestamps and durations.
- **Charts** of the samples: `currentTime`, frames presented, buffer ahead over the run, with stalls/freezes shaded.
- **Network summary:** counts and status codes per type (playlist, segment, licence, other), and slowest requests. Built from the sanitised HAR.
- **ffmpeg findings:** black / freeze / silence intervals.
- **Evidence:** inline video player for the clip, screenshot gallery, downloads (sanitised HAR, `trace.zip`) and the `show-trace` command with a Copy button.
- **Label this result:** buttons "Real problem" / "False alarm" / "Not sure", saved to `data/labels.jsonl`. These feed false-alert numbers and the golden set (PRD-07 BR-702).
- Previous/next run for the same target.

**5. Incidents** (`/incidents`)
- Open incidents first: target, reason, started, duration so far, link to the runs. Then resolved incidents with start, end, duration.

**6. Fault lab** (`/lab`)
- Reads the latest `inject.py` / eval results file. Per fault class: runs, caught, **catch rate**, average detection time; plus the healthy set: runs, **false alerts per 100 checks**.
- Clear pass/fail against POC criteria: catch rate ≥ 90%, false alerts = 0 on the healthy set.
- Timestamp and git commit of the evaluated code.

**7. Monitor health** (`/health`)
- Everything from 1e, plus **load**: runs per hour (chart, last 24 h), max concurrency used, against the limits (1 playback at a time).
- Session state with instructions if expired: "Run `python check.py --login` on the VM."
- Disk usage and evidence retention status.

**8. Targets** (`/targets`)
- Read-only view of `targets.yaml`: id, type, env, URL (shortened), interval, expected audio/subtitles. No editing in the UI.

### Controls (protected; confirm dialog built into the page, no `alert()`)
- **Pause / Resume:** writes the kill switch (`control.yaml`). Shows who paused and when.
- **Run now** (on a target tile or in Run history): queues one run. It waits for the overlap lock, refuses while paused or when the session is expired, and shows "queued → running → done".
- Both are logged to `data/audit.jsonl` (time, action, user).

### API (JSON, used by the pages)
`GET /api/status` · `GET /api/health` · `GET /api/targets` · `GET /api/runs?target=&result=&from=&to=&page=` · `GET /api/runs/{id}` · `GET /api/runs/{id}/events` · `GET /api/incidents` · `GET /api/lab` · `POST /api/control/pause` · `POST /api/control/resume` · `POST /api/runs/now {target}` · `POST /api/runs/{id}/label {label}` · `GET /evidence/{run_id}/{file}` (safe file serving)

### Design
- Clean, calm, information-dense: neutral background, one accent colour, status colours (green OK, amber warn/suspect, red fail/down, grey blocked/idle), always paired with text and an icon.
- System font stack; numbers in tabular figures; times in IST with relative times ("4 min ago") and the exact time on hover.
- Sticky top nav: Overview · Live now · Runs · Incidents · Fault lab · Health · Targets.
- Empty states that explain what to do ("No runs yet: start the monitor with …").
- Responsive: tiles stack on a phone; tables scroll horizontally.

---

## Part 3: Files, run command, tests

```
poc/
├── dashboard/
│   ├── app.py              # FastAPI app: pages + API + safe evidence serving
│   ├── readers.py          # read runs, events, status, health, lab results, labels
│   ├── templates/          # Jinja pages (or static HTML that calls the API)
│   └── static/             # app.css, app.js (vanilla), chart lib if vendored
├── data/
│   ├── events/ status/     # written by check.py (Part 1)
│   ├── labels.jsonl  audit.jsonl
└── tests/test_dashboard.py
```
- **Run:** `uvicorn dashboard.app:app --host 127.0.0.1 --port 8080` (add a `make dashboard` or README line). In Docker, add a `dashboard` service to compose that shares the `data/` and `evidence/` volumes and only listens on localhost unless auth is configured.
- **Tests** (pytest, using FastAPI's TestClient with small fixture files):
  - every page returns 200 with empty data and with sample data
  - `/evidence/../../.env` and other traversal attempts → 404
  - no response ever contains the contents of `.env` or `state.json`
  - "Run now" is refused while paused or while another run holds the lock
  - labels are written and read back
- Update the README with screenshots of Overview, Live now and Run detail.

## Acceptance criteria
1. While `check.py` runs, **Live now** shows the current step and a live screenshot within 2 s, and the step timeline advances in order.
2. After a run, **Run detail** shows verdict, plain summary, step timeline, charts, network summary, clip and (for FAIL) a downloadable trace.
3. `inject.py` results appear in **Fault lab** with catch rate per fault and false alerts per 100 checks.
4. Pause stops new runs within one cycle; Resume restarts them; both appear in the audit log.
5. Nothing secret is reachable; all tests pass; the monitor's PASS/FAIL results are unchanged by the instrumentation (re-run `inject.py` and compare).

## Build order
1. Part 1 instrumentation + tests (re-run `inject.py`: results must match before/after).
2. API + Overview + Run history + Run detail.
3. Live now.
4. Incidents, Fault lab, Health, Targets.
5. Controls (Pause / Run now) + audit + auth.
6. README + screenshots.

Show me the Overview and Run detail pages running on sample data after step 2 before continuing.
