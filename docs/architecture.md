# OTT Stream Monitor — Architecture Diagrams
Mermaid diagrams. They render on GitHub, GitLab, Notion, Obsidian and VS Code.

## 1. System architecture

Every component and how data flows between them.

```mermaid
flowchart LR
  subgraph SCHED["Scheduler"]
    CRON["cron<br/>priority 1: 10 min<br/>priority 2: 30 min<br/>auth: 3x/day<br/>sweep: nightly"]
  end
  subgraph MON["Monitor VM · 4 vCPU / 8 GB · Mumbai"]
    direction TB
    CHECK["check.py / sweep.py<br/>orchestrator"]
    AUTH["auth.py<br/>session + OTP"]
    subgraph BROWSER["Headed Chrome on Xvfb"]
      PAGE["Platform web player<br/>video element"]
      SDK["OpenQoE SDK<br/>injected, bypass_csp"]
      PROBE["JS probe<br/>1 s samples + rVFC frames"]
    end
    REC["ffmpeg recorder<br/>x11grab + pulse"]
    DET["ffmpeg detectors<br/>black / freeze / silence"]
    DECIDE["decide.py<br/>pure rules BR-2xx..4xx"]
    AI["ai.py<br/>faster-whisper local<br/>+ vision LLM client"]
    STORE[("SQLite<br/>targets / runs / incidents")]
    EVID[("Evidence<br/>clip, HAR, screenshot, logs")]
    SM["store.py<br/>incident state machine"]
    COR["correlate.py<br/>PLATFORM_WIDE grouping"]
    PG["pages.py<br/>selectors + fallbacks"]
    APPH["app_health.py<br/>home, banners, rails, nav"]
    OCR["ocr.py<br/>scoreboard / channel text"]
    SUMM["summarize.py<br/>AI summary + hypotheses"]
  end
  subgraph EXT["External"]
    OTT["OTT platform<br/>CDN, DRM licence, APIs"]
    OTP["OTP source<br/>Gmail API or SMS webhook"]
    LLM["Vision LLM API"]
    HC["Heartbeat service<br/>healthchecks.io"]
  end
  subgraph QOE["OpenQoE VM · 2 vCPU / 8 GB"]
    WK["Go worker :8788<br/>/v2/events"]
    ALLOY["Grafana Alloy"]
    MIM[("Mimir metrics")]
    LOKI[("Loki logs")]
    TEMPO[("Tempo traces")]
    GRAF["Grafana :3000<br/>QoE dashboards + trend alerts"]
  end
  subgraph OUT["People"]
    SLACK["Slack / Telegram<br/>#ott-incidents"]
    TREND["#ott-qoe-trends"]
    OPS["Ops / on-call"]
  end
  CRON --> CHECK
  CRON --> AUTH
  AUTH <--> OTP
  AUTH -->|storageState| CHECK
  CHECK --> PAGE
  PAGE <-->|manifest, segments, licence| OTT
  SDK --> PAGE
  PROBE --> PAGE
  SDK -->|QoE events| WK
  REC --> DET
  PROBE --> DECIDE
  DET --> DECIDE
  DECIDE -->|suspect only| AI
  AI <--> LLM
  AI --> DECIDE
  DECIDE --> SM
  PG --> PAGE
  SM --> COR
  COR -->|1 incident, not 30| SLACK
  CHECK -->|ping every cycle| HC
  HC -->|silent 20 min: page| MAINT["Maintainer"]
  REC --> EVID
  SM --> STORE
  SM -->|DOWN / RESOLVED| SUMM
  SUMM -->|summary + hypotheses, never blocks| SLACK
  SUMM <--> LLM
  APPH --> PAGE
  APPH --> DECIDE
  OCR --> DECIDE
  PG -.->|SELECTOR_BROKEN| MAINT
  WK --> ALLOY --> MIM & LOKI & TEMPO --> GRAF
  GRAF -->|trend alerts| TREND
  SLACK --> OPS
  TREND --> OPS
  GRAF --> OPS
  EVID -.->|links in alert| SLACK
```

## 2. One check run, step by step

What happens in a single 25-second playback check (PRD-02 + PRD-08).

```mermaid
sequenceDiagram
  autonumber
  participant C as cron
  participant K as check.py
  participant S as store.py / SQLite
  participant B as Chrome + OpenQoE SDK
  participant P as OTT platform
  participant F as ffmpeg
  participant W as OpenQoE worker
  participant D as decide.py
  participant A as ai.py
  participant N as Slack
  C->>K: run --priority 1
  K->>S: account state OK? concurrency slot free?
  S-->>K: OK + slot
  K->>B: new context with storageState, bypass_csp, HAR
  K->>B: inject OpenQoE SDK + shim
  B->>P: open channel URL, click Play
  P-->>B: manifest, licence, segments
  K->>F: start 25 s screen + audio recording
  loop every 1 s
    K->>B: evaluate video state
    B-->>K: currentTime, readyState, rVFC presented frames, buffered
  end
  B-)W: QoE events: startup, stalls, errors, bitrate
  F-->>K: clip.mp4
  K->>F: blackdetect / freezedetect / silencedetect
  K->>B: flush SDK, close page
  K->>D: decide(samples, network, clip, expected)
  alt suspect black or content check due
    D->>A: frame + expectation
    A-->>D: match / mismatch / unclear
  end
  D-->>K: PASS / WARN / FAIL + rule IDs
  Note over K: Production: no immediate retry.<br/>2 consecutive scheduled failures open an incident
  K->>S: save run + evidence path, update state machine
  opt state became DOWN or RESOLVED
    S->>A: evidence bundle, scrubbed
    A-->>S: AI summary + hypotheses, 10 s timeout
    S->>N: alert with clip, HAR, Grafana link, AI summary
  end
```

## 3. Decision pipeline

How raw signals become a verdict. Cheap deterministic checks run first; AI only confirms.

```mermaid
flowchart TD
  IN1["Player samples<br/>JS probe"] --> R
  IN2["Network log<br/>manifest / segment / licence"] --> R
  IN3["ffmpeg detector output"] --> R
  IN4["Selector lookups<br/>pages.py"] --> R
  R{"Rule engine<br/>decide.py"}
  R -->|page 200 but selector missing| SEL["SELECTOR_BROKEN<br/>maintainer only"]
  R -->|no first frame in 15 s, video.error, 4xx/5xx| F1["FAIL NO_START"]
  R -->|stall over 3 s or over 5 pct| F2["FAIL BUFFERING"]
  R -->|rVFC presented frames flat 4 s| F3["FAIL FROZEN"]
  R -->|freezedetect only, frames still presenting| SF["SUSPECT static scene<br/>scoreboard, anchor"]
  SF --> V
  R -->|live sequence flat, seekEnd flat| F4["FAIL LIVE_STALLED"]
  R -->|silencedetect 5 s twice| F5["FAIL AUDIO_SILENT"]
  R -->|blackdetect 4 s| SB["SUSPECT BLACK"]
  R -->|content check due| CC["Content layers"]
  R -->|all clear| P["PASS"]
  SB --> V{"Vision LLM<br/>is_black_or_blank?"}
  V -->|yes| F6["FAIL BLACK"]
  V -->|no| P
  CC --> L1{"L1 content_id in manifest?"}
  L1 -->|mismatch| F7["FAIL WRONG_CONTENT"]
  L1 -->|match or unknown| L2{"L2 title fuzzy match?"}
  L2 -->|mismatch| F7
  L2 -->|ok| LG{"L2.5 logo match<br/>L2.6 OCR vs EPG"}
  LG -->|different teams or channel x2| F7
  LG -->|match| P
  LG -->|nothing readable| L3{"L3 vision LLM<br/>2 frames, conf 0.8"}
  L3 -->|mismatch x2| F7
  L3 -->|unclear| I["INCONCLUSIVE<br/>re-sample next run"]
  L3 -->|match| P
  F1 & F2 & F3 & F4 & F5 & F6 & F7 --> RT{"Target type?<br/>BR-001"}
  RT -->|production| OUT["Run result FAIL<br/>no retry, state machine needs<br/>2 consecutive runs"]
  RT -->|lab / test stream| RTY["Retry once"] --> OUT
```

## 4. Incident state machine

Per target. Alerts fire only on DOWN and RESOLVED, so a single flaky check never pages anyone.

```mermaid
stateDiagram-v2
  [*] --> OK
  OK --> SUSPECT: scheduled run FAILs
  SUSPECT --> OK: PASS
  SUSPECT --> DOWN: 2nd consecutive FAIL / alert DOWN
  DOWN --> DOWN: FAIL / re-alert every 60 min
  DOWN --> RECOVERING: PASS
  RECOVERING --> OK: 2nd consecutive PASS / alert RESOLVED
  RECOVERING --> DOWN: FAIL / no new alert
  OK --> MUTED: ops mute, max 24 h
  DOWN --> MUTED: ops mute
  MUTED --> OK: mute expires
```

## 5. Auth, OTP and account gating

PRD-01. If the account is unhealthy, all content checks pause so you get one auth alert instead of 30 false channel alerts.

```mermaid
flowchart TD
  T1["Every 30 min: session check"] --> S{"Home loads with<br/>saved storageState?"}
  T2["3x/day: full login"] --> L
  S -->|yes| SUB{"Premium title shows Play?"}
  S -->|redirect to login| L["Fresh context<br/>enter identifier, request OTP"]
  L --> CAP{"Captcha?"}
  CAP -->|yes| BC["BLOCKED_CAPTCHA<br/>alert maintainer, never bypass"]
  CAP -->|no| O{"OTP arrives in 90 s?<br/>Gmail API or SMS webhook"}
  O -->|no| E1["OTP_NOT_RECEIVED"]
  O -->|yes| SUBMIT["Submit OTP"]
  SUBMIT --> OK2{"Home loads in 15 s?"}
  OK2 -->|no| E2["LOGIN_FAILED"]
  OK2 -->|yes| SAVE["Save storageState chmod 600"] --> SUB
  SUB -->|yes| GOOD["Account OK<br/>content checks run"]
  SUB -->|no| E3["ENTITLEMENT_BROKEN"]
  E1 & E2 & E3 --> BLK["Account BLOCKED<br/>all content checks paused, 1 alert"]
  E2 --> CNT{"3 failures in a row?"}
  CNT -->|yes| LOCK["Stop logins 6 h<br/>page maintainer"]
```

## 6. Evaluation loop

PRD-07. No detector alerts anyone until it passes the golden set, and production mistakes feed back into it.

```mermaid
flowchart LR
  subgraph BUILD["Build golden set"]
    FI["Fault injection<br/>page.route abort / delay<br/>held-frame, black, silent streams"]
    PUB["Public test streams<br/>bipbop, DASH-IF, Shaka"]
    REAL["Hand-verified real runs<br/>+ hard negatives"]
  end
  FI & PUB & REAL --> G[("eval/golden<br/>clip + samples + label")]
  G --> RUN["run_eval.py<br/>replays decide offline"]
  RUN --> M["Confusion matrix<br/>precision / recall per class"]
  M --> GATE{"precision 0.95<br/>recall 0.90<br/>hard-neg FP 2 pct"}
  GATE -->|fail| TUNE["Tune thresholds / prompts"] --> RUN
  GATE -->|pass| SH["Shadow mode in prod<br/>7 days, logs only"]
  SH --> REV{"1 false alert/day or fewer?"}
  REV -->|no| TUNE
  REV -->|yes| LIVE["Detector ALERTING"]
  LIVE --> FB["False alert or missed incident"]
  FB -->|added within 24 h| G
```

## 7. Deployment view

What runs where, and which ports are open.

```mermaid
flowchart LR
  subgraph VM1["Monitor VM · Docker"]
    direction TB
    X["Xvfb :99 + PulseAudio null sink"]
    CH["Chrome stable + Playwright"]
    PY["Python app<br/>check / auth / sweep / decide / store"]
    FF["ffmpeg"]
    WH["faster-whisper small"]
    DB[("SQLite + evidence/")]
    KU["Uptime Kuma<br/>week 1 only"]
  end
  subgraph VM2["OpenQoE VM · docker compose"]
    direction TB
    W2["worker :8788"]
    AL["Alloy"]
    ST[("Mimir / Loki / Tempo")]
    GF["Grafana :3000"]
  end
  NET(("Internet"))
  VM1 -->|HTTPS 443: platform, LLM API, Slack, Gmail| NET
  VM1 -->|POST /v2/events, allowlisted IP + secret| W2
  W2 --> AL --> ST --> GF
  GF -->|HTTPS behind login| OPS["Ops browser"]
  DB -.->|optional S3 sync| S3[("S3 evidence bucket")]
  VM1 -->|heartbeat ping each cycle| HCK["healthchecks.io<br/>outside both VMs"]
  HCK -->|no ping 20 min| MNT["Maintainer phone"]
  GF -->|absent worker metrics| MNT
```

## 8. Alert routing and correlation

PRD-09. Every failure is classified as monitor-side, UI drift, platform-wide or single-target before anyone is paged. Severity decides who hears about it.

```mermaid
flowchart TD
  RUN["Run result FAIL"] --> CTRL{"Control stream<br/>also failing?"}
  CTRL -->|yes| ME["MONITOR_ERROR"] --> MT["Maintainer"]
  CTRL -->|no| SELQ{"SELECTOR_BROKEN?"}
  SELQ -->|on 2+ targets| UI["UI_CHANGED<br/>pause that check type"] --> MT
  SELQ -->|on 1 target| MT
  SELQ -->|no| ACC{"Account check failing?"}
  ACC -->|yes| AU["AUTH incident<br/>all checks BLOCKED"] --> OC
  ACC -->|no| SM["Target state machine<br/>OK, SUSPECT, DOWN"]
  SM -->|DOWN| WIN{"30 pct of targets, min 5,<br/>same reason family<br/>in 5 min?"}
  WIN -->|yes| PW["PLATFORM_WIDE incident<br/>suppress individual alerts"] --> OC
  WIN -->|no| SEV{"Target severity"}
  SEV -->|P0 live sports, top 5| PAGE["Phone page + #ott-incidents"]
  SEV -->|P1 top 30, new releases| OC["#ott-incidents"]
  SEV -->|P2 other live| OC
  SEV -->|P3 VOD long tail| DG["09:00 morning digest"]
  PAGE & OC & DG --> RB["Every alert links its runbook section"]
  HB["No heartbeat 20 min"] --> MT
```

## 9. Tiered probing and load safety

PRD-10. A cheap no-browser probe runs often; full playback runs less often or the moment the probe sees trouble. Every request passes the load guards.

```mermaid
flowchart TD
  subgraph GUARD["Load guards, every request"]
    KS{"Kill switch<br/>paused?"} -->|no| CB{"Circuit breaker<br/>open?"}
    CB -->|no| TB{"Token bucket<br/>2 req/s, burst 10"}
    TB --> BUD{"Daily budget<br/>under 80 pct?"}
  end
  SCH["Scheduler + 0-60 s jitter"] --> T0
  T0["T0 stream probe every 2 min<br/>GET playlist, HEAD newest segment<br/>no browser, no licence"] --> KS
  BUD -->|yes| SEND["Request to platform"]
  BUD -->|over 80 pct| DEFER["Defer P2/P3<br/>P0 always runs"]
  KS -->|yes| STOP["Stop all tiers"]
  CB -->|open| BO["BLOCKED_BACKOFF<br/>5, 10, 20, 40 min"]
  SEND --> R0{"T0 result"}
  R0 -->|T0_OK| NEXT["Next probe in 2 min"]
  R0 -->|token expired| REF["Refresh token<br/>via next T1"]
  R0 -->|manifest err, stalled, segment err| ESC["Escalate: T1 for this target<br/>within 1 min, front of queue"]
  R0 -->|429 / 503 / conn errors| TRIP["Trip circuit breaker"]
  Q["Priority queue<br/>escalations, P0, P1, P2, P3"] --> SURF
  ESC --> Q
  SCH -->|P0 5 min, P1 30 min, P2 60 min| Q
  subgraph SURF["T1 surf sessions, max screens minus 1"]
    S1["Slot 1"] & S2["Slot 2"] & S3["Slot 3"]
  end
  SURF --> BLK["Block analytics, ads, images, fonts<br/>force lowest rendition"]
  BLK --> PLAY["PRD-02 playback check<br/>+ harvest tokens for T0"]
  PLAY --> T2{"Deep check due?"}
  T2 -->|yes| DEEP["T2: audio, subs, content<br/>logo match before vision AI"]
  T2 -->|no| RES["Result to state machine"]
  DEEP --> RES
  RES --> AD{"6 PASS in a row?"}
  AD -->|yes| SLOW["Double interval up to cap"]
  AD -->|any failure| RESET["Reset to base interval"]
```

## 10. Credentials and account custody

PRD-11. Build with no credentials first, ask the platform for a monitoring account, fall back to a one-time manual login. Secrets never touch code, chat or evidence.

```mermaid
flowchart TD
  START["Day 1"] --> O4["Option 4: no credentials<br/>auth none targets<br/>public test streams + free content"]
  START --> ASK["Approval email to platform<br/>6 asks incl. monitoring account"]
  ASK --> DEC{"Platform provides<br/>monitoring account?"}
  DEC -->|yes| O1["Option 1<br/>comped plan, fixed-OTP test number<br/>flagged internal"]
  DEC -->|no or slow| O2["Option 2: session only<br/>human logs in once via noVNC over SSH"]
  O1 --> SM[("Platform's secret manager")]
  SM -->|IAM role, runtime read| MON["Monitor VM"]
  O2 --> STATE[("state.json<br/>chmod 600, encrypted disk")]
  MON --> LOGIN["Automated login<br/>max 3/day"] --> STATE
  STATE --> CHECKS["Content checks"]
  STATE -->|expired, Option 2| EXP["SESSION_EXPIRED<br/>maintainer re-bootstraps"] --> O2
  CHECKS --> SCRUB["Evidence scrubbed<br/>no cookies, tokens, OTP"]
  LEAK["Suspected leak or<br/>too many devices"] --> RB["Sign out all devices, rotate,<br/>delete state + HAR, re-bootstrap<br/>within 1 h"]
```

## 11. App health check

PRD-12. Checks what a subscriber sees before pressing Play: home, banners, rails, navigation, search, content pages, error dialogs and visual layout.

```mermaid
flowchart TD
  T["Every 30 min per client app<br/>+ after every platform release"] --> A1{"A1 home loads in 8 s?"}
  A1 -->|no| HD["APP_HOME_DOWN P0<br/>other app checks BLOCKED"]
  A1 -->|yes| PAR["Run A2 to A10 in the same session"]
  PAR --> A2["A2 banners visible, images loaded"]
  PAR --> A3["A3 rails have 4+ tiles with images"]
  PAR --> A4["A4 nav items open, no bad redirect"]
  PAR --> A5["A5 search finds known title"]
  PAR --> A6["A6 content page: title, poster, Play"]
  PAR --> A7["A7 no error dialog, not blank"]
  PAR --> A9["A9 screenshot diff vs approved baseline<br/>dynamic regions masked"]
  A9 --> D{"Diff over 15 pct<br/>twice, 5 s apart?"}
  D -->|no| OK["PASS"]
  D -->|yes| VL{"Vision model:<br/>broken or just new content?"}
  VL -->|broken| VB["APP_VISUAL_BROKEN"]
  VL -->|updated| VC["APP_VISUAL_CHANGE<br/>maintainer: re-baseline?"]
  A2 & A3 & A4 & A5 & A6 & A7 --> SEL{"Selector missing<br/>on healthy page?"}
  SEL -->|yes| SB["SELECTOR_BROKEN<br/>maintainer only"]
  SEL -->|no, check failed| F["APP_* failure<br/>severity P1 to P3"]
  F & HD --> CORR["Correlate with playback failures<br/>same client = PLATFORM_WIDE"]
```

## 12. AI analysis layer

PRD-13. Deterministic checks decide; AI confirms ambiguous cases and explains incidents. AI never decides PASS/FAIL or severity, and never delays an alert.

```mermaid
flowchart LR
  subgraph DET["Deterministic, always first"]
    P1["Player stats + rVFC frames"]
    P2["Network codes and latency"]
    P3["ffmpeg black / freeze / silence"]
    P4["Content ID, title, logo match"]
  end
  subgraph AIC["AI confirmation, only when ambiguous"]
    O["OCR: scoreboard, channel text"]
    W["faster-whisper: audio language"]
    V["Vision LLM: black, static scene,<br/>wrong content, app layout"]
  end
  subgraph AIE["AI explanation, after an incident opens"]
    S["LLM incident summary"]
    H["Root-cause hypotheses<br/>with cited evidence"]
  end
  subgraph LATER["Later, needs 4 weeks of data"]
    IF["Isolation Forest<br/>trend anomalies"]
  end
  P1 & P2 & P3 & P4 --> R{"decide.py"}
  R -->|ambiguous| O & W & V
  O & W & V --> R
  R -->|incident opened or resolved| SC["Scrub: no tokens, cookies, IDs"]
  SC --> S --> H --> AL["Alert: labelled AI summary, unconfirmed<br/>on-call rates it"]
  AL -->|thumbs down over 30 pct| PR["Revise prompt + eval run"]
  GR[("Grafana history")] -.-> IF -.->|trend alerts only| TR["#ott-qoe-trends"]
```

## 13. Probe interface, fault lab and device roadmap

PRD-14 + PRD-07. Every way of observing playback implements one interface, and every probe is tested against the same fault lab.

```mermaid
flowchart TB
  subgraph LAB["Fault lab, shared by all probes"]
    GEN["ffmpeg lavfi media<br/>black, frozen, silent, video-only,<br/>audio-only, wrong subs, live source"]
    CSP["Eyevinn Chaos Stream Proxy<br/>delays, 404/500, timeouts, corruption"]
    GEN --> CSP
  end
  subgraph PROBES["Probe interface: run(target) to Observations"]
    BR["browser<br/>Playwright, now"]
    ST["stream<br/>T0 probe or HLS Monitor"]
    TE["telemetry<br/>OpenQoE, internal"]
    AP["appium<br/>Android TV, Fire TV, mobile"]
    HD["hdmi<br/>Tizen, webOS, set-top box"]
  end
  CSP --> BR & ST & AP & HD
  OTT["Approved OTT client<br/>staging or production"] --> BR & ST & TE & AP & HD
  BR & ST & TE & AP & HD --> OBS["Observations<br/>samples, network, clip, ui, errors<br/>+ declared capabilities"]
  OBS --> DEC{"decide.py<br/>missing capability = inconclusive"}
  DEC --> EV["Eval gates per probe type<br/>BR-705, BR-1401"]
  DEC --> INC["Incidents tagged by probe type<br/>e.g. web only"]
  classDef now fill:#e6f2ec,stroke:#0b6e4f
  classDef later fill:#f4f5f7,stroke:#9aa0a8,stroke-dasharray:4 3
  class BR,ST now
  class TE,AP,HD later
```

## 14. Dashboard access (D-84)

One middleware (`monitor/dashboard/security.py`) checks every request before any route runs:

```
request ─► login? ── no users set up: this machine only ── users: HTTP basic auth (.env admin, secrets/dashboard_users.json)
        └► a change (POST/PUT/DELETE)? ── needs X-Monitor-Request: 1 and our own Origin (no other site can send both)
        └► allowed? ── viewer: read only · operator: its projects · admin: all (kill switch, unknown paths)
                       project = from the path: /api/projects/{p}, monitor, monitor run, flow, job, run label
```

New write routes are admin-only until their path is mapped in `security.RESOLVE`, so a forgotten mapping fails closed.
The audit log (`runs/audit.jsonl`) records the user. Later (B3) users can move into Postgres without changing the routes.

## 15. Scheduler, queue and worker (D-86)

Deciding *when* and running *what* are separate. The scheduler only queues; the worker only runs what is queued.

```
scheduler (thread in worker.py, or python -m monitor.scheduler)      worker.py (one job at a time, BR-002)
  every 15 s: monitors.tick()                                           claim oldest queued job -> run it -> next
    advisory lock (several schedulers: one ticks)                       Stop / Abort ends the process tree
    per monitor group (live / vod), slot = next_*_at                    crash: job finished 'failed', never left running
      slot in future            -> nothing
      a run of the group waits/plays -> slot waits, then runs once (no overlap)
      else -> monitor_run(planned_at = slot) + job        unique (monitor, group, planned_at): a slot queues once
      next slot = slot + interval, moved past now          on the grid (no drift), missed slots skipped (no burst)
```

Each scheduled run keeps three times: `planned_at` (the slot), `queued_at` (it entered the queue) and `started_at`
(it began). planned -> queued is the scheduler's accuracy (at most one tick late, or later when the previous run of the
group was still playing); queued -> started is the wait for the one-stream queue. Reports keep the two apart.
More workers or devices later: each claims with `FOR UPDATE SKIP LOCKED`; the scheduler does not change.
