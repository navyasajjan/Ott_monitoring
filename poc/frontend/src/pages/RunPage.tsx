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

/** Run step 1's "Select all" kinds -> the catalogue types a batch plays, and their words on the chip. */
const KIND_TYPES: Record<string, string[]> = { movie: ["movie"], shows: ["tvEpisode"], trailer: ["trailer"], other: ["shortVideo", "microDrama", "story"] };
const KIND_WORD: Record<string, string> = { movie: "movies", shows: "show episodes", trailer: "trailers", other: "shorts and other" };

/** The ticked boxes in plain words, instead of "titles": "trailers", "movies and trailers"; four or more = "videos". */
const NOUN: Record<string, string> = { movie: "movies", shows: "show episodes", trailer: "trailers", short: "short videos", other: "micro-dramas and stories" };
const nounOf = (ids: string[]) => { const w = ids.map((id) => NOUN[id]).filter(Boolean);
  return !w.length ? "videos" : w.length > 3 ? "videos" : w.length === 1 ? w[0] : `${w.slice(0, -1).join(", ")} and ${w[w.length - 1]}`; };

/** The titles a catalogue batch would play, in the sweep's own order (monitor/sweep.py order + to_check): interleaved
 * by type; "not checked yet" = no result or ERROR; "all" = never checked first, then the oldest check. Collapsible. */
function TitleQueue({ project, kinds, again, onCount, noun }: { project: string; kinds: string[]; again: boolean; onCount: (n: number) => void; noun: string }) {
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
  if (!cat || !done) return <p className="small muted" style={{ margin: "8px 0 0" }}>Loading the {noun}…</p>;
  return (
    <div style={{ marginTop: 8 }}>
      <p className="small" style={{ margin: 0, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <button className="btn btn-sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "▾ Hide list" : "▸ Show list"}</button>
        <b>{list.length}</b> {again ? `${noun} will be checked again: first the ones never checked, then the ones checked longest ago` : `${noun} never checked yet (or our monitor could not check them last time)`}
        {list.length > 200 && <span className="muted">· this run checks the first 200 {noun} (safety limit), press Run now again for the next ones</span>}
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
  const how = "full" as "quick" | "full";  // one kind of run on this screen (user 2026-12-09); the quick batch (D-125) is hidden, its code kept
  const [types, setTypes] = useState(new Set(["movie"]));  // Does it play?: which kinds of titles
  const [chans, setChans] = useState<Set<string> | null>(null);  // Full test: null = every channel / stream
  const [mode, setMode] = useState<"new" | "all">("new");  // never checked yet / all, oldest check first (D-104)
  const [titles, setTitles] = useState(new Set<string>());  // Full test: picked movies / shows
  const [names, setNames] = useState<Record<string, string>>({});  // picked titles' names for their chips
  const [seeded, setSeeded] = useState(false);  // live TV ticked once, when the list first loads
  const [liveIds, setLiveIds] = useState<string[]>([]);  // the catalogue's live channels (ticked one by one)
  const [allKinds, setAllKinds] = useState(new Set<string>());  // "Select all Movies" etc. bigger than 50: the whole kind, 200 per run
  const [count, setCount] = useState(0);  // titles the batch would play (TitleQueue)
  const cat = !!opts?.titles;  // only the project that owns the catalogue has movies, shows and so on
  const quick = how === "quick" && cat;
  const shown = opts?.targets ?? [];
  const pick = chans ?? new Set(shown.filter((t) => t.live).map((t) => t.id));  // by default the live channels
  const chosen = quick || cat ? [] : shown.filter((t) => pick.has(t.id)).map((t) => t.id);  // aha: live TV is ticked in the list
  const kinds = quick ? TYPES.filter(([id]) => id !== "live" && types.has(id)).flatMap(([, , k]) => k) : [];
  const noun = nounOf(TYPES.filter(([id]) => id !== "live" && types.has(id)).map(([id]) => id));
  const extra = quick && kinds.length && count
    ? [{ kind: "sweep" as const, limit: Math.min(200, count), types: kinds, again: mode === "all", on_fail: "continue" as const }]
    : !quick && allKinds.size ? [{ kind: "sweep" as const, limit: 200, on_fail: "continue" as const, again: true,  // Safety 5: 200 per run; never-checked first, then the oldest
        types: [...allKinds].flatMap((k) => KIND_TYPES[k] ?? []) as ("movie" | "tvEpisode" | "trailer" | "shortVideo" | "microDrama" | "story")[] }] : [];

  const last = runs[0];
  const rows = last?.results.items ?? [];
  const n = (s: string) => rows.filter((r) => r.state === s).length;

  return (
    <section className="view on" aria-labelledby="h-run">
      <div className="page-head">
        <div><h1 id="h-run">Run</h1>
          <p>Choose what to play and what to test, then press Run now. Each item plays in turn; a problem is noted and the run carries on.</p></div>
      </div>

      {/* 1. what to play: channels and / or picked titles (one kind of run, user 2026-12-09) */}
      <div className="glass card" style={{ marginBottom: 14, border: "2px solid var(--cornflower)", background: "rgba(106,166,218,.10)", boxShadow: "0 0 0 4px rgba(106,166,218,.15)" }}>
        <h2>1. What to play<span className="sub">{cat ? "tick channels, movies, shows, trailers ... from the tabs" : "tick the channels or streams"}</span></h2>
        {!opts ? <p className="small muted">Loading…</p> : cat ? <>
            {(titles.size > 0 || allKinds.size > 0) && <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 8 }}>
              {[...allKinds].map((k) => (
                <span key={`all-${k}`} className="badge b-ok" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>All {KIND_WORD[k]}
                  <button type="button" aria-label={`Remove all ${KIND_WORD[k]}`} onClick={() => setAllKinds(flip(allKinds, k))}
                    style={{ border: 0, background: "none", cursor: "pointer", padding: 0, marginLeft: 2 }}>✕</button></span>))}
              {[...titles].map((id) => (
                <span key={id} className="badge b-info" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>{names[id] ?? `title ${id}`}
                  <button type="button" aria-label={`Remove ${names[id] ?? id}`} onClick={() => setTitles(flip(titles, id))}
                    style={{ border: 0, background: "none", cursor: "pointer", padding: 0, marginLeft: 2 }}>✕</button></span>))}
            </div>}
            {(() => {  // one button for everything: live TV ticked, every other kind as a whole (200 per run)
              const every = Object.keys(KIND_TYPES).every((k) => allKinds.has(k)) && liveIds.every((id) => titles.has(id));
              return <div style={{ marginBottom: 8 }}>{every
                ? <button type="button" className="btn btn-sm btn-primary" onClick={() => { setAllKinds(new Set()); setTitles(new Set([...titles].filter((id) => !liveIds.includes(id)))); }}>✓ Everything · undo</button>
                : <button type="button" className="btn btn-sm" onClick={() => { setAllKinds(new Set(Object.keys(KIND_TYPES))); setTitles(new Set([...titles, ...liveIds])); }}>Select everything (live TV, movies, shows, trailers, other)</button>}</div>;
            })()}
            {allKinds.size > 0 && <p className="small muted" style={{ margin: "0 0 8px" }}>"All …" plays up to 200 per Run now, never-checked first, with the built-in playback checks (starts, buffering, frozen, black, sound); press Run now again for the next 200. Step 2's tests apply to the ones you tick one by one.</p>}
            <ContentPicker project={project} picked={titles} setPicked={setTitles} max={opts.titles?.max ?? 50} simple allKinds={allKinds} setAllKinds={setAllKinds}
              onLoad={(c) => {
                setNames(Object.fromEntries(c.items.map((x) => [x.id, x.title])));
                setLiveIds(c.items.filter((x) => x.type === "live").map((x) => x.id));
                if (!seeded) { setSeeded(true); setTitles(new Set(c.items.filter((x) => x.type === "live").map((x) => x.id))); }  // live TV ticked by default
              }} />
          </> : <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {shown.map((t) => (
                <label key={t.id} className="check" style={{ fontSize: 16 }}>
                  <input type="checkbox" checked={pick.has(t.id)} onChange={() => setChans(flip(pick, t.id))} />
                  <b>{t.shows ?? t.title ?? t.id}</b> <span className="small muted">· {t.live ? "live channel" : "test video"}</span>
                </label>))}
              {!shown.length && <span className="small muted">No channels in this project.</span>}
            </div>}
      </div>

      <Monitors key={project} project={project} status={status} toast={toast} targets={chosen} extra={extra} part="run" quick={quick} titleIds={quick ? [] : [...titles]} />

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
            {(last.state === "running" || last.state === "queued") && <a href="#live"><span className="live-dot" aria-hidden="true" />Watch it live (log, screenshot, Stop)</a>}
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
