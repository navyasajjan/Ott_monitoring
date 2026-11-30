# Product plan: from POC monitor to a configurable OTT monitoring product

Answer to the brief in [Dashboard.md](Dashboard.md) (section 18). **Status: waiting for approval. No code is written yet.**
Written 2026-11-30. Visual reference: the "OTT Monitor — Quality Operations" HTML mock. The brief expects it at `docs/design/ott-monitor.html`, but that file does not exist yet.

## 1. Where we are today (architecture assessment)

| Part | What exists | Size |
|---|---|---|
| Engine | `poc/monitor/`: one playback in real Chrome (`playback/browser.py`). The verdict comes from `detection/rules.py decide()`, and extra checks come from `checks/` (account, availability, content, controls, subtitles, ads) | ~2,900 lines of Python |
| Config | `targets.yaml` (what to check), `app_map.yaml` (aha selectors and texts), thresholds as constants in `rules.py` | 3 files |
| Results | one folder per run in `poc/runs/` (606 so far) and `runs/sweep/results.jsonl` for the catalogue sweep | files, no database |
| Dashboard | FastAPI (`monitor/dashboard/`) with 8 read endpoints plus run start/stop and pause. React UI (8 pages, 11 components) | read-mostly |
| Proof | 218 pytest tests; `inject.py` catches 24 of 24 faults; hard negatives pass | |
| POC pass criteria | DRM 🟡, faults + alerts 🟡 (Slack not set up), **48 h with no false alarm ⏳ not started**, clip with every alert 🟡 | README Status |

**The key fact for the design:** one playback produces **every** verdict at once (start, buffering, frozen, black, silence, live edge, title, controls, subtitles, ads). A "test" here is not a separate script. It is a **rule applied to a playback**. So "run a package of 30 tests" must still mean **one playback per target**, not 30 playbacks. Anything else breaks the load rule (BR-001, one stream at a time).

## 2. What is built, measured against the mock's 47 tests

✅ built (code and tests) · 🟡 partly built · ❌ not built · ⛔ not allowed or not possible

| Category | ✅ | 🟡 | ❌ / ⛔ |
|---|---|---|---|
| Authentication | Session persistence (SESSION_EXPIRED, SESSION_LIFETIME_DROP), Subscription (PLAN_EXPIRING, ACCOUNT_EXPIRED), Premium access (ENTITLEMENT_BROKEN) | | Login availability ❌; **OTP login ⛔ (rule 7: a person types the OTP)** |
| Playback | VOD playback, Startup time, Buffering, Freeze, Pause/resume, Seek | Unexpected end (LIVE_ENDED, PLAYER_ERROR) | |
| Audio & video | Missing audio / silence (AUDIO_SILENT), Black screen | | Audio language switch ❌, Resolution ❌, AV sync ❌ |
| Content | Wrong content (WRONG_CONTENT), Missing content (NOT_AVAILABLE, PLAY_MISSING), Subtitle availability and rendering | Subtitle switching, Metadata (DURATION_MISMATCH) | Subtitles not yet proven on aha |
| Live TV | Channel availability, Stream continuity (LIVE_STALLED), Live edge (LIVE_NOT_LIVE) | | Channel switching ❌, Event availability ❌ |
| Ads | Pre-roll, mid-roll, resume, stuck ad, ad-free plan | **all in shadow mode** (no alert yet, not run on aha) | |
| API & DRM | | Manifest, segments, Widevine errors, timeouts (seen as NO_START, BUFFERING, PLAYER_ERROR) | API checks ❌; **PlayReady ⛔ (Chrome has no PlayReady)** |
| UI & navigation | | Category browsing (sweep reads the catalogue), Content details | Homepage, Banner, Search ❌ |

Roughly: **24 built, 9 partly built, 14 not built or not possible.** The Test Cases page has to show exactly this. The brief says "do not mark unimplemented tests as operational".

## 3. Gaps and conflicts in the brief

Most of the mock's pages are empty shells: 15 of 32 pages are "Reserved". These parts of the brief clash with our safety rules and must change:

| Brief asks for | Rule | Plan |
|---|---|---|
| Retry policies, concurrency limits | BR-001 / rule 4: one stream, no automatic retry on a platform | Retry is allowed only on `source: test` targets. Concurrency is fixed at 1 and shown read-only |
| Onboard platforms from the dashboard | Rule 3: a written OK and a non-personal account are needed first | The onboarding wizard keeps an **approval gate**: a platform stays "Draft" (no runs) until someone records the OK |
| Test accounts in the UI | Rule 8: credentials only in `.env` / `secrets/` | The UI shows only a **reference** (`secrets/state-x.json`, last login, expiry), never the value |
| Free-form "Click element / Type text" builder | Small scope, rule 11 (selectors come from app_map) | The builder combines **our checks and parameters**. Selectors come from the platform's app_map. No raw scripts |
| Android TV, Samsung, LG, iOS devices | We have only web Chrome | They are shown as "Unsupported", and Phase 7 only |
| Email, Teams, WhatsApp, AI features | Rule 1 (ask before installing), rule 10 (no new dependency without a need) | Phase 6–7, each with its own OK |
| Fault Simulation Lab | Rule 6: test and lab targets only | It reuses `inject.py`, and its target list shows only `source: test` / `lab` |

## 4. Target architecture (small)

```
React UI ──► FastAPI (existing app) ──► store.py (SQLite, Python stdlib, nothing to install)
                                    └─► jobs.py (existing, one job at a time, honours PAUSE)
                                              └─► check.py / sweep.py (unchanged engine)
registry.py: the list of real checks, each mapped to its result codes and honest status
```

- **No new services, no new packages.** SQLite comes with Python.
- The engine stays as it is. A package decides **which targets to play** and **which result codes count**. It does not change how a playback runs.
- `targets.yaml` stays the home of targets until Phase 4. It moves to the database only once the dashboard can edit it safely.

## 5. Database (Phase 1 tables only)

| Table | Columns |
|---|---|
| `tests` | id, name, category, codes (the result codes it owns), status (built/partial/none/blocked), version |
| `packages` | id, name, archived, created_at, updated_at |
| `package_tests` | package_id, test_id, position |
| `package_targets` | package_id, target_name (a name from targets.yaml) |
| `executions` | id, package_id, started_at, ended_at, state (queued/running/passed/failed/cancelled/blocked), config_snapshot (JSON) |
| `execution_runs` | execution_id, run_folder (links to the existing `runs/` folder, so no evidence is copied) |

Later phases add: test_versions, actions, journeys, collections, plans, incidents, audit_log.

## 6. API (Phase 1)

| Endpoint | What it does |
|---|---|
| `GET /api/tests` | registry, status and last result for each test |
| `GET/POST /api/packages`, `PUT /api/packages/{id}`, `POST …/{id}/duplicate`, `POST …/{id}/archive` | package editing |
| `POST /api/packages/{id}/run` (optional `tests`, `targets`) | starts **one** job through the existing jobs.py. 409 if a job is already running, 423 if paused, max 200 targets |
| `GET /api/executions`, `GET /api/executions/{id}` | history, with each run linked to its existing run detail page |

All of these sit behind the dashboard's existing basic auth. Every write goes to `audit_log`.

## 7. Frontend

The new sidebar groups follow the mock. Pages that do not exist yet are **left out of the sidebar** instead of showing "Reserved" shells.
Phase 1 adds `pages/TestsPage.tsx`, `pages/PackagesPage.tsx` and `pages/PackageDetailPage.tsx`. It reuses `Badge`, `RunPanel`, `LogPanel`, `Toast`, `useHash` and `api/getJSON`/`postJSON`. No new UI library.

## 8. Files

| Action | Files |
|---|---|
| New | `poc/monitor/registry.py`, `poc/monitor/store.py`, `poc/monitor/dashboard/routes/packages.py`, the 3 pages above, `poc/tests/test_registry.py`, `poc/tests/test_packages.py` |
| Change | `dashboard/app.py` (add the router), `dashboard/services/jobs.py` (a job can carry a package id), `App.tsx` (routes and sidebar), `api/types.ts` |
| Unchanged | `check.py`, `sweep.py`, `inject.py`, `rules.py`, `checks/`, `targets.yaml`, `app_map.yaml`. No detector change, so rule 13 does not apply |

## 9. Migration

Nothing has to move. The SQLite file (`poc/runs/monitor.db`, git-ignored) is created on first start. The registry is filled from `registry.py`. Default packages (Smoke, Playback, Live, Content, Subtitles, Ads-shadow, Account) are created once. Existing run folders show up in history as "no package".

## 10. Phases

| Phase | Delivers | Acceptance | Gate |
|---|---|---|---|
| **0 (recommended first)** | Slack alerts on, Docker run, 48 h clean run | POC criteria 2–4 green | finishes the POC we were asked to prove |
| **1** | Test registry, packages, real package runs, history | Every test shows its true status; a package run starts real playbacks one at a time; pause and busy are respected; pytest green | your OK on this plan |
| 2 | Action library (our checks as typed actions), test builder, versions | A new test built from existing checks runs with no code change | Phase 1 used for a week |
| 3 | Platform builder and discovery (approval gate, app_map editor) | aha config edited from the UI; Manorama stays Draft | Manorama allowlist working |
| 4 | Catalogue, collections, coverage, monitoring plans (targets move into the database) | Sweep batches start from a collection; the 200 cap holds | |
| 5 | Journeys, scheduling | A "Watch a movie" journey gives step-by-step results | |
| 6 | Incidents, CP comparison, reports | Dedup, human-approved escalation | Teams/WhatsApp OK |
| 7 | More devices, distributed workers, AI | each its own plan | budget and approvals |

## 11. Risks and open decisions (you choose)

1. **Phase 0 before Phase 1?** The product work delays the 48 h proof. I recommend Phase 0 first, or both side by side with Phase 1 kept small.
2. **The dashboard stops being "read-only by default".** [dashboard-purpose.md](dashboard-purpose.md) and the PRD would change. This becomes decision D-51.
3. **SQLite** as the store (stdlib, no install). The alternative is YAML files written by the API.
4. **Save the HTML mock** at `docs/design/ott-monitor.html` so the brief's link works.

## 12. Testing and rollback

- Tests first (rule 12). `test_registry.py` checks that every code a test claims exists in the engine, and that no test is "built" without one. `test_packages.py` covers editing, archiving, and refusing a run when busy, paused or over 200 targets.
- Before "done": dashboard up, `pytest` green, then one real package run on test streams. aha runs only with the kill switch off and on your OK.
- Rollback: every change is in new files plus one router line. Removing the router line returns the old dashboard. Deleting `monitor.db` loses only packages, never runs or evidence.
