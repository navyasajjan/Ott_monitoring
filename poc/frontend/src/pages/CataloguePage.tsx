import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { Sweep, SweepResult } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { PAGE, SWEEP_RES, TYPE_NAME } from "../constants/labels";
import { dayTime } from "../utils/format";

export function CataloguePage() {
  const [sw, setSw] = useState<Sweep | null>(null);
  const [res, setRes] = useState("");
  const [typ, setTyp] = useState("");
  const [page, setPage] = useState(0);
  useEffect(() => {
    const load = () => getJSON<Sweep>("/api/sweep").then(setSw).catch(() => undefined);
    load();
    const t = window.setInterval(load, 10000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => setPage(0), [res, typ]);
  if (!sw) return <section className="view on"><div className="glass card"><h2>Loading…</h2></div></section>;

  const all = (r: SweepResult) => Object.values(sw.counts).reduce((n, c) => n + (c[r] ?? 0), 0);
  const rows = sw.items.filter((i) => (!res || i.result === res) && (!typ || i.type === typ));
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const p = Math.min(page, pages - 1);

  return (
    <section className="view on" aria-labelledby="h-cat">
      <div className="page-head"><div><h1 id="h-cat">Title results</h1>
        <p>The result of every catalogue title the monitor has played. A title check opens each movie, episode, trailer or short, plays it for {sw.window_s} s, one after another, and notes whether it played fine. Start one on the Run tab: tick Movies, Shows, Trailers, Short videos or Other.</p></div></div>
      <div className="kpis" style={{ marginBottom: 16 }}>
        <div className="kpi glass-strong"><div className="v">{sw.checked}<span className="small muted"> / {sw.total}</span></div><div className="l">Checked</div></div>
        {(["PASS", "FAIL", "NOT_AVAILABLE", "ERROR"] as SweepResult[]).map((r) => (
          <div key={r} className="kpi glass-strong"><div className="v">{all(r)}</div><div className="l">{SWEEP_RES[r][2]}</div></div>
        ))}
      </div>
      <div className="glass card" data-spec="SweepTable · GET /api/sweep">
        <div className="filters">
          <label className="sr-only" htmlFor="sResult">Result</label>
          <select id="sResult" value={res} onChange={(e) => setRes(e.target.value)}>
            <option value="">All results</option>
            {(Object.keys(SWEEP_RES) as SweepResult[]).map((r) => <option key={r} value={r}>{SWEEP_RES[r][2]}</option>)}
          </select>
          <label className="sr-only" htmlFor="sType">Type</label>
          <select id="sType" value={typ} onChange={(e) => setTyp(e.target.value)}>
            <option value="">All types</option>
            {Object.keys(sw.counts).sort().map((t) => <option key={t} value={t}>{TYPE_NAME[t] ?? t}</option>)}
          </select>
          <span className="muted small">{rows.length} items</span>
          {pages > 1 && (
            <span style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
              <button className="btn btn-sm" disabled={p === 0} onClick={() => setPage(p - 1)} aria-label="Previous page"><Icon id="i-left" /></button>
              <span className="small muted num">page {p + 1} of {pages}</span>
              <button className="btn btn-sm" disabled={p >= pages - 1} onClick={() => setPage(p + 1)} aria-label="Next page"><span style={{ display: "inline-flex", transform: "rotate(180deg)" }}><Icon id="i-left" /></span></button>
            </span>
          )}
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Checked (IST)</th><th>Title</th><th>Type</th><th>Result</th><th>Reason</th><th>Evidence</th></tr></thead>
            <tbody>
              {rows.slice(p * PAGE, (p + 1) * PAGE).map((i) => (
                <tr key={i.id}>
                  <td className="num" title={i.at}>{dayTime(i.at)}</td>
                  <td><b>{i.title}</b><div className="small muted mono">{i.path}</div></td>
                  <td>{TYPE_NAME[i.type] ?? i.type}</td>
                  <td><Badge c={SWEEP_RES[i.result][0]} i={SWEEP_RES[i.result][1]}>{SWEEP_RES[i.result][2]}</Badge></td>
                  <td>{i.reason}</td>
                  <td>{i.run ? <a href={`#run/${i.run}`}>{i.clip ? "clip + screenshot" : "screenshot"}</a> : <span className="muted">—</span>}</td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={6} className="muted">{sw.checked ? "No items match these filters." : "No titles checked yet: start a title check on the Run tab"}</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
