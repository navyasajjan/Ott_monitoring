import { useCallback, useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { Monitor, MonitorOptions, MonitorRun } from "../api/types";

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
