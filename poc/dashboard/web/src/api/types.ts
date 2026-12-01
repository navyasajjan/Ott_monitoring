
// Shapes returned by dashboard/api.py.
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
  checked: number;
  counts: Record<string, Partial<Record<SweepResult, number>>>;
  items: SweepItem[];
}

export interface Sample {
  t: number;
  ts: number;
  paused: boolean;
  rs: number;
  err: string | null;
  frames: number | null;
  pf?: number | null;
}

export interface Target {
  id: string;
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
  reason: string;
  result: Result;
  started_at: string;
  ended_at: string | null;
  open: boolean;
  runs: string[];
}

export interface Status {
  state: "running" | "idle" | "paused";
  paused_since: string | null;
  current: { id: string; target: string; source: Source; title: string; started_at: string; elapsed_s: number; log?: string[] } | null;
  now: string;
  /** The dashboard's job (D-48, B2): the running one, else the last one that started, else the next queued one. */
  job: Job | null;
}

export interface Job {
  id: number;
  kind: "live" | "sweep" | "package";
  limit: number;
  execution: number | null;
  state: "queued" | "running" | "done" | "cancelled" | "failed";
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

export type TestResult = "FAIL" | "CLEAR" | "NOT_RUN" | "PASS";  // PASS: a flow whose steps all held

export interface Execution {
  id: number; package_id: number; started_at: string; tests: Record<string, Partial<Record<TestResult, number>>>;
  targets: string[]; state: "queued" | "running" | "finished" | "incomplete" | "cancelled" | "failed"; results: Partial<Record<Result, number>>;
  runs: { id: string; target: string; title: string; result: Result; summary: string; codes: string[]; started_at: string }[];
  flows?: { id: number; flow_id: number; name: string; version: number; state: FlowRunState; run_id: string | null; target: string }[];
}

export interface Package {
  id: number; name: string; archived: boolean; tests: string[]; targets: string[]; created_at: string; updated_at: string;
  last: Pick<Execution, "id" | "started_at" | "state" | "results"> | null;
}

/** A target a package may use (GET /api/package-targets). */
export interface PkgTarget { id: string; type: string }

// ---------------------------------------------------------------- P1: projects, Action Library, test flows

export interface Project {
  id: string; name: string; state: "active" | "blocked" | "draft"; environment: string; devices: string[]; note: string;
  targets: string[]; flows: number; published: number; last_run: string | null; runs_24h: number; failures_24h: number;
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

export type FlowRunState = "queued" | "running" | "passed" | "failed" | "error" | "cancelled";

export interface FlowRunRow {
  id: number; flow_id: number; version: number; trial: boolean; state: FlowRunState; run_id: string | null;
  reasons: string[] | null; created_at: string; started_at: string | null; ended_at: string | null; name: string; target: string;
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

export type StepStatus = "PASSED" | "FAILED" | "BLOCKED" | "SKIPPED" | "NOT_TESTED";

export interface StepResult {
  n: number; step_id: string; action: string; status: StepStatus; start_s: number | null; end_s: number | null;
  expected: string | null; actual: string | null; error: string | null; note: string | null; evidence: string[];
}

export interface FlowRunDetail extends FlowRunRow {
  definition: FlowDefinition; project: string; steps: StepResult[]; categories: string[];
}

export interface LogLine { ts: string; category: string; message: string }

export interface AppMapNames { kind: string; nav: Record<string, string>; elements: Record<string, string> }

// ---------------------------------------------------------------- P3: pipelines

export interface PipelineItem { kind: "flow" | "package"; id: number; version?: number }
export interface PipelineStage { id: string; name: string; items: PipelineItem[]; after: string[]; on_fail: "stop" | "continue" }
export interface PipelineDef { name: string; stages: PipelineStage[] }
export type StageState = "QUEUED" | "RUNNING" | "PASSED" | "FAILED" | "BLOCKED" | "CANCELLED";
export interface StageProgress {
  state: StageState; note?: string;
  items: { kind: string; id: number; name: string; result: "passed" | "failed" | "error"; flow_run?: number; note?: string }[];
}
export interface PipelineRunRow {
  id: number; state: "queued" | "running" | "passed" | "failed" | "cancelled" | "error"; stages: Record<string, StageProgress>;
  created_at: string; started_at: string | null; ended_at: string | null;
}
export interface Pipeline {
  id: number; project: string; name: string; definition: PipelineDef; archived: boolean; created_at: string; updated_at: string;
  issues: Issue[]; depth: Record<string, number>; runs: PipelineRunRow[];
}
export interface PipelineRow extends Omit<Pipeline, "issues" | "depth" | "runs"> { last: PipelineRunRow | null }
export interface PipelineRunDetail extends PipelineRunRow { name: string; project: string; pipeline_id: number; definition: PipelineDef; depth: Record<string, number> }
