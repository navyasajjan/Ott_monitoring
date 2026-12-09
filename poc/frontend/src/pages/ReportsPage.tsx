import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import { Icon } from "../components/Icon";

interface Report {
  project: string; period: "day" | "week"; from: string; to: string;
  checks: number; passed: number; failed: number; pass_pct: number | null; failures_by_reason: Record<string, number>;
  not_available: number; login_blocked: number; monitor_errors: number; not_counted: number;
  incidents: { opened: number; closed: number; open_now: number; false_alarms: number; mean_recover_min: number | null };
  monitor_runs: Record<string, number>; retries: number; days: { day: string; checks: number; passed: number; failed: number }[];
  live_run?: { watched_s: number; fine_pct: number | null; buffering_events: number; buffering_s: number; longest_stall_s: number;
    delay_avg_s: number | null; items: number; incidents: number; incidents_open: number } | null;  // D-124
}
const hours = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.round(s / 60)} min`);

const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const back = (d: string, n: number) => new Date(new Date(d).getTime() - n * 86400000).toISOString().slice(0, 10);

/** Reports (D-94): the project's day or week, counted like the Overview (platform + catalogue runs only, D-29),
 * and CSV downloads of its runs and monitor runs for a date range. Read-only. */
export function ReportsPage({ project }: { project: string }) {
  const [period, setPeriod] = useState<"day" | "week">("day");
  const [end, setEnd] = useState(today());
  const [r, setR] = useState<Report | null>(null);
  const [err, setErr] = useState("");
  const [from, setFrom] = useState(back(today(), 6));
  const [to, setTo] = useState(today());
  useEffect(() => {
    setR(null);
    getJSON<Report>(`/api/projects/${project}/report?period=${period}&end=${end}`).then((x) => { setR(x); setErr(""); }).catch((e: Error) => setErr(e.message));
  }, [project, period, end]);
  const csv = (kind: string) => `/api/projects/${project}/export/${kind}.csv?start=${from}&end=${to}`;
  const tile = (label: string, value: string | number, note?: string) => (
    <div className="glass card"><div className="small muted">{label}</div><div style={{ fontSize: 28, fontWeight: 700 }}>{value}</div>{note && <div className="small muted">{note}</div>}</div>);
  return (
    <section className="view on" aria-labelledby="h-rep">
      <div className="page-head"><div><h1 id="h-rep">Reports</h1>
        <p>Counted like the Overview: only platform and catalogue runs count; Live Run (non-stop watching) has its own box below. Monitor errors, titles not available and expired logins are kept apart; test-stream and lab runs are not counted.</p></div></div>
      <div className="glass card" style={{ marginBottom: 14 }}>
        <div className="run-bar" style={{ borderTop: 0, paddingTop: 0, flexWrap: "wrap" }}>
          <div className="tabs" role="tablist" aria-label="Period">
            {(["day", "week"] as const).map((p) => <button key={p} role="tab" aria-selected={period === p} className={`btn btn-sm${period === p ? " on" : ""}`} onClick={() => setPeriod(p)}>{p === "day" ? "Daily" : "Weekly"}</button>)}
          </div>
          <label className="small" htmlFor="rep-end">{period === "day" ? "Day" : "Week ending"}</label>
          <input id="rep-end" type="date" value={end} max={today()} onChange={(e) => e.target.value && setEnd(e.target.value)} />
          {r && <span className="small muted">{r.from === r.to ? r.from : `${r.from} to ${r.to}`}</span>}
        </div>
        {err && <p className="notice">{err}</p>}
      </div>
      {!r ? !err && <div className="glass card">Loading…</div> : (<>
        <div className="grid g3" style={{ marginBottom: 14 }}>
          {tile("Checks", r.checks, `${r.passed} passed · ${r.failed} failed`)}
          {tile("Pass rate", r.pass_pct == null ? "—" : `${r.pass_pct} %`)}
          {tile("Incidents", r.incidents.opened, `opened · ${r.incidents.closed} closed · ${r.incidents.open_now} open now${r.incidents.false_alarms ? ` · ${r.incidents.false_alarms} false alarm` : ""}`)}
          {tile("Time to recover", r.incidents.mean_recover_min == null ? "—" : `${r.incidents.mean_recover_min} min`, "mean, incidents closed in this period")}
          {tile("Kept apart", r.monitor_errors, `monitor errors · ${r.not_available} not available · ${r.login_blocked} login expired`)}
          {tile("Not counted", r.not_counted, "test-stream and lab runs")}
        </div>
        {r.live_run && <div className="glass card" style={{ marginBottom: 14 }}>
          <h2><span className="live-dot" aria-hidden="true" />Live Run<span className="sub">non-stop watching in this period · <a href="#livetv">open Live Run</a></span></h2>
          {!r.live_run.watched_s ? <p className="small muted" style={{ margin: 0 }}>Nothing was watched non-stop in this period.</p> : <div className="grid g3">
            {tile("Watched", hours(r.live_run.watched_s), `${r.live_run.items} item${r.live_run.items === 1 ? "" : "s"}`)}
            {tile("Playing fine", r.live_run.fine_pct == null ? "—" : `${r.live_run.fine_pct} %`, "of the time watched")}
            {tile("Buffering", r.live_run.buffering_events, `events · ${r.live_run.buffering_s} s in total · longest ${r.live_run.longest_stall_s} s`)}
            {tile("Incidents", r.live_run.incidents, `30 s or more · ${r.live_run.incidents_open} open now`)}
            {tile("Behind live", r.live_run.delay_avg_s == null ? "—" : `${r.live_run.delay_avg_s} s`, "average, live channels")}
          </div>}
        </div>}
        <div className="grid g2" style={{ marginBottom: 14 }}>
          <div className="glass card">
            <h2>Failures by reason</h2>
            {Object.keys(r.failures_by_reason).length ? <table><tbody>{Object.entries(r.failures_by_reason).map(([k, n]) => <tr key={k}><td className="mono">{k}</td><td className="num">{n}</td></tr>)}</tbody></table>
              : <p className="small muted" style={{ margin: 0 }}>No failures.</p>}
          </div>
          <div className="glass card">
            <h2>Monitor runs<span className="sub">{r.retries ? `${r.retries} manual retr${r.retries === 1 ? "y" : "ies"}` : "no retries"}</span></h2>
            {Object.keys(r.monitor_runs).length ? <table><tbody>{Object.entries(r.monitor_runs).map(([k, n]) => <tr key={k}><td>{k}</td><td className="num">{n}</td></tr>)}</tbody></table>
              : <p className="small muted" style={{ margin: 0 }}>No monitor runs.</p>}
          </div>
        </div>
        {r.days.length > 1 && (
          <div className="glass card" style={{ marginBottom: 14 }}>
            <h2>By day</h2>
            <div className="table-wrap"><table>
              <thead><tr><th>Day</th><th>Checks</th><th>Passed</th><th>Failed</th></tr></thead>
              <tbody>{r.days.map((d) => <tr key={d.day}><td>{d.day}</td><td className="num">{d.checks}</td><td className="num">{d.passed}</td><td className="num">{d.failed}</td></tr>)}</tbody>
            </table></div>
          </div>)}
      </>)}
      <div className="glass card">
        <h2>Download<span className="sub">pick a period (up to 92 days), then what to download · names only, never URLs or passwords</span></h2>
        <div className="run-bar" style={{ borderTop: 0, paddingTop: 0, flexWrap: "wrap" }}>
          {([[0, "Today"], [6, "Last 7 days"], [29, "Last 30 days"]] as const).map(([d, l]) => (
            <button key={l} type="button" className={`btn btn-sm${from === back(today(), d) && to === today() ? " btn-primary" : ""}`}
              onClick={() => { setFrom(back(today(), d)); setTo(today()); }}>{l}</button>))}
          <label className="small" htmlFor="csv-from">From</label><input id="csv-from" type="date" value={from} max={to} onChange={(e) => e.target.value && setFrom(e.target.value)} />
          <label className="small" htmlFor="csv-to">to</label><input id="csv-to" type="date" value={to} min={from} max={today()} onChange={(e) => e.target.value && setTo(e.target.value)} />
        </div>
        <div className="run-bar" style={{ borderTop: 0, paddingTop: 0, flexWrap: "wrap" }}>
          <a className="btn btn-sm" href={csv("runs")} download><Icon id="i-download" />Runs (CSV)</a>
          <a className="btn btn-sm" href={csv("monitor-runs")} download><Icon id="i-download" />Monitor runs (CSV)</a>
          <a className="btn btn-sm btn-primary" href={`/api/projects/${project}/export/logs.zip?start=${from}&end=${to}`} download><Icon id="i-download" />All logs (zip)</a>
          <span className="small muted">All logs = each check's step log, each run's log, the Live Run log per item and the daily worker / Live Run files</span>
        </div>
      </div>
    </section>
  );
}
