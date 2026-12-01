# Backend plan

**Status: Postgres chosen (D-52). B1 done 2026-12-01 (D-53): Overview 1.40 s → 27–78 ms, same data. B2 done 2026-12-01 (D-55): Postgres job queue + worker.py. Next: P1 of [pipeline-plan.md](pipeline-plan.md) (D-54).** Written 2026-11-30. This is part of [product-plan.md](product-plan.md). It is the backend work that Phases 2–7 build on.

## 1. What the backend is today

| Part | Today | Problem |
|---|---|---|
| API | FastAPI (`poc/monitor/dashboard/`): 20 endpoints, basic auth only when set | No users or roles. Anyone who can reach it can start runs |
| Data | Run results are **files**: 608 folders in `runs/` (581 MB). Packages are in SQLite (`runs/monitor.db`) | Every Overview refresh re-reads every folder: **1.4 s and 466 KB, every 10 s**. The full catalogue sweep (2,103 titles) adds about 2,100 more folders, which gets slower each day |
| Running checks | The API process starts `check.py` / `sweep.py` as a child process (one job slot). Cron starts `check.py` every 15 min | If the API restarts, it forgets its job. There is no queue, so a second request is refused instead of waiting. Cron and the dashboard each have their own way of starting runs |
| Settings | `targets.yaml`, `app_map.yaml`, thresholds in code | Phases 3–4 need these editable from the dashboard, with a history of changes |
| Audit | `runs/audit.jsonl` (append-only file) | Can't be searched or filtered from the UI |

## 2. Target design (one new service: Postgres in Docker)

```
 React UI ──► FastAPI (API only: read the database, write requests)
                 │
                 ▼
            Postgres (Docker) ◄── one database for runs, results, packages, executions, queue, audit, users
                 ▲
 Worker (new, 1 process) ── picks the next queued job ─► check.py engine (unchanged) ─► run folder (evidence only)
                 ▲
 Scheduler (inside the worker) ── adds plan runs to the queue (replaces cron in Phase 5)
```

- **The database becomes the source of truth.** Each finished check writes one row for the run and one row per check result. Run folders keep only the evidence (screenshot, clip, log). The dashboard reads the database, so Overview becomes fast whatever the number of runs.
- **A worker runs the checks, not the API.** The API only adds a job to the queue. The worker takes one job at a time, which keeps the "one stream at a time" rule (BR-001) in one place. Stop, cancel and the kill switch go through the queue. A restart loses nothing.
- **The engine does not change.** The worker calls the same `check.py` / `sweep.py` code. Detection rules and `inject.py` are untouched.
- **Users and roles:** *viewer* (read only) and *operator* (runs, packages, pause). Passwords are hashed with the standard library (`hashlib.scrypt`). This replaces the single basic-auth user.
- **Migrations:** numbered SQL files (`migrations/001_runs.sql` …) applied on start. A table records which ones have run. No migration library is needed.
- **Postgres from the start (D-52).** Postgres 17 runs in Docker (`docker compose`), on this laptop first and the same way on a VM later. Python talks to it with `psycopg`. The queue uses `SELECT … FOR UPDATE SKIP LOCKED`, so a second worker machine needs no extra service. The packages and executions now in `runs/monitor.db` (SQLite) move into Postgres once. Tests use their own database (`monitor_test`).

## 3. Database tables

| Table | Holds | Phase |
|---|---|---|
| `runs` | id (folder name), target, source, started_at, ended_at, result, reasons, start_s, stall_s, black_s … | B1 |
| `run_checks` | run_id, check_type, status, code, reason (from `stats.checks`) | B1 |
| `jobs` | id, kind (live / sweep / package / plan), args, state (queued / running / done / failed / cancelled / blocked), requested_by, created_at, started_at, ended_at, execution_id | B2 |
| `packages`, `executions` | moved from SQLite `runs/monitor.db` (D-51) in B1; `executions` gains `job_id` in B2 | B1/B2 |
| `audit` | ts, user, action, details (replaces audit.jsonl, which is imported once) | B3 |
| `users` | name, password hash, role | B3 |
| `incidents`, `labels` | moved from files | B4 |
| `targets`, `platforms`, `config_versions` | moved from YAML, with a version on every change | Phase 3–4 |

## 4. API changes

- All routes keep their paths, and the UI keeps working at every step.
- Phase B adds `GET /api/runs?target=&source=&result=&page=` (paged, from the database), `GET /api/jobs`, `POST /api/jobs/{id}/cancel`, `POST /api/login`, `POST /api/logout`, `GET /api/audit`.
- Overview stops sending every run. It sends counts plus the latest run per target.

## 5. Steps (each one ships on its own and keeps everything working)

| Step | What | Done when |
|---|---|---|
| **B1 Run index** | `runs` table (check results stay inside `stats` JSON; a separate `run_checks` table only when a page needs it). Built as a sync, not a write in `check.py`: on each read, a finished folder that has not changed for 5 min becomes a row, and a row whose folder is gone is dropped. So every check, sweep, cron and fault run, and the existing 608 folders, get in with no engine change and no separate import. The API reads the database; Postgres down → it reads the folders as before | Overview under 100 ms; every page shows the same numbers before and after; pytest green |
| **B2 Worker + queue** | `worker.py` (one process, started next to uvicorn). The Run panel and package runs add jobs; the worker runs them one by one; Stop and Cancel work through the queue | Two package runs in a row: the second one waits and then runs; restarting the API does not lose the job; pause stops the next job |
| **B3 Users + audit** | Login page, operator and viewer roles, audit in the database with a viewer page (the "Audit Logs" page stops being "soon") | A viewer cannot start runs (403); every write shows who did it |
| **B4 Incidents + labels** | Moved into the database (still the same rules: 2 fails in a row) | Same incidents as before on the same data |
| Later | Scheduler in the worker (replaces cron, Phase 5); targets, platforms and app_map in the database with versions (Phases 3–4); Postgres when there is a 2nd machine (Phase 7) | |

## 6. Risks

- **The worker must be running.** If it isn't, jobs stay "queued". The health page shows "worker last seen N s ago", and the README start command starts both processes.
- **Postgres must be running.** Docker Desktop has to be up before the dashboard, the worker and the tests. The start command checks it and says so in plain words; pytest skips the database tests with a clear message if it is down.
- **Checks never need the database.** `check.py` only writes its folder; the dashboard adds it to the index later.
- **The import of old runs must match today's numbers.** There is a test that compares the file-based readers with the database readers on the same folders.
- **Cron keeps working** until the scheduler replaces it. Its runs reach the database through the same folder sync.

## 7. Open decisions (you choose)

1. ~~Stack~~ **Decided (D-52):** Python + FastAPI + Postgres in Docker.
2. **Order:** B1 → B2 → B3 → B4 as above, or users and login (B3) first?
3. **Where it runs:** this Windows laptop for now, or the VM / Docker from the start?
