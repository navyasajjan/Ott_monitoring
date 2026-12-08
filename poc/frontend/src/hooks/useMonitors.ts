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
  useEffect(() => {  // a slow answer for the project left behind must not overwrite the new one's
    let live = true;
    setOpts(null);
    getJSON<MonitorOptions>(`/api/projects/${project}/monitor-options`).then((o) => live && setOpts(o)).catch(() => live && setOpts(null));
    return () => { live = false; };
  }, [project]);
  return opts;
}

const RUN_NOW = "Run now";  // the one reusable run-once monitor per project

/** Run these test cases (registry ids) and flows ("flow:<id>") once now, on every target of the project (or only the `only` ones: Run screen), through the
 * project's "Run now" monitor (D-64). Every rule is checked again by the API (paused, published flows, targets). */
export async function runSelected(project: string, keys: string[], only?: string[], extra: MonitorItem[] = []): Promise<number> {
  const opts = await getJSON<MonitorOptions>(`/api/projects/${project}/monitor-options`);
  const tests = keys.filter((k) => !k.startsWith("flow:"));
  const items: MonitorItem[] = [
    ...(tests.length ? opts.targets.filter((t) => !only || only.includes(t.id)).map((t) => ({ kind: "check" as const, target: t.id, tests, on_fail: "continue" as const })) : []),
    ...keys.filter((k) => k.startsWith("flow:")).map((k) => ({ kind: "flow" as const, flow: Number(k.slice(5)), on_fail: "continue" as const })),
    ...extra,  // the Run screen's catalogue batch of the chosen types (D-102)
  ];
  // its own run of the project's "Run now" monitor: never edits it, so runs already waiting stay queued
  return (await sendJSON<{ run: number }>("POST", `/api/projects/${project}/run-now`, { name: RUN_NOW, items, mode: "once" })).run;
}
