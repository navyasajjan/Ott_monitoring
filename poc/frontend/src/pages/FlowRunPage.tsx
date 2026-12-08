import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { FlowRunDetail, LogLine } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { JobControl, runWord } from "../components/JobControl";
import { STEP_STATUS } from "../constants/labels";
import { useActions } from "../hooks/useProjects";
import { dayTime } from "../utils/format";

/** One flow run (ui.md §9-10): each step's expected vs actual, the exact step that failed, evidence, and the
 * timestamped log with categories, search and download. Refreshes while it is queued or running. */
export function FlowRunPage({ id }: { id: number }) {
  const actions = useActions();
  const [run, setRun] = useState<FlowRunDetail | null | undefined>(undefined);
  const [logs, setLogs] = useState<LogLine[]>([]);
  const [cat, setCat] = useState("");
  const [q, setQ] = useState("");
  const [tick, setTick] = useState(0);  // one per refresh: the live log follows the run
  const live = !run || run.state === "queued" || run.state === "running";
  useEffect(() => {
    const load = () => getJSON<FlowRunDetail>(`/api/flow-runs/${id}`).then((r) => { setRun(r); setTick((n) => n + 1); }).catch(() => setRun(null));
    load();
    if (!live) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [id, live]);
  const qs = new URLSearchParams({ ...(cat ? { category: cat } : {}), ...(q ? { q } : {}) }).toString();
  useEffect(() => { getJSON<LogLine[]>(`/api/flow-runs/${id}/logs?${qs}`).then(setLogs).catch(() => setLogs([])); }, [id, qs, run?.state, live ? tick : 0]);

  if (run === undefined || !actions) return <section className="view on"><div className="glass card">Loading…</div></section>;
  if (run === null) return <section className="view on"><div className="glass card"><h2>Run not found</h2><a href="#tests">Tests</a></div></section>;
  const title = Object.fromEntries(actions.map((a) => [a.id, a.title]));
  const failed = run.steps.find((s) => s.status === "FAILED");
  const ev = (f: string) => run.run_id ? `/evidence/${run.run_id}/${f}` : "#";

  return (
    <section className="view on" aria-labelledby="h-fr">
      <a href={`#flow/${run.flow_id}`} className="btn btn-ghost btn-sm back"><Icon id="i-left" />{run.name}</a>
      <div className="page-head">
        <div><h1 id="h-fr">{run.trial ? "Trial run" : "Run"} #{run.id} · {run.name} v{run.version}</h1>
          <p>Target <span className="mono">{run.definition.target}</span> · asked {dayTime(run.created_at)}
            {run.started_at && <> · started {dayTime(run.started_at)}</>}{run.ended_at && <> · ended {dayTime(run.ended_at)}</>}</p></div>
        <div className="actions">{(() => { const w = runWord(run.state, run.job_cancel); return <Badge c={w[0]} i={w[1]}>{w[2]}</Badge>; })()}
          <JobControl job={run.job_id} state={run.state} aborting={run.job_cancel} /></div>
      </div>
      {run.state === "queued" && <p className="notice">Waiting in the queue. The worker runs one check at a time (python -m monitor.worker must be running).</p>}
      {failed && (
        <div className="glass card" role="alert" style={{ borderColor: "var(--bad)", marginBottom: 14 }}>
          <h2 style={{ color: "var(--bad)" }}>Failed at step {failed.n}: {title[failed.action] ?? failed.action} <span className="mono small">({failed.step_id})</span></h2>
          <dl className="small" style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "4px 14px", margin: 0 }}>
            <dt className="muted">Observed</dt><dd style={{ margin: 0 }}>{failed.error}</dd>
            <dt className="muted">Expected</dt><dd style={{ margin: 0 }}>{failed.expected || "—"}</dd>
            <dt className="muted">Actual</dt><dd style={{ margin: 0 }}>{failed.actual || "—"}</dd>
            <dt className="muted">After it</dt><dd style={{ margin: 0 }}>{run.steps.filter((s) => s.n > failed.n && s.status === "BLOCKED").length} step(s) blocked, not failed</dd>
          </dl>
          <p className="small muted" style={{ margin: "8px 0 0" }}>This is what the monitor saw. A likely cause, when there is one (e.g. network vs player for a stall), is in the log and the run's evidence page; it is a suspicion, not a finding.</p>
        </div>
      )}
      {run.state === "error" && <p className="notice" role="alert">Could not run: {run.reasons?.join("; ") || "the job was stopped or the worker stopped"}.</p>}
      {(run.state === "aborted" || run.state === "cancelled") && <p className="notice">{run.state === "aborted" ? "Aborted" : "Cancelled"}: {run.reasons?.join("; ") || "stopped by hand"}. Steps that finished, the log and evidence are kept.</p>}

      <div className="glass card">
        <h2>Steps<span className="sub">{run.steps.length ? `${run.steps.filter((s) => s.status === "PASSED").length} of ${run.steps.length} passed` : "no step ran yet"}</span></h2>
        <div className="table-wrap"><table>
          <thead><tr><th>#</th><th>Step</th><th>Status</th><th>Expected</th><th>Actual</th><th>Time</th><th>Evidence</th></tr></thead>
          <tbody>{run.steps.map((s) => (
            <tr key={s.n}>
              <td className="num">{s.n}</td>
              <td>{title[s.action] ?? s.action}<div className="mono small muted">{s.step_id}</div></td>
              <td><Badge c={STEP_STATUS[s.status][0]} i={STEP_STATUS[s.status][1]}>{STEP_STATUS[s.status][2]}</Badge>
                {(s.error || s.note) && <div className="small" style={{ color: s.status === "FAILED" ? "var(--bad)" : "var(--ink-3)" }}>{s.error || s.note}</div>}</td>
              <td className="small">{s.expected || "—"}</td>
              <td className="small">{s.actual || "—"}</td>
              <td className="num small">{s.start_s != null && s.end_s != null ? `${s.start_s.toFixed(1)}–${s.end_s.toFixed(1)} s` : "—"}</td>
              <td className="small">{[...(s.evidence ?? []), ...(s.actual?.startsWith("shot-") ? [s.actual] : [])].map((f) => <div key={f}><a href={ev(f)} target="_blank" rel="noreferrer">{f}</a></div>)}</td>
            </tr>))}</tbody>
        </table></div>
        {run.run_id && <p className="small" style={{ margin: "10px 0 0" }}><a href={`#run/${run.run_id}`}>Full evidence for this run</a> (player charts, clip on failure, check log).</p>}
      </div>

      <div className="glass card" style={{ marginTop: 14 }}>
        <h2>Log<span className="sub">{logs.length} lines</span></h2>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
          <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Log category">
            <option value="">All categories</option>{run.categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search the log" aria-label="Search the log" />
          <a className="btn btn-sm" href={`/api/flow-runs/${id}/logs.txt?${qs}`}><Icon id="i-download" /><span>Download</span></a>
        </div>
        {logs.length ? (
          <pre className="mono small" style={{ margin: 0, maxHeight: 420, overflow: "auto", whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
            {logs.map((l) => `${l.ts}  ${l.category.padEnd(14)} ${l.message}`).join("\n")}</pre>
        ) : <p className="small muted" style={{ margin: 0 }}>{live ? "The log appears when the browser opens." : "No lines match."}</p>}
      </div>
    </section>
  );
}
