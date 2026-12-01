import { useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Pipeline, PipelineDef, PipelineRow, PipelineRunDetail, PipelineStage, StageState } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { PipelineDiagram } from "../components/PipelineDiagram";
import { RUN_STATE } from "../constants/labels";
import { dayTime } from "../utils/format";

const STAGE: Record<StageState, [string, string, string]> = {
  QUEUED: ["b-idle", "i-clock", "Waiting"], RUNNING: ["b-info", "i-play", "Running"], PASSED: ["b-ok", "i-check", "Passed"],
  FAILED: ["b-bad", "i-x", "Failed"], BLOCKED: ["b-idle", "i-lock", "Blocked"], CANCELLED: ["b-idle", "i-x", "Cancelled"],
};

type Items = { flows: { id: number; name: string }[]; packages: { id: number; name: string }[] };
const nameMap = (it: Items | null) => Object.fromEntries([...(it?.flows ?? []).map((f) => [`flow:${f.id}`, f.name]), ...(it?.packages ?? []).map((p) => [`package:${p.id}`, p.name])]);
// a run-depth guess for the live diagram while editing (the server's depth is the one that runs)
const depthOf = (stages: PipelineStage[]) => {
  const d: Record<string, number> = {};
  for (let i = 0; i < stages.length + 1; i++) for (const s of stages) d[s.id] = 1 + Math.max(-1, ...s.after.map((a) => (a in d ? d[a] : 0)));
  return d;
};

/** List of the project's pipelines (ui.md §8). */
export function PipelinesPage({ project }: { project: string }) {
  const [rows, setRows] = useState<PipelineRow[] | null>(null);
  useEffect(() => { getJSON<PipelineRow[]>(`/api/pipelines?project=${encodeURIComponent(project)}`).then(setRows).catch(() => setRows([])); }, [project]);
  return (
    <section className="view on" aria-labelledby="h-pp">
      <div className="page-head"><div><h1 id="h-pp">Automated Pipeline</h1>
        <p>Stages of published test flows and packages, in order. A stage waits for the ones it is "after"; if one fails it can stop what comes after it or let it carry on. Branches never run at the same time: one stream at a time.</p></div>
        <div className="actions"><a className="btn btn-primary" href="#pipeline/new"><Icon id="i-play" /><span>New pipeline</span></a></div></div>
      <div className="glass card">
        {!rows ? <p className="muted">Loading…</p> : !rows.length ? <p className="muted small" style={{ margin: 0 }}>No pipelines in this project yet.</p> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Pipeline</th><th>Stages</th><th>Last run</th></tr></thead>
            <tbody>{rows.map((p) => (
              <tr key={p.id} style={p.archived ? { opacity: 0.55 } : undefined}>
                <td><a href={`#pipeline/${p.id}`}>{p.name}</a>{p.archived && <span className="muted small"> · archived</span>}</td>
                <td className="small">{p.definition.stages.map((s) => s.name).join(" → ") || "—"}</td>
                <td>{p.last ? <a href={`#pipelinerun/${p.last.id}`}><Badge c={RUN_STATE[p.last.state][0]} i={RUN_STATE[p.last.state][1]}>{RUN_STATE[p.last.state][2]}</Badge> <span className="small muted">{dayTime(p.last.created_at)}</span></a> : <span className="muted small">never</span>}</td>
              </tr>))}</tbody>
          </table></div>
        )}
      </div>
    </section>
  );
}

/** Build, check and run one pipeline. Saving keeps the definition; every run stores the exact one it ran. */
export function PipelinePage({ id, project, toast }: { id: number | null; project: string; toast: (m: string) => void }) {
  const [p, setP] = useState<Pipeline | null>(null);
  const [def, setDef] = useState<PipelineDef | null>(id ? null : { name: "", stages: [] });
  const [items, setItems] = useState<Items | null>(null);
  const [busy, setBusy] = useState(false);
  const proj = p?.project ?? project;
  const load = () => id && getJSON<Pipeline>(`/api/pipelines/${id}`).then((x) => { setP(x); setDef((d) => d ?? x.definition); }).catch(() => toast("Pipeline not found"));
  useEffect(() => { load(); }, [id]);
  useEffect(() => { getJSON<Items>(`/api/projects/${encodeURIComponent(proj)}/pipeline-items`).then(setItems).catch(() => setItems(null)); }, [proj]);
  if (!def) return <section className="view on"><div className="glass card">Loading…</div></section>;
  const names = nameMap(items);
  const set = (stages: PipelineStage[]) => setDef({ ...def, stages });
  const setStage = (i: number, patch: Partial<PipelineStage>) => set(def.stages.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const addStage = () => { let n = def.stages.length + 1; while (def.stages.some((s) => s.id === `stage${n}`)) n++; set([...def.stages, { id: `stage${n}`, name: `Stage ${n}`, items: [], after: def.stages.length ? [def.stages[def.stages.length - 1].id] : [], on_fail: "stop" }]); };
  const save = async () => {
    if (id) { const x = await sendJSON<Pipeline>("PUT", `/api/pipelines/${id}`, { definition: def }); setP(x); return x; }
    const x = await sendJSON<Pipeline>("POST", `/api/projects/${proj}/pipelines`, { definition: def });
    location.hash = `pipeline/${x.id}`;
    return x;
  };
  const act = (run: boolean) => {
    setBusy(true);
    save().then(async (x) => {
      if (x.issues.length) { toast(`${x.issues.length} thing(s) to fix`); return; }
      if (!run) { toast("Saved · valid · logged to audit"); return; }
      const r = await sendJSON<{ pipeline_run: number }>("POST", `/api/pipelines/${x.id}/run`);
      toast("Pipeline queued · logged to audit");
      location.hash = `pipelinerun/${r.pipeline_run}`;
    }).catch((e: Error) => toast(`Not done: ${e.message}`)).finally(() => setBusy(false));
  };
  const issues = p?.issues ?? [];
  const opts = [...(items?.flows ?? []).map((f) => ({ key: `flow:${f.id}`, label: `▶ ${f.name}` })), ...(items?.packages ?? []).map((k) => ({ key: `package:${k.id}`, label: `▦ ${k.name}` }))];
  return (
    <section className="view on" aria-labelledby="h-pl">
      <a href="#pipelines" className="btn btn-ghost btn-sm back"><Icon id="i-left" />Automated Pipeline</a>
      <div className="page-head">
        <div><h1 id="h-pl">{id ? p?.name ?? "" : "New pipeline"}</h1><p>Project {proj} · runs stage by stage, one stream at a time, never retried</p></div>
        <div className="actions">
          <button className="btn" disabled={busy || !def.name.trim()} onClick={() => act(false)}>Save and check</button>
          <button className="btn btn-primary" disabled={busy || !def.name.trim() || !def.stages.length} onClick={() => act(true)}><Icon id="i-play" /><span>Save and run</span></button>
          {p && <button className="btn" onClick={() => sendJSON("POST", `/api/pipelines/${p.id}/archive`, { archived: !p.archived }).then(() => { toast(p.archived ? "Restored" : "Archived"); load(); })}>{p.archived ? "Restore" : "Archive"}</button>}
        </div>
      </div>
      {issues.length > 0 && <div className="notice" role="alert" style={{ background: "var(--bad-bg)", color: "var(--bad)" }}><b>To fix before it can run:</b>
        <ul style={{ margin: "6px 0 0" }}>{issues.map((x, i) => <li key={i}>{x.step ? `${x.step}: ` : ""}{x.message}</li>)}</ul></div>}
      <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Pipeline<span className="sub">dashed arrow: the stage before carries on if it fails</span></h2>
        <PipelineDiagram stages={def.stages} depth={depthOf(def.stages)} names={names} />
      </div>
      <div className="glass card">
        <label className="field">Name *<input value={def.name} maxLength={80} onChange={(e) => setDef({ ...def, name: e.target.value })} /></label>
        <h2 style={{ marginTop: 14 }}>Stages</h2>
        {def.stages.map((s, i) => (
          <div key={i} className="glass card" style={{ marginBottom: 10 }}>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <b className="num">{i + 1}.</b>
              <input value={s.name} aria-label={`Name of stage ${i + 1}`} maxLength={60} onChange={(e) => setStage(i, { name: e.target.value })} />
              <label className="small muted">id <input className="mono" value={s.id} style={{ width: 110 }} aria-label={`Id of stage ${i + 1}`}
                onChange={(e) => { const nid = e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "").slice(0, 20); set(def.stages.map((x, j) => (j === i ? { ...x, id: nid } : { ...x, after: x.after.map((a) => (a === s.id ? nid : a)) }))); }} /></label>
              <label className="small">If it fails <select value={s.on_fail} onChange={(e) => setStage(i, { on_fail: e.target.value as PipelineStage["on_fail"] })}>
                <option value="stop">stop what waits for it</option><option value="continue">let the rest carry on</option></select></label>
              <button className="btn btn-sm" style={{ marginLeft: "auto" }} aria-label={`Remove stage ${i + 1}`}
                onClick={() => set(def.stages.filter((_, j) => j !== i).map((x) => ({ ...x, after: x.after.filter((a) => a !== s.id) })))}><Icon id="i-x" /></button>
            </div>
            <div className="small" style={{ marginTop: 8 }}>After: {def.stages.filter((x) => x.id !== s.id).map((x) => (
              <label key={x.id} className="check" style={{ display: "inline-flex", marginRight: 12 }}><input type="checkbox" checked={s.after.includes(x.id)}
                onChange={() => setStage(i, { after: s.after.includes(x.id) ? s.after.filter((a) => a !== x.id) : [...s.after, x.id] })} />{x.name}</label>))}
              {def.stages.length < 2 && <span className="muted">nothing (first stage)</span>}</div>
            <div className="small" style={{ marginTop: 6 }}>Runs: {s.items.map((it, j) => (
              <span key={j} className="badge b-info" style={{ marginRight: 6 }}>{names[`${it.kind}:${it.id}`] ?? `${it.kind} ${it.id}`}
                <button className="btn btn-sm" style={{ height: 18, padding: "0 4px", marginLeft: 4 }} aria-label="Remove item" onClick={() => setStage(i, { items: s.items.filter((_, k) => k !== j) })}>×</button></span>))}
              <select value="" aria-label={`Add to stage ${i + 1}`} onChange={(e) => { if (!e.target.value) return; const [kind, n] = e.target.value.split(":"); setStage(i, { items: [...s.items, { kind: kind as "flow" | "package", id: Number(n) }] }); }}>
                <option value="">add a flow or package…</option>{opts.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}</select>
              {!opts.length && <span className="muted"> (publish a flow or make a package first)</span>}</div>
          </div>
        ))}
        <button className="btn" onClick={addStage}><Icon id="i-play" /><span>Add a stage</span></button>
      </div>
      {p && (
        <div className="glass card" style={{ marginTop: 14 }}>
          <h2>Runs<span className="sub">{p.runs.length}</span></h2>
          {!p.runs.length ? <p className="muted small" style={{ margin: 0 }}>Not run yet.</p> : (
            <div className="table-wrap"><table><thead><tr><th>Run</th><th>State</th><th>Asked</th><th>Stages</th></tr></thead>
              <tbody>{p.runs.map((r) => (
                <tr key={r.id}><td><a href={`#pipelinerun/${r.id}`}>#{r.id}</a></td>
                  <td><Badge c={RUN_STATE[r.state][0]} i={RUN_STATE[r.state][1]}>{RUN_STATE[r.state][2]}</Badge></td>
                  <td className="num small">{dayTime(r.created_at)}</td>
                  <td className="small">{Object.entries(r.stages).map(([k, v]) => `${k}: ${v.state.toLowerCase()}`).join(" · ") || "—"}</td></tr>))}</tbody></table></div>
          )}
        </div>
      )}
    </section>
  );
}

/** One pipeline run: the diagram coloured by stage state, and what each item did. Refreshes while it runs. */
export function PipelineRunPage({ id }: { id: number }) {
  const [r, setR] = useState<PipelineRunDetail | null | undefined>(undefined);
  const live = !r || r.state === "queued" || r.state === "running";
  useEffect(() => {
    const load = () => getJSON<PipelineRunDetail>(`/api/pipeline-runs/${id}`).then(setR).catch(() => setR(null));
    load();
    if (!live) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [id, live]);
  if (r === undefined) return <section className="view on"><div className="glass card">Loading…</div></section>;
  if (r === null) return <section className="view on"><div className="glass card"><h2>Run not found</h2></div></section>;
  const states = Object.fromEntries(Object.entries(r.stages).map(([k, v]) => [k, v.state])) as Record<string, StageState>;
  return (
    <section className="view on" aria-labelledby="h-pr2">
      <a href={`#pipeline/${r.pipeline_id}`} className="btn btn-ghost btn-sm back"><Icon id="i-left" />{r.name}</a>
      <div className="page-head"><div><h1 id="h-pr2">Pipeline run #{r.id} · {r.name}</h1>
        <p>Asked {dayTime(r.created_at)}{r.started_at && ` · started ${dayTime(r.started_at)}`}{r.ended_at && ` · ended ${dayTime(r.ended_at)}`}</p></div>
        <div className="actions"><Badge c={RUN_STATE[r.state][0]} i={RUN_STATE[r.state][1]}>{RUN_STATE[r.state][2]}</Badge></div></div>
      {r.state === "queued" && <p className="notice">Waiting in the queue (python worker.py must be running). Stop it from the Run panel or cancel it in the queue.</p>}
      <div className="glass card" style={{ marginBottom: 14 }}><PipelineDiagram stages={r.definition.stages} depth={r.depth} states={states}
        names={Object.fromEntries(Object.values(r.stages).flatMap((v) => (v.items ?? []).map((it) => [`${it.kind}:${it.id}`, it.name])))} /></div>
      <div className="glass card">
        <h2>Stages</h2>
        <div className="table-wrap"><table><thead><tr><th>Stage</th><th>State</th><th>Items</th></tr></thead>
          <tbody>{r.definition.stages.map((s) => { const pr = r.stages[s.id]; const st = pr?.state ?? "QUEUED"; return (
            <tr key={s.id}><td>{s.name}<div className="mono small muted">{s.id}{s.after.length ? ` · after ${s.after.join(", ")}` : ""}</div></td>
              <td><Badge c={STAGE[st][0]} i={STAGE[st][1]}>{STAGE[st][2]}</Badge>{pr?.note && <div className="small muted">{pr.note}</div>}</td>
              <td className="small">{(pr?.items ?? []).map((it, i) => (
                <div key={i}>{it.kind === "flow" ? "▶" : "▦"} {it.flow_run ? <a href={`#flowrun/${it.flow_run}`}>{it.name}</a> : it.name}: <b style={{ color: it.result === "passed" ? "var(--ok)" : "var(--bad)" }}>{it.result}</b>{it.note && <span className="muted"> · {it.note}</span>}</div>))}
                {!pr?.items?.length && <span className="muted">{st === "BLOCKED" ? "not run" : "—"}</span>}</td></tr>); })}</tbody></table></div>
      </div>
    </section>
  );
}
