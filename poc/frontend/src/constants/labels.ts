import type { Result, Source, SweepResult, TestResult, TestStatus } from "../api/types";

/** Only these count toward failures, incidents and health (D-29). */
export const counts = (r: { source: Source }) => r.source === "platform" || r.source === "sweep";

export const RES: Record<Result, [string, string]> = {
  PASS: ["b-ok", "i-check"], WARN: ["b-warn", "i-minus"], FAIL: ["b-bad", "i-x"],
  BLOCKED: ["b-idle", "i-lock"], MONITOR_ERROR: ["b-warn", "i-alert"], NOT_AVAILABLE: ["b-idle", "i-clock"],
};

/** A check's result in plain words, the same as a run's ("Could not run", not MONITOR ERROR). */
export const RES_WORD: Record<Result, string> = {
  PASS: "Passed", WARN: "Warning", FAIL: "Failed", BLOCKED: "Blocked: log in again", MONITOR_ERROR: "Could not run", NOT_AVAILABLE: "Not available",
};

export const SOURCE: Record<Source, [string, string, string]> = {
  platform: ["s-platform", "i-target", "Check"], sweep: ["s-sweep", "i-book", "Title check"],  // plain words (2026-12-09): "Platform" was jargon
  test: ["s-test", "i-play", "Test stream"], fault: ["s-fault", "i-flask", "Fault test"],
};

export const REASON_ICON: Record<string, string> = { FROZEN: "i-snow", BLACK: "i-eye", SESSION_EXPIRED: "i-lock", NO_START: "i-play" };

/** Main navigation (plan v2 §4, D-65): the Projects landing, then the items that work inside the chosen project.
 * [hash id, label, sub-pages shown as tabs]. Packages and pipelines are gone: a monitor does both (D-62). */
export const NAV_MAIN: [string, string, [string, string][]][] = [
  ["runnow", "Run", [["runnow", "Run"], ["livetv", "Live Run"], ["runs", "History"] /* , ["catalogue", "Catalogue health"]: hidden 2026-12-09 (user); its last result per title is the Catalogue page's "Last check" column; #catalogue still opens it */]],  // History includes monitor runs (D-111)
  ["content", "Catalogue", []],
  // ["overview", "Overview", []],  // hidden on the user's request (D-112); OverviewPage kept. Active Runs moved to Run (D-110)
  ["tests", "Tests", [["tests", "Tests"], /* ["rules", "Detection rules"], hidden 2026-12-08 (user); page #rules still works */ ["actions", "Action Library"]]],  // test cases + flows on one screen (D-107)
  ["funtest", "Functional Tests", [["funtest", "Run tests"], ["ftcases", "Test cases"], ["ftjourneys", "User journeys"], ["ftcoverage", "Coverage"], ["fthistory", "History"]]],  // D-134, D-140
  ["reports", "Reports", [["reports", "Reports"], ["incidents", "Incidents"]]],  // Issues & Logs is a tab of Reports (D-113)
  // ["discovery", "App Discovery", []],  // hidden on the user's request; AppDiscoveryPage kept, still opens at #discovery
  ["logins", "Logins & Test Accounts", []],
  ["settings", "Project Settings", []],
];
/** Every routable page id and its main item. */
export const NAV_OF: Record<string, string> = Object.fromEntries([["projects", "projects"], ["schedules", "projects"], ["devices", "projects"], ["project", "projects"], ["monitorruns", "runnow"], ...NAV_MAIN.flatMap(([id, , subs]) =>
  (subs.length ? subs : [[id, ""]]).map(([sub]) => [sub, id])), ["flows", "tests"]]);  // old #flows links open Tests filtered to flows

export const SWEEP_RES: Record<SweepResult, [string, string, string]> = {
  PASS: ["b-ok", "i-check", "Pass"], FAIL: ["b-bad", "i-x", "Fail"],
  NOT_AVAILABLE: ["b-idle", "i-clock", "Not available"], ERROR: ["b-warn", "i-alert", "Monitor error"],
};

export const TYPE_NAME: Record<string, string> = {
  movie: "Movie", tvEpisode: "Episode", trailer: "Trailer", shortVideo: "Short", live: "Live TV", tvSeries: "Series", tvSeason: "Season",
  microDrama: "Micro drama", microSeries: "Micro series", microSeason: "Micro season", promotion: "Collection", story: "Story",
  any: "Any type", series: "Series", episode: "Episode",  // a searched name's type hint (D-76)
};

export const PAGE = 50;

export const TEST_STATUS: Record<TestStatus, [string, string, string]> = {
  built: ["b-ok", "i-check", "Built"], shadow: ["b-info", "i-eye", "Shadow (no alert)"], partial: ["b-warn", "i-minus", "Partly built"],
  none: ["b-idle", "i-clock", "Not built"], blocked: ["b-bad", "i-lock", "Not possible"],
};

/** A test's result in a run: FAIL = its code was raised; CLEAR = not raised (not proof of a pass). */
export const TEST_RESULT: Record<TestResult, [string, string, string]> = {
  FAIL: ["b-bad", "i-x", "Failed"], CLEAR: ["b-ok", "i-check", "No problem found"], NOT_RUN: ["b-idle", "i-minus", "Not run"],
  PASS: ["b-ok", "i-check", "Passed"], NOT_APPLICABLE: ["b-idle", "i-minus", "Not applicable"],
  ERROR: ["b-warn", "i-alert", "Could not run"],  // our browser broke: the stream was not judged
};

/** Step and flow-run states (ui.md §10): a step after a failure is Blocked, never Failed. */
export const STEP_STATUS: Record<string, [string, string, string]> = {
  PASSED: ["b-ok", "i-check", "Passed"], FAILED: ["b-bad", "i-x", "Failed"], BLOCKED: ["b-idle", "i-lock", "Blocked"],
  SKIPPED: ["b-idle", "i-minus", "Skipped"], NOT_TESTED: ["b-warn", "i-alert", "Not tested"],
  RUNNING: ["b-info", "i-play", "Running"], WAITING: ["b-idle", "i-clock", "Waiting"],  // while the flow plays
};
export const RUN_STATE: Record<string, [string, string, string]> = {
  queued: ["b-idle", "i-clock", "Queued"], running: ["b-info", "i-play", "Running"], passed: ["b-ok", "i-check", "Passed"],
  failed: ["b-bad", "i-x", "Failed"], error: ["b-warn", "i-alert", "Could not run"], cancelled: ["b-idle", "i-x", "Cancelled"],
  aborted: ["b-warn", "i-x", "Aborted"], aborting: ["b-warn", "i-clock", "Aborting…"],
  legacy: ["b-idle", "i-book", "Converted (old run)"],
};
export const VERSION_STATE: Record<string, [string, string, string]> = {
  draft: ["b-idle", "i-minus", "Draft"], validated: ["b-info", "i-check", "Validated"], published: ["b-ok", "i-check", "Published"],
};

/** Device picker. shortcut: a fixed list until Phase 7 stores devices. */
export const DEVICES: [string, boolean][] = [["Web", true], ["Android TV", false], ["Samsung TV", false], ["LG TV", false], ["Android", true], ["iOS", true]];
