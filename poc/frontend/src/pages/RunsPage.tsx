import { Fragment, useEffect, useMemo, useState } from "react";
import { getJSON } from "../api/client";
import { LiveSessions } from "../components/LiveSessions";
import type { MonitorRun, Overview, Run, Source } from "../api/types";
import { Badge, ResultBadge, SourceBadge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { JobControl, runWord } from "../components/JobControl";
import { PAGE, SOURCE } from "../constants/labels";
import { dayTime } from "../utils/format";

const took = (r: MonitorRun) => r.started_at && r.ended_at ? `${Math.round((+new Date(r.ended_at) - +new Date(r.started_at)) / 1000)} s` : "—";
const counts = (r: MonitorRun) => {
  const items = r.results.items ?? [];
  if (!items.length) return `${r.definition.items?.length ?? 0} items`;
  const n = (s: string) => items.filter((i) => i.state === s).length;
  return [[n("PASSED"), "passed"], [n("FAILED"), "failed"], [n("ERROR"), "could not run"], [n("BLOCKED"), "blocked"],
    [n("ABORTED"), "aborted"], [n("CANCELLED"), "cancelled"]].filter(([k]) => k).map(([k, w]) => `${k} ${w}`).join(" · ") || `${items.length} items`;
};

type Entry = { at: string; check: Run } | { at: string; group: MonitorRun; checks: Run[] };

/** History (D-111): History and Monitor runs on one screen. Grouped: each monitor run is one row that opens to its
 * checks; checks started outside a monitor run (terminal, cron, sweep batch, fault lab) are rows of their own.
 * Ungrouped: one row per check, as before. Check rows: GET /api/overview; groups: GET /api/projects/{p}/monitor-runs. */
export function RunsPage({ ov, project, filter, setFilter }: { ov: Overview; project: string; filter: string; setFilter: (s: string) => void }) {
  const [res, setRes] = useState("");
  const [src, setSrc] = useState("");
  const [page, setPage] = useState(0);
  const [grouped, setGrouped] = useState(true);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [mruns, setMruns] = useState<MonitorRun[]>([]);
  useEffect(() => {
    const load = () => getJSON<MonitorRun[]>(`/api/projects/${project}/monitor-runs?limit=500`).then(setMruns).catch(() => setMruns([]));
    load();
    const t = window.setInterval(load, 10000);
    return () => clearInterval(t);
  }, [project]);
  // sweep items are one run each: filter them with Source, not one target entry per title
  const names = useMemo(() => [...new Set(ov.runs.filter((r) => r.source !== "sweep").map((r) => r.target))].sort(), [ov.runs]);
  const filtered = !!(filter || res || src);
  const match = (r: Run) => (!filter || r.target === filter) && (!res || r.result === res) && (!src || r.source === src);

  const entries = useMemo<Entry[]>(() => {
    const checks = ov.runs.filter(match);
    if (!grouped) return checks.map((check) => ({ at: check.started_at, check }));
    const owner = new Map<string, number>();
    for (const m of mruns) for (const i of m.results.items ?? []) if (i.run_id) owner.set(i.run_id, m.id);
    const inGroup = new Map<number, Run[]>();
    const out: Entry[] = [];
    for (const c of checks) {
      const g = owner.get(c.id);
      if (g == null) out.push({ at: c.started_at, check: c });
      else inGroup.set(g, [...(inGroup.get(g) ?? []), c]);
    }
    // a group shows when one of its checks matches the filters; unfiltered, every monitor run shows (queued, flow-only, cancelled too)
    for (const m of mruns) if (inGroup.has(m.id) || !filtered) out.push({ at: m.started_at ?? m.created_at, group: m, checks: inGroup.get(m.id) ?? [] });
    return out.sort((a, b) => b.at.localeCompare(a.at));
  }, [ov.runs, mruns, grouped, filter, res, src]);  // eslint-disable-line react-hooks/exhaustive-deps

  const pages = Math.max(1, Math.ceil(entries.length / PAGE));
  const p = Math.min(page, pages - 1);
  useEffect(() => setPage(0), [filter, res, src, grouped]);
  const flip = (id: number) => { const n = new Set(open); if (n.has(id)) n.delete(id); else n.add(id); setOpen(n); };
  const nChecks = entries.reduce((k, e) => k + ("check" in e ? 1 : e.checks.length), 0);
  const nGroups = entries.filter((e) => "group" in e).length;

  const CheckRow = ({ r, inner }: { r: Run; inner?: boolean }) => (
    <tr className={`click${inner ? " sub-row" : ""}`} tabIndex={0} onClick={() => (location.hash = `run/${r.id}`)} onKeyDown={(e) => e.key === "Enter" && (location.hash = `run/${r.id}`)}>
      <td className="num" title={r.started_at}>{inner && <span className="sub-mark" aria-hidden="true">↳ </span>}{dayTime(r.started_at)}</td>
      <td><SourceBadge s={r.source} /></td>
      <td><b>{r.title}</b>{r.title !== r.target && <div className="small muted mono">{r.target}</div>}</td>
      <td><ResultBadge r={r.result} /></td>
      <td>{r.summary}</td>
      <td className="num">{r.duration_s != null ? `${Math.round(r.duration_s)} s` : "—"}</td>
      <td>{r.label ? <Badge c="b-info" i="i-check">{r.label === "false" ? "False alarm" : r.label === "real" ? "Real" : "Not sure"}</Badge> : <span className="muted">—</span>}</td>
    </tr>
  );

  return (
    <section className="view on" aria-labelledby="h-runs">
      <div className="page-head"><div><h1 id="h-runs">History</h1><p>Everything that already ran, newest first. <b>Run #</b> = a run you started (Run now or a schedule): press "Show checks" to see each channel or title it played. <b>Check</b> = one channel or title played on aha; <b>Title check</b> = one title played by a title check (the Movies / Shows / Trailers batch). Only checks on aha count toward failures and incidents; test streams and fault tests do not.</p></div></div>
      <LiveSessions project={project} />
      <div className="glass card" data-spec="History · GET /api/overview → runs + GET /api/projects/{p}/monitor-runs">
        <div className="filters">
          <label className="check"><input type="checkbox" checked={grouped} onChange={(e) => setGrouped(e.target.checked)} />Group by run</label>
            {grouped && nGroups > 0 && <span style={{ display: "inline-flex", gap: 4 }}>
              <button type="button" className="btn btn-sm" onClick={() => setOpen(new Set(entries.flatMap((e) => ("group" in e ? [e.group.id] : []))))}>▾ Expand all</button>
              <button type="button" className="btn btn-sm" onClick={() => setOpen(new Set())}>▸ Collapse all</button></span>}
          <label className="sr-only" htmlFor="fSource">Source</label>
          <select id="fSource" value={src} onChange={(e) => setSrc(e.target.value)}>
            <option value="">All sources</option>
            {(Object.keys(SOURCE) as Source[]).map((s) => <option key={s} value={s}>{SOURCE[s][2]}</option>)}
          </select>
          <label className="sr-only" htmlFor="fTarget">Target</label>
          <select id="fTarget" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All targets</option>
            {names.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <label className="sr-only" htmlFor="fResult">Result</label>
          <select id="fResult" value={res} onChange={(e) => setRes(e.target.value)}>
            <option value="">All results</option>
            {["PASS", "WARN", "FAIL", "NOT_AVAILABLE", "BLOCKED", "MONITOR_ERROR"].map((r) => <option key={r} value={r}>{r === "NOT_AVAILABLE" ? "NOT AVAILABLE" : r}</option>)}
          </select>
          <span className="muted small">{grouped ? `${nGroups} runs · ` : ""}{nChecks} checks</span>
          {pages > 1 && (
            <span style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
              <button className="btn btn-sm" disabled={p === 0} onClick={() => setPage(p - 1)} aria-label="Newer"><Icon id="i-left" /></button>
              <span className="small muted num">page {p + 1} of {pages}</span>
              <button className="btn btn-sm" disabled={p >= pages - 1} onClick={() => setPage(p + 1)} aria-label="Older"><span style={{ display: "inline-flex", transform: "rotate(180deg)" }}><Icon id="i-left" /></span></button>
            </span>
          )}
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Time (IST)</th><th>Source</th><th>Title</th><th>Result</th><th>What happened</th><th>Duration</th><th>Label</th></tr></thead>
            <tbody>
              {entries.slice(p * PAGE, (p + 1) * PAGE).map((e) => {
                if ("check" in e) return <CheckRow key={e.check.id} r={e.check} />;
                const m = e.group, on = open.has(m.id), w = runWord(m.state, m.job_cancel);
                return (
                  <Fragment key={`m${m.id}`}>
                    <tr className="click group-row" tabIndex={0} aria-expanded={on} onClick={() => flip(m.id)} onKeyDown={(k) => k.key === "Enter" && flip(m.id)}>
                      <td className="num"><button type="button" className="btn btn-sm toggle" aria-label={`${on ? "Hide" : "Show"} the checks of run ${m.id}`}
                        disabled={!e.checks.length && !(m.results.items?.length)} onClick={(k) => { k.stopPropagation(); flip(m.id); }}>{!e.checks.length ? "No checks" : `${on ? "▾ Hide" : "▸ Show"} ${e.checks.length} check${e.checks.length === 1 ? "" : "s"}`}</button>
                        <div className="small" style={{ marginTop: 4 }}>{dayTime(m.started_at ?? m.created_at)}</div></td>
                      <td><Badge c="b-info" i="i-list">Run #{m.id}</Badge></td>
                      <td><b>{m.name}</b><div className="small muted">{counts(m)}</div></td>
                      <td><Badge c={w[0]} i={w[1]}>{w[2]}</Badge></td>
                      <td className="small">{e.checks.length} check{e.checks.length === 1 ? "" : "s"}{filtered && e.checks.length < (m.results.items?.length ?? 0) ? " match the filters" : ""} · <a href={`#monitorrun/${m.id}`} onClick={(k) => k.stopPropagation()}>Open run</a></td>
                      <td className="num">{took(m)}</td>
                      <td onClick={(k) => k.stopPropagation()}><JobControl job={m.job_id} state={m.state} aborting={m.job_cancel} /></td>
                    </tr>
                    {on && (e.checks.length ? e.checks.map((c) => <CheckRow key={c.id} r={c} inner />)
                      : <tr className="sub-row"><td colSpan={7} className="small muted">↳ No playback checks in this run (queued, cancelled, or flows only): <a href={`#monitorrun/${m.id}`}>open the run</a> for its items.</td></tr>)}
                  </Fragment>
                );
              })}
              {!entries.length && <tr><td colSpan={7} className="muted">{ov.runs.length || mruns.length ? "Nothing matches these filters." : "No runs yet: start one on Run."}</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
