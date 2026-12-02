import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { MonitorRun, Status } from "../api/types";
import { Badge } from "../components/Badge";
import { JobControl, runWord } from "../components/JobControl";
import { LiveStrip } from "../components/Monitors";
import { useMonitorOptions, useMonitors } from "../hooks/useMonitors";
import { dayTime } from "../utils/format";

const took = (r: MonitorRun) => r.started_at && r.ended_at ? `${Math.round((+new Date(r.ended_at) - +new Date(r.started_at)) / 1000)} s` : "—";

/** Run History > Monitor runs (plan v2): every run of this project's monitors, newest first, with its items. */
export function MonitorRunsPage({ project }: { project: string }) {
  const { runs } = useMonitors(project);
  return (
    <section className="view on" aria-labelledby="h-mr">
      <div className="page-head"><div><h1 id="h-mr">Monitor runs</h1><p>Each run of a monitor: its items in order, and what each one found. Converted package and pipeline runs are kept here too.</p></div></div>
      <div className="glass card">
        {!runs.length ? <p className="small muted" style={{ margin: 0 }}>No monitor runs yet. Start one on the Overview.</p> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Run</th><th>Monitor</th><th>State</th><th>Items</th><th>Started</th><th>Took</th><th><span className="sr-only">Stop</span></th></tr></thead>
            <tbody>{runs.map((r) => {
              const items = r.results.items ?? [];
              const n = (s: string) => items.filter((i) => i.state === s).length;
              const w = runWord(r.state, r.job_cancel);
              return (
                <tr key={r.id}>
                  <td><a href={`#monitorrun/${r.id}`}>#{r.id}</a></td>
                  <td>{r.name}</td>
                  <td><Badge c={w[0]} i={w[1]}>{w[2]}</Badge></td>
                  <td className="small">{items.length ? `${n("PASSED")} passed · ${n("FAILED") + n("ERROR")} failed · ${n("BLOCKED")} blocked${n("ABORTED") + n("CANCELLED") ? ` · ${n("ABORTED")} aborted · ${n("CANCELLED")} cancelled` : ""}` : `${r.definition.items?.length ?? 0} items`}</td>
                  <td className="small muted">{dayTime(r.started_at ?? r.created_at)}</td>
                  <td className="small muted">{took(r)}</td>
                  <td><JobControl job={r.job_id} state={r.state} aborting={r.job_cancel} /></td>
                </tr>
              );
            })}</tbody>
          </table></div>
        )}
      </div>
    </section>
  );
}

/** One monitor run: each item's state with links to its evidence (check run) or steps (flow run). */
export function MonitorRunPage({ id, project, status }: { id: number; project: string; status: Status | null }) {
  const [run, setRun] = useState<MonitorRun | null>(null);
  const [err, setErr] = useState("");
  const opts = useMonitorOptions(project);
  useEffect(() => {
    const load = () => getJSON<MonitorRun>(`/api/monitor-runs/${id}`).then(setRun).catch((e: Error) => setErr(e.message));
    load();
    const t = window.setInterval(load, 3000);
    return () => clearInterval(t);
  }, [id]);
  return (
    <section className="view on" aria-labelledby="h-mrd">
      <div className="page-head"><div><h1 id="h-mrd">Monitor run #{id}</h1>
        <p>{run ? `${run.name} · queued ${dayTime(run.created_at)} · took ${took(run)}` : err || "Loading…"}</p></div>
        <div className="actions"><a className="btn btn-sm" href="#monitorruns">All monitor runs</a></div></div>
      {run && run.state === "legacy" ? <LegacyRun run={run} /> : run && <div className="glass card"><LiveStrip run={run} status={status} opts={opts} /></div>}
    </section>
  );
}

/** A package or pipeline run copied over by the conversion (D-62): only what the old run kept. */
function LegacyRun({ run }: { run: MonitorRun }) {
  const d = run.definition as unknown as { targets?: string[]; tests?: string[]; stages?: { id: string; name: string }[] };
  const st = (run.results as unknown as { state?: string; job_state?: string; stages?: Record<string, { state: string; note?: string }> });
  return (
    <div className="glass card">
      <h2>Converted from an old {d.stages ? "pipeline" : "package"} run<span className="sub">ended: {st.state ?? st.job_state ?? "unknown"}</span></h2>
      {d.targets && <p className="small">Targets: <span className="mono">{d.targets.join(", ")}</span><br />Tests: {d.tests?.join(", ")}</p>}
      {d.stages && <ol className="strip-items">{d.stages.map((s) => <li key={s.id}>{s.name}: {st.stages?.[s.id]?.state ?? "—"}</li>)}</ol>}
      <p className="small muted" style={{ margin: 0 }}>Its check runs are in Run History &gt; Runs, at the time it ran.</p>
    </div>
  );
}
