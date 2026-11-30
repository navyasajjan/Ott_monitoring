import { useEffect, useMemo, useState } from "react";
import type { Overview, Source } from "../api/types";
import { Badge, ResultBadge, SourceBadge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { PAGE, SOURCE } from "../constants/labels";
import { dayTime } from "../utils/format";

export function RunsPage({ ov, filter, setFilter }: { ov: Overview; filter: string; setFilter: (s: string) => void }) {
  const [res, setRes] = useState("");
  const [src, setSrc] = useState("");
  const [page, setPage] = useState(0);
  // sweep items are one run each: filter them with Source, not one target entry per title
  const names = useMemo(() => [...new Set(ov.runs.filter((r) => r.source !== "sweep").map((r) => r.target))].sort(), [ov.runs]);
  const rows = ov.runs.filter((r) => (!filter || r.target === filter) && (!res || r.result === res) && (!src || r.source === src));
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const p = Math.min(page, pages - 1);
  useEffect(() => setPage(0), [filter, res, src]);

  return (
    <section className="view on" aria-labelledby="h-runs">
      <div className="page-head"><div><h1 id="h-runs">Runs</h1><p>Every check from every source, newest first. Only Platform and Catalogue sweep runs count toward failures and incidents.</p></div></div>
      <div className="glass card" data-spec="RunsTable · GET /api/overview → runs">
        <div className="filters">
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
          <span className="muted small">{rows.length} runs</span>
          {pages > 1 && (
            <span style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
              <button className="btn btn-sm" disabled={p === 0} onClick={() => setPage(p - 1)} aria-label="Newer runs"><Icon id="i-left" /></button>
              <span className="small muted num">page {p + 1} of {pages}</span>
              <button className="btn btn-sm" disabled={p >= pages - 1} onClick={() => setPage(p + 1)} aria-label="Older runs"><span style={{ display: "inline-flex", transform: "rotate(180deg)" }}><Icon id="i-left" /></span></button>
            </span>
          )}
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Time (IST)</th><th>Source</th><th>Title</th><th>Result</th><th>What happened</th><th>Duration</th><th>Label</th></tr></thead>
            <tbody>
              {rows.slice(p * PAGE, (p + 1) * PAGE).map((r) => (
                <tr key={r.id} className="click" tabIndex={0} onClick={() => (location.hash = `run/${r.id}`)} onKeyDown={(e) => e.key === "Enter" && (location.hash = `run/${r.id}`)}>
                  <td className="num" title={r.started_at}>{dayTime(r.started_at)}</td>
                  <td><SourceBadge s={r.source} /></td>
                  <td><b>{r.title}</b>{r.title !== r.target && <div className="small muted mono">{r.target}</div>}</td>
                  <td><ResultBadge r={r.result} /></td>
                  <td>{r.summary}</td>
                  <td className="num">{r.duration_s != null ? `${Math.round(r.duration_s)} s` : "—"}</td>
                  <td>{r.label ? <Badge c="b-info" i="i-check">{r.label === "false" ? "False alarm" : r.label === "real" ? "Real" : "Not sure"}</Badge> : <span className="muted">—</span>}</td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={7} className="muted">{ov.runs.length ? "No runs match these filters." : "No runs yet: start the monitor with python check.py --no-alert"}</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
