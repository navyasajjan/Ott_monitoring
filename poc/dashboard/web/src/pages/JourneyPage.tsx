import { useCallback, useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Journey, Status } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { LogPanel } from "../components/LogPanel";
import { ActiveRuns } from "../components/Monitors";
import { word } from "../components/TestCard";
import { runSelected } from "../hooks/useMonitors";
import { dayTime } from "../utils/format";

const TABS = ["Overview", "Test Steps", "Execution Logs", "Evidence", "Run History", "Configuration"] as const;
type Tab = (typeof TABS)[number];
const secs = (s: number | null | undefined) => (s == null ? "—" : `${s < 10 ? s.toFixed(1) : Math.round(s)} s`);

/** The execution journey of one Test Case or Test Flow (D-70): every step in order with what it checks, expected vs
 * actual, duration, status and failure reason, from its latest real run; logs, evidence, history, configuration.
 * Refreshes every 3 s; while one of its runs is playing, the live log is shown. */
export function JourneyPage({ project, kind, id, status, toast }: { project: string; kind: "test" | "flow"; id: string; status: Status | null; toast: (m: string) => void }) {
  const [j, setJ] = useState<Journey | null>(null);
  const [err, setErr] = useState("");
  const [tab, setTab] = useState<Tab>("Overview");
  const url = kind === "test" ? `/api/projects/${project}/journey/test/${id}` : `/api/journey/flow/${id}`;
  const load = useCallback(() => { getJSON<Journey>(url).then((x) => { setJ(x); setErr(""); }).catch((e: Error) => setErr(e.message)); }, [url]);
  useEffect(() => { load(); const t = window.setInterval(load, 3000); return () => clearInterval(t); }, [load]);
  if (!j) return <section className="view on"><div className="glass card">{err || "Loading…"}</div></section>;

  const cur = status?.current;
  const live = !!cur && (kind === "flow" || (j.config.targets as { id: string }[] | undefined)?.some((t) => t.id === cur.target));
  const key = kind === "test" ? String(j.id) : `flow:${j.id}`;
  const run = () => runSelected(project, [key]).then((rid) => { toast(`Queued as monitor run #${rid}`); location.hash = `monitorrun/${rid}`; }).catch((e: Error) => toast(e.message));
  const duplicate = () => (kind === "test" ? sendJSON<{ id: number }>("POST", `/api/projects/${project}/tests/${j.id}/duplicate`) : sendJSON<{ id: number }>("POST", `/api/flows/${j.id}/duplicate`))
    .then((f) => { toast("Copied as an editable flow"); location.hash = `flow/${f.id}/edit`; }).catch((e: Error) => toast(e.message));
  const published = kind === "flow" ? Boolean(j.config.published) : true;
  const lr = word(j.last?.result ?? null);

  return (
    <section className="view on" aria-labelledby="h-j">
      <div className="crumb small muted"><a href={kind === "test" ? "#tests" : "#flows"}>{kind === "test" ? "Test Cases" : "Test Flows"}</a> / {j.name}</div>
      <div className="page-head">
        <div><h1 id="h-j">{j.name} <Badge c={j.status === "built" || j.status === "published" ? "b-ok" : "b-idle"} i="i-check">{j.status}</Badge></h1><p>{j.description || j.category}</p></div>
        <div className="actions">
          <button className="btn btn-primary btn-sm" disabled={!published} title={published ? "Run it once now on this project's targets" : "Publish the flow first"} onClick={run}><Icon id="i-play" />Run</button>
          {kind === "flow" && <a className="btn btn-sm" href={`#flow/${j.id}/edit`}>Edit</a>}
          <button className="btn btn-sm" onClick={duplicate}>{kind === "test" ? "Duplicate as flow" : "Duplicate"}</button>
          {kind === "flow" && <a className="btn btn-sm" href={`#flow/${j.id}`}>Versions, trial & publish</a>}
        </div>
      </div>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <div className="stat"><div className="top">Steps</div><div className="v">{j.steps.length}</div></div>
        <div className="stat"><div className="top">Last duration</div><div className="v">{secs(j.last?.duration_s)}</div></div>
        <div className="stat"><div className="top">Last result</div><div className="v"><Badge c={lr[0]} i={lr[1]}>{lr[2]}</Badge></div>{j.last && <span className="small muted">{dayTime(j.last.at)}{j.last.target ? ` · ${j.last.target}` : ""}</span>}</div>
        <div className="stat"><div className="top">{kind === "flow" ? "Pass rate" : "No problem found"}</div><div className="v">{j.pass_rate == null ? "—" : `${j.pass_rate}%`}</div><span className="small muted">{j.history.length} runs</span></div>
      </div>
      {live && <p className="notice"><Icon id="i-play" /> Running now on {cur!.target} · {cur!.elapsed_s} s. Steps update when the run ends; the live log is in Execution Logs.</p>}
      <ActiveRuns project={project} toast={toast} />
      <div className="tabs" role="tablist">{TABS.map((t) => <button key={t} role="tab" aria-selected={tab === t} className={`btn btn-sm${tab === t ? " on" : ""}`} onClick={() => setTab(t)}>{t}</button>)}</div>

      {tab === "Overview" && <div className="glass card">
        <h2>Execution journey<span className="sub">{j.last ? `latest run ${dayTime(j.last.at)}` : "no run yet"}</span></h2>
        <ol className="jsteps compact">{j.steps.map((s) => { const w = word(s.status); return <li key={s.n}><Badge c={w[0]} i={w[1]}>{s.status ? w[2] : "—"}</Badge> {s.n}. {s.title}{s.judges && kind === "test" ? <span className="muted small"> · judges this test</span> : null}<span className="muted small" style={{ float: "right" }}>{secs(s.duration_s)}</span></li>; })}</ol>
        {j.last?.summary && <p className="small" style={{ margin: "10px 0 0" }}>{j.last.summary}</p>}
      </div>}

      {tab === "Test Steps" && <div className="glass card">
        <h2>Test steps<span className="sub">in execution order</span></h2>
        <ol className="jsteps">{j.steps.map((s) => { const w = word(s.status); return (
          <li key={s.n} className={s.status === "FAILED" ? "bad" : ""}>
            <div className="jstep-top"><Badge c={w[0]} i={w[1]}>{s.status ? w[2] : "Not run yet"}</Badge><b>{s.n}. {s.title}</b><span className="mono small muted">{s.action}</span><span className="muted small" style={{ marginLeft: "auto" }}>{secs(s.duration_s)}</span></div>
            {s.about && <div className="small muted">{s.about}</div>}
            <div className="small"><span className="muted">Before it:</span> {s.prerequisite}{s.on_fail ? <> · <span className="muted">if it fails:</span> {s.on_fail}</> : null}{s.timeout_s ? <> · <span className="muted">time limit</span> {s.timeout_s} s</> : null}</div>
            {s.params && Object.keys(s.params).length > 0 && <div className="small mono muted" style={{ wordBreak: "break-all" }}>{JSON.stringify(s.params)}</div>}
            {(s.expected || s.actual) && <div className="jexp small"><div><b>Expected:</b> {s.expected ?? "—"}</div><div><b>Actual:</b> {s.actual ?? "—"}</div>{s.error && <div className="err">{s.error}</div>}</div>}
          </li>); })}</ol>
      </div>}

      {tab === "Execution Logs" && (live ? <LogPanel lines={cur!.log ?? []} note="Live: last 15 lines of the run playing now." />
        : <LogPanel lines={j.last?.log ?? []} note={j.last ? `Latest run, ${dayTime(j.last.at)}.` : undefined} />)}

      {tab === "Evidence" && <div className="glass card">
        <h2>Evidence<span className="sub">{j.last?.run ?? "no run yet"}</span></h2>
        {!j.last?.files.length ? <p className="small muted" style={{ margin: 0 }}>No evidence yet.</p> : <div className="evid">
          {j.last.files.map((f) => f.name.endsWith(".png") ? <figure key={f.name}><a href={f.url} target="_blank" rel="noreferrer"><img src={f.url} alt={f.name} /></a><figcaption className="small">{f.name}</figcaption></figure>
            : /\.(mp4|webm)$/.test(f.name) ? <figure key={f.name}><video src={f.url} controls /><figcaption className="small">{f.name}</figcaption></figure>
            : <a key={f.name} className="btn btn-sm" href={f.url} target="_blank" rel="noreferrer">{f.name}</a>)}
        </div>}
        {j.last?.run && <p className="small" style={{ margin: "10px 0 0" }}><a href={`#run/${j.last.run}`}>Open the full run page</a>{j.last.flow_run ? <> · <a href={`#flowrun/${j.last.flow_run}`}>flow run steps and logs</a></> : null}</p>}
      </div>}

      {tab === "Run History" && <div className="glass card"><div className="table-wrap"><table>
        <thead><tr><th>When</th><th>Result</th><th>Took</th><th>{kind === "test" ? "Target" : "Version"}</th><th>Evidence</th></tr></thead>
        <tbody>{j.history.map((h, i) => { const w = word(h.result); return (
          <tr key={i}><td className="small">{dayTime(h.at)}</td><td><Badge c={w[0]} i={w[1]}>{w[2]}</Badge>{h.trial ? <span className="muted small"> trial</span> : null}</td><td className="small">{secs(h.duration_s)}</td>
            <td className="small mono">{kind === "test" ? h.target : `v${h.version}`}</td>
            <td className="small">{h.run ? <a href={`#run/${h.run}`}>run</a> : "—"}{h.flow_run ? <> · <a href={`#flowrun/${h.flow_run}`}>steps</a></> : null}</td></tr>); })}</tbody>
      </table></div>{!j.history.length && <p className="small muted">No runs yet.</p>}</div>}

      {tab === "Configuration" && <div className="glass card">
        <h2>Configuration<span className="sub">{j.config.editable ? "editable: Edit opens the builder" : "built-in rule: duplicate it to change it"}</span></h2>
        <dl className="small kv">{Object.entries(j.config).filter(([k]) => k !== "editable").map(([k, v]) => (
          <div key={k}><dt className="muted">{k.replace(/_/g, " ")}</dt><dd className="mono">{Array.isArray(v) ? v.map((x) => (typeof x === "object" ? JSON.stringify(x) : String(x))).join(", ") || "—" : String(v ?? "—")}</dd></div>))}</dl>
      </div>}
    </section>
  );
}
