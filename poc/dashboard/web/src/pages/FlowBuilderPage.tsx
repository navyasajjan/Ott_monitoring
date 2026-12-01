import { useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { ActionSpec, AppMapNames, Flow, FlowDefinition, FlowStep, Issue, ParamSchema, Project } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { VERSION_STATE } from "../constants/labels";
import { useActions } from "../hooks/useProjects";

const csv = (v: string) => v.split(",").map((x) => x.trim()).filter(Boolean);
const typeOf = (s: ParamSchema) => s.type ?? s.anyOf?.find((x) => x.type !== "null")?.type ?? "string";

function ParamField({ name, s, value, required, names, onChange }: {
  name: string; s: ParamSchema; value: unknown; required: boolean; names: AppMapNames | null; onChange: (v: unknown) => void;
}) {
  const label = `${s.title ?? name}${required ? " *" : ""}`;
  const t = typeOf(s);
  const ref = s.ref ?? (s.anyOf?.find((x) => x.ref)?.ref as ParamSchema["ref"]);
  let input;
  if (ref) {
    const opts = Object.keys(names?.[ref] ?? {});
    input = (
      <select value={String(value ?? "")} onChange={(e) => onChange(e.target.value || undefined)} aria-label={label}>
        <option value="">{required ? "choose…" : "(none)"}</option>
        {opts.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>);
  } else if (t === "array" && s.items?.enum) {
    const sel = new Set((value as string[] | undefined) ?? (s.default as string[] | undefined) ?? []);
    input = (
      <div style={{ display: "flex", flexWrap: "wrap", gap: "2px 12px" }}>
        {s.items.enum.map((o) => (
          <label key={o} className="check small"><input type="checkbox" checked={sel.has(o)}
            onChange={() => { const n = new Set(sel); if (n.has(o)) n.delete(o); else n.add(o); onChange([...n]); }} />{o}</label>
        ))}
      </div>);
  } else if (t === "array") {
    input = <input value={((value as string[] | undefined) ?? []).join(", ")} onChange={(e) => onChange(csv(e.target.value))} aria-label={label} placeholder="comma separated" />;
  } else if (t === "integer") {
    input = <input type="number" value={value == null ? "" : String(value)} min={s.minimum} max={s.maximum} aria-label={label}
      placeholder={s.default == null ? "" : `default ${s.default}`} onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))} />;
  } else {
    input = <input value={String(value ?? "")} onChange={(e) => onChange(e.target.value || undefined)} aria-label={label} maxLength={200} />;
  }
  return <label className="field small" style={{ margin: "6px 0" }}>{label}{s.description && <span className="muted"> · {s.description}</span>}{input}</label>;
}

/** Create or edit a test flow (ui.md §4 A, manual visual builder): steps from the Action Library, parameters,
 * checks, on-fail, conditions and time limits; Save, Validate, Trial run. Publish is on the flow page. */
export function FlowBuilderPage({ id, project, projects, toast }: { id: number | null; project: string; projects: Project[] | null; toast: (m: string) => void }) {
  const actions = useActions();
  const [flow, setFlow] = useState<Flow | null>(null);
  const [def, setDef] = useState<FlowDefinition | null>(id ? null : { name: "", objective: "", requirements: [], expected: "", preconditions: "", tags: [], target: "", steps: [] });
  const [names, setNames] = useState<AppMapNames | null>(null);
  const [issues, setIssues] = useState<Issue[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [add, setAdd] = useState("");

  useEffect(() => {
    if (!id) return;
    getJSON<Flow>(`/api/flows/${id}`).then((f) => { setFlow(f); setDef(f.versions[0].definition); setIssues(f.versions[0].issues.length ? f.versions[0].issues : null); })
      .catch(() => toast("Flow not found"));
  }, [id]);
  const projectId = flow?.project ?? project;
  const targets = projects?.find((p) => p.id === projectId)?.targets ?? [];
  useEffect(() => { if (def && !def.target && targets.length) setDef({ ...def, target: targets[0] }); }, [targets.join(), def?.target]);
  useEffect(() => { if (def?.target) getJSON<AppMapNames>(`/api/app-map?target=${encodeURIComponent(def.target)}`).then(setNames).catch(() => setNames(null)); }, [def?.target]);

  if (!actions || !def) return <section className="view on"><div className="glass card">Loading…</div></section>;
  const spec = Object.fromEntries(actions.map((a) => [a.id, a])) as Record<string, ActionSpec>;
  const usable = actions.filter((a) => !names || a.kinds.includes(names.kind));
  const set = (patch: Partial<FlowDefinition>) => setDef({ ...def, ...patch });
  const setStep = (i: number, patch: Partial<FlowStep>) => set({ steps: def.steps.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const move = (i: number, d: number) => { const s = [...def.steps]; [s[i], s[i + d]] = [s[i + d], s[i]]; set({ steps: s }); };
  const newId = (action: string) => { let n = 1; const base = action.split("_")[0].slice(0, 12); while (def.steps.some((s) => s.id === `${base}${n}`)) n++; return `${base}${n}`; };
  const addStep = (action: string) => { if (action) set({ steps: [...def.steps, { id: newId(action), action, params: {}, on_fail: "stop" }] }); setAdd(""); };
  const stepIssues = (sid: string, n: number) => (issues ?? []).filter((x) => x.step === sid || x.step === `step ${n}`);
  const general = (issues ?? []).filter((x) => !x.step || !def.steps.some((s, i) => x.step === s.id || x.step === `step ${i + 1}`));

  const save = async (): Promise<number> => {
    const body = { definition: def };
    if (id) { await sendJSON("PUT", `/api/flows/${id}`, body); return id; }
    const f = await sendJSON<Flow>("POST", `/api/projects/${projectId}/flows`, body);
    return f.id;
  };
  const act = (what: "save" | "validate" | "trial") => {
    setBusy(true);
    (async () => {
      const fid = await save();
      if (what === "save") { toast("Draft saved · logged to audit"); }
      if (what === "validate" || what === "trial") {
        const v = await sendJSON<{ issues: Issue[] }>("POST", `/api/flows/${fid}/validate`);
        setIssues(v.issues);
        if (v.issues.length) { toast(`${v.issues.length} thing${v.issues.length === 1 ? "" : "s"} to fix`); if (!id) location.hash = `flow/${fid}/edit`; return; }
        if (what === "validate") toast("Valid: ready for a trial run");
        if (what === "trial") {
          const t = await sendJSON<{ flow_run: number }>("POST", `/api/flows/${fid}/trial`);
          toast("Trial run queued · logged to audit");
          location.hash = `flowrun/${t.flow_run}`;
          return;
        }
      }
      if (!id) location.hash = `flow/${fid}/edit`;
    })().catch((e: Error) => toast(`Not done: ${e.message}`)).finally(() => setBusy(false));
  };

  const groups = [...new Set(usable.map((a) => a.group))];
  const v = flow?.versions[0];
  return (
    <section className="view on" aria-labelledby="h-fb">
      <a href={id ? `#flow/${id}` : "#tests"} className="btn btn-ghost btn-sm back"><Icon id="i-left" />{id ? "Back to the flow" : "Test Cases"}</a>
      <div className="page-head">
        <div><h1 id="h-fb">{id ? `Edit: ${flow?.name ?? ""}` : "New test flow"}</h1>
          <p>Project <b>{projectId}</b>{v && <> · version {v.version} <Badge c={VERSION_STATE[v.state][0]} i={VERSION_STATE[v.state][1]}>{VERSION_STATE[v.state][2]}</Badge>
            {v.state === "published" && " (saving starts the next version)"}</>}</p></div>
        <div className="actions">
          <button className="btn" disabled={busy || !def.name.trim()} onClick={() => act("save")}>Save draft</button>
          <button className="btn" disabled={busy || !def.name.trim() || !def.steps.length} onClick={() => act("validate")}><Icon id="i-check" /><span>Validate</span></button>
          <button className="btn btn-primary" disabled={busy || !def.name.trim() || !def.steps.length} onClick={() => act("trial")}><Icon id="i-play" /><span>Validate and trial run</span></button>
        </div>
      </div>

      {issues && (issues.length ? (
        <div className="notice" role="alert" style={{ background: "var(--bad-bg)", color: "var(--bad)" }}>
          <b>{issues.length} thing{issues.length === 1 ? "" : "s"} to fix before it can run.</b>
          {general.length > 0 && <ul style={{ margin: "6px 0 0" }}>{general.map((x, i) => <li key={i}>{x.field}: {x.message}</li>)}</ul>}
        </div>) : <p className="notice">Valid. Next: a trial run, then review it and publish from the flow page.</p>)}

      <div className="grid g2">
        <div className="glass card">
          <h2>What it tests</h2>
          <label className="field">Name *<input value={def.name} maxLength={80} onChange={(e) => set({ name: e.target.value })} /></label>
          <label className="field">Objective<input value={def.objective ?? ""} maxLength={500} onChange={(e) => set({ objective: e.target.value })} /></label>
          <label className="field">Expected behaviour<input value={def.expected ?? ""} maxLength={500} onChange={(e) => set({ expected: e.target.value })} /></label>
          <label className="field">Preconditions<input value={def.preconditions ?? ""} maxLength={500} onChange={(e) => set({ preconditions: e.target.value })} /></label>
          <label className="field">Requirements <span className="muted small">· e.g. BR-201, PRD-15 F1</span>
            <input value={(def.requirements ?? []).join(", ")} onChange={(e) => set({ requirements: csv(e.target.value) })} /></label>
          <label className="field">Tags <span className="muted small">· e.g. functional, performance</span>
            <input value={(def.tags ?? []).join(", ")} onChange={(e) => set({ tags: csv(e.target.value) })} /></label>
        </div>
        <div className="glass card">
          <h2>Where it runs</h2>
          <label className="field">Target *
            <select value={def.target} onChange={(e) => set({ target: e.target.value })} style={{ display: "block", marginTop: 6 }}>
              {targets.map((t) => <option key={t} value={t}>{t}</option>)}
            </select></label>
          <p className="small muted">Device: Web Chrome (the only device today). {names?.kind === "page"
            ? "A platform page: page steps use the app map's pages and elements; the saved login is reused (a person logs in)."
            : "A test stream in our own player: page steps don't apply here."}</p>
          <p className="small muted" style={{ margin: 0 }}>Every run: one stream at a time, never retried, refused while paused, a screenshot when a step fails.</p>
        </div>
      </div>

      <div className="glass card" style={{ marginTop: 14 }}>
        <h2>Steps<span className="sub">run in this order · {def.steps.length} of 40</span></h2>
        {!def.steps.length && <p className="muted small">No steps yet. Most flows start with "Open the app".</p>}
        <ol style={{ listStyle: "none", padding: 0, margin: 0 }}>
          {def.steps.map((st, i) => {
            const a = spec[st.action];
            const mine = stepIssues(st.id, i + 1);
            const props = a?.params.properties ?? {};
            return (
              <li key={i} className="glass card" style={{ marginBottom: 10, borderColor: mine.length ? "var(--bad)" : undefined }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <b className="num">{i + 1}.</b>
                  <select value={st.action} aria-label={`Action of step ${i + 1}`} onChange={(e) => setStep(i, { action: e.target.value, params: {} })}>
                    {!a && <option value={st.action}>{st.action} (unknown)</option>}
                    {groups.map((g) => <optgroup key={g} label={g}>{usable.filter((x) => x.group === g).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</optgroup>)}
                  </select>
                  {a?.asserts && <Badge c="b-info" i="i-check">Checks</Badge>}
                  <label className="small muted">id <input className="mono" value={st.id} style={{ width: 110 }} aria-label={`Id of step ${i + 1}`}
                    onChange={(e) => setStep(i, { id: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "").slice(0, 20) })} /></label>
                  <span style={{ marginLeft: "auto", display: "flex", gap: 4 }}>
                    <button className="btn btn-sm" disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move step ${i + 1} up`}>↑</button>
                    <button className="btn btn-sm" disabled={i === def.steps.length - 1} onClick={() => move(i, 1)} aria-label={`Move step ${i + 1} down`}>↓</button>
                    <button className="btn btn-sm" onClick={() => set({ steps: def.steps.filter((_, j) => j !== i) })} aria-label={`Remove step ${i + 1}`}><Icon id="i-x" /></button>
                  </span>
                </div>
                {a && <p className="small muted" style={{ margin: "4px 0" }}>{a.note}</p>}
                {Object.entries(props).map(([k, s]) => (
                  <ParamField key={k} name={k} s={s} value={st.params?.[k]} required={!!a?.params.required?.includes(k)} names={names}
                    onChange={(val) => { const p = { ...(st.params ?? {}) }; if (val === undefined) delete p[k]; else p[k] = val; setStep(i, { params: p }); }} />
                ))}
                <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 6 }} className="small">
                  <label>If it fails{" "}
                    <select value={st.on_fail ?? "stop"} onChange={(e) => setStep(i, { on_fail: e.target.value as FlowStep["on_fail"] })}>
                      <option value="stop">stop (later steps blocked)</option><option value="continue">carry on</option>
                    </select></label>
                  <label>Run only if{" "}
                    <select value={st.when ?? ""} onChange={(e) => setStep(i, { when: e.target.value || null })}>
                      <option value="">always</option>
                      {def.steps.slice(0, i).flatMap((p) => [<option key={`${p.id}.passed`} value={`${p.id}.passed`}>{p.id} passed</option>,
                        <option key={`${p.id}.failed`} value={`${p.id}.failed`}>{p.id} failed</option>])}
                    </select></label>
                  <label>Time limit (s){" "}
                    <input type="number" min={1} max={600} value={st.timeout_s ?? ""} style={{ width: 80 }}
                      onChange={(e) => setStep(i, { timeout_s: e.target.value === "" ? null : Number(e.target.value) })} /></label>
                </div>
                {mine.length > 0 && <ul className="err small" role="alert" style={{ margin: "6px 0 0" }}>{mine.map((x, j) => <li key={j}>{x.field}: {x.message}</li>)}</ul>}
              </li>
            );
          })}
        </ol>
        <label className="small">Add a step{" "}
          <select value={add} onChange={(e) => addStep(e.target.value)} aria-label="Add a step">
            <option value="">choose an action…</option>
            {groups.map((g) => <optgroup key={g} label={g}>{usable.filter((x) => x.group === g).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</optgroup>)}
          </select></label>
      </div>
    </section>
  );
}
