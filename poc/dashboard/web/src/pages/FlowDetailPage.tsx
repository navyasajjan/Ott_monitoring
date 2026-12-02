import { useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Flow } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { JobControl, runWord } from "../components/JobControl";
import { VERSION_STATE } from "../constants/labels";
import { useActions } from "../hooks/useProjects";
import { dayTime } from "../utils/format";

const params = (p?: Record<string, unknown>) =>
  Object.entries(p ?? {}).filter(([, v]) => v != null && !(Array.isArray(v) && v.length > 4)).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : v}`).join(" · ");

/** One test flow (ui.md §9): what it tests, its steps, versions and every run. Publish needs a reviewed trial run. */
export function FlowDetailPage({ id, toast }: { id: number; toast: (m: string) => void }) {
  const actions = useActions();
  const [flow, setFlow] = useState<Flow | null | undefined>(undefined);
  const load = () => getJSON<Flow>(`/api/flows/${id}`).then(setFlow).catch(() => setFlow(null));
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);  // runs move from queued to done
    return () => clearInterval(t);
  }, [id]);
  if (flow === undefined || !actions) return <section className="view on"><div className="glass card">Loading…</div></section>;
  if (flow === null) return <section className="view on"><div className="glass card"><h2>Flow not found</h2><a href="#tests">Test Cases</a></div></section>;

  const title = Object.fromEntries(actions.map((a) => [a.id, a.title]));
  const v = flow.versions[0];
  const pub = flow.versions.find((x) => x.state === "published");
  const d = v.definition;
  const trialDone = flow.runs.some((r) => r.version === v.version && r.trial && (r.state === "passed" || r.state === "failed"));
  const post = (url: string, msg: string, go?: (j: { flow_run?: number }) => void) =>
    sendJSON<{ flow_run?: number }>("POST", url, url.endsWith("archive") ? { archived: !flow.archived } : undefined)
      .then((j) => { toast(msg); load(); go?.(j); }).catch((e: Error) => toast(`Not done: ${e.message}`));

  return (
    <section className="view on" aria-labelledby="h-fd">
      <a href="#tests" className="btn btn-ghost btn-sm back"><Icon id="i-left" />Test Cases</a>
      <div className="page-head">
        <div><h1 id="h-fd">{flow.name}</h1>
          <p>Project {flow.project} · target <span className="mono">{d.target}</span> · version {v.version}{" "}
            <Badge c={VERSION_STATE[v.state][0]} i={VERSION_STATE[v.state][1]}>{VERSION_STATE[v.state][2]}</Badge>
            {pub && pub.version !== v.version && <> · v{pub.version} is the published one</>}{flow.archived && " · archived"}</p></div>
        <div className="actions">
          <a className="btn" href={`#flow/${id}/edit`}>Edit</a>
          <button className="btn" onClick={() => post(`/api/flows/${id}/trial`, "Trial run queued · logged to audit", (j) => { location.hash = `flowrun/${j.flow_run}`; })}
            disabled={v.state === "draft" || flow.archived} title={v.state === "draft" ? "Validate it first (Edit → Validate)" : undefined}>Trial run</button>
          <button className="btn" onClick={() => post(`/api/flows/${id}/publish`, "Published · logged to audit")}
            disabled={v.state !== "validated" || !trialDone} title={!trialDone ? "Needs a finished trial run of this version, reviewed" : undefined}>Publish v{v.version}</button>
          <button className="btn btn-primary" onClick={() => post(`/api/flows/${id}/run`, "Run queued · logged to audit", (j) => { location.hash = `flowrun/${j.flow_run}`; })}
            disabled={!pub || flow.archived}><Icon id="i-play" /><span>Run published</span></button>
          <button className="btn" onClick={() => post(`/api/flows/${id}/duplicate`, "Copied · logged to audit")}>Duplicate</button>
          <button className="btn" onClick={() => post(`/api/flows/${id}/archive`, flow.archived ? "Restored" : "Archived")}>{flow.archived ? "Restore" : "Archive"}</button>
        </div>
      </div>
      <p className="small muted">Lifecycle: create → validate → trial run → review the result → publish → run in monitors. A published version never changes; editing starts the next version.</p>

      <div className="grid g2">
        <div className="glass card">
          <h2>What it tests</h2>
          <dl className="small" style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "6px 14px", margin: 0 }}>
            <dt className="muted">Objective</dt><dd style={{ margin: 0 }}>{d.objective || "—"}</dd>
            <dt className="muted">Expected</dt><dd style={{ margin: 0 }}>{d.expected || "—"}</dd>
            <dt className="muted">Preconditions</dt><dd style={{ margin: 0 }}>{d.preconditions || "—"}</dd>
            <dt className="muted">Requirements</dt><dd style={{ margin: 0 }}>{d.requirements?.join(", ") || "—"}</dd>
            <dt className="muted">Tags</dt><dd style={{ margin: 0 }}>{d.tags?.join(", ") || "—"}</dd>
            <dt className="muted">Environment</dt><dd style={{ margin: 0 }}>{flow.project} · Web Chrome</dd>
          </dl>
        </div>
        <div className="glass card">
          <h2>Steps<span className="sub">version {v.version}</span></h2>
          <ol className="small" style={{ margin: 0, paddingLeft: 20 }}>
            {d.steps.map((s) => (
              <li key={s.id} style={{ marginBottom: 4 }}>{title[s.action] ?? s.action} <span className="mono muted">{s.id}</span>
                {params(s.params) && <div className="muted">{params(s.params)}</div>}
                {(s.when || s.on_fail === "continue" || s.timeout_s) && <div className="muted">
                  {s.when && `only if ${s.when.replace(".", " ")} · `}{s.on_fail === "continue" ? "carries on if it fails · " : ""}{s.timeout_s ? `limit ${s.timeout_s} s` : ""}</div>}
              </li>))}
          </ol>
          {v.issues.length > 0 && <p className="err small" role="alert">{v.issues.length} validation issue(s): open Edit to fix them.</p>}
        </div>
      </div>

      <div className="glass card" style={{ marginTop: 14 }}>
        <h2>Runs<span className="sub">{flow.runs.length} · newest first</span></h2>
        {!flow.runs.length ? <p className="muted small" style={{ margin: 0 }}>Not run yet.</p> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Run</th><th>Version</th><th>Kind</th><th>State</th><th>Asked</th><th>Took</th><th>Problems</th><th><span className="sr-only">Stop</span></th></tr></thead>
            <tbody>{flow.runs.map((r) => (
              <tr key={r.id}>
                <td><a href={`#flowrun/${r.id}`}>#{r.id}</a></td><td>v{r.version}</td><td className="small">{r.trial ? "trial" : "run"}</td>
                <td>{(() => { const w = runWord(r.state, r.job_cancel); return <Badge c={w[0]} i={w[1]}>{w[2]}</Badge>; })()}</td>
                <td className="num small">{dayTime(r.created_at)}</td>
                <td className="num small">{r.started_at && r.ended_at ? `${Math.round((+new Date(r.ended_at) - +new Date(r.started_at)) / 1000)} s` : "—"}</td>
                <td className="mono small">{r.reasons?.join(", ") || "—"}</td>
                <td><JobControl job={r.job_id} state={r.state} aborting={r.job_cancel} toast={(t) => { toast(t); load(); }} /></td>
              </tr>))}</tbody>
          </table></div>
        )}
      </div>

      <div className="glass card" style={{ marginTop: 14 }}>
        <h2>Versions</h2>
        <div className="table-wrap"><table>
          <thead><tr><th>Version</th><th>State</th><th>Saved</th><th>Steps</th></tr></thead>
          <tbody>{flow.versions.map((x) => (
            <tr key={x.version}><td>v{x.version}</td><td><Badge c={VERSION_STATE[x.state][0]} i={VERSION_STATE[x.state][1]}>{VERSION_STATE[x.state][2]}</Badge></td>
              <td className="num small">{dayTime(x.created_at)}</td><td className="small">{x.definition.steps.length}</td></tr>))}</tbody>
        </table></div>
      </div>
    </section>
  );
}
