import { useEffect, useMemo, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import { dayTime } from "../utils/format";
import { FailureVideo, type Step } from "./FtSteps";
import { GROUPS, groupOf, pageName, plain, type Case } from "./FtPicker";
import { Icon } from "./Icon";

/** Functional Tests > User journeys (D-140): every journey (from Home to each page type, yours, the platform file's,
 * and the multi-step ones inside pages), its flow step by step with the screen at each step, where it failed, the
 * failure video; run one or several; write your own or copy one to change it. */
type JStep = Record<string, unknown>;
interface Detail { key: string; kind: string; name: string; spec: Case["spec"] & { source?: string; jid?: number; steps?: JStep[] };
  last: { id: number; run_id: number; state: string; reason: string; expected: string; actual: string; at: string; seconds: number; steps: (Step & { has_shot: boolean })[]; has_video?: boolean } | null;
  history: { id: number; run_id: number; state: string; reason: string | null; at: string; seconds: number }[] }

const SOURCES: [string, string, string][] = [
  ["auto", "From Home to every page", "found by Discover: the shortest way a viewer gets to each kind of page"],
  ["user", "Your journeys", "written on this page"],
  ["config", "From the platform file", "written in config/platforms/<name>.yaml"],
  ["map", "Inside pages", "multi-step: menus, tabs, filters and cards Discover used"],
];
const sourceOf = (t: Case) => t.kind === "flow" ? (String((t.spec as { source?: string }).source ?? "config")) : "map";
const isJourney = (t: Case) => t.kind === "flow" || t.kind === "card" || (t.spec.path?.length ?? 0) > 0;
const title = (t: Case) => t.kind === "flow" ? t.name.replace(/^Journey: /, "") : plain(t).title;

/** The steps a journey is made of (journey steps, or open + path + control for a screen-map test). */
const defSteps = (s: Detail["spec"]): JStep[] => s.steps ?? (s.action ? [{ goto: s.url }, ...(s.path ?? []).map((a) => ({ do: a })), { do: s.action }] : []);
const KINDS: [string, string][] = [["goto", "Open page"], ["click", "Click a button or link"], ["click_card", "Open a content card of type"],
  ["do", "Use a control (tab, menu item, filter)"], ["fill", "Type into a field"], ["press", "Press a key"], ["expect_text", "Should see text"],
  ["expect_url", "Address should contain"], ["expect_page", "Should be on a page of type"]];
const kindOf = (st: JStep) => KINDS.find(([k]) => k in st)?.[0] ?? "goto";
export function stepText(st: JStep): string {
  const k = kindOf(st), v = st[k];
  const d = v as { role?: string; name?: string; label?: string; value?: string };
  return { goto: `Open ${pageName(String(v))} (${v})`, click: `Click "${v}"`, click_card: `Open a ${pageName(String(v))} card`,
    do: d && typeof d === "object" ? (d.role === "combobox" ? `Set ${d.name} to ${d.label ?? d.value}` : `${d.role === "tab" ? "Open tab" : d.role === "menuitem" ? "Choose" : "Press"} "${d.name}"`) : "",
    fill: `Type "${st.value}" into "${v}"`, press: `Press ${v}`, expect_text: `Should see "${v}"`, expect_url: `Address should contain ${v}`,
    expect_page: `Should be on a ${pageName(String(v))} page` }[k] ?? k;
}
const COLOR: Record<string, string> = { passed: "var(--ok, #2a7)", failed: "var(--bad, #c33)", "not reached": "#aaa", blocked: "#aaa", "not run": "#ccc" };

export function FtJourneys({ base, platform, tick, busy, onRun, all = false }: { base: string; platform: string; tick?: string; busy: boolean;
  onRun: (keys: string[]) => void; all?: boolean }) {
  const [rows, setRows] = useState<Case[] | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [edit, setEdit] = useState<{ id?: number; name: string; steps: JStep[] } | null>(null);
  const [n, setN] = useState(0);
  useEffect(() => { getJSON<Case[]>(`${base}/tests?platform=${platform}`).then(setRows).catch(() => setRows([])); }, [base, platform, tick, n]);
  const js = useMemo(() => (rows ?? []).filter((t) => all || isJourney(t)), [rows, all]);
  const groups: [string, string, string, (t: Case) => boolean][] = all
    ? GROUPS.map(([g, label]) => [g, label, "", (t: Case) => groupOf(t) === g])
    : SOURCES.map(([src, label, help]) => [src, label, help, (t: Case) => sourceOf(t) === src]);
  if (!rows) return <div className="glass card">Loading…</div>;
  const flip = (k: string) => { const s = new Set(picked); if (s.has(k)) s.delete(k); else s.add(k); setPicked(s); };
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(300px, 400px) 1fr", gap: 14, alignItems: "start" }}>
      <div className="glass card" style={{ maxHeight: "80vh", overflow: "auto", position: "sticky", top: 70 }}>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 8 }}>
          <button className="btn btn-sm" onClick={() => { setEdit({ name: "", steps: [{ goto: "/" }] }); setSel(null); }}>+ New journey</button>
          <button className="btn btn-sm btn-primary" disabled={busy || !picked.size} onClick={() => onRun([...picked])}><Icon id="i-play" /> Run selected ({picked.size})</button>
          {picked.size > 0 && <button className="btn btn-sm" onClick={() => setPicked(new Set())}>Clear</button>}
        </div>
        {!js.length && <p className="small muted">No journeys yet: press Discover on Run tests, or add your own.</p>}
        {groups.map(([src, label, help, inGroup]) => { const list = js.filter(inGroup); if (!list.length) return null;
          const all = list.every((t) => picked.has(t.key));
          return (<div key={src} style={{ marginBottom: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}><b className="small">{label} ({list.length})</b><span style={{ flex: 1 }} />
              <label className="check small"><input type="checkbox" checked={all} onChange={() => { const s = new Set(picked); list.forEach((t) => (all ? s.delete(t.key) : s.add(t.key))); setPicked(s); }} />all</label></div>
            {help && <div className="small muted" style={{ marginBottom: 4 }}>{help}</div>}
            {list.map((t) => (
              <div key={t.key} style={{ display: "flex", gap: 8, alignItems: "center", padding: "6px 8px", borderRadius: 8, cursor: "pointer",
                background: sel === t.key ? "var(--accent-tint, #e8f0fe)" : undefined }} onClick={() => { setSel(t.key); setEdit(null); }}>
                <input type="checkbox" aria-label={`Select ${title(t)}`} checked={picked.has(t.key)} onClick={(e) => e.stopPropagation()} onChange={() => flip(t.key)} />
                <span style={{ flex: 1, fontSize: 13.5 }}>{title(t)}</span>
                <span title={t.last_reason ?? ""} style={{ width: 10, height: 10, borderRadius: 5, flex: "none",
                  background: COLOR[t.last_state === "error" ? "failed" : t.last_state === "skipped" ? "blocked" : t.last_state ?? "not run"] ?? "#ccc" }} />
              </div>))}
          </div>); })}
      </div>
      <div>
        {edit ? <JourneyEditor base={base} platform={platform} initial={edit} onCancel={() => setEdit(null)}
          onSaved={(k) => { setEdit(null); setN((x) => x + 1); setSel(k); }} />
          : sel ? <JourneyFlow key={`${sel}-${tick}-${n}`} base={base} platform={platform} testKey={sel} busy={busy} onRun={() => onRun([sel])}
            onEdit={(d) => setEdit({ id: d.spec.jid, name: d.name.replace(/^Journey: /, ""), steps: defSteps(d.spec) })}
            onCopy={(d) => setEdit({ name: `Copy of ${d.name.replace(/^Journey: /, "")}`, steps: defSteps(d.spec) })}
            onDeleted={() => { setSel(null); setN((x) => x + 1); }} />
          : <div className="glass card muted">Click {all ? "a test case" : "a journey"} to see what it does, its flow and past runs{all ? "" : <>, or press <b>+ New journey</b></>}.</div>}
      </div>
    </div>
  );
}

export function JourneyFlow({ base, platform, testKey, busy, onRun, onEdit, onCopy, onDeleted }: { base: string; platform: string; testKey: string; busy: boolean;
  onRun: () => void; onEdit: (d: Detail) => void; onCopy: (d: Detail) => void; onDeleted: () => void }) {
  const [d, setD] = useState<Detail | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { getJSON<Detail>(`${base}/tests/${testKey}?platform=${platform}`).then(setD).catch((e: Error) => setErr(e.message)); }, [base, platform, testKey]);
  if (err) return <div className="glass card notice">{err}</div>;
  if (!d) return <div className="glass card">Loading…</div>;
  const defs = defSteps(d.spec);
  const what = plain({ key: d.key, kind: d.kind, name: d.name, spec: d.spec, last_state: null, last_reason: null });
  const res = (d.last?.steps ?? []).filter((s) => s.text !== "check");
  const check = d.last?.steps?.find((s) => s.text === "check");
  const user = d.spec.source === "user";
  const del = async () => { if (!d.spec.jid || !confirm("Delete this journey? Its past results are kept.")) return;
    await sendJSON("DELETE", `${base}/journeys/${d.spec.jid}?platform=${platform}`); onDeleted(); };
  return (
    <div className="glass card">
      <h2>{d.kind === "flow" ? d.name.replace(/^Journey: /, "") : what.title}</h2>
      <p className="small" style={{ marginTop: 0 }}><b>What it does:</b> {d.name.replace(/^Journey: /, "")}{what.what ? <> · <b>Expected:</b> {what.what}</> : null}</p>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", margin: "0 0 10px" }}>
        <button className="btn btn-sm btn-primary" disabled={busy} onClick={onRun}><Icon id="i-play" /> Run this test</button>
        {!location.hash.startsWith("#fttest/") && <a className="btn btn-sm" href={`#fttest/${platform}/${encodeURIComponent(testKey)}`}>Open full page</a>}
        {user ? <><button className="btn btn-sm" onClick={() => onEdit(d)}>Edit</button><button className="btn btn-sm" onClick={del}>Delete</button></>
          : <button className="btn btn-sm" onClick={() => onCopy(d)}>Copy to my journeys</button>}
        <span className="small muted" style={{ alignSelf: "center" }}>{d.last ? `Last run #${d.last.run_id} · ${dayTime(d.last.at)} · ${d.last.seconds} s` : "Not run yet"}</span>
      </div>
      {d.last && d.last.state !== "passed" && <p className="notice small" style={{ marginTop: 0 }}><b>{d.last.state === "skipped" ? "Blocked" : "Failed"}:</b> {d.last.reason}</p>}
      <ol style={{ listStyle: "none", padding: 0, margin: 0 }}>
        {(defs.length ? defs.map(stepText) : res.map((s) => s.text)).map((text, i, all) => {
          const r = res[i];
          const status = r ? r.status : d.last ? "not reached" : "not run";
          const failedHere = status === "failed";
          return (
            <li key={i} style={{ display: "grid", gridTemplateColumns: "34px 1fr 150px", gap: 10, alignItems: "start", position: "relative", paddingBottom: 14 }}>
              <div style={{ display: "flex", flexDirection: "column", alignItems: "center", height: "100%" }}>
                <span style={{ width: 28, height: 28, borderRadius: 14, display: "grid", placeItems: "center", color: "#fff", fontWeight: 700, fontSize: 13,
                  background: COLOR[status] ?? "#ccc" }}>{i + 1}</span>
                {i < all.length - 1 && <span style={{ flex: 1, width: 2, background: "#ddd", marginTop: 4 }} />}
              </div>
              <div style={{ opacity: status === "not reached" ? 0.55 : 1 }}>
                <div style={{ fontWeight: 600 }}>{text}</div>
                {r?.call && <div className="mono small muted" style={{ wordBreak: "break-all" }}>{r.call}</div>}
                <div className="small">{status === "passed" ? `✓ done${r?.ms ? ` in ${(r.ms / 1000).toFixed(1)} s` : ""}` : status === "failed" ? "✗ failed here" : status === "not reached" ? "not reached (an earlier step failed)" : "not run yet"}</div>
                {failedHere && <div className="notice small" style={{ marginTop: 6 }}><div><b>Expected:</b> {d.last?.expected || check?.expected}</div><div><b>Actual:</b> {d.last?.actual || check?.actual}</div></div>}
              </div>
              <div>{r?.has_shot && d.last && <a href={`${base}/results/${d.last.id}/steps/${r.n}`} target="_blank" rel="noreferrer">
                <img src={`${base}/results/${d.last.id}/steps/${r.n}`} alt={`Screen after step ${i + 1}`} loading="lazy" style={{ width: 150, borderRadius: 6, display: "block", border: "1px solid #ddd" }} /></a>}</div>
            </li>); })}
        {check && <li style={{ display: "grid", gridTemplateColumns: "34px 1fr", gap: 10 }}>
          <span style={{ width: 28, height: 28, borderRadius: 14, display: "grid", placeItems: "center", color: "#fff", background: COLOR[check.status] ?? "#ccc" }}>✓</span>
          <div><b>Result: {check.status === "passed" ? "the whole journey works" : check.status === "blocked" ? "blocked (safety)" : check.status === "failed" ? "the check failed" : "stopped at the failed step"}</b>
            {check.status === "failed" && <div className="small"><b>Expected:</b> {check.expected} · <b>Actual:</b> {check.actual}</div>}</div></li>}
      </ol>
      {d.last?.has_video && <FailureVideo src={`${base}/results/${d.last.id}/video`} />}
      {d.history.length > 0 && <><h3 className="small" style={{ marginTop: 14 }}>Past runs</h3>
        <div className="table-wrap"><table className="tbl"><thead><tr><th>Run</th><th>When</th><th>Result</th><th>Why</th><th>Time</th></tr></thead><tbody>
          {d.history.map((h) => <tr key={h.id}><td>#{h.run_id}</td><td className="small">{dayTime(h.at)}</td>
            <td><span className={`badge ${h.state === "passed" ? "b-ok" : h.state === "skipped" ? "b-idle" : "b-bad"}`}>{h.state === "skipped" ? "Blocked" : h.state === "error" ? "Failed" : h.state[0].toUpperCase() + h.state.slice(1)}</span></td>
            <td className="small">{h.reason}</td><td className="small mono">{h.seconds} s</td></tr>)}
        </tbody></table></div></>}
    </div>
  );
}

function JourneyEditor({ base, platform, initial, onCancel, onSaved }: { base: string; platform: string; initial: { id?: number; name: string; steps: JStep[] };
  onCancel: () => void; onSaved: (key: string) => void }) {
  const [name, setName] = useState(initial.name);
  const [steps, setSteps] = useState<JStep[]>(initial.steps);
  const [sug, setSug] = useState<{ paths: string[]; types: string[]; names: string[] }>({ paths: [], types: [], names: [] });
  const [err, setErr] = useState("");
  useEffect(() => { getJSON<typeof sug>(`${base}/suggest?platform=${platform}`).then(setSug).catch(() => undefined); }, [base, platform]);
  const set = (i: number, st: JStep) => setSteps(steps.map((x, j) => (j === i ? st : x)));
  const move = (i: number, d: number) => { const s = [...steps]; const [x] = s.splice(i, 1); s.splice(i + d, 0, x); setSteps(s); };
  const save = async () => {
    setErr("");
    try {
      const body = { platform, name, steps };
      const r = await sendJSON<{ key: string }>(initial.id ? "PUT" : "POST", initial.id ? `${base}/journeys/${initial.id}` : `${base}/journeys`, body);
      onSaved(r.key);
    } catch (e) { setErr((e as Error).message); }
  };
  const list = (k: string) => k === "goto" ? "ft-paths" : k === "click_card" || k === "expect_page" ? "ft-types" : "ft-names";
  return (
    <div className="glass card">
      <h2>{initial.id ? "Edit journey" : "New journey"}</h2>
      <datalist id="ft-paths">{sug.paths.map((x) => <option key={x} value={x} />)}</datalist>
      <datalist id="ft-types">{sug.types.map((x) => <option key={x} value={x} />)}</datalist>
      <datalist id="ft-names">{sug.names.map((x) => <option key={x} value={x} />)}</datalist>
      <label className="small" htmlFor="jn">Name</label>
      <input id="jn" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Search a movie and play its trailer" style={{ width: "100%", marginBottom: 10 }} />
      <ol style={{ paddingLeft: 20, margin: 0 }}>
        {steps.map((st, i) => { const k = kindOf(st); const v = st[k]; const ctl = (k === "do" ? v : {}) as { role?: string; name?: string; value?: string };
          return (
            <li key={i} style={{ marginBottom: 8 }}>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <select aria-label={`Step ${i + 1} kind`} value={k} onChange={(e) => set(i, e.target.value === "do" ? { do: { role: "button", name: "" } } : e.target.value === "fill" ? { fill: "", value: "" } : { [e.target.value]: "" })}>
                  {KINDS.map(([x, l]) => <option key={x} value={x}>{l}</option>)}</select>
                {k === "do" ? <>
                  <select aria-label="Control" value={ctl.role ?? "button"} onChange={(e) => set(i, { do: { ...ctl, role: e.target.value } })}>
                    {[["button", "Button"], ["link", "Link"], ["tab", "Tab"], ["menuitem", "Menu item"], ["combobox", "Filter / drop-down"]].map(([x, l]) => <option key={x} value={x}>{l}</option>)}</select>
                  <input aria-label="Its name" list="ft-names" placeholder="its name" value={ctl.name ?? ""} onChange={(e) => set(i, { do: { ...ctl, name: e.target.value } })} />
                  {ctl.role === "combobox" && <input aria-label="Value" placeholder="value" value={ctl.value ?? ""} onChange={(e) => set(i, { do: { ...ctl, value: e.target.value } })} />}
                </> : <input aria-label={`Step ${i + 1} value`} list={list(k)} style={{ minWidth: 240 }} value={String(v ?? "")}
                  placeholder={k === "goto" ? "/path" : k === "fill" ? "field label" : k === "press" ? "Enter" : k === "click_card" || k === "expect_page" ? "/movie/*" : "text"}
                  onChange={(e) => set(i, { ...st, [k]: e.target.value })} />}
                {k === "fill" && <input aria-label="Text to type" placeholder="text to type" value={String(st.value ?? "")} onChange={(e) => set(i, { ...st, value: e.target.value })} />}
                <button type="button" className="btn btn-sm" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up">↑</button>
                <button type="button" className="btn btn-sm" disabled={i === steps.length - 1} onClick={() => move(i, 1)} aria-label="Move down">↓</button>
                <button type="button" className="btn btn-sm" disabled={steps.length === 1} onClick={() => setSteps(steps.filter((_, j) => j !== i))} aria-label="Remove step">✕</button>
              </div>
            </li>); })}
      </ol>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 8 }}>
        <button type="button" className="btn btn-sm" onClick={() => setSteps([...steps, { click: "" }])}>+ Add step</button>
        <span style={{ flex: 1 }} />
        <button type="button" className="btn btn-sm" onClick={onCancel}>Cancel</button>
        <button type="button" className="btn btn-sm btn-primary" disabled={!name.trim()} onClick={save}>Save journey</button>
      </div>
      {err && <p className="notice small" style={{ marginTop: 8 }}>{err}</p>}
      <p className="small muted" style={{ marginBottom: 0 }}>The first step opens a page. Suggestions come from the last Discover. Buttons on the never-press list are recorded as Blocked when run.</p>
    </div>
  );
}
