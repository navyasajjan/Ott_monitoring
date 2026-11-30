// Shapes returned by dashboard/api.py, plus small formatting helpers.

export type Result = "PASS" | "WARN" | "FAIL" | "BLOCKED" | "MONITOR_ERROR" | "NOT_AVAILABLE";
export type Source = "platform" | "sweep" | "test" | "fault";
/** Only these count toward failures, incidents and health (D-29). */
export const counts = (r: { source: Source }) => r.source === "platform" || r.source === "sweep";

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

export async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json() as Promise<T>;
}

export async function postJSON<T>(url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json() as Promise<T>;
}

/** "4 min ago" style relative time. */
export function ago(iso: string | null, now = Date.now()): string {
  if (!iso) return "never";
  const s = Math.round((now - new Date(iso).getTime()) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

export const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour12: false });
export const dayTime = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

export function duration(fromIso: string, toIso: string | null): string {
  const m = Math.max(0, Math.round(((toIso ? new Date(toIso).getTime() : Date.now()) - new Date(fromIso).getTime()) / 60000));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

/** "block_playlist" -> "Block playlist" */
export const human = (s: string) => (s.charAt(0).toUpperCase() + s.slice(1)).replace(/_/g, " ");

export const frameCount = (s: Sample) => (s.pf ?? s.frames ?? 0);

/** Frames shown per second between consecutive samples. */
export function fpsSeries(samples: Sample[]): number[] {
  return samples.map((s, i) => {
    if (i === 0) return 0;
    const dt = s.ts - samples[i - 1].ts;
    return dt > 0 ? Math.max(0, (frameCount(s) - frameCount(samples[i - 1])) / dt) : 0;
  });
}

/** Longest stretch (in sample ts) where no frames were shown while not paused; for chart shading. */
export function stuckWindow(samples: Sample[]): [number, number] | null {
  const fps = fpsSeries(samples);
  let best: [number, number] | null = null;
  let start: number | null = null;
  samples.forEach((s, i) => {
    const stuck = i > 0 && fps[i] < 0.5 && !s.paused && frameCount(s) > 0;
    if (stuck && start === null) start = samples[i - 1].ts;
    if ((!stuck || i === samples.length - 1) && start !== null) {
      const end = stuck ? s.ts : samples[i - 1].ts;
      if (!best || end - start > best[1] - best[0]) best = [start, end];
      start = null;
    }
  });
  return best && (best as [number, number])[1] - (best as [number, number])[0] >= 2 ? best : null;
}
