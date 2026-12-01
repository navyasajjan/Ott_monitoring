# Pipeline plan: from test packages to an Automated Testing Pipeline

Answer to the brief in [ui.md](ui.md) (section 16). **Status: approved 2026-12-01 with the 5 recommendations (D-54). B2 done (D-55); P1 done (D-56, D-57); P2 done (D-58); P3 done (D-59); next P4.**
Written 2026-12-01. It builds on [product-plan.md](product-plan.md) (Phase 1 done, D-51) and [backend-plan.md](backend-plan.md) (B1 done, D-53; B2 planned).

## 1. Where we are today

| Part | What exists | Fits the brief? |
|---|---|---|
| Engine | `monitor/playback/browser.py` `_watch()`: one Chrome session does **one fixed flow**: open page → close popups → click Play → sample every 1 s → shadow checks (title, length, app error, subtitles, pause/seek, ads) → screenshot → ffmpeg black/silence → `decide()` | ✅ the right engine, but its steps are hard-coded in one function |
| Checks | `checks/` (account, availability, content, controls, subtitles, ads), `player_api.py`; one result shape `{check_type, status, code, reason, evidence, readings}` | ✅ already step-sized; this becomes the Action Library |
| Platform config | `app_map.yaml` (aha selectors, menu texts), `targets.yaml` (URLs, logins), thresholds in `rules.py` | 🟡 aha only, no navigation map, no versions |
| Tests | `registry.py`: 47 tests, honest status, each = result codes of one playback | 🟡 fixed list; no user-made tests |
| Packages | Postgres `packages` + `executions`; run = `check.py --target …` per target via one job slot | 🟡 no steps, no per-step result |
| Jobs | API starts a child process (D-48); B2 (worker + `jobs` queue in Postgres) is planned | ❌ until B2 |
| Results | run folders (`log.txt`, `result.json`, `samples.json`, shot, clip) + `runs` index table | 🟡 log is plain text, no categories, no step rows |
| UI | React: Overview, Live now, Runs, Run detail, Incidents, Catalogue, Health, Targets, Test Cases, Packages, Package detail | 🟡 no project landing, no builder |
| Proof | 246 pytest tests; `inject.py` 14/14 rows CAUGHT | ✅ must stay green |

**The key fact stays:** one playback gives many verdicts. A user-made flow is **one browser session running ordered steps**; the "watch playback" step runs today's sampler + `decide()`. A flow never opens one playback per assertion.

## 2. Reuse, refactor, build new

| Brief item | Works today | Refactor | New |
|---|---|---|---|
| Select a project | | | Project landing (aha active, ManoramaMAX "Blocked: Akamai", D-46) |
| Test definitions + versions | registry (fixed) | registry entries become read-only "built-in" tests | `test_defs` + `test_versions` |
| Action Library | checks/, player_api, the playback loop | split `_watch()` into session open / page steps / watch / close (same code, moved) | `monitor/flow/actions.py`: id, params, needs, platforms, timeout, evidence |
| One engine for all tests | `check_once` | `check_once` = the built-in "Play target" flow run by the same interpreter | `monitor/flow/engine.py` (~200 lines) |
| Validation | allowlist (D-35), 200 cap (D-48) | | `monitor/flow/validate.py` |
| Step results, evidence | one verdict per run | | `step_results` rows; evidence stays in the run folder |
| Structured logs | `log.txt` lines via `say()` | `say(msg)` → `log(category, msg)`, still writes log.txt | `exec_logs` table, filter/search/download |
| Packages with flows | packages of registry tests | `packages.tests` holds `{kind: builtin\|flow, id, version}` | add/remove/reorder, run one / selected / all |
| Durable jobs | | | B2 worker + queue (already planned): **this is the job mechanism** |
| Pipelines | | | `pipelines` + versions, run serially by the worker |
| Onboarding | app_map.yaml, targets.yaml, login (D-40) | move into `project_configs` with versions | wizard with an approval gate (rule 3) |
| Record & replay | headed login browser (D-40) | | recorder (later) |
| AI-assisted | | | later, needs an API key (rule 1) |
| Scheduling, coverage | cron, sweep.py | scheduler inside the worker; sweep becomes a coverage strategy | later |

## 3. Conflicts with our safety rules (the plan follows the rules)

| Brief asks | Rule | Plan |
|---|---|---|
| Retry behaviour per step / pipeline | BR-001, Safety 4: never an automatic retry on a platform | Retry allowed only on `source: test/lab` projects. On a platform the validator rejects `retry > 0`. A **wait with a timeout** (wait for element, wait for page) is allowed: it is not a second request for a stream |
| Parallel branches | Safety 4: one stream at a time | Branches are logical only. The worker runs every step and branch one after another. The validator rejects anything that would need two playbacks at once |
| Free selectors from recording or the builder | Rule 11: selectors come from app_map | Steps name a **mapping key** (`movies_tab`, `play_button`). The recorder proposes new mapping keys (role + accessible name first, CSS last) for the user to accept into the project config. No raw CSS inside a test |
| "Authenticate" action | Safety 7: a person types the OTP | `authenticate` only **checks** the saved login (My Aha "Active plan:"). If logged out → step BLOCKED "re-login needed". The login itself stays `check.py --login` |
| Onboard any OTT app | Safety 3: written OK + non-personal account | New project = **Draft**; nothing runs until the OK is recorded (who, when, link). Manorama stays Blocked |
| Test accounts in the UI | Safety 8 | UI shows only a reference (state file name, last login, expiry), never a value |
| Catalogue playback coverage | Safety 5 | Playback coverage = sweep batches, max 200, then stop for review |
| AI generates tests | Rules 1, 10 | Phase P6, own OK: needs an Anthropic API key in `.env` and the `anthropic` package. Output is JSON only, validated like any flow; never code |
| Celery / Temporal | Rule 10 | Not needed: the Postgres queue (B2, `SKIP LOCKED`) is durable and survives restarts. Revisit only with several worker machines |
| Fault injection from the UI | Safety 6 | Only on `source: test/lab` targets, as today |

## 4. UI structure

```
Landing: Automated Testing Pipeline ── project cards (aha, ManoramaMAX [Blocked], + Add project)
   card: environment, devices (Web Chrome), state, tests, packages, failures 24 h, last run

Inside a project (sidebar, 7 items):
 1 Overview          today's Overview + Health (counts, latest run per target, live now)
 2 Test Packages     list → package detail (tests, order, targets, run all/selected/one, history)
 3 Test Cases        built-in (registry, honest status) + flows (draft/validated/published)
                     → Test detail (objective, steps, versions, last result, history)
                     → Flow Builder (step list: add from Action Library, params, assertions,
                        on-fail, wait/timeout, up/down reorder, Validate, Trial run, Publish)
 4 Automated Pipeline  stages of tests/packages with "after" links, on-fail, Run / Cancel
 5 Run History       today's Runs + executions; Run detail gains a Steps table and Logs tab
 6 Issues & Logs     Incidents + log search (category, level, text) + download
 7 Project Settings  config (mappings, navigation, player), targets, accounts (reference only),
                     approval record, Catalogue/coverage, Live now's Run panel, Pause
```

Today's pages are kept and moved under these 7; no page is lost. Reorder uses up/down buttons (no drag-and-drop library). The pipeline view is our own small SVG of stages and arrows, backed by the saved definition (no new library; ask first if one is wanted).

## 5. Test definition schema (JSON, stored per version)

```json
{
  "schema": 1,
  "name": "Movie opens and plays with subtitles",
  "objective": "A subscriber can open a movie from Movies and watch it with English subtitles",
  "requirements": ["BR-201", "PRD-15 F1"],
  "tags": ["functional", "playback", "subtitles"],
  "context": {"project": "aha", "environment": "staging", "device": "web-chrome", "auth": "required"},
  "preconditions": [{"action": "authenticate"}],
  "steps": [
    {"id": "s1", "action": "open_app"},
    {"id": "s2", "action": "navigate", "params": {"to": "movies"}},
    {"id": "s3", "action": "assert_visible", "params": {"key": "content_card", "min": 1}, "timeout_s": 15},
    {"id": "s4", "action": "select_content", "params": {"by": "title", "value": "Aadi Shambhala"}},
    {"id": "s5", "action": "assert_text", "params": {"key": "detail_title", "equals": "{s4.title}"}},
    {"id": "s6", "action": "start_playback"},
    {"id": "s7", "action": "watch_playback", "params": {"window_s": 30},
     "assert": {"no_codes": ["NO_START", "BUFFERING", "FROZEN", "BLACK", "AUDIO_SILENT"]}},
    {"id": "s8", "action": "enable_subtitles", "params": {"lang": "en"}, "when": "s7.passed"},
    {"id": "s9", "action": "check_subtitles", "params": {"lang": "en"}}
  ],
  "on_fail": "stop",
  "evidence": {"screenshot": "on_fail", "clip": "on_fail"}
}
```

Rules: `action` must exist in the registry; `params` are checked against that action's model; `key` must exist in the project's mapping; `{s4.title}` may only point to an earlier step's output; `when` takes `sN.passed` / `sN.failed` (no free expressions); `on_fail` per step or test: `stop` (later steps BLOCKED) or `continue`; `retry` exists but is only accepted on test/lab projects. Models are Pydantic (already installed with FastAPI, no new package).

## 6. Action Library

`monitor/flow/actions.py`: one entry per action.

```python
@action("watch_playback", needs="playback", platforms="*", timeout_s=180,
        params=WatchParams, outputs={"codes": list, "start_s": float}, evidence=["samples", "clip", "shot"])
async def watch_playback(ctx: FlowContext, p: WatchParams) -> StepResult: ...
```

| Group | First slice (P1) | Built from |
|---|---|---|
| App + page | open_app, navigate, wait_for, assert_visible, assert_text, click, scroll, screenshot | Playwright + mapping keys |
| Content | select_content, assert_detail (title, metadata) | catalog-myplex.json, `content.py` |
| Account | authenticate (check only) | `account.py` |
| Playback | start_playback, watch_playback (all PRD-02 rules + ads), pause_resume, seek | `_watch()` loop, `decide()`, `controls.py`, `ads.py` |
| Tracks | read_tracks, enable_subtitles, check_subtitles | `player_api.py`, `subtitles.py` |
| Later | search, switch_audio, check_broken_images, network_summary, check_drm_errors, branch | new code, each with a lab test (rule 12) |

Each action declares what it needs (`page`, `playback`, `login`), the platforms it is proven on, its timeout, the failure codes it can raise, and the evidence it saves. New combinations need no code; a new primitive is an engineering task with a test.

## 7. Execution engine

```
React ──► FastAPI (control plane: projects, defs, packages, pipelines, validate, enqueue)
             │  writes jobs + a frozen snapshot (definition version + project config version)
             ▼
          Postgres ◄──────────────────────────────┐
             ▲                                    │ step_results, exec_logs, runs index
 worker.py (B2, 1 process, one job at a time) ──► engine.run(flow, snapshot)
                                                    ├─ validate again (defence in depth)
                                                    ├─ session: launch Chrome, saved login, listeners (from _watch)
                                                    ├─ for each step: when? → handler with timeout → assert → record
                                                    │    on fail: stop → rest BLOCKED / continue
                                                    ├─ evidence into the run folder (as today)
                                                    └─ always close browser, release lock
```

- **One engine.** `check.py --target X` becomes "run the built-in *Play target* flow for X". Same order of work as `_watch()` today, so verdicts must not change: proved by `inject.py` (all rows CAUGHT, clean and hard negatives PASS, rule 13) and the 246 tests before this lands.
- **Lock and limits stay:** `runs/.lock`, `runs/PAUSE`, one playback at a time, 200-target cap.
- **States:** Draft, Queued, Running, Passed, Failed, Skipped (a `when` was false), Blocked (an earlier step failed), Unsupported (action not proven on this platform), Cancelled, Not tested. A retried step keeps its first failure (`attempts` list).
- **Failure view:** the failed step names its action, the expected value, the observed value, the assertion, and evidence. "Suspected cause" is shown apart (e.g. stall notes: "network" vs "player or our side", D-36).

## 8. Platform configuration schema (per project, versioned)

```yaml
project: aha
environment: staging
base_url: https://www.myplex-stag.example/   # real value stays in the DB row, as targets.yaml today
devices: [web-chrome]
auth: {kind: otp-manual, state: secrets/state-myplex.json, logged_in: 'Active plan:', logged_out: 'Create your aha experience'}
approval: {by: "<who>", at: 2026-11-23, ref: D-23}
nav:            # NEW: what "navigate to movies" means on this app
  movies: {path: /movies}
  live:   {click: live_tab}
mappings:       # today's app_map.yaml keys, unchanged
  play_button: 'button:text-matches("(Start|Continue) Watching") >> visible=true >> nth=0'
  ...
player: {kind: videojs-dashjs, container: .video-js}
features: {subtitles: true, audio_switch: unverified, ads: unverified}
limits: {playbacks_at_once: 1, retry: false, sweep_batch_max: 200}
```

Step 1 is a copy of app_map.yaml + the aha part of targets.yaml into `project_configs` (version 1). Until the editor exists, the YAML files stay the source and are copied on change, so nothing breaks.

## 9. Database (adds to migrations/001)

| Table | Columns |
|---|---|
| `projects` | id, name, state (draft / active / blocked), environment, created_at |
| `project_configs` | project_id, version, config JSONB, created_by, created_at, approval JSONB |
| `test_defs` | id, project_id (NULL = shared), name, tags, archived |
| `test_versions` | test_id, version, definition JSONB, state (draft / validated / published), validation JSONB, created_by, created_at |
| `packages` | existing + project_id; `tests` items become `{kind, id, version}` (old items read as `builtin`) |
| `pipelines`, `pipeline_versions` | id, project_id, name / version, definition JSONB (stages, after, on_fail), state |
| `jobs` | B2 as planned + kind `flow` / `package` / `pipeline`, snapshot JSONB |
| `executions` | existing + job_id, kind, state, snapshot JSONB, ended_at |
| `step_results` | execution_id, run_id, step_id, n, action, started_at, ended_at, expected, actual, assertion, status, attempts JSONB, evidence JSONB, error |
| `exec_logs` | execution_id, ts, category, level, message (URLs cleaned as today, D-31) |
| `audit` | B3 as planned (who changed / ran what) |

## 10. API

| Endpoint | Does |
|---|---|
| `GET/POST /api/projects`, `GET /api/projects/{p}` | landing cards, create Draft |
| `GET/PUT /api/projects/{p}/config` | read / save a new config version |
| `GET /api/actions` | the Action Library with param schemas (drives the builder form) |
| `GET/POST /api/projects/{p}/tests`, `GET/PUT /api/tests/{id}` | list, create, save draft |
| `POST /api/tests/{id}/validate` | returns `[{step, field, message}]`, never runs anything |
| `POST /api/tests/{id}/trial` | queues one run of the draft (must be valid); 409 busy, 423 paused |
| `POST /api/tests/{id}/publish`, `/duplicate` | freeze a validated version / copy |
| packages (existing) | + add/remove/reorder tests, `run` with `tests` / `targets` |
| `GET/POST /api/projects/{p}/pipelines`, `POST /api/pipelines/{id}/run` | save, validate (no cycles, one playback at a time), run |
| `GET /api/jobs`, `POST /api/jobs/{id}/cancel` | B2 |
| `GET /api/executions/{id}` | steps + evidence links |
| `GET /api/executions/{id}/logs?category=&level=&q=`, `…/logs.txt` | filter, download |

All behind the dashboard auth (B3 adds viewer / operator roles); every write goes to the audit.

## 11. Migration

1. Nothing is removed. Old run folders, packages and executions keep working; old package tests read as `builtin`.
2. aha becomes project 1, config version 1 copied from the YAML files.
3. `check.py`, `sweep.py`, `inject.py`, cron and the Run panel keep their commands; they now go through the engine's built-in flow.
4. The engine refactor of `_watch()` lands alone, before any new action, with `inject.py` + pytest showing the same results. If anything differs, it does not merge.

## 12. Milestones

| # | Delivers | Done when |
|---|---|---|
| **B2** (planned) | worker + Postgres job queue; Run panel and package runs queue | second run waits and then runs; restart loses nothing; pause stops the next job |
| **P1 vertical slice** | engine refactor (built-in flow), schema + validator, 15 actions, step results + logs, project landing (aha), Flow Builder (manual), Test detail with steps and logs, add flow to package, run package | brief criteria 1–9, 11–13 on aha + test streams; inject.py unchanged |
| P2 | 7-item navigation, today's pages moved under it, log search and download | every old page reachable; same numbers |
| P3 | Pipeline builder (stages, after, on-fail, cancel, progress) | brief §8 example runs end to end, serially |
| P4 | Project onboarding wizard + config editor with versions + approval gate; reuse tests across projects (criterion 10) | a second project (test streams) onboarded with no code change; Manorama stays Blocked |
| P5 | Record and replay (headed browser, proposes mapping keys) | a recorded flow re-runs and passes |
| P6 | AI-assisted generation (own OK: API key + package) | a sentence → valid draft; unsupported steps named, never guessed |
| P7 | Scheduling (worker scheduler replaces cron), content coverage strategies (sweep), B3 roles + audit page | schedules run on time; coverage counts match the sweep |

## 13. Acceptance tests

| Test | Kind |
|---|---|
| `test_flow_validate.py`: unknown action, missing param, unknown mapping key, forward `{sN}` reference, `retry` on a platform, two playbacks at once, cycle in a pipeline → each a clear message | pytest |
| `test_flow_engine.py`: steps run in order; stop → later steps BLOCKED; `when` false → SKIPPED; a retried step keeps its first failure; browser always closed | pytest, fake page |
| Built-in flow = old `check_once`: same verdict on every lab case | `inject.py` table, all CAUGHT / PASS |
| Draft → validate → trial on Apple test stream → step table + logs in the UI → publish → add to package → run package | end to end, dashboard up |
| Same flow on aha (one playback, saved login) | one real run, with kill switch off and your OK |
| Restart API and worker mid-queue: history and queued jobs still there | manual + pytest on the queue |

## 14. Dependencies and limits

- **Nothing new to install for B2–P4 and P7.** Postgres, psycopg, FastAPI, Pydantic, Playwright, React are already here. P6 needs the `anthropic` package and a key (ask first).
- **Web Chrome only.** Android TV, Samsung, LG, iOS show as Unsupported. PlayReady cannot run in Chrome.
- **Not universal zero-code onboarding.** A new app works without code only if its login is "saved session", its player is one `player_api.py` knows (video.js, dash.js, hls.js, Shaka), and its pages can be mapped. Others need an adapter.
- **Recording records intent, not truth.** A recorded flow needs at least one assertion before it can be published (validator rule).
- **The POC proof is not done.** 48 h with no false alarm has not started, Slack is not set up, Docker run not proven. This work delays it unless run side by side.

## 15. Open decisions (you choose)

1. **Order:** finish B2 (queue) first, then P1? Recommended: yes, P1 needs the queue for trial runs.
2. **Retry on platforms:** keep "never" (BR-001) and allow only waits with timeouts? Recommended: yes.
3. **Selectors:** mapping keys only in tests (recorder proposes keys)? Recommended: yes (rule 11).
4. **POC proof:** start the 48 h clean run on the VM / Docker now, in parallel with P1? Recommended: yes.
5. **Navigation change (P2)** replaces today's sidebar from the mock (D-51). OK to change it?
