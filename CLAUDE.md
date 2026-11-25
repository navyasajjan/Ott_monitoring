# OTT Stream Monitor

## Standing rules (always, every chat)

When rules conflict, **Safety wins**, then Testing, then the rest.

### Records
1. **Worklog:** log every request in `worklog/YYYY-MM-DD.md` (one file per day, numbered entries: **asked / done / blocked**, with real numbers). Write it before ending the turn, even when nothing changed.
2. **Daily summary:** end each day's worklog with `## Summary`, three lines: **Done / Blocked / Next**. Rewrite it whenever a new entry is added that day.
3. **Docs follow changes:** after any change, update **README.md** (status, layout, changelog) and **this CLAUDE.md** in the same turn.
4. **TODO.md:** keep the open-task list current every chat. Tick finished items off and add new ones.
5. **decisions.md:** record every decision (what, why, alternatives, date). Never delete an entry; mark replaced ones "Superseded by D-n".
6. **PRD sync:** when a design decision changes something in the PRD, update `ott-monitor-prd.md` (and the `.html`) in the same change and note it in decisions.md.

### Git and GitHub
7. **Never commit to `main`.** Work on a branch (`feat/…`, `fix/…`, `docs/…`, `chore/…`) and open a pull request into `main` for the user to review and merge.
8. **One change, one commit,** with a clear message saying what changed and why.
9. **Push after every change:** push the branch to GitHub as soon as it's committed, once the checks in rules 10–13 pass.
10. **Secret check before every commit:** scan the staged diff for tokens, passwords, cookies, `.env`, `state.json`, webhook URLs and personal emails. If anything is found, stop and tell the user.
11. **Review before every push:** review the diff (gstack `/review`, or `code-review` for code changes) and fix anything real before pushing.
12. **Tag milestones:** tag `v0.x` on `main` after a milestone merges (v0.1 = POC code, v0.2 = Docker fault run passes, v0.3 = Slack alerts, v1.0 = 48 h clean run = POC done).

### Testing and quality
13. **Tests before done:** run `python -m pytest -q tests` and show the output before saying anything is done.
14. **Fault tests after detector changes:** any change to `check.py`, `inject.py` or a threshold → run `python inject.py` and show the table.
15. **New rule or feature = new test** in `poc/tests/`.

### Safety
16. **Ask before installing** any software, package, plugin or tool.
17. **Ask before deleting** any file the user or a teammate made. (My own temporary run output is fine.)
18. **No real platform without written OK:** no platform URL goes in targets.yaml and nothing runs against the platform until the user confirms the platform team's OK in writing (a message counts).

### Working with the user
19. **Plan first** for any change touching more than one file: show a short plan and wait for OK. Single-file fixes go ahead directly.
20. **Simple English, no jargon.** If a technical word is needed, explain it in a few words.
21. **Short replies:** a summary table or a few bullets, then **Next step**. No long essays.
22. **Ask only when blocked or when rules 16–19 require it.** Otherwise decide, do it, and say what was decided.

A viewer-side monitor for an OTT platform. It plays channels in real Chrome (with DRM), watches them, and alerts Slack when one fails (won't start, buffers, freezes, goes black or silent, or the live stream stops).

We are in the **POC phase**: 1 week, 1 person. The POC has to prove two things: it works on our platform, and it catches real problems with no false alarms. The full design is in [ott-monitor-prd.md](ott-monitor-prd.md) and [ott-monitor-architecture.md](ott-monitor-architecture.md). Most of it waits until after the POC.

## Layout

```
README.md                     what it is, status table, quick start, changelog (keep current)
TODO.md                       open tasks (keep current)
decisions.md                  decision log D-1, D-2, ... (append only)
worklog/                      YYYY-MM-DD.md per day: every request and what was done
ott-monitor-prd.md            full PRD v2.0 (PRD-00..PRD-14): read the relevant PRD before building a feature
ott-monitor-architecture.md   Mermaid diagrams of the full system
docs/APP_DISCOVERY_GUIDE.md   aha staging map (pages, selectors, player internals, error texts): read before writing any aha selector or check
poc/
  check.py        open -> play -> sample 1 s -> ffmpeg detectors -> decide() -> Slack. Also --login.
  inject.py       (writes fault.json into each fault run folder for the dashboard) 12 fault rows + 3 hard negatives (dark_scene, static_scene, silence_gap: must PASS): browser-side + local ffmpeg lab streams (normal, video_gap, video_only, audio_only) + session expiry + clean baselines; proves every detector fires
  targets.yaml    what to check; the control stream comes first. kind: hls (hls.js), dash (Shaka + Widevine license_url), page (platform; own login file via `state:`). Platform OK given 2026-11-23 (D-23): myplex-stag, manorama
  sweep.py        catalogue sweep (aha staging): every movie/episode/trailer/short once, 20 s, PASS/FAIL/NOT_AVAILABLE/ERROR, resumable via runs/sweep/results.jsonl, clips only for FAIL under SWEEP_CLIP_CAP_MB; a 403 fails only that title if My Aha still shows the plan (can't tell → ERROR, retried), logged out or 3 refused in a row stops (D-32, D-33). D-28
  tests/          pytest for decide() and the ffmpeg log parser (no browser needed); test_dashboard.py for the dashboard API
  dashboard/      api.py (FastAPI, read-only over runs/: every run with a source label platform/sweep/test/fault; only platform + sweep counted (D-29); Pause + labels only writes) + web/ (React + TypeScript, Vite; same look as the reference mockup). D-24
  Dockerfile, entrypoint.sh   Chrome stable + Xvfb + PulseAudio null sink + ffmpeg
  .env.example    Slack + session settings. The real .env is never committed.
  runs/           (generated) evidence per run (log.txt step log ≤ 200 lines, no tokens, D-31; result/samples/shot/clip), state.json, .lock, PAUSE
```

## Commands (run from poc/)

```bash
python -m pytest -q tests                           # decision rules + lab streams (needs ffmpeg), ~35 s, works on Windows
HEADLESS=1 python check.py --target control-apple-bipbop --no-alert   # local smoke run (no audio check)
python inject.py                                     # fault table: every row must say CAUGHT
python inject.py --repeat 20 --healthy 15            # PRD-07 eval (~3.5 h): catch rate, false alerts, detection time -> runs/eval/
python sweep.py --limit 10                           # catalogue sweep batch (200 per batch only after Tech Ops OK); resumes by itself
python check.py --login <target>                     # one-time manual login (OTP by hand; without a terminal: close the window to finish); replaces the target's state file only when you finish, previous one kept as .bak
cd dashboard/web && npm run build && cd ../..        # build the dashboard UI (after changing web/src)
uvicorn dashboard.api:app --host 127.0.0.1 --port 8080   # dashboard on http://127.0.0.1:8080 (never 0.0.0.0 without DASHBOARD_USER/PASSWORD); start it before every test run

docker build -t ott-monitor-poc .
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" -v "$PWD/secrets:/app/secrets" ott-monitor-poc
docker run --rm --shm-size=1g --env-file .env -v "$PWD/runs:/app/runs" ott-monitor-poc python inject.py
```

Cron on the VM (every 15 min, one stream at a time; the lock in runs/ stops overlaps):
`*/15 * * * * cd /opt/ott-monitor/poc && docker run --rm --shm-size=1g --env-file .env -v $PWD/runs:/app/runs -v $PWD/secrets:/app/secrets ott-monitor-poc >> runs/cron.log 2>&1`

Kill switch: `touch runs/PAUSE` (or remove the cron line).

## How a check decides (PRD-02 rules, thresholds at the top of check.py)

| Reason | Rule |
|---|---|
| NO_START | no `currentTime > 0` within 15 s, or a player/hls.js fatal error |
| BUFFERING | time stuck > 3 s while not paused, or total stall > 5 % of the window |
| FROZEN | presented-frame counter (requestVideoFrameCallback; fallback totalVideoFrames) flat ≥ 4 s while time advances. a still picture alone (frame difference) → PASS with `suspect: STATIC_SCENE`, never FAIL |
| LIVE_STALLED | live only: seekable end flat ≥ 20 s |
| BLACK | ≥ 98 % black pixels **and** motionless (frame difference: no pixel changes > 10 %) for ≥ 4 s inside the video rectangle (whole page if the video is hidden or under 16 px). Black but moving → PASS, `suspect: DARK_SCENE` |
| AUDIO_SILENT | ffmpeg silencedetect at −50 dB covering ≥ 80 % of the judged window and ≥ 5 s (Linux/Docker only; shorter → PASS, `suspect: SILENT_SCENE`), or no audio decoded at all in the window (`webkitAudioDecodedByteCount` = 0 for ≥ 5 s of playback: no audio track; works everywhere) |
| SESSION_EXPIRED | any 401/403 on manifest, segment or licence, only for targets with a login (`auth: required`; default for `kind: page`, never for public test streams). Wins over every other reason; recorded as the `account` incident, remaining channels skipped (BR-003) |

Every DOWN alert carries one plain-English line per reason with its number and limit (`summary()`, e.g. "Black and not moving for 7.2 s (limit 4 s)") and the evidence folder; raw stats stay in `result.json`. URLs are recorded without their query string (tokens, BR-1101).

A FAIL is retried once only for public test streams (`kind: hls`); platform pages (`kind: page`) are never retried (PRD BR-001, D-12). A target alerts **DOWN** after 2 failed runs in a row, and **RESOLVED** on the next PASS. If the control stream fails, the monitor itself is broken: channel checks are skipped.

DRM needs two Chrome settings that check.py sets: Playwright's `--disable-component-update` is removed (it blocks the Widevine module: SHAKA_6001) and the local player page is https (DRM needs a secure page).

On Windows/macOS there is no Xvfb, so check.py falls back to Playwright's video recording (video only, so the silence check is skipped). The real POC runs in Docker.

## POC success criteria

1. DRM content plays and records real frames on the VM (not black).
2. Every injected fault class is detected in ≥ 90 % of 20–30 repetitions and alerted in Slack within 15 min.
3. **Zero false alerts** over 48 h on healthy streams, including hard negatives (dark scene, static scoreboard, intentional silence).
4. Each alert has a clip someone can understand without reproducing the problem.

## Next phase: real platform

README "Monitoring the real platform" has the plan: login check (PRD-01), audio languages and subtitles (PRD-03), wrong channel/match (PRD-04). Until the user confirms the platform OK (rule 18), build these only against public test streams.

## Out of scope for the POC (don't build these unless asked)

OpenQoE/Grafana, cheap probe tier, load budgets, AI (Whisper/vision), audio-language and subtitle checks, full state machine/grouping/severity tiers, heartbeat, runbooks, secret manager, the full evaluation set. Each one is in the PRD for after the POC.

## Rules

- **Safety (it's still production):** 1 stream at a time, no automatic retry on platform targets (BR-001), no load tests against the platform. A platform team OK and a non-personal account come before any platform URL goes in targets.yaml.
- **Credentials:** only in `.env` and `secrets/state.json` (chmod 600). Never in code, targets.yaml, logs, Slack messages or evidence. No HAR files or cookies in `runs/`.
- **Login:** manual, once (`--login`). No OTP automation in the POC, and never bypass a captcha.
- **Faults:** inject them only in our browser (page.route / page.evaluate). Never touch the platform itself.
- **Thresholds:** change a threshold or rule only together with `tests/test_decide.py`, then re-run `inject.py` to check every fault is still CAUGHT and the clean row still PASSes.
- **Keep it small:** the POC is ~5 files. Use the stdlib first and add no new dependencies or abstractions unless a success criterion needs them.
- **Verify before claiming done:** run pytest. For browser changes, also run a smoke check or inject.py, and show the output.

## Skills to use on this project

Use these installed skills when the task fits:

| Task | Skill |
|---|---|
| Any Python in poc/ | `python-pro` (typed, docstrings), held back by `ponytail` (simplest working version, YAGNI) |
| Browser automation, selectors, page.route faults | `playwright-expert`, `playwright-skill` |
| Detector rules, alerts, false-alarm tuning | `monitoring-expert` |
| SLOs, retry/alert policy, kill switch, on-call | `sre-engineer` |
| Tests for decide() and fault coverage | `test-master`, superpowers `test-driven-development` |
| A check fails or behaves oddly | `debugging-wizard`, superpowers `systematic-debugging` |
| Dockerfile, VM, cron, deployment | `devops-engineer` |
| Turning a PRD section into rules/edge cases | `business-logic-dev` |
| Planning a multi-step change | superpowers `writing-plans` / `brainstorming` |
| Before saying a task is done | superpowers `verification-before-completion` |

Project skills in `.claude/skills/`: `run-check`, `fault-test`, `add-target`, `tune-detector`.
