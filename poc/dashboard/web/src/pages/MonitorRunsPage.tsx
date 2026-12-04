import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { MonitorOptions, MonitorRun, Status, TitleHistory } from "../api/types";
import { Badge } from "../components/Badge";
import { JobControl, runWord } from "../components/JobControl";
import { LiveStrip } from "../components/Monitors";
import { STEP_STATUS, TEST_RESULT, TYPE_NAME } from "../constants/labels";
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
                  <td className="small">{items.length ? `${n("PASSED")} passed · ${n("FAILED")} failed · ${n("ERROR") ? `${n("ERROR")} could not run · ` : ""}${n("BLOCKED")} blocked${n("ABORTED") + n("CANCELLED") ? ` · ${n("ABORTED")} aborted · ${n("CANCELLED")} cancelled` : ""}` : `${r.definition.items?.length ?? 0} items`}</td>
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
      {run && run.definition.items?.some((i) => i.kind === "title" || i.kind === "search") && <TitleHistoryCard monitor={run.monitor_id} opts={opts} />}
    </section>
  );
}

const ITEM = (s: string) => STEP_STATUS[s] ?? (s === "ERROR" ? ["b-warn", "i-alert", "Could not run"] : ["b-idle", "i-minus", s]);

/** Each catalogue title of the monitor with its own history (D-75): the last 10 results, newest first, with links
 * to their evidence, and each test's latest result (Not applicable for a Live TV test on a movie and so on). */
function TitleHistoryCard({ monitor, opts }: { monitor: number; opts: MonitorOptions | null }) {
  const [rows, setRows] = useState<TitleHistory[] | null>(null);
  useEffect(() => { getJSON<TitleHistory[]>(`/api/monitors/${monitor}/titles`).then(setRows).catch(() => setRows([])); }, [monitor]);
  if (!rows?.length) return null;
  const name = (id: string) => opts?.tests.find((t) => t.id === id)?.name ?? id;
  return (
    <div className="glass card" style={{ marginTop: 14 }}>
      <h2>Each title's history<span className="sub">this monitor's last 10 runs per title or searched name, newest first</span></h2>
      <div className="table-wrap"><table>
        <thead><tr><th>Title</th><th>Type</th><th>Found as</th><th>Last results</th><th>Tests (latest run)</th><th>Last reason</th></tr></thead>
        <tbody>{rows.map((r) => { const last = r.history[0]; return (
          <tr key={r.id}>
            <td><b>{r.title}</b></td><td className="muted">{TYPE_NAME[r.type ?? ""] ?? r.type ?? "not in catalogue"}</td>
            <td className="small">{last?.found ? <>{last.found} <span className="muted">via {last.method === "live_tv_section" ? "Live TV" : "search"}</span></>
              : last?.stage ? <span className="muted">{opts?.search.stages[last.stage] ?? last.stage}</span> : <span className="muted">—</span>}</td>
            <td>{r.history.length ? r.history.map((h) => { const s = ITEM(h.state); return (
              <a key={h.run} href={h.run_id ? `#run/${h.run_id}` : `#monitorrun/${h.run}`} title={`run #${h.run} ${h.at ? dayTime(h.at) : ""}: ${s[2]}`} style={{ marginRight: 2 }}>
                <Badge c={s[0]} i={s[1]}>{""}</Badge></a>); }) : <span className="muted">not run yet</span>}</td>
            <td className="small">{last ? Object.entries(last.tests).map(([id, res]) => <span key={id} style={{ marginRight: 6 }}>
              <Badge c={TEST_RESULT[res][0]} i={TEST_RESULT[res][1]}>{TEST_RESULT[res][2]}</Badge> {name(id)}</span>) : "—"}</td>
            <td className="small muted">{last?.note || "—"}</td>
          </tr>); })}</tbody>
      </table></div>
    </div>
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
