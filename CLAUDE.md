# OTT Stream Monitor

A viewer-side monitor for an OTT platform: it plays channels in real Chrome (with DRM), watches them, and alerts Slack when one won't start, buffers, freezes, goes black or silent, or a live stream stops.
We are in the POC phase. The POC must prove it works on our platform and catches real problems with no false alarms.
What it checks, how to run it, the layout and the status are in [README.md](README.md). This file holds only the rules and the map.

## Where each fact lives

| Fact | Its only home |
|---|---|
| Detection rules (words), commands, layout, status, changelog | [README.md](README.md) |
| Threshold values | constants at the top of [poc/backend/monitor/detection/rules.py](poc/backend/monitor/detection/rules.py) |
| What to check (targets, URLs, logins) | [poc/backend/config/targets.yaml](poc/backend/config/targets.yaml); public test streams added from the dashboard: Postgres table `test_streams` (D-93) |
| Platform catalogue (every aha title, new / removed) | Postgres `catalogue_items` + `catalogue_refreshes` (D-103), first loaded from `poc/backend/runs/catalog-myplex.json`; "Get latest" (D-117) refreshes both the tables and that file, which the title picker and title checks read; how it reads aha: `catalogue_api` in app_map.yaml |
| aha selectors, menu texts, player facts | [poc/backend/config/app_map.yaml](poc/backend/config/app_map.yaml) |
| Android apps: package, how to open the player, button ids | [poc/backend/config/app_map.android.yaml](poc/backend/config/app_map.android.yaml) (D-127) |
| Functional Tests: each platform's adapter (URLs, approval, browsers, budgets, never-click words, forms, player, searches, journeys; Android apps: `device: android`, package, APK, allowed devices) | `poc/backend/config/platforms/<name>.yaml` (D-134, D-138, D-144); registered APKs in Postgres `ft_apps`; runs, screen map, tests, results with steps and failure videos, user journeys (`ft_journeys`) in Postgres `ft_*` |
| aha as a viewer sees it (pages, screenshots, error texts) | [docs/APP_DISCOVERY_GUIDE.md](docs/APP_DISCOVERY_GUIDE.md) |
| Full design, requirements (BR-xxx), POC success criteria | [docs/PRD.md](docs/PRD.md) (+ [.html](docs/PRD.html)), [docs/architecture.md](docs/architecture.md) |
| Remaining validations, build phases, load budget | [docs/PRD-15-validations.md](docs/PRD-15-validations.md) |
| Scaling limits and plan | [docs/scale.md](docs/scale.md) |
| Live Watcher (24/7 live channel) and auto-clean keep times | `monitor/livewatch.py`, `monitor/cleanup.py` (top of each file); alert threshold `LIVE_ALERT_S` in rules.py |
| Mobile app monitoring plan (Android, iOS) | [docs/mobile-app-plan.md](docs/mobile-app-plan.md) |
| Dashboard purpose and build brief | [docs/dashboard-purpose.md](docs/dashboard-purpose.md), [docs/dashboard-build-prompt.md](docs/dashboard-build-prompt.md) |
| Why things are the way they are | [decisions.md](decisions.md) (append only) |
| Open tasks | [TODO.md](TODO.md) |
| What was asked and done each day | [worklog/](worklog/) |

When a fact changes, change it in its home and link to it elsewhere. Never copy it.

## Safety (wins over every other rule)

1. **Ask before installing** any software, package, plugin or tool.
2. **Ask before deleting** any file the user or a teammate made (my own temporary run output is fine).
3. **New platforms need a written OK.** No platform URL goes in targets.yaml and nothing runs against a platform until the user confirms the platform team's OK in writing (a message counts) and a non-personal account exists.
   - **aha staging** (`myplex-stag`): cleared (D-23). Up to 4 playbacks at once from the monitor's account, each in its own Chrome (platform team's written OK 2026-12-08, D-109), no retries. Non-stop 24/7 playback of watched items with automatic reconnect allowed (written OK 2026-12-09, D-121), one screen always kept free for scheduled runs.
   - **aha staging Functional Tests** (D-135, D-138): written OK confirmed 2026-12-09. 4 browsers (user 12-09), no forms, never-click words in `config/platforms/aha.yaml` (the explorer never presses Play / Watch); player tests at most 1 playing at once; only when the user presses Discover / Run / Fill gaps.
   - **aha app Functional Tests** (D-145): staging build only; Install refuses an APK nobody marked "staging build" on the dashboard.
   - **aha production + aha Android app** (staging and production): OK confirmed 2026-12-09 (D-126). Production: 1 stream at a time until a higher number is agreed, and no run until a non-personal production account exists. Never fault tests on production.
   - **Manorama:** approved but blocked by Akamai ("Access Denied" again on 2026-11-30, D-46) until Kondal confirms the allowlist works. No runs against it until then (disabled in targets.yaml).
4. **Platform load:** one stream at a time unless the platform team agreed in writing to more (the project's "Streams at once" setting, D-109; aha: 4), never an automatic retry on a platform target (BR-001), no load tests.
5. **Catalogue sweep** (D-30, D-47, D-102): the four types (movies, episodes, trailers, shorts) by default, or only the types ticked on the Run screen (Other = micro-dramas and stories), one batch of at most 200, then stop for the user's review before the next batch. The dashboard's Start button enforces the 200 cap (D-48).
6. **Faults** are injected only in our own browser, and only on `source: test` / `source: lab` targets (D-35). Never touch the platform itself.
7. **Login** (D-40): Claude opens a headed browser and fills in the email; the user types the OTP in that browser window. OTPs are never pasted in chat, stored, logged or fetched automatically. Never bypass a captcha.
8. **Credentials** live only in `.env` and `secrets/` (chmod 600). Never in code, targets.yaml, logs, Slack, evidence or `runs/` (no HAR files, no cookies). URLs are stored without query strings.

## Code rules

9. **Plan first** for any change touching more than one file: show a short plan and wait for OK. Single-file fixes go ahead.
10. **Keep it small:** standard library first, no new dependency or abstraction unless a success criterion needs it. Python via `python-pro`, held back by `ponytail`.
11. **Selectors and texts** come from app_map.yaml (Android: app_map.android.yaml), never hard-coded. **Thresholds** change only together with `tests/test_decide.py`.
12. **New rule or feature = new test** in `poc/backend/tests/`.
13. **Detector changes** (`monitor/cli/check.py`, `monitor/cli/inject.py`, `monitor/detection/` or a threshold): run `python -m monitor.cli.inject` and show the table. Every row must say CAUGHT, and the clean and hard-negative rows must PASS.

## How to run the tests (from `poc/backend/`)

```bash
uvicorn api.app:app --host 127.0.0.1 --port 5000   # start the API first, every time (UI: `npm run dev` in poc/frontend, http://localhost:3000)
python -m pytest -q tests                                 # must pass before anything is "done"; show the output
python -m monitor.cli.inject                                          # after detector changes (rule 13)
```

Other commands (smoke check, sweep, login, eval, Docker, cron, kill switch) are in [README.md](README.md#commands).

## Records

14. **Worklog:** every request goes in `worklog/YYYY-MM-DD.md` as numbered entries (asked / done / blocked, with real numbers), written before the turn ends even when nothing changed. The day ends with `## Summary` in three lines (Done / Blocked / Next), rewritten after each new entry.
15. **Docs follow changes** in the same turn: README (status, layout, changelog), TODO.md (tick off, add), decisions.md (what, why, alternatives, date; replaced entries marked "Superseded by D-n"). Update this file only when a rule or a home changes.
16. **PRD sync:** a decision that changes the PRD updates `docs/PRD.md` and `docs/PRD.html` in the same change, noted in decisions.md.

## Git

17. **Never commit to `main`.** Use a branch (`feat/…`, `fix/…`, `docs/…`, `chore/…`) and open a pull request for the user to merge.
18. **One change, one commit,** with a message saying what changed and why. Push right after the checks below pass.
19. **Before every commit:** scan the staged diff for tokens, passwords, cookies, `.env`, `state*.json`, webhook URLs and personal emails. If anything turns up, stop and tell the user.
20. **Before every push:** review the diff (`/review`, or `code-review` for code) and fix anything real.
21. **Tags on `main`** after a milestone merges: v0.1 POC code, v0.2 Docker fault run passes, v0.3 Slack alerts, v1.0 48 h clean run.

## Working with the user

22. Simple English, no jargon (explain a needed technical word in a few words).
23. Short replies: a table or a few bullets, then **Next step**.
24. Ask only when blocked or when rules 1–3 or 9 require it. Otherwise decide, do it, and say what was decided.

## Skills

Python: `python-pro` + `ponytail`. Browser and selectors: `playwright-expert`. Detector tuning: `monitoring-expert`, project skill `tune-detector`. Tests: `test-master`, `test-driven-development`. Odd failures: `systematic-debugging`. Docker/VM: `devops-engineer`. Before saying done: `verification-before-completion`. Project skills in `.claude/skills/`: `run-check`, `fault-test`, `add-target`, `tune-detector`.
