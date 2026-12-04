# Dashboard end-to-end audit · 2026-12-04

Every result below comes from a real run on 2026-12-04: dashboard (`uvicorn`) and `worker.py` running, Postgres in Docker, a headless Chrome driven by Playwright clicking the real UI, and the result checked again through the API, the database, the run folders and `runs/audit.jsonl`. Runs used only the `test-streams` project (public Apple and Shaka streams). **No aha run, login or search was started.** aha was only viewed.

Evidence (screenshots + a list of every control on every page): [audit-2026-12-04/](audit-2026-12-04/). Run ids are in the table.

**Status words:** Verified = worked end to end today · Partial = works with a gap · UI only = backend missing · Backend only = UI missing · Broken · Not built · Blocked = needs something outside the code.

## Starting state found

| Item | Found |
|---|---|
| Postgres | down (Docker Desktop not running); started it with the project's `docker compose up -d` |
| aha project | **not paused**: resumed from the dashboard 2026-12-03 14:53, reason "ok to test" (then a 200-title sweep ran). README and the 12-03 worklog still say paused. Left as found. |
| Kill switch `runs/PAUSE` | off |
| Monitors | all stopped; no queued job |

## Results

| # | Page | Feature | Expected | Actual | Status | Evidence | Root cause | Fix | Pri |
|---|---|---|---|---|---|---|---|---|---|
| 1 | All 15 pages | Load, no errors | Each page renders, no console or HTTP errors | 15/15 rendered, 0 console errors, 0 failed calls | Verified | page-inventory.json | – | – | – |
| 2 | Overview | Tick 1 test → Run now | Queued, plays every target of the project | Run #34 queued, 3 targets played one at a time | Verified | j1_live.png | – | – | – |
| 3 | Overview | Live progress | Item, test, step line, counts update while it plays | "Now: control-apple-bipbop · VOD playback · step: 13.4 s video at 10.0 s, frames 418, audio 208 KB", counts 0→1→2 done | Verified | j1_live.png | – | – | – |
| 4 | Monitor run | Item that hit a monitor error | Shows reason and links its evidence | Item 3 of run #34 said "Could not run", **no reason, no evidence link**, though `runs/…_shaka-angel-one-widevine/` has log + result | Broken | j1_monitorrun.png | `runmonitor.check_result` saves `run_id=None` when the row's folder is `runs/`; UI shows `note` only, not `reasons` | Save the real folder on error; show `reasons` | **High** |
| 5 | Test Cases | Result of an errored item | Test marked not run / error | `vod-playback: CLEAR` saved for the errored item | Broken | DB run 34 | `registry.results_for` gives CLEAR when the only code is MONITOR_ERROR | Mark tests ERROR when the item is ERROR | **High** |
| 6 | (runner) | Chrome closed mid-play | Run finishes | Run #34 item 3: `TargetClosedError` at 14.5 s of good video; the same stream passed in #35 and #37 | Partial | run folder 095128 | Checks open a **visible** Chrome on Windows (`HEADLESS` unset); closing or losing that window ends the run | Run the worker headless or in Docker on the VM; say in README not to touch the window | Medium |
| 7 | Run detail | Verdict, chart, screenshot, files, log | All shown and downloadable | PASS, 25 samples, screenshot loads (1280 px), log/result/samples/shot download | Verified | j1_rundetail.png | – | – | – |
| 8 | Test Cases | Select several → Run selected | One run with all chosen tests | Run #35: Startup time + Black screen on 3 targets, all passed | Verified | DB run 35 | – | – | – |
| 9 | Test Cases / Flows | Second ad-hoc run while one waits or plays | Queued behind it | **Refused**: "this monitor already has a run waiting or running" (409) | Partial | j2 log | Run now, Run selected and card Run all reuse one hidden "Run now" monitor | Let ad-hoc runs queue (one run row per click), keeping one stream at a time | Medium |
| 10 | Test Cases | Abort a running run | Stops now, keeps finished items | Run #36 aborted in **1.1 s**; 2 passed items kept with evidence; playing item ABORTED; no check Chrome left; lock freed | Verified | j2 log | – | – | – |
| 11 | Overview | Cancel a waiting run | Removed before it starts | Run #38 "Cancelled before it started" while #37 played | Verified | j2_two_runs.png | – | – | – |
| 12 | Overview | Single-stream queue | One at a time | #38 waited behind #37; never two Chrome checks | Verified | j2 log | – | – | – |
| 13 | Overview › New | Form validation | Create disabled until name + content + test | Disabled empty and name-only | Verified | j3 log | – | – | – |
| 14 | Overview › New | Interval below project minimum | Refused with reason | "Movies & episodes every 5 min is under this project's minimum of 15 min" | Verified | j3 log | – | – | – |
| 15 | Overview › New | Every N minutes → starts | Saved, started, scheduler queues a run | "Saved and started"; run #39 fired by the scheduler and passed; next slot +15 min | Verified | j3_interval_started.png | – | – | – |
| 16 | Overview › New | Daily / Weekly / Custom / One time | Next runs previewed by the scheduler | Daily 5–7 Dec 09:00; Weekly Mon–Wed; Custom 18:00 + 09:00; One time 5 Jan 10:00; past date refused, Create disabled | Verified (preview + save) | j3 log | – | – | – |
| 17 | Overview › New | Daily at a set time fires | Runs at that time | Saved "Daily at 23:59", next 4 Dec 23:59; **not waited for** today (fired by itself on 2026-12-02) | Partial (not re-run today) | j3 log | – | Re-check in the 48 h run | Low |
| 18 | Overview › New | Continuous | Runs at once, then back to back with the gap | Run #40 started at once; Stop schedule stopped further runs, the playing run finished | Verified | j3 log | – | – | – |
| 19 | Monitor card | Pause / Resume / Stop schedule | DB state follows | paused → running → stopped, each with a toast | Verified | j3 log | – | – | – |
| 20 | Monitor card | Edit | Saved, survives refresh | Name + playback 12 s kept after reload and after restart | Verified | j3 log | – | – | – |
| 21 | Monitor card | Duplicate / Delete / Show deleted / Restore | Copy paused; delete keeps history; restore | All four worked | Verified | j3 log | – | – | – |
| 22 | Flow builder | Build + validation errors | Missing params flagged | "params.langs: Field required" on Check subtitles | Verified | j4 log | – | – | – |
| 23 | Flow builder | Validate → trial run → publish → run | Whole lifecycle from UI | Trial run #9 passed (5 steps); Publish v1; Run published #10 passed; flow appears in Overview and Flows (100 %) | Verified | j4_flowrun_done.png | – | – | – |
| 24 | Flow run | Step progress while running | Steps fill in as they run | API returns **0 steps** and no log until the end; page shows "no step ran yet" while playing, then all 5 at the end | Partial | j4_flowrun.png | Flow steps and log are written only when the run ends (known TODO) | Write each step result and log line as it happens | Medium |
| 25 | Flow detail | Archive | Hidden, history kept | "Archived" | Verified | – | – | – | – |
| 26 | Top bar | Kill switch Pause / Resume | `runs/PAUSE` made / removed; nothing starts | Dialog → file made, status paused, Run now greyed; API refused monitor, flow and live check (409); Resume removed the file | Verified | j5 log | – | – | – |
| 27 | Project Settings | Pause / Resume project (test-streams) | Resume needs typed id + reason | Paused → API 409 with D-68 text; wrong id / 3-letter reason keep Resume disabled; good one resumed; API without confirm → 422 | Verified | j5 log | – | – | – |
| 28 | Project Settings | Minimum interval | < 5 refused, change audited | 4 refused; 16 saved and logged; set back to 15 | Verified | j5 log | Error text is the raw API message ("Input should be greater than or equal to 5") | Plain words | Low |
| 29 | Run detail | False alarm / Real / Not sure | Saved, survives refresh, in eval file | Saved to `runs/labels.jsonl`, kept after refresh and restart | Verified | j5 log | – | – | – |
| 30 | Issues & Logs | Incidents | Open after 2 fails, close on pass | Empty state shown correctly (no test-stream incident to show); **no false-alarm marking on an incident**, only on single runs | Partial | j5_incidents.png | Labels exist per run only | Add "false alarm" on the incident (labels its runs) | Low |
| 31 | Run History › Runs | Source / Target / Result filters, paging | Filtered rows only | Source 50/50 match, Result FAIL 50/50, Target 23/23; Older/Newer paging works | Verified | j6 log | – | – | – |
| 32 | Run History › Monitor runs | List | Each run with state, items, time | Listed #40 and older | Verified | j6 log | – | – | – |
| 33 | Test Cases | Search, Category, Last result, Select all | Cards filter | "black" → 1; API & DRM → 4; Never run → 0; Select all ticked 33 cards | Verified | j6 log | – | – | – |
| 34 | Test case journey | Tabs | Overview, Steps, Logs, Evidence, History, Configuration | All 6 tabs show real data | Verified | j6_journey.png | – | – | – |
| 35 | Detection rules | Category filter | Rows by category | All 47, Playback 7, API & DRM 7, Ads 5 | Verified | j6 log | – | – | – |
| 36 | Catalogue sweep | Results, filters, paging | Counts and rows | 439/2103 checked, 22 pass, 37 fail, 367 not available, 13 error; Fail filter 37 rows; paging | Verified (view only) | j6 log | Header says "15 s", README says a 20 s window | Make them match | Low |
| 37 | Active Runs | Check live TV / Sweep next N | Only on the project they play | **Shown on every project, including Test streams**; both play aha | Broken (safety) | crawl live.png | The panel is not tied to the project | Show only on aha, and API refuses when the chosen project isn't aha | **High** |
| 38 | Active Runs | Worker down warning | Says the worker is off | "The worker is not running, so queued runs will wait" (about 30–60 s after it stops) | Verified | j7_worker_down.png | – | – | – |
| 39 | Overview / Test Cases | Worker down warning | Same warning | Overview says only "Waiting for the worker"; Test Cases says nothing | Partial | j7 log | Warning only on Active Runs | Show it in the top bar | Low |
| 40 | (worker) | Run queued while worker is down | Runs after restart | Run #41 passed 10 s after restart | Verified | j7 log | – | – | – |
| 41 | (all) | API down | Clear message, last data kept | Top bar "Can't reach the API", page kept its data | Verified | j7_api_down.png | – | – | – |
| 42 | (all) | Persistence after API + worker restart | Monitors, schedules, flows, settings, labels kept | All kept; no stuck job or lock | Verified | j7 log | – | – | – |
| 43 | (all) | Running schedule survives restart | Next slot kept, no double run | Not re-tested today (my schedules were stopped first); passed on 2026-12-02 | Partial | worklog 12-02 | – | Include in the 48 h run | Low |
| 44 | Monitor editor | Alerts: Slack, after N, recovery | Used when alerting | Only Slack on/off is used; "after N" fixed at 2, recovery always on | Partial | `monitor/state.py` | `update_state` ignores the monitor's settings | Pass `after` / `recovery` through | Medium |
| 45 | (alerts) | Slack message sent | Alert reaches Slack | **No `SLACK_*` webhook in `.env`**: nothing can be sent | Blocked | `.env` keys | No webhook configured | Add the webhook (your choice of channel) | Medium |
| 46 | Logins & Test Accounts | Log in + OTP | Visible Chrome, you type OTP | Page lists "myplex-stag login · saved 11 d ago · Log in"; **not pressed** (needs you and the OTP) | Blocked | j6_aha_logins.png | Needs a person | Do it together when you choose | – |
| 47 | Monitor editor (aha) | Search-based viewer monitoring (D-76) | Search a name, open, play | Form present (names, type, language, season, up to 50); **never run on aha** | Blocked | j6_aha_editor.png | Needs your OK for an aha run | One search run on your OK | – |
| 48 | Monitor editor | Manual content entry (a URL) | Add a stream from the UI | Not possible: targets only in `targets.yaml` (Settings shows them read-only) | Not built (by D-25) | settings | Decision D-25: no typed-in URLs | Keep, or add an "add target" form with review | Low |
| 49 | – | Reports (daily / weekly summary, export) | A report page or download | None; only per-run file downloads and a flow log `.txt` | Not built | – | – | Build after the 48 h run | Low |
| 50 | Top bar | Devices other than Web | – | Listed as "not supported yet", disabled | Not built (by plan) | – | – | – | – |
| 51 | All projects | Add new project | – | Button disabled ("Phase P4") | Not built (by plan) | – | – | – | – |
| 52 | App Discovery | App map | Pages and elements, read-only | aha: pages with Seen / Unverified; test streams: plain empty state | Verified (view) | j6 log | – | – | – |

**Totals:** 52 checks · 34 verified · 8 partial · 3 broken (one is a safety issue) · 3 blocked · 4 not built. Test suite at the end: **417 passed**. No code was changed.

## Plan to make the platform work from the frontend

Ordered by risk. Each step is one small change with its own test.

1. **Safety (High):** tie **Check live TV** and **Sweep next N** to the project, in the UI and the API (#37). Decide whether aha stays resumed; README says paused.
2. **Truthful results (High):** for an item with a monitor error, keep its evidence link, show the reason, and mark its tests ERROR, not CLEAR (#4, #5).
3. **Ad-hoc runs queue (Medium):** let Run now / Run selected / a card's Run each add a waiting run instead of being refused (#9). Still one stream at a time.
4. **Live flow steps (Medium):** write each flow step and log line as it happens, so the flow run page fills in live (#24).
5. **Alerts (Medium):** use the monitor's "after N" and "recovery" settings; add the Slack webhook; group alerts for many titles (#44, #45; also open TODO items for D-75/D-76).
6. **Robust runner (Medium):** run checks headless (or on the Docker VM) so a closed window can't end a run (#6); start the worker on boot (known TODO).
7. **Small UI items (Low):** worker-down warning in the top bar (#39), plain error text (#28), catalogue 15 s vs 20 s (#36), false alarm on incidents (#30).
8. **Blocked items, on your OK:** one aha login (you type the OTP), then one aha search run (D-76) and one title run (D-75) (#46, #47).
9. **Later:** reports page (#49), "add target" form if D-25 is revisited (#48), then the 48 h clean run that also re-checks #17 and #43.
