# Scaling the OTT Stream Monitor

What the code can grow into, where it stops, and what to change and when. Written 2026-11-30 from a review of the code (no code changed). Proposals only: nothing here is built yet.

## Goal

Help the manual OTT monitoring team: the product catches what they now find by hand, so they only look at real problems. Scaling means more checks, more titles, more platforms, and running all day without anyone watching it.

## Where the code is today (2026-11-30)

| Fact | Value |
|---|---|
| Python code | 2,858 lines; [poc/check.py](../poc/check.py) alone is 855 |
| Tests | 14 test files, 188 tests; fault table 19 of 19 CAUGHT |
| Run output | `poc/runs/`: 540 run folders, 511 MB (about 1 MB per run) |
| Speed | one check at a time (lock file, BR-001/002); about 25 s watch + up to 20 s play wait, so about 60 titles an hour, about 1,400 a day (from the settings, not timed) |

## What already scales well

| Part | Why it is fine |
|---|---|
| Adding new checks | Each check is its own small file in [poc/checks/](../poc/checks/) with its own tests; a new check does not touch the others |
| Adding titles and channels | A list in [poc/targets.yaml](../poc/targets.yaml); no code change |
| Screen texts and buttons | In [poc/app_map.yaml](../poc/app_map.yaml); an aha website change is a file edit |
| Safety | tests + fault injection (`inject.py`) protect every change |

## Limits and their fixes

| Limit | Today | Problem at scale | Fix | Size |
|---|---|---|---|---|
| **One stream at a time** | Lock file; about 60 titles an hour | Thousands of titles take days to cover | Replace the lock with "max N checks at once" (N = 1 by default). Raise N only with the platform's written OK (safety rule 4), with a gap between checks. **Smart scheduling:** live channels every few minutes, new or popular titles daily, the rest of the catalogue weekly | Small |
| **One machine** | Everything on one PC | No sharing work; one failure stops everything | **Queue + workers:** a waiting list of checks; each worker is a Docker container that takes the next check. Start with 2 workers on 2 machines; the queue can live in the same SQLite database | Medium |
| **Plain-file storage** | 1 MB per run, about 1.4 GB a day if run all day; the dashboard reads every run folder on each load | Disk fills up; the dashboard slows down | **SQLite** (a database in one file, built into Python, no install) for results and labels. **Clean-up rule:** keep evidence for passing runs 3 days, failing runs 30 days. Later: evidence in cloud storage | Small to medium |
| **check.py is large** | 855 lines doing everything | Risky to change as checks grow | Split in 3: **watch** (browser), **decide** (pure rules, already tested), **report** (Slack and dashboard). Each check stays in `poc/checks/`. Test-first, behaviour unchanged | Medium |
| **One platform's map** | app_map.yaml is written for aha | A new platform needs code changes | One map per platform (`app_map/aha.yaml`, `app_map/manorama.yaml`); targets.yaml names its platform. A new platform is then mostly a file edit | Small |

## For running smoothly

| What | Why |
|---|---|
| **Watchdog:** a hung browser is killed and the run moves to the next title | One stuck stream never blocks the day. Not a retry on the platform (BR-001) |
| **One Chrome per run** (done, D-78): a fresh context per item, a new Chrome after a crash or every 20 items | Saves the Chrome start, about 1.3 s per item on Windows; adds up over 200-item batches |
| **"Monitor is alive" alert:** Slack message if no check finished in the last 30 minutes | A silent monitor is worse than no monitor |
| **Tests on every pull request** (GitHub Actions) | A broken change can't be merged |
| **One Docker image for every machine** | Same setup everywhere |
| **Daily report to the team:** failures, titles that keep failing, change since yesterday | The team trusts results it sees every day |
| **Proof level per check:** a check alerts only after it is confirmed against real problems | Keeps false alarms at zero (the POC goal) |

## Order of work

1. **Now (POC):** watchdog, clean-up rule, "monitor is alive" alert, tests on every pull request. Small; no platform OK needed.
2. **Before the 48 h run:** SQLite for results; the dashboard reads from it.
3. **After the POC passes:** split check.py, one map per platform, the "max N at once" setting.
4. **Product stage:** queue + workers on several machines, evidence in cloud storage, smart scheduling.

## How each step is built

Test-first (TDD): write a failing test (for example "two checks run at once when N = 2"), watch it fail, write the smallest code that passes, then run the full suite (`python -m pytest -q tests`) and, for detector changes, `python inject.py` (CLAUDE.md rule 13). Steps that touch more than one file need a plan and OK first (rule 9).

## Not decided here

- Raising N above 1 needs the platform team's written OK (CLAUDE.md safety rules 3 and 4).
- The new checks the monitoring team needs (wrong movie, audio language, subtitles in sync, catalogue pages, ads, live TV guide) are a separate list: to be matched against the team's real checklist, then tracked in [TODO.md](../TODO.md) and [PRD-15-validations.md](PRD-15-validations.md).
