import type { Result, Source, SweepResult, TestResult, TestStatus } from "../api/types";

/** Only these count toward failures, incidents and health (D-29). */
export const counts = (r: { source: Source }) => r.source === "platform" || r.source === "sweep";

export const RES: Record<Result, [string, string]> = {
  PASS: ["b-ok", "i-check"], WARN: ["b-warn", "i-minus"], FAIL: ["b-bad", "i-x"],
  BLOCKED: ["b-idle", "i-lock"], MONITOR_ERROR: ["b-warn", "i-alert"], NOT_AVAILABLE: ["b-idle", "i-clock"],
};

export const SOURCE: Record<Source, [string, string, string]> = {
  platform: ["s-platform", "i-target", "Platform"], sweep: ["s-sweep", "i-book", "Catalogue sweep"],
  test: ["s-test", "i-play", "Test stream"], fault: ["s-fault", "i-flask", "Fault lab"],
};

export const STATE: Record<TileState, [string, string, string]> = {
  ok: ["b-ok", "i-check", "OK"], warn: ["b-warn", "i-minus", "Suspect"], down: ["b-bad", "i-x", "Down"],
  blocked: ["b-idle", "i-lock", "Blocked"], idle: ["b-idle", "i-clock", "Not checked"],
};

export type TileState = "ok" | "warn" | "down" | "blocked" | "idle";

export const REASON_ICON: Record<string, string> = { FROZEN: "i-snow", BLACK: "i-eye", SESSION_EXPIRED: "i-lock", NO_START: "i-play" };

/** Sidebar groups, same order as the design mock (docs/Dashboard.md section 3). [hash id, label] */
export const NAV_GROUPS: [string, [string, string][]][] = [
  ["Overview", [["projects", "Projects"], ["overview", "Command Center"], ["health", "Platform Health"]]],
  ["Test Studio", [["packages", "Test Packages"], ["tests", "Test Cases"], ["actions", "Action Library"]]],
  ["Journeys", [["journeys", "Journey Library"]]],
  ["Content Monitoring", [["catalogue", "Catalogue"], ["targets", "Targets"], ["collections", "Collections"], ["coverage", "Coverage"]]],
  ["Execution Center", [["plans", "Monitoring Plans"], ["live", "Active Runs"], ["runs", "Run History"], ["recordings", "Recordings"]]],
  ["Incidents", [["incidents", "All Incidents"], ["cp", "CP Verification"], ["devices-compare", "Device Comparison"], ["regression", "Regression Testing"]]],
  ["Intelligence", [["ai", "AI Investigation"], ["analytics", "Analytics"], ["reports", "Reports"]]],
  ["Administration", [["platforms", "OTT Platforms"], ["partners", "Content Partners"], ["accounts", "Test Accounts"], ["devices", "Devices"],
    ["environments", "Environments"], ["escalation", "Escalation Rules"], ["workers", "Workers & Queues"], ["faults", "Fault Simulation Lab"], ["audit", "Audit Logs"]]],
];
export const NAV = NAV_GROUPS.flatMap(([, items]) => items);

/** Pages in the mock that are not built yet: what they will do and in which phase (docs/product-plan.md). */
export const PLANNED: Record<string, [number, string]> = {
  journeys: [5, "End-to-end viewer journeys (login, find a movie, play, switch audio) with step-by-step results."],
  collections: [4, "Saved groups of content targets, used by sweeps and monitoring plans."],
  coverage: [4, "Tested, untested, failed and unavailable content per type."],
  plans: [4, "Platform + package + content + schedule. Concurrency stays 1 and no automatic retry on a platform (BR-001)."],
  recordings: [5, "All clips and screenshots in one place. Until then, evidence is on each run's detail page."],
  cp: [6, "Compare a failure on our app with the content partner's own app; result is a suspected cause, never a confirmed one."],
  "devices-compare": [7, "Same check on several devices. Only web Chrome exists today."],
  regression: [6, "Re-run the checks behind a fixed incident and reopen it if it fails again."],
  ai: [7, "Suggested causes from the evidence. Pass/fail stays with the rules."],
  analytics: [6, "Trends from real runs only."],
  reports: [6, "Daily and weekly reports from real runs."],
  platforms: [3, "Onboard a platform step by step. It stays Draft (no runs) until the platform team's written OK is recorded (rule 3)."],
  partners: [6, "Content partners and who to contact."],
  accounts: [3, "Which test account each platform uses and when its login expires. Passwords and OTPs never appear here (rule 8)."],
  devices: [7, "Device adapters. Today: web Chrome only."],
  environments: [3, "Staging / production per platform, each with its own approval."],
  escalation: [6, "Who gets which alert. Slack first; email, Teams and WhatsApp need their own OK."],
  workers: [7, "Check machines and the queue. Today: one machine, one playback at a time."],
  faults: [2, "Run fault tests from here. Until then: python inject.py (test and lab streams only, rule 6)."],
  audit: [1, "Who changed what and who started which run. Pause/Resume is already logged."],
};

export const SWEEP_RES: Record<SweepResult, [string, string, string]> = {
  PASS: ["b-ok", "i-check", "Pass"], FAIL: ["b-bad", "i-x", "Fail"],
  NOT_AVAILABLE: ["b-idle", "i-clock", "Not available"], ERROR: ["b-warn", "i-alert", "Monitor error"],
};

export const TYPE_NAME: Record<string, string> = { movie: "Movie", tvEpisode: "Episode", trailer: "Trailer", shortVideo: "Short" };

export const PAGE = 50;

export const RUN_NOW_HELP = (t: string) => `Run now comes in the next step. For now: python check.py --target ${t} --no-alert`;

export const TEST_STATUS: Record<TestStatus, [string, string, string]> = {
  built: ["b-ok", "i-check", "Built"], shadow: ["b-info", "i-eye", "Shadow (no alert)"], partial: ["b-warn", "i-minus", "Partly built"],
  none: ["b-idle", "i-clock", "Not built"], blocked: ["b-bad", "i-lock", "Not possible"],
};

/** A test's result in a run: FAIL = its code was raised; CLEAR = not raised (not proof of a pass). */
export const TEST_RESULT: Record<TestResult, [string, string, string]> = {
  FAIL: ["b-bad", "i-x", "Failed"], CLEAR: ["b-ok", "i-check", "No problem found"], NOT_RUN: ["b-idle", "i-minus", "Not run"],
  PASS: ["b-ok", "i-check", "Passed"],
};

/** Step and flow-run states (ui.md §10): a step after a failure is Blocked, never Failed. */
export const STEP_STATUS: Record<string, [string, string, string]> = {
  PASSED: ["b-ok", "i-check", "Passed"], FAILED: ["b-bad", "i-x", "Failed"], BLOCKED: ["b-idle", "i-lock", "Blocked"],
  SKIPPED: ["b-idle", "i-minus", "Skipped"], NOT_TESTED: ["b-warn", "i-alert", "Not tested"],
};
export const RUN_STATE: Record<string, [string, string, string]> = {
  queued: ["b-idle", "i-clock", "Queued"], running: ["b-info", "i-play", "Running"], passed: ["b-ok", "i-check", "Passed"],
  failed: ["b-bad", "i-x", "Failed"], error: ["b-warn", "i-alert", "Could not run"], cancelled: ["b-idle", "i-x", "Cancelled"],
};
export const VERSION_STATE: Record<string, [string, string, string]> = {
  draft: ["b-idle", "i-minus", "Draft"], validated: ["b-info", "i-check", "Validated"], published: ["b-ok", "i-check", "Published"],
};

/** Device picker. shortcut: a fixed list until Phase 7 stores devices. */
export const DEVICES: [string, boolean][] = [["Web", true], ["Android TV", false], ["Samsung TV", false], ["LG TV", false], ["Android", false], ["iOS", false]];
