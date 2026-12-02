import { useCallback, useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Monitor, MonitorItem, MonitorOptions, MonitorRun } from "../api/types";

/** The project's monitors and their recent runs, polled every 3 s (the live strip follows the running one). */
export function useMonitors(project: string) {
  const [monitors, setMonitors] = useState<Monitor[] | null>(null);
  const [runs, setRuns] = useState<MonitorRun[]>([]);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    Promise.all([getJSON<Monitor[]>(`/api/projects/${project}/monitors`), getJSON<MonitorRun[]>(`/api/projects/${project}/monitor-runs?limit=20`)])
      .then(([m, r]) => { setMonitors(m); setRuns(r); setError(""); })
      .catch((e: Error) => setError(e.message));
  }, [project]);
  useEffect(() => {
    load();
    const t = window.setInterval(load, 3000);
    return () => clearInterval(t);
  }, [load]);
  return { monitors, runs, error, reload: load };
}

/** What the setup panel may offer for this project; loaded once per project. */
export function useMonitorOptions(project: string) {
  const [opts, setOpts] = useState<MonitorOptions | null>(null);
  useEffect(() => { getJSON<MonitorOptions>(`/api/projects/${project}/monitor-options`).then(setOpts).catch(() => setOpts(null)); }, [project]);
  return opts;
}

const RUN_NOW = "Run now";  // the one reusable run-once monitor per project

/** Run these test cases (registry ids) and flows ("flow:<id>") once now, on every target of the project, through the
 * project's "Run now" monitor (D-64). Every rule is checked again by the API (paused, published flows, targets). */
export async function runSelected(project: string, keys: string[]): Promise<number> {
  const [opts, mons] = await Promise.all([getJSON<MonitorOptions>(`/api/projects/${project}/monitor-options`),
    getJSON<Monitor[]>(`/api/projects/${project}/monitors`)]);
  const tests = keys.filter((k) => !k.startsWith("flow:"));
  const items: MonitorItem[] = [
    ...(tests.length ? opts.targets.map((t) => ({ kind: "check" as const, target: t.id, tests, on_fail: "continue" as const })) : []),
    ...keys.filter((k) => k.startsWith("flow:")).map((k) => ({ kind: "flow" as const, flow: Number(k.slice(5)), on_fail: "continue" as const })),
  ];
  const body = { name: RUN_NOW, items, mode: "once" };
  const mine = mons.find((m) => m.name === RUN_NOW && m.mode === "once" && !m.archived);
  const m = await (mine ? sendJSON<Monitor>("PUT", `/api/monitors/${mine.id}`, body) : sendJSON<Monitor>("POST", `/api/projects/${project}/monitors`, body));
  return (await sendJSON<{ run: number }>("POST", `/api/monitors/${m.id}/run`)).run;
}
