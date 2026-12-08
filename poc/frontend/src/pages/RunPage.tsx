import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { Content, Project, Status } from "../api/types";
import { Badge } from "../components/Badge";
import { JobControl, runWord } from "../components/JobControl";
import { ContentPicker } from "../components/ContentPicker";
import { ITEM_STATE, Monitors } from "../components/Monitors";
import { useMonitorOptions, useMonitors } from "../hooks/useMonitors";
import { dayTime } from "../utils/format";
import { SWEEP_RES, TYPE_NAME } from "../constants/labels";

const flip = (s: Set<string>, v: string) => { const n = new Set(s); if (n.has(v)) n.delete(v); else n.add(v); return n; };
const secs = (s?: number | null) => (s == null ? "—" : s >= 60 ? `${Math.floor(s / 60)} m ${Math.round(s % 60)} s` : `${s} s`);

/** What each type box runs (D-102). Live: the project's live channels. The rest: one catalogue batch of only those
 * types (catalogue projects only); a project's own video streams (test streams) count as Movies. */
const TYPES: [string, string, string[]][] = [
  ["live", "Live channels", []], ["movie", "Movies", ["movie"]], ["shows", "Shows (series)", ["tvEpisode"]],
  ["trailer", "Trailers", ["trailer"]], ["short", "Short videos", ["shortVideo"]], ["other", "Other (micro-dramas, stories)", ["microDrama", "story"]],
];

type Done = Record<string, { result: keyof typeof SWEEP_RES; at: string }>;

/** The titles a catalogue batch would play, in the sweep's own order (monitor/sweep.py order + to_check): interleaved
 * by type; "not checked yet" = no result or ERROR; "all" = never checked first, then the oldest check. Collapsible. */
function TitleQueue({ project, kinds, again, onCount }: { project: string; kinds: string[]; again: boolean; onCount: (n: number) => void }) {
  const [cat, setCat] = useState<Content | null>(null);
  const [done, setDone] = useState<Done | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    getJSON<Content>(`/api/projects/${project}/content`).then(setCat).catch(() => setCat(null));
    getJSON<{ items: { id: string; result: keyof typeof SWEEP_RES; at: string }[] }>("/api/sweep")
      .then((r) => setDone(Object.fromEntries(r.items.map((x) => [String(x.id), x])))).catch(() => setDone({}));
  }, [project]);
  const queues = kinds.map((k) => (cat?.items ?? []).filter((x) => x.type === k));
  const mixed = Array.from({ length: Math.max(0, ...queues.map((q) => q.length)) }, (_, i) => queues.flatMap((q) => (i < q.length ? [q[i]] : []))).flat();
  const list = !done ? [] : again ? [...mixed].sort((a, b) => (done[a.id]?.at ?? "").localeCompare(done[b.id]?.at ?? ""))
    : mixed.filter((x) => !done[x.id] || done[x.id].result === "ERROR");
  useEffect(() => onCount(list.length), [list.length, onCount]);
  if (!cat || !done) return <p className="small muted" style={{ margin: "8px 0 0" }}>Loading the titles…</p>;
  return (
    <div style={{ marginTop: 8 }}>
      <p className="small" style={{ margin: 0, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <button className="btn btn-sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "▾ Hide list" : "▸ Show list"}</button>
        <b>{list.length}</b> {again ? "titles will be checked again: first the ones never checked, then the ones checked longest ago" : "titles never checked yet (or our monitor could not check them last time)"}
        {list.length > 200 && <span className="muted">· this run checks the first 200 (safety limit), press Run now again for the next ones</span>}
        {list.length === 0 && <span className="muted">· nothing to check</span>}
      </p>
      {open && <ol className="small" style={{ maxHeight: 320, overflow: "auto", margin: "8px 0 0", paddingLeft: 28 }}>
        {list.map((x, i) => { const d = done[x.id]; return (
          <li key={x.id} style={i >= 200 ? { opacity: 0.5 } : undefined}>{x.title} <span className="muted">· {TYPE_NAME[x.type] ?? x.type}
            {d ? ` · last: ${SWEEP_RES[d.result]?.[2] ?? d.result}, ${dayTime(d.at)}` : " · never checked"}{i === 200 ? " · next run starts here" : ""}</span></li>); })}
      </ol>}
    </div>);
}

/** Run (one place to run monitoring): pick content types and channels, then test cases and flows (the Overview
 * section), press Run now and watch each result come in. Every item is checked even when an earlier one fails
 * (on_fail continue); each row keeps its result, time to first frame and time taken. */
export function RunPage({ project, status, toast }: {
  project: string; current?: Project; status: Status | null; setStatus: (s: Status) => void; toast: (m: string) => void;
}) {
  const opts = useMonitorOptions(project);
  const { runs } = useMonitors(project);
  const [types, setTypes] = useState(new Set(["live"]));
  const [chans, setChans] = useState<Set<string> | null>(null);  // null: every shown channel
  const [mode, setMode] = useState<"new" | "all" | "pick">("new");  // not checked yet / all, oldest check first (D-104) / ticked titles
  const [titles, setTitles] = useState(new Set<string>());
  const [count, setCount] = useState(0);  // titles the batch would play (TitleQueue)
  const cat = !!opts?.titles;  // only the project that owns the catalogue has movies, shows and so on
  const shown = (opts?.targets ?? []).filter((t) => (t.live ? types.has("live") : types.has("movie")));
  const pick = chans ?? new Set(shown.map((t) => t.id));
  const chosen = shown.filter((t) => pick.has(t.id)).map((t) => t.id);
  const kinds = cat ? TYPES.filter(([id]) => types.has(id)).flatMap(([, , k]) => k) : [];
  const built = opts?.tests.filter((t) => t.status === "built").map((t) => t.id) ?? [];  // a picked title runs every built test that applies
  const extra = !kinds.length ? [] : mode === "pick"
    ? [...titles].map((id) => ({ kind: "title" as const, id, tests: built, on_fail: "continue" as const }))
    : count ? [{ kind: "sweep" as const, limit: Math.min(200, count), types: kinds, again: mode === "all", on_fail: "continue" as const }] : [];  // Safety 5

  const last = runs[0];
  const rows = last?.results.items ?? [];
  const n = (s: string) => rows.filter((r) => r.state === s).length;

  return (
    <section className="view on" aria-labelledby="h-run">
      <div className="page-head">
        <div><h1 id="h-run">Run</h1>
          <p>Tick what to check, pick test cases, press Run now. Test streams play up to 4 at once, each in its own Chrome; aha plays one at a time. A failed or slow item is logged and the run goes on.</p></div>
      </div>

      {/* highlighted: the main choice on this screen */}
      <div className="glass card" style={{ marginBottom: 14, border: "2px solid var(--cornflower)", background: "rgba(106,166,218,.10)", boxShadow: "0 0 0 4px rgba(106,166,218,.15)" }}>
        <h2>1. What to check<span className="sub">only the ticked types run</span></h2>
        {!opts ? <p className="small muted">Loading…</p> : <>
          <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
            {TYPES.map(([id, label]) => {
              const off = id !== "live" && id !== "movie" && !cat;
              return (
                <label key={id} className="check" title={off ? "This project has no catalogue" : undefined} style={off ? { opacity: 0.5 } : undefined}>
                  <input type="checkbox" disabled={off} checked={types.has(id) && !off} onChange={() => { setTypes(flip(types, id)); setChans(null); }} />{label}
                </label>);
            })}
          </div>
          {kinds.length > 0 && (<div style={{ margin: "10px 0 0" }}>
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }} role="radiogroup" aria-label="Which titles">
              {([["new", "Only titles not checked yet"], ["all", "All titles (check again)"], ["pick", "Pick titles"]] as const).map(([v, l]) => (
                <label key={v} className="check"><input type="radio" name="which" checked={mode === v} onChange={() => setMode(v)} />{l}</label>))}
            </div>
            {mode === "pick" ? <div style={{ marginTop: 8 }}>
              <p className="small muted" style={{ margin: "0 0 6px" }}>{titles.size} picked (at most {opts.titles?.max ?? 50}). Search or use the type tabs; for a show, add its episodes. Each picked title runs once.</p>
              <ContentPicker key={[...types].sort().join()} project={project} picked={titles} setPicked={setTitles} max={opts.titles?.max ?? 50}
                tab0={(() => { const on = TYPES.filter(([id]) => id !== "live" && types.has(id)).map(([id]) => id); return on.length === 1 ? { movie: "movie", shows: "series", trailer: "trailer", short: "short", other: "other" }[on[0]] : undefined; })()} />
            </div> : <TitleQueue key={`${mode}-${kinds.join()}`} project={project} kinds={kinds} again={mode === "all"} onCount={setCount} />}</div>)}
          {shown.length > 0 && <>
          <h3 className="small" style={{ margin: "14px 0 6px" }}>Channels and streams<span className="muted"> · {chosen.length} of {shown.length} chosen</span>
            {shown.length > 0 && <><button className="btn btn-sm" style={{ marginLeft: 8 }} onClick={() => setChans(null)}>All</button>
              <button className="btn btn-sm" style={{ marginLeft: 4 }} onClick={() => setChans(new Set())}>None</button></>}</h3>
          <div style={{ display: "flex", gap: 14, flexWrap: "wrap" }}>
            {shown.map((t) => (
              <label key={t.id} className="check">
                <input type="checkbox" checked={pick.has(t.id)} onChange={() => setChans(flip(pick, t.id))} />
                {t.title ?? t.id} <span className="small muted">({t.live ? "live" : "video"})</span>
              </label>))}
          </div>
          </>}
          {shown.length > 0 && kinds.length > 0 && <p className="small muted" style={{ margin: "8px 0 0" }}>Channels run the test cases picked below; the titles use the catalogue checks.</p>}
        </>}
      </div>

      <Monitors key={project} project={project} status={status} toast={toast} targets={chosen} extra={extra} part="run" />

      <div className="glass card" style={{ marginBottom: 14 }} aria-live="polite">
        <h2>Latest run, channel by channel{last && <span className="sub">run #{last.id} · {last.name} · {dayTime(last.created_at)}</span>}</h2>
        {!last ? <p className="small muted">No run yet. Pick channels above and press Run.</p> : <>
          <p className="small" style={{ margin: "0 0 8px", display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <b>{runWord(last.state, last.job_cancel)[2]}</b>
            · {rows.length} items · {n("PASSED")} passed · {n("FAILED")} failed · {n("ERROR")} could not run
            {n("QUEUED") + n("RUNNING") > 0 && ` · ${n("QUEUED") + n("RUNNING")} still to go`}
            {n("RUNNING") > 0 && <b>{` · ${n("RUNNING")} Chrome${n("RUNNING") === 1 ? "" : "s"} playing now`}</b>}
            <JobControl job={last.job_id} state={last.state} aborting={last.job_cancel} toast={toast} />
            <a href={`#monitorrun/${last.id}`}>Full details</a>
          </p>
          <table className="tbl">
            <thead><tr><th>#</th><th>Channel / title / flow</th><th>Result</th><th>Started</th><th>First frame</th><th>Took</th><th>Why</th></tr></thead>
            <tbody>{rows.map((r) => {
              const [c, i, w] = ITEM_STATE[r.state] ?? ["b-idle", "i-minus", r.state];
              const it = r.item as { target?: string; flow?: number; id?: string };
              const name = r.name ?? r.title ?? it.target ?? (it.flow != null ? `flow ${it.flow}` : it.id ? `title ${it.id}` : r.kind);
              return (
                <tr key={r.n}>
                  <td className="mono">{r.n}</td>
                  <td>{r.run_id ? <a href={`#run/${r.run_id}`}>{name}</a> : name}{r.chrome && <span className="small muted"> · Chrome {r.chrome}</span>}</td>
                  <td><Badge c={c} i={i}>{w}</Badge></td>
                  <td className="mono">{r.at ?? "—"}</td>
                  <td className="mono">{secs(r.start_s)}</td>
                  <td className="mono">{secs(r.took_s)}</td>
                  <td className="small muted">{r.progress && <div style={{ color: "inherit" }}><b>{r.progress.done} of {r.progress.done + r.progress.left} done · {r.progress.left} left</b>
                    {` · ${r.progress.passed} played fine · ${r.progress.failed} failed · ${r.progress.errors} could not check`}{r.progress.now && r.state === "RUNNING" ? ` · now: ${r.progress.now}` : ""}</div>}
                    {r.note || (r.progress ? "" : "—")}</td>
                </tr>);
            })}</tbody>
          </table>
        </>}
      </div>
    </section>
  );
}
