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

/** Main navigation (ui.md §2, D-54): the Projects landing, then 7 items that work inside the chosen project.
 * [hash id, label, sub-pages shown as tabs]. Pages of the old mock that are not built are left out (plan §4). */
export const NAV_MAIN: [string, string, [string, string][]][] = [
  ["overview", "Overview", [["overview", "Command Center"], ["health", "Platform Health"], ["live", "Active Runs"]]],
  ["packages", "Test Packages", []],
  ["tests", "Test Cases", [["tests", "Test Cases"], ["actions", "Action Library"]]],
  ["pipelines", "Automated Pipeline", []],
  ["runs", "Run History", [["runs", "Runs"], ["catalogue", "Catalogue sweep"]]],
  ["incidents", "Issues & Logs", []],
  ["settings", "Project Settings", [["settings", "Project"], ["targets", "Targets"]]],
];
/** Every routable page id and its main item. */
export const NAV_OF: Record<string, string> = Object.fromEntries([["projects", "projects"], ...NAV_MAIN.flatMap(([id, , subs]) =>
  (subs.length ? subs : [[id, ""]]).map(([sub]) => [sub, id]))]);
/** Pages that are not built yet: what they will do and in which phase (docs/pipeline-plan.md). */
export const PLANNED: Record<string, [number, string]> = {
  pipelines: [3, "Connect tests and packages into one saved, runnable pipeline: stages, order, stop or carry on after a failure. Runs one stream at a time."],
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
