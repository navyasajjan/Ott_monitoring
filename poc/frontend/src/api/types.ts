
// Shapes returned by poc/backend/api (FastAPI).
export type Result = "PASS" | "WARN" | "FAIL" | "BLOCKED" | "MONITOR_ERROR" | "NOT_AVAILABLE";

export type Source = "platform" | "sweep" | "test" | "fault";

export interface Run {
  id: string;
  target: string;
  source: Source;
  title: string;
  started_at: string;
  result: Result;
  ok: boolean;
  reasons: string[];
  lines: string[];
  stats: Record<string, unknown> & { start_s?: number | null; net_errors?: string[]; suspect?: string[] };
  summary: string;
  duration_s: number | null;
  files: string[];
  label: string | null;
  /** Run detail only: the reading under a later rule (rejudge.py); result and reasons stay as recorded. */
  rejudge?: { rule: string; at: string; new: { ok: boolean; reasons: string[] } } | null;
}

export type SweepResult = "PASS" | "FAIL" | "NOT_AVAILABLE" | "ERROR";

export interface SweepItem {
  id: string;
  title: string;
  type: string;
  path: string;
  result: SweepResult;
  reason: string;
  start_s: number | null;
  run: string | null;
  clip: boolean;
  at: string;
}

export interface Sweep {
  total: number;
  window_s: number; // sweep.WINDOW_S: how long each title plays
  checked: number;
  counts: Record<string, Partial<Record<SweepResult, number>>>;
  items: SweepItem[];
}

export interface Sample {
  t?: number;  // missing in title-check samples (time stamp only)
  ts: number;
  paused: boolean;
  rs?: number;
  err: string | null;
  frames: number | null;
  pf?: number | null;
}

export interface Target {
  id: string;
  title?: string;  // the name shown (targets.yaml title); id stays the internal name
  kind: string;
  type: string;
  env: string;
  auth: string;
  audio: boolean;
  window_s: number | null;
  url: string;
  logged_in: boolean;
}

export interface Incident {
  target: string;
  title?: string;  // the channel / movie / episode name (run title); target stays the id
  reason: string;
  result: Result;
  started_at: string;
  ended_at: string | null;
  open: boolean;
  runs: string[];
  key: string;
  last_at?: string;
  /** D-92: resolved = a pass closed it; resolved_by_hand = a person did and nothing failed since. */
  status: "open" | "acknowledged" | "resolved_by_hand" | "resolved";
  acknowledged?: Who | null;
  resolved_by_hand?: Who | null;
  false_alarm?: boolean | null;
  history?: (Who & { action: IncidentAction; note: string | null })[];
}
export interface Who { by: string | null; at: string }
export type IncidentAction = "acknowledge" | "resolve" | "reopen" | "false_alarm" | "real" | "note";

export interface Status {
  watching?: number;  // Live Run items playing now (D-121)
  state: "running" | "idle" | "paused";
  paused_since: string | null;
  current: { id: string; target: string; source: Source; title: string; started_at: string; elapsed_s: number; log?: string[] } | null;
  now: string;
  /** The dashboard's job (D-48, B2): the running one, else the last one that started, else the next queued one. */
  job: Job | null;
  /** Database up; worker checked in within 30 s (null: unknown while the database is down). */
  health?: { db: boolean; worker: boolean | null; worker_seen_s: number | null };
}

export interface Job {
  id: number;
  kind: "live" | "sweep" | "flow" | "monitor" | "login" | "catalogue";
  limit: number;
  state: "queued" | "running" | "done" | "cancelled" | "aborted" | "failed";
  started_at: string | null;
  running: boolean;
  exit: number | null;
  stopped: boolean;
  /** Stop was pressed; the worker is ending the run. */
  stopping: boolean;
  note: string | null;
  done: number | null;
  log: string[];
  queued: { id: number; kind: Job["kind"]; limit: number; created_at: string }[];
  /** The worker checked in within the last 30 s. */
  worker_running: boolean;
}

export interface Health {
  last_run_at: string | null;
  runs_today: number;
  runs_last_hour: number;
  per_hour: number[];
  disk_used_pct: number;
  logins: { target: string; logged_in: boolean }[];
  monitor_errors: number;
}

export interface Overview {
  status: Status;
  targets: Target[];
  runs: Run[];
  incidents: Incident[];
  health: Health;
}

export type TestStatus = "built" | "shadow" | "partial" | "none" | "blocked";

/** One entry of the test registry (monitor/registry.py). */
export interface TestDef { id: string; name: string; category: string; status: TestStatus; codes: string[]; measure: string; note: string }

export type TestResult = "FAIL" | "CLEAR" | "NOT_RUN" | "PASS" | "NOT_APPLICABLE" | "ERROR";  // PASS: a flow whose steps all held; NOT_APPLICABLE: a Live TV test on a movie (D-75)

// ---------------------------------------------------------------- P1: projects, Action Library, test flows

export interface Project {
  id: string; name: string; state: "active" | "blocked" | "draft"; environment: string; devices: string[]; note: string; min_interval_min: number; streams_at_once?: number; paused: boolean;
  targets: string[]; flows: number; published: number; last_run: string | null; runs_24h: number; failures_24h: number;
  catalogue: boolean;  // owns the catalogue target: Check live TV and the sweep run only here
}

/** One parameter of an action, from its JSON schema (Pydantic). `ref` names an app-map list (nav / elements). */
export interface ParamSchema {
  type?: string; title?: string; description?: string; default?: unknown; minimum?: number; maximum?: number;
  ref?: "nav" | "elements"; items?: { enum?: string[]; type?: string }; anyOf?: { type?: string; ref?: string }[];
}

export interface ActionSpec {
  id: string; title: string; group: string; note: string; kinds: string[]; needs: string[]; gives: string[];
  asserts: boolean; evidence: string[];
  params: { properties?: Record<string, ParamSchema>; required?: string[] };
}

export interface FlowStep {
  id: string; action: string; params?: Record<string, unknown>; timeout_s?: number | null;
  when?: string | null; on_fail?: "stop" | "continue";
}

export interface FlowDefinition {
  name: string; objective?: string; requirements?: string[]; preconditions?: string; expected?: string;
  tags?: string[]; target: string; steps: FlowStep[];
}

export interface Issue { step: string | null; field: string; message: string }

export type FlowRunState = "queued" | "running" | "passed" | "failed" | "error" | "cancelled" | "aborted";

export interface FlowRunRow {
  id: number; flow_id: number; version: number; trial: boolean; state: FlowRunState; run_id: string | null;
  reasons: string[] | null; created_at: string; started_at: string | null; ended_at: string | null; name: string; target: string;
  /** Its queue job: Cancel / Abort act on it; job_cancel on a running run = Aborting (D-72). */
  job_id: number | null; job_state: string | null; job_cancel: boolean | null;
}

export interface FlowVersion {
  flow_id: number; version: number; definition: FlowDefinition; state: "draft" | "validated" | "published";
  issues: Issue[]; created_at: string;
}

export interface Flow {
  id: number; project: string; name: string; archived: boolean; created_at: string; updated_at: string;
  versions: FlowVersion[]; runs: FlowRunRow[];
}

/** A row of GET /api/flows: the latest version plus the last run. */
export interface FlowRow {
  id: number; project: string; name: string; archived: boolean; version: number; state: FlowVersion["state"];
  published: number | null; definition: FlowDefinition; last: FlowRunRow | null;
}

export type StepStatus = "PASSED" | "FAILED" | "BLOCKED" | "SKIPPED" | "NOT_TESTED" | "RUNNING" | "WAITING";

export interface StepResult {
  n: number; step_id: string; action: string; status: StepStatus; start_s: number | null; end_s: number | null;
  expected: string | null; actual: string | null; error: string | null; note: string | null; evidence: string[];
}

export interface FlowRunDetail extends FlowRunRow {
  definition: FlowDefinition; project: string; steps: StepResult[]; categories: string[];
}

export interface LogLine { ts: string; category: string; message: string }

export interface AppMapNames { kind: string; nav: Record<string, string>; elements: Record<string, string> }

/** Plan v2 (D-62..D-64): a monitor is an ordered list of items, run one at a time. */
export type MonitorItem =
  | { kind: "check"; target: string; tests: string[]; on_fail: "stop" | "continue" }
  | { kind: "flow"; flow: number; on_fail: "stop" | "continue" }
  | { kind: "title"; id: string; tests: string[]; on_fail: "stop" | "continue" }
  | ({ kind: "search"; target: string; tests: string[]; on_fail: "stop" | "continue" } & SearchEntry)
  | { kind: "sweep"; limit: number; types?: string[]; on_fail: "stop" | "continue" };

export interface Monitor {
  id: number; project: string; name: string; environment_id: number | null; account_id: number | null;
  items: MonitorItem[]; live_every_min: number | null; vod_every_min: number | null; window_s: number | null;
  alerts: { slack: boolean; after: number; recovery: boolean }; mode: "once" | "scheduled" | "continuous";
  state: "running" | "paused" | "stopped"; next_live_at: string | null; next_vod_at: string | null; note: string;
  schedule: Schedule | null;
  active_from?: string | null; active_until?: string | null;  // D-122: from / until (empty = no limit)
  legacy: string | null; archived: boolean;
  last: { id: number; state: string; created_at: string; started_at: string | null; ended_at: string | null } | null;
}

export interface MonitorOptions {
  min_interval_min: number; paused: boolean;
  environments: { id: number; name: string; state: string }[];
  accounts: { id: number; label: string; environment_id: number | null }[];
  targets: { id: string; live: boolean; source: string; window_s: number | null; env: string; login: boolean; title?: string; shows?: string | null }[];
  tests: { id: string; name: string; category: string; status: TestStatus; only: "" | "live" | "vod" }[];
  flows: { id: number; name: string }[];
  /** Catalogue titles (D-75): the per-monitor limit and seconds per title for the estimate; null = no catalogue. */
  titles: { max: number; overhead_s: number; vod_s: number; live_s: number } | null;
  /** Search monitors (D-76): platform targets to search on, languages, stage names, the limit and the estimate. */
  search: { max: number; overhead_s: number; vod_s: number; languages: string[]; stages: Record<string, string>;
    targets: { id: string; env: string; live_s: number }[] };
}

/** A discovered title (D-75). Series and seasons are groups (not playable); `inferred` = linked by code name. */
/** A typed name a search monitor looks for (D-76), with optional hints that tell same-named results apart. */
export interface SearchEntry {
  name: string; type: "any" | "live" | "movie" | "series" | "episode"; language: string | null; season: number | null; episode: number | null;
}

export interface ContentItem {
  id: string; title: string; type: string; playable: boolean; why: string | null;
  series: string | null; season: string | null; inferred: boolean;
}
export interface Content { discovered_at: string | null; file: string | null; items: ContentItem[]; groups: Record<string, string[]> }
export interface TitleHistory {
  id: string; title: string; type: string | null;
  history: { run: number; at: string | null; state: string; note: string; tests: Record<string, TestResult>; run_id: string | null;
    stage?: string | null; found?: string | null; method?: string | null }[];
}

export interface MonitorRunItem {
  n: number; kind: string; item: MonitorItem; state: string; note?: string; run_id?: string | null; flow_run?: number | null;
  name?: string; title?: string; reasons?: string[]; tests?: Record<string, TestResult>;
  stage?: string | null; found?: string | null; method?: string | null;
  took_s?: number; start_s?: number | null; chrome?: number; at?: string;
  progress?: { done: number; left: number; passed: number; failed: number; errors: number; now: string | null };  // title check: done / left  // at: start clock; own time, time to first frame (Run screen), parallel lane (D-108)
}

/** When a scheduled monitor runs (D-72); null = every N minutes (Live TV / VOD). days: 0 = Monday. */
export interface Schedule {
  type: "interval" | "once" | "daily" | "weekly" | "custom"; tz?: string; at?: string; days?: number[]; times?: string[];
}
export interface MonitorRun {
  id: number; monitor_id: number; name: string; job_id: number | null; state: string; created_at: string;
  job_state: string | null; job_cancel: boolean | null;
  started_at: string | null; ended_at: string | null; definition: { group: string; items: MonitorItem[]; retry_of?: { run: number; item?: number; items?: number[] } };
  results: { items?: MonitorRunItem[]; note?: string };
}

/** Test Cases and Test Flows as cards (D-70): real numbers from runs only; null when there is no run yet. */
export interface CardItem {
  key: string; kind: "test" | "flow"; id: string | number; name: string; category: string; description: string; status: string;
  steps: number; stages?: string[]; published?: number | null; last_result: string | null; last_duration_s: number | null;
  pass_rate: number | null; runs: number; recent: { result: string; at: string; run: string | number }[];
}

export interface JourneyStep {
  n: number; action: string; title: string; about: string; prerequisite: string; judges: boolean; params?: Record<string, unknown>;
  on_fail?: string; timeout_s?: number | null; expected: string | null; actual: string | null; status: string | null;
  duration_s: number | null; error: string | null;
}

export interface Journey {
  kind: "test" | "flow"; id: string | number; name: string; category: string; status: string; description: string;
  steps: JourneyStep[]; pass_rate: number | null;
  last: { run: string | null; flow_run?: number; target?: string; at: string; result: string; duration_s: number | null; summary: string;
    log: string[]; files: { name: string; url: string }[] } | null;
  history: { run: string | null; flow_run?: number; target?: string; at: string; result: string; duration_s: number | null; summary?: string; trial?: boolean; version?: number }[];
  config: Record<string, unknown>;
}
