# Product plan v2: one Overview to run monitoring (draft for approval)

Status: **draft, waiting for the user's OK** (2026-12-01). Nothing here is built yet.
Replaces the navigation of D-58 and, once approved, removes Packages (D-51) and Pipelines (D-59) entirely: see §8. The engine, detection rules, worker, queue and safety limits stay.

## 1. What we are building (as I understand it)

A simple, configurable OTT monitoring and test platform for many projects. aha is the first project, not the product.
An operator opens a project. On the **Overview** they pick what to watch and how often, then start it. They watch it run and see failures with their evidence. There are three ideas only: **Test Case**, **Test Flow**, **Monitor**.

## 2. What exists today vs. what is wanted

| Wanted | Today | Gap |
|---|---|---|
| Overview = control center | Overview only shows results; runs start from 5 places (Active Runs, Packages, Flows, Pipelines, Sweep) | **New Overview** with a Monitor setup panel and live progress |
| Choose environment, test account, targets | One environment per project (text field); accounts = one saved login file per target; targets only in targets.yaml | Environments and test accounts become **records**; targets are picked in the UI |
| Choose tests: one, many, flows, all | Built-in checks always all run; flows are chosen in packages | **Test picker** on the Overview |
| Frequency, playback length, alerts; separate frequency for TV | Fixed: cron every 15 min, `window_s` in targets.yaml, Slack after 2 failures in a row | **Saved monitors** with these settings |
| Run once / schedule / continuous; start, pause, resume, stop | Run once (queue) and a global Pause; the schedule is a cron line outside the app | **Scheduler inside the worker**; per-monitor state |
| Live progress, steps, logs, evidence | Exists (Active Runs, flow run page, run detail) | Move into the Overview; no new engine |
| Test Cases vs detection rules | Mixed together: the 47 "test cases" are really detection rules | **Split**: Detection rules (read-only list) vs Test Cases (things you can run) |
| Test Flows | Built (Flow Builder, D-57) | Rename only, and make sure a flow can be used as a test |
| App Discovery | A doc (APP_DISCOVERY_GUIDE.md) + app_map.yaml, edited by hand | **Page** showing the app map per project; discovery runs later, with OK |
| Logins & Test Accounts | `python check.py --login` in a terminal; OTP typed by a person | **Page**: list accounts, session status, "Log in" opens a browser where the person types the OTP |
| Project Settings: environments, configs, limits | Read-only page | Editable environments and limits (limits can only be lowered, never above the safety rules) |
| Orgs, projects, environments, isolated data | Projects table only; no orgs | `organizations` table; every row carries its project; one org for now |
| Project-specific app maps and adapters | One app_map.yaml (aha) | `app_maps/<project>.yaml`; adapter = existing playback code chosen per project kind |

## 3. The user journey

1. **All projects** → pick *aha*.
2. **Overview** opens on the project's monitors (saved setups), each with its state: Running / Scheduled / Paused / Stopped, last result and next run.
3. **New monitor** (or edit one), in one panel:
   - Environment: *staging*
   - Test account: *aha-staging-1* (session OK)
   - Targets: *Live TV: Tv9 Telugu*; or *Catalogue: 20 movies*
   - Tests: Select all / pick tests / pick flows
   - How often: Live TV every *15 min*; Movies & episodes every *6 h*
   - Playback length: *25 s*
   - Alerts: Slack after *2* failures in a row, recovery message *on*
   - **Run once** · **Schedule** · **Start continuous**
4. When it runs, the Overview shows a **live strip**: current target, current step, a progress bar and the last 15 log lines. A failure links to its run with steps, screenshots, clip and log.
5. **Pause / Resume / Stop** per monitor, plus the existing global kill switch.

## 4. Interface (8 items)

| Item | What is on it | Built from |
|---|---|---|
| Overview | Monitors list, monitor setup panel, live run strip, health cards, target tiles | Overview + Active Runs + Run panel |
| Test Cases | Runnable tests (built-in checks, one-step tests) + a **Detection rules** tab (read-only) | Test Cases page split in two |
| Test Flows | List, builder, flow page, trial run | Flow Builder (D-57), unchanged |
| Run History | Every run; filters; step-level results | Runs + Catalogue sweep tab |
| Issues & Logs | Incidents, failures, log search | Issues & Logs |
| App Discovery | Pages, elements, player controls per project, and which are verified | Settings' "Pages and elements" + app_map |
| Logins & Test Accounts | Accounts, session status, "Log in" (person types the OTP), last check | `--login` CLI |
| Project Settings | Environments, targets, limits, alert channel | Settings page, made editable |

Packages and Automated Pipeline are **removed**, front end and back end (§8). Catalogue sweep leaves the menu and becomes a target type in a monitor ("Catalogue: N titles").

## 5. Architecture

Kept as is: check engine and flow engine, detection rules (`rules.py`), worker + Postgres queue, `check.py` / `sweep.py` / `flow.py`, evidence folders, safety limits.

New, small:

| Piece | What it is |
|---|---|
| `organizations` table | id, name. One row now ("default"); projects gain `org_id` |
| `environments` table | project, name (staging / production), base URL, state |
| `test_accounts` table | project, environment, label, session file name, last checked. **No password or OTP stored**; the session stays in `secrets/` (rule 8) |
| `monitors` table | project, environment, account, **items** (ordered list of check / flow / sweep, each with on_fail), interval per target type (live / VOD), playback seconds, alert rule, mode (once / scheduled / continuous), state, next_run_at |
| Scheduler (in `worker.py`) | Every 30 s: queue the due monitors (`next_run_at <= now`, not paused). Still one job at a time. Replaces the cron line |
| Monitor runner (`monitor/monitors.py`) | Runs a monitor's items in order, one at a time: `check` (check.py on a target), `flow` (flow.py), `sweep` (sweep.py). Each item has "if it fails: stop / carry on"; items after a stop are Blocked. The ordering and blocking code comes from today's pipeline runner (moved, not rewritten) |
| Per-project app map | `app_maps/aha.yaml` (moved from app_map.yaml); loaded by project |
| API | `/api/projects/{p}/monitors` (CRUD, run, pause, resume, stop), `/environments`, `/accounts`, `/app-map` |
| Frontend | Same React structure: new `OverviewPage` parts (`MonitorList`, `MonitorEditor`, `LiveStrip`), pages `AppDiscoveryPage`, `AccountsPage`; hooks `useMonitors` |

Safety stays enforced in the backend, never only in the UI:
- One stream at a time (one worker, one job).
- No automatic retry on a platform; a missed slot is skipped, never run twice.
- Minimum interval on a platform target (proposal: **5 min**); "continuous" means back to back with that minimum gap.
- Catalogue: at most 200 titles per batch, then it stops for review.
- Pause (`runs/PAUSE`) stops every monitor.
- A new platform still needs the written OK (rule 3).

SaaS later, not now: user logins and roles, one worker per org, billing. The `org_id` column is the only thing added now so data can be split later without a migration of every table.

## 6. Build order (each step works on its own and is tested)

| Step | What | Visible result |
|---|---|---|
| M1 | Tables: organizations, environments, test_accounts, monitors; aha seeded with today's setup (staging, its account, Tv9 every 15 min, 25 s) | Nothing changes for the user yet |
| M2 | Scheduler in the worker + compiler; cron line removed after a side-by-side day | The 15-min aha check now comes from a saved monitor |
| M3 | New Overview: monitors list, setup panel, run once / schedule / continuous, pause / resume / stop, live strip | Monitoring is run from the Overview |
| M4 | Navigation to the 8 items; Test Cases split from Detection rules; Test Flows renamed; Packages / Pipeline / Sweep out of the menu | The simple navigation |
| M5 | Logins & Test Accounts page (status, log in with OTP typed by the person) | No more terminal for logins |
| M6 | App Discovery page (read-only map per project), Project Settings editable | Per-project config in the UI |

## 7. Questions to settle before M1

1. "Separate frequency for TV": does TV mean **Live TV channels** (vs. movies and episodes)? Or TV devices?
2. Minimum interval on aha: is **5 minutes** OK?
3. Packages and Pipelines leave the menu but stay in the code (old links still open). OK?
4. App Discovery in M6 is **read-only**. A crawler that opens many aha pages would be platform load, so it needs its own OK later.

## 8. Packages and Pipelines are redundant: remove them

Checked against the code (2026-12-01):

| Layer | What it does today | Who can do it instead |
|---|---|---|
| Package (`packages`, `executions`, routes/packages.py 211 lines, PackageEditor, 2 pages) | A saved list of targets + flows, run one after another, every item runs even if one fails; a history of its runs | A **Monitor**: same list, plus schedule, alerts, account. Its runs are the history. Package "test selection" never changed what ran (check.py always runs every detection rule); it only filtered the report |
| Pipeline (`pipelines`, `pipeline_runs`, pipeline.py 96 + cli 130 + routes 124 lines, builder, diagram, run page) | Stages of flows/packages in order, "after" links, stop/continue on failure, Blocked after a stop | A **Monitor's ordered items** with stop / carry on. Inside one session a **Test Flow** already has ordered steps, `when`, on_fail, time limits |

What a Pipeline does that an ordered list cannot: a **branch**, e.g. "C waits only for A, not for B". Because everything runs one at a time anyway, a branch only changes *which failures block which items*. An ordered list covers it by putting C before B, or by giving B "carry on". The one P3 test pipeline is the only branch ever saved. **Proposal: drop branches.**

Why a Flow cannot replace a Monitor: a flow is one browser session on one target with at most one playback (validator rule). Checking Tv9, then 20 movies, then a subtitles journey is several sessions, so it is a list of items: that is the Monitor.

Result: three ideas, three tables (`flows` + versions, `monitors`, `monitor_runs`), one runner.

### Safe consolidation steps
1. **Add** `monitors` + `monitor_runs`; the runner reuses pipeline.py's ordering/blocking code (moved into monitors.py).
2. **Convert the saved data once** (script, with a dry-run print first): 10 packages -> 10 monitors (mode "once", stopped; items = their targets as `check` + their flows); 1 pipeline -> 1 monitor (stages flattened in their run order, on_fail kept). Old `executions` (5) and `pipeline_runs` (1) are copied into `monitor_runs` so Run History keeps them.
3. **Run both side by side** for one check: a converted monitor and its package give the same commands (a test compares the worker command lists).
4. **Delete**: package and pipeline routes, worker kinds `package` / `pipeline` (only after the queue holds none), PackagesPage, PackageDetailPage, PackageEditor, PipelinesPage, PipelineDiagram, `usePackageTargets`, their tests (replaced by monitor tests). Old URLs `#package/..` and `#pipeline/..` open the converted monitor.
5. **Drop the old tables** in a later migration, after the user has checked the converted data (rule 2: ask before deleting).
