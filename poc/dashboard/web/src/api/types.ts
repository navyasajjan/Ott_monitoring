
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
  /** The run started from the dashboard (D-48), if any since the dashboard started. */
  job: Job | null;
}

export interface Job {
  kind: "live" | "sweep";
  limit: number;
  started_at: string;
  running: boolean;
  exit: number | null;
  stopped: boolean;
  done: number | null;
  log: string[];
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
