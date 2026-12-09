import { useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Project } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { MonitorEditor } from "../components/MonitorEditor";
import { SWEEP_RES, TYPE_NAME } from "../constants/labels";
import { useMonitorOptions } from "../hooks/useMonitors";
import { ago, dayTime } from "../utils/format";

interface Title {
  id: string; type: string; title: string; access: string | null; section: string | null; path: string | null;
  first_seen: string; last_seen: string; removed_at: string | null; new: boolean | null; children: number;
}
interface Refresh { source: string; started_at: string; state: string; total: number | null; added: number | null; removed: number | null }
type Catalogue = { has_catalogue: false } | {
  has_catalogue: true; last_refresh: Refresh | null; total: number; page: number; page_size: number; items: Title[];
  counts: Record<string, number>; removed: number; parent: { id: string; type: string; title: string } | null;
};

const TABS: [string, string][] = [["live", "Live"], ["movie", "Movies"], ["shows", "Shows"], ["trailer", "Trailers"], ["short", "Shorts"], ["other", "Other"]];
const ACCESS: [string, string][] = [["", "All"], ["free", "Free"], ["Guest", "Guest"], ["Subscribed", "Subscribed"], ["Authorized", "Authorized"]];

/** Catalogue (D-103): every title of the project's platform, from the database. Tabs by type with counts, search,
 * access and New / Removed filters, pages of 50; shows open into seasons, seasons into episodes. Read only: "Get
 * latest" (re-reading the lists from the platform) is not built yet. */
const PLAYABLE = ["live", "movie", "tvEpisode", "trailer", "shortVideo", "microDrama"];  // monitor/titles.py PLAYABLE

export function TitlesPage({ project, current, toast }: { project: string; current?: Project; toast: (m: string) => void }) {
  const opts = useMonitorOptions(project);
  const [sel, setSel] = useState(new Set<string>());
  const [busy, setBusy] = useState(false);
  const [sched, setSched] = useState(false);
  const [getting, setGetting] = useState<number | null>(null);  // the Get latest job that waits or runs
  const [reload, setReload] = useState(0);  // the schedule window for the ticked titles
  const [tab, setTab] = useState("movie");
  const [q, setQ] = useState("");
  const [typed, setTyped] = useState("");
  const [access, setAccess] = useState("");
  const [onlyNew, setOnlyNew] = useState(false);
  const [removed, setRemoved] = useState(false);
  const [path, setPath] = useState<{ id: string; title: string }[]>([]);  // opened show > season
  const [page, setPage] = useState(0);
  const [data, setData] = useState<Catalogue | null>(null);
  const [err, setErr] = useState("");
  // each title's latest title-check result (runs/sweep results): the "Last check" column and the summary line
  const [checks, setChecks] = useState<{ total: number; checked: number; counts: Record<string, number>; byId: Record<string, { result: keyof typeof SWEEP_RES; at: string; run: string | null; reason: string }> } | null>(null);
  useEffect(() => {
    getJSON<{ total: number; checked: number; counts: Record<string, number>; items: { id: string; result: keyof typeof SWEEP_RES; at: string; run: string | null; reason: string }[] }>("/api/sweep")
      .then((r) => setChecks({ total: r.total, checked: r.checked, counts: Object.values(r.counts as unknown as Record<string, Record<string, number>>).reduce<Record<string, number>>((a, byRes) => { for (const [k, n] of Object.entries(byRes)) a[k] = (a[k] ?? 0) + n; return a; }, {}), byId: Object.fromEntries(r.items.map((x) => [String(x.id), x])) })).catch(() => setChecks(null));
  }, [project]);
  const parent = path[path.length - 1]?.id;
  const max = opts?.titles?.max ?? 50;
  /** Play these titles once now, one at a time, every built test that applies (the project's "Run now" monitor). */
  const run = (ids: string[]) => {
    const tests = built;
    setBusy(true);
    sendJSON<{ run: number }>("POST", `/api/projects/${project}/run-now`, { name: "Run now", mode: "once",
      items: ids.map((id) => ({ kind: "title", id, tests, on_fail: "continue" })) })
      .then((r) => { toast(`Run #${r.run} queued: ${ids.length} title${ids.length === 1 ? "" : "s"}, one at a time · see Run`); setSel(new Set()); })
      .catch((e: Error) => toast(`Not started: ${e.message}`)).finally(() => setBusy(false));
  };
  const built = opts?.tests.filter((t) => t.status === "built").map((t) => t.id) ?? [];
  const flipSel = (id: string) => { const n = new Set(sel); if (n.has(id)) n.delete(id); else if (n.size < max) n.add(id); setSel(n); };

  useEffect(() => { const t = window.setTimeout(() => setQ(typed), 300); return () => clearTimeout(t); }, [typed]);
  useEffect(() => setPage(0), [tab, q, access, onlyNew, removed, parent]);
  useEffect(() => {
    let live = true;
    const p = new URLSearchParams({ tab, q, access, new: String(onlyNew), removed: String(removed), page: String(page), ...(parent ? { parent } : {}) });
    getJSON<Catalogue>(`/api/projects/${project}/catalogue?${p}`).then((d) => { if (live) { setData(d); setErr(""); } })
      .catch((e: Error) => live && setErr(e.message));
    return () => { live = false; };
  }, [project, tab, q, access, onlyNew, removed, page, parent, reload]);
  useEffect(() => {  // opened while a Get latest waits or runs (a reload, another tab): follow that one, no second press
    getJSON<{ id: number; kind: string; state: string; args: { project?: string } }[]>("/api/jobs").then((jobs) => {
      const j = jobs.find((x) => x.kind === "catalogue" && x.args?.project === project && (x.state === "queued" || x.state === "running"));
      if (j) setGetting(j.id);
    }).catch(() => undefined);
  }, [project]);
  const getLatest = () => {
    sendJSON<{ job: number }>("POST", `/api/projects/${project}/catalogue/refresh`)
      .then((r) => { setGetting(r.job); toast("Get latest queued: it reads the lists one request at a time (a few minutes); see Run > History"); })
      .catch((e: Error) => toast(`Not started: ${e.message}`));
  };
  useEffect(() => {  // while getting: follow the job every 5 s; when it ends, reload and say how it went
    if (!getting) return;
    const t = window.setInterval(() => {
      getJSON<{ id: number; state: string; exit_code: number | null; note: string | null }[]>("/api/jobs").then((jobs) => {
        const j = jobs.find((x) => x.id === getting);
        if (!j || j.state === "queued" || j.state === "running") return;
        setGetting(null); setReload((n) => n + 1);
        toast(j.state === "done" && j.exit_code === 0 ? "Get latest finished: the list is up to date"
          : `Get latest did not load anything${j.note ? ` (${j.note})` : ""}: the reason is in its log (Run > History)`);
      }).catch(() => undefined);
    }, 5000);
    return () => clearInterval(t);
  }, [getting]);  // eslint-disable-line react-hooks/exhaustive-deps

  if (data && !data.has_catalogue) return (
    <section className="view on"><div className="page-head"><div><h1>Catalogue</h1></div></div>
      <div className="glass card"><p className="small muted" style={{ margin: 0 }}>{current?.name ?? project} has no platform catalogue. Only a project with a platform target that lists its titles has one (aha).</p></div></section>);
  const c = data && data.has_catalogue ? data : null;
  const last = c?.last_refresh;
  const pages = c ? Math.max(1, Math.ceil(c.total / c.page_size)) : 1;

  return (
    <section className="view on" aria-labelledby="h-cat">
      <div className="page-head">
        <div><h1 id="h-cat">Catalogue · {current?.name ?? project}</h1>
          <p>Every title the platform lists, kept in the database. New titles are marked New; titles that disappear are kept and marked Removed.</p></div>
        <div className="actions">
          <span className="small muted">{last ? `Last updated ${ago(last.started_at)} (${last.source === "file" ? "from the 23 Nov list" : `Get latest: ${last.added ?? 0} new, ${last.removed ?? 0} removed`})` : "Loading…"}</span>
          <button className="btn" style={{ whiteSpace: "nowrap" }} disabled={getting !== null} onClick={getLatest}
            title="Reads the platform's current title lists (no playback, one request at a time): new titles are marked New, missing ones Removed"><Icon id="i-refresh" />{getting ? "Getting the latest…" : "Get latest"}</button>
        </div>
      </div>

      {checks && <p className="small" style={{ margin: "0 0 10px" }}><b>{checks.checked}</b> of {checks.total} titles checked · {(["PASS", "FAIL", "NOT_AVAILABLE", "ERROR"] as const).map((k) => `${checks.counts[k] ?? 0} ${SWEEP_RES[k][2].toLowerCase()}`).join(" · ")}
        <span className="muted"> · each title's latest result is in the Last check column (click it for that check)</span></p>}
      <div className="glass card">
        {!path.length && <div className="tabs" role="tablist" aria-label="Type" style={{ marginBottom: 10 }}>
          {TABS.map(([id, label]) => (
            <button key={id} role="tab" aria-selected={tab === id} className={`btn btn-sm${tab === id ? " on" : ""}`} onClick={() => setTab(id)}>
              {label} <span className="muted">{c?.counts[id] ?? "…"}</span></button>))}
        </div>}
        {path.length > 0 && <p className="small" style={{ margin: "0 0 10px", display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
          <button className="btn btn-sm" onClick={() => setPath(path.slice(0, -1))}><Icon id="i-left" />Back</button>
          <a href="#content" onClick={(e) => { e.preventDefault(); setPath([]); }}>Shows</a>
          {path.map((p) => <span key={p.id}>› <b>{p.title}</b></span>)}
        </p>}
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
          <input type="search" placeholder="Search titles…" value={typed} onChange={(e) => setTyped(e.target.value)} maxLength={100} aria-label="Search titles" style={{ minWidth: 240 }} />
          <label className="small">Access <select value={access} onChange={(e) => setAccess(e.target.value)}>
            {ACCESS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          <label className="check small"><input type="checkbox" checked={onlyNew} onChange={(e) => setOnlyNew(e.target.checked)} />New only</label>
          <label className="check small"><input type="checkbox" checked={removed} onChange={(e) => setRemoved(e.target.checked)} />Removed{c ? ` (${c.removed})` : ""}</label>
          <button className="btn btn-primary btn-sm" disabled={busy || !sel.size || !opts} onClick={() => run([...sel])}
            title={`Plays the ticked titles once, one at a time (at most ${max})`}><Icon id="i-play" />Run {sel.size || ""} selected</button>
          <button className="btn btn-sm" disabled={!sel.size || !opts} onClick={() => setSched(true)}
            title="Play the ticked titles on a timer (every N min, daily, ...): choose when, then save"><Icon id="i-clock" />Schedule {sel.size || ""} selected</button>
          {sel.size > 0 && <button className="btn btn-sm" onClick={() => setSel(new Set())}>Clear</button>}
          <span className="small muted" style={{ marginLeft: "auto" }}>{c ? `${c.total} title${c.total === 1 ? "" : "s"}` : ""}</span>
        </div>
        {err && <p className="notice" role="alert">{err}</p>}
        <div className="table-wrap"><table>
          <thead><tr><th aria-label="Pick"></th><th>Title</th><th>Type</th><th>Access</th><th>Last check</th><th>Seen</th><th aria-label="Run"></th></tr></thead>
          <tbody>
            {c?.items.map((t) => (
              <tr key={t.id}>
                <td>{PLAYABLE.includes(t.type) && !t.removed_at && <input type="checkbox" aria-label={`Pick ${t.title}`} checked={sel.has(t.id)} onChange={() => flipSel(t.id)} />}</td>
                <td>{t.children > 0 ? <a href="#content" onClick={(e) => { e.preventDefault(); setPath([...path, { id: t.id, title: t.title }]); }}>{t.title} <span className="small muted">· {t.children} inside</span></a> : t.title}</td>
                <td className="small">{TYPE_NAME[t.type] ?? t.type}</td>
                <td className="small">{t.access ?? "Free"}</td>
                <td className="small">{(() => { const k = checks?.byId[t.id]; if (!k) return PLAYABLE.includes(t.type) ? <span className="muted">never checked</span> : <span className="muted">—</span>;
                  const [c, i, w] = SWEEP_RES[k.result] ?? ["b-idle", "i-minus", k.result];
                  return <span title={k.reason}>{k.run ? <a href={`#run/${k.run}`}><Badge c={c} i={i}>{w}</Badge></a> : <Badge c={c} i={i}>{w}</Badge>} <span className="muted">{dayTime(k.at)}</span></span>; })()}</td>
                <td className="small">{t.removed_at ? <Badge c="b-warn" i="i-x">Removed {dayTime(t.removed_at)}</Badge>
                  : t.new ? <Badge c="b-info" i="i-check">New</Badge> : <span className="muted">{dayTime(t.last_seen)}</span>}</td>
                <td>{PLAYABLE.includes(t.type) && !t.removed_at
                  ? <button className="btn btn-sm" disabled={busy || !opts} onClick={() => run([t.id])} title="Play this title once now"><Icon id="i-play" />Run</button>
                  : t.children > 0 ? <span className="small muted">open to run</span> : null}</td>
              </tr>))}
            {c && !c.items.length && <tr><td colSpan={7} className="muted">Nothing matches.</td></tr>}
          </tbody>
        </table></div>
        {pages > 1 && <p className="small" style={{ margin: "10px 0 0", display: "flex", gap: 8, alignItems: "center" }}>
          <button className="btn btn-sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
          Page {page + 1} of {pages}
          <button className="btn btn-sm" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</button></p>}
      </div>
      {sched && opts && <MonitorEditor project={project} opts={opts} mon={null} preset={{ tests: built, flows: [], titles: [...sel] }}
        onClose={() => setSched(false)} onSaved={(m) => {
          setSched(false);
          setSel(new Set());
          (m.mode === "once" ? Promise.resolve() : sendJSON("POST", `/api/monitors/${m.id}/state`, { state: "running" }))  // as on Run: a new schedule starts
            .then(() => toast(`Saved${m.mode === "once" ? "" : " and started"} ${m.name} · see Schedules`)).catch((e: Error) => toast(`Saved ${m.name}, not started: ${e.message}`));
        }} />}
    </section>
  );
}
