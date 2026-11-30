import type { Overview, Status } from "../api/types";
import { Badge } from "../components/Badge";
import { clock } from "../utils/format";

export function HealthPage({ ov, status, now }: { ov: Overview; status: Status | null; now: number }) {
  const h = ov.health;
  const ageMin = h.last_run_at ? (now - new Date(h.last_run_at).getTime()) / 60000 : Infinity;
  const loggedIn = h.logins.filter((l) => l.logged_in).length;
  const peak = Math.max(0, ...h.per_hour);
  const W = 400, H = 120, bw = (W - 20) / 24, unit = (H - 20) / Math.max(1, peak);
  const paused = status?.state === "paused";

  return (
    <section className="view on" aria-labelledby="h-health">
      <div className="page-head"><div><h1 id="h-health">Monitor health</h1><p>Is the bot itself running, logged in and inside its limits?</p></div></div>
      <div className="grid g4" style={{ marginBottom: 14 }} data-spec="GET /api/overview → health">
        <div className="glass card"><div className="small muted">Last run</div>
          <div style={{ fontSize: 20, fontWeight: 600 }} className="num">{h.last_run_at ? clock(h.last_run_at) : "—"}</div>
          {ageMin <= 30 ? <Badge c="b-ok" i="i-check">On schedule</Badge> : <Badge c="b-warn" i="i-minus">No run for {ageMin === Infinity ? "ever" : `${Math.round(ageMin)} min`}</Badge>}
        </div>
        <div className="glass card"><div className="small muted">Monitor now</div>
          <div style={{ fontSize: 20, fontWeight: 600 }}>{paused ? "Paused" : status?.state === "running" ? "Running" : "Idle"}</div>
          {paused ? <Badge c="b-idle" i="i-pause">runs/PAUSE set</Badge> : <Badge c="b-ok" i="i-check">{h.runs_last_hour} runs last hour</Badge>}
        </div>
        <div className="glass card"><div className="small muted">Login sessions</div>
          <div style={{ fontSize: 20, fontWeight: 600 }}>{h.logins.length ? `${loggedIn} of ${h.logins.length} saved` : "None needed"}</div>
          <span className="small muted">{h.logins.filter((l) => !l.logged_in).map((l) => `python check.py --login ${l.target}`)[0] ?? "Session files exist (contents never read)"}</span>
        </div>
        <div className="glass card"><div className="small muted">Disk</div>
          <div style={{ fontSize: 20, fontWeight: 600 }} className="num">{h.disk_used_pct}%</div>
          <div className={`bar${h.disk_used_pct > 85 ? " low" : ""}`} style={{ marginTop: 6 }}><i style={{ width: `${h.disk_used_pct}%` }} /></div>
        </div>
      </div>
      <div className="grid g2">
        <div className="glass card" data-spec="runs per hour · last 24 h"><h2>Load on the platform<span className="sub">runs per hour, last 24 h</span></h2>
          <svg className="chart" viewBox="0 0 400 120" preserveAspectRatio="none" aria-label="Runs per hour">
            {h.per_hour.map((v, i) => (
              <rect key={i} x={10 + i * bw + 2} y={H - 14 - v * unit} width={bw - 4} height={v * unit} rx="3" fill={`rgba(15,118,110,${Math.min(0.85, 0.35 + (v / Math.max(1, peak)) * 0.5)})`}><title>{v} runs</title></rect>
            ))}
            <text x="10" y={H - 2}>-24 h</text><text x={W - 34} y={H - 2}>now</text>
          </svg>
          <p className="small muted" style={{ margin: "6px 0 0" }}>Peak {peak} runs/hour · {h.runs_today} runs today</p>
        </div>
        <div className="glass card"><h2>From the run files</h2>
          <dl className="kv">
            <dt>Kill switch</dt><dd>{paused ? `Paused since ${status?.paused_since ? clock(status.paused_since) : "?"}` : "Not set"}</dd>
            <dt>Monitor errors</dt><dd>{h.monitor_errors}</dd>
            <dt>Runs today</dt><dd>{h.runs_today} (platform + sweep; test and fault-lab runs not counted)</dd>
            <dt>Logins saved</dt><dd>{h.logins.map((l) => `${l.target}: ${l.logged_in ? "yes" : "no"}`).join(" · ") || "none"}</dd>
          </dl>
        </div>
      </div>
    </section>
  );
}
