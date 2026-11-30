# Monitor Dashboard: what it is, who uses it, and why

> Context file for Claude Code. Read this before building or changing the dashboard. The build instructions are in `docs/dashboard-build-prompt.md`.

## What it is
A small internal website for the OTT Stream Monitor POC. It shows, in plain language:
1. **What the monitor is doing right now:** which target is playing, which step it's on, and a live screenshot.
2. **What it checked and what it found:** every run, its verdict (PASS / WARN / FAIL / BLOCKED / MONITOR_ERROR), the rule that fired and the evidence.
3. **Whether the monitor itself is healthy:** last cycle, heartbeat, session (logged in or expired), kill switch state.
4. **How good the detection is:** fault-lab catch rate and false alerts, the numbers the POC is judged on.

It is a **window into the monitor, not the monitor itself**. All checking, deciding and alerting stays in `check.py` / `decide.py`. The dashboard reads their output.

## Why we need it
- Today the only way to see what the bot did is to read logs and open evidence folders by hand.
- The monitoring team needs to **trust** the bot before relying on it. Seeing each step, each frame count and each clip builds that trust.
- Engineers need to **debug fast:** "Why did this run FAIL? Was it the stream, the app, or our bot?"
- The POC demo needs one place to show results to managers and Tech Ops.

## Who uses it

| User | What they want | Main pages |
|---|---|---|
| **Monitoring team** (primary) | "Is everything OK right now? Is this alert real? Show me the proof." | Overview, Incidents, Run detail (clip + screenshots) |
| **Maintainer / engineer**  | "What exactly did Playwright do? Which step failed? Did a selector break?" | Live now, Run detail (step timeline, samples, network, Playwright trace), Monitor health |
| **Manager / stakeholders** | "Does the POC work? How many faults does it catch? How many false alarms?" | Overview, Fault lab results |
| **Tech Ops** | "How much load does it put on staging? Can we stop it?" | Monitor health (runs per hour, concurrency), Pause control |

## Key questions each page must answer in under 10 seconds
- **Overview:** Is anything broken right now? When was each target last checked?
- **Live now:** What is the bot doing this second?
- **Run detail:** Why did this run pass or fail, and what's the evidence?
- **Incidents:** What's been down, for how long, and is it resolved?
- **Fault lab:** Does detection work (catch rate, false alerts per 100 checks)?
- **Monitor health:** Is the monitor itself running, logged in and within limits?

## Principles
- **Writes are few and audited** (D-51): Pause/Resume, Run a check, and test packages (create, edit, duplicate, archive, run). Every run respects the existing lock, budget and "one playback at a time" rule; nothing is written to the platform.
- **Plain language first, details on click.** "Video froze for 6 s" before "BR-204 rVFC presentedFrames delta = 0".
- **Evidence is one click away** from every FAIL.
- **Never expose secrets:** no `.env`, `state.json`, cookies, tokens or OTPs anywhere in the UI, logs or downloads.
- **Internal only:** runs on localhost or the VM behind a login. Never public.
- **Status is never colour-only:** every status has text and an icon too (accessibility).

## What it is NOT
- Not the alerting system: Slack alerts still come from the monitor.
- Not a replacement for Grafana: in production, QoE trends move to Grafana (PRD-08). This dashboard stays as the "what did the bot do" view.
- Not a control panel for the OTT platform: it never changes anything on the platform.
- Not for customers or external users.

## Scope by phase
| Phase | Dashboard scope |
|---|---|
| **POC (now)** | Overview, Live now, Run history, Run detail, Incidents, Fault lab, Monitor health, Pause / Run now |
| **Production (later)** | Login (company SSO), multiple clients, app-health pages (PRD-12), AI summaries shown in run detail (PRD-13), links out to Grafana |

## Related documents
- `docs/dashboard-build-prompt.md`: build instructions for Claude Code
- [PRD.md](PRD.md): PRD-00 (states), PRD-02 (rules), PRD-06 (evidence), PRD-07 (eval metrics), PRD-09 (health, kill switch), PRD-10 (load limits)
- `docs/app-map.md`: the app being monitored
