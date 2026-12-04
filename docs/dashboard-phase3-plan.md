# Dashboard Phase 3 plan (2026-12-04)

Plan only. Nothing here is built yet. It follows the audit ([dashboard-audit-2026-12-04.md](dashboard-audit-2026-12-04.md)) and Phases 1 and 2 (D-77, D-79, D-81).
It starts after PRs #2 → #3 → #4 → #5 are merged and the Docker stall-ratio fix (TODO) is done.

**Goal:** a person can run the POC day to day from the dashboard: retry a failed item, see every schedule in one place, handle an issue, get a report, and add a test stream. All of this works without editing files or using the terminal.

## Rules that stay as they are

- Only one stream plays at a time, and every run goes through the queue (BR-002).
- There is never an *automatic* retry on a platform target (BR-001). A manual retry is a person's click, and it queues like any run.
- Every run is tied to its project (D-77). A paused project refuses new runs.
- Platform targets (aha, Manorama) stay in `targets.yaml`, behind the written OK (Safety 3). The UI can add **test streams only**.
- URLs are saved without query strings (Safety 8). No credentials appear in reports or exports.
- Faults are injected only on `source: test` / `lab` targets (Safety 6). Nothing in this phase injects faults.

## Steps (in build order; each one is a commit with its own tests)

| # | What | Why now | Where (main files) | Size |
|---|---|---|---|---|
| 1 | **Manual retry**: a "Retry" button on a failed or "Could not run" item (monitor run page, run detail) | The audit's most common next action after a failure; today you rebuild the run by hand | `routes/monitors.py` (new `POST /api/monitor-runs/{rid}/items/{n}/retry`, reuses `run_now(..., queue=True, settings=...)`), `MonitorRunsPage`, `RunDetailPage` | S |
| 2 | **Schedule list**: one table of every running monitor in every project, with its next 3 runs, last result, Pause / Resume | Today each monitor's next run is only on its own card; there is no view across projects | `routes/monitors.py` (new `GET /api/schedules`, reuses `monitors.preview` / `next_slot`), new section on the Overview page | S |
| 3 | **Issue handling**: on an incident: Acknowledge (who, when), mark "False alarm" (labels all its runs), add a short note | Labels exist per run only (#30). There is no way to say "seen, working on it" | this is backend step **B4** ([backend-plan.md](backend-plan.md): incidents + labels into the database, same 2-fails rule, same incidents on the same data) plus three columns (acknowledged by / at, note); `services/readers.incidents`, `IncidentsPage` | M |
| 4 | **Reports and export**: daily / weekly summary per project (checks, pass %, failures by reason, incidents opened / closed, time to recover, monitor errors kept separate) + CSV of runs and monitor runs for a date range | Nothing exists (#49). Needed for the 48 h clean run and for showing results to the platform team | new `routes/reports.py` (read-only SQL + existing run records), new Reports page, CSV with the standard `csv` module | M |
| 5 | **Test streams from the UI**: an "Add test stream" form (name, HLS / DASH URL, live or VOD, tests), plus disable | Today you must edit `targets.yaml` (#48) | `routes/project.py` (new endpoint), `config.py` (append one block to `targets.yaml`, keeping comments; refuse any `source` other than `test`, strip the query string, refuse duplicate names, one quick probe that the URL answers), Settings page | M |
| 6 | **Projects from the UI**: kept disabled; it stays P4 (onboarding wizard) | A new platform needs the written OK and a non-personal account (Safety 3); a form can't check that | none in Phase 3 | – |

Small audit leftovers go in with whichever step touches the same page: plain error text (#28), catalogue 15 s vs 20 s (#36).

## How each step is checked

- **Tests first** (rule 12). Each step adds tests in `poc/tests/test_phase3.py` that fail on the old code. Examples:
  - a retry of an item queues exactly one run with only that item;
  - a retry is refused on a paused project, and refused while the same item already waits;
  - the schedule list matches `preview()`;
  - a false alarm on an incident labels all its runs;
  - the report counts leave out monitor errors and test-stream runs, like the Overview (D-29);
  - the CSV has no query strings;
  - adding a stream with `source: page`, or a URL with `?token=`, is refused, and `targets.yaml` comments survive an add.
- **Full suite** must pass (`python -m pytest -q tests`, 465 today).
- **Live on test streams only:**
  - retry a "Could not run" item (kill Chrome, as in run #60);
  - watch a schedule fire from the list;
  - acknowledge and mark an incident (made from a lab fault target);
  - download the CSV and open it;
  - add a public test stream and run it.
- No detector or threshold changes, so `inject.py` is not needed (rule 13), unless a step touches `check.py`.

## Docs that change with it

- README: status, dashboard section, changelog.
- TODO: tick items off.
- decisions.md:
  - D-82: manual retry is allowed on platform targets because a person starts it;
  - D-83: the UI adds test streams only, appended to `targets.yaml`;
  - D-84: incidents stored in the database (B4), with acknowledge and note.
- PRD.md + PRD.html: BR-001 wording on manual retry; the reports section (rule 16).

## Decisions for you

1. **Retry on aha items:** should Retry be allowed on aha (platform) items? It is a person's click, it queues and plays one at a time. My recommendation is yes, with a "this plays on aha" confirm. Or test streams only.
2. **Where UI-added test streams live:** they could be appended to `targets.yaml`, keeping it the only home (my recommendation). Or they could go in a database table, which is easier to edit but adds a second home for targets.
3. **Report delivery:** reports could live only on a page plus a CSV download (my recommendation for now). Or the daily summary could also be posted to Slack, which needs the webhook that is still missing.

## Not in Phase 3

- Parallel runs.
- Mobile / Android (Appium).
- New platforms.
- The onboarding wizard (P4).
- PDF reports.
- Editing or deleting platform targets from the UI.
