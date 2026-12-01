import type { Incident, Overview, Run, Status, Target } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { RUN_NOW_HELP, STATE, TileState, counts } from "../constants/labels";
import { ago, clock, dayTime } from "../utils/format";

export function tileState(t: Target, runs: Run[], incidents: Incident[]): TileState {
  if (incidents.some((i) => i.open && i.target === t.id)) return "down";
  if (t.auth === "required" && !t.logged_in) return "blocked";
  const last = runs[0];
  if (!last) return "idle";
  if (last.result === "BLOCKED") return "blocked";
  return last.result === "PASS" ? "ok" : "warn";
}

export function OverviewPage({ ov, status, now, onTile, toast }: { ov: Overview; status: Status | null; now: number; onTile: (id: string) => void; toast: (m: string) => void }) {
  const today = new Date(now).toISOString().slice(0, 10);
  const counted = ov.runs.filter(counts);  // test-stream and fault-lab runs are never counted (D-29)
  const realRuns = counted.filter((r) => ov.targets.some((t) => t.id === r.target));
  const runsToday = counted.filter((r) => r.started_at.slice(0, 10) === today);
  const open = ov.incidents.filter((i) => i.open);
  const labelled = counted.filter((r) => r.label);
  const falsePer100 = labelled.length ? (100 * counted.filter((r) => r.label === "false").length) / counted.length : 0;
  const first = open[0];
  const firstRun = first ? first.runs[first.runs.length - 1] : realRuns.find((r) => !r.ok)?.id;
  // Monitor health (was its own page): is the bot running, logged in and inside its limits?
  const h = ov.health;
  const ageMin = h.last_run_at ? (now - new Date(h.last_run_at).getTime()) / 60000 : Infinity;
  const paused = status?.state === "paused";
  const loggedIn = h.logins.filter((l) => l.logged_in).length;
  const needLogin = h.logins.find((l) => !l.logged_in);

  return (
    <section className="view on" aria-labelledby="h-ov">
      <div className="page-head"><div><h1 id="h-ov">Overview</h1><p>What every target looks like right now.</p></div></div>
      <div className="hero glass-tint" data-spec="Hero · .glass-tint (one per screen) · GET /api/overview">
        <div>
          {first ? (
            <>
              <Badge c="b-bad" i="i-alert">{open.length} incident{open.length > 1 ? "s" : ""} open</Badge>
              <h2>{first.target} is down</h2>
              <p>{first.reason}. Failed {first.runs.length} runs in a row since {clock(first.started_at)}.</p>
            </>
          ) : (
            <>
              <Badge c={counted.length ? "b-ok" : "b-idle"} i={counted.length ? "i-check" : "i-clock"}>No open incidents</Badge>
              <h2>{counted.length ? "No target has failed twice in a row" : "No platform runs yet"}</h2>
              <p>{counted.length ? `Last check ${ago(ov.health.last_run_at, now)}.` : "Log in once, then run a check: the results appear here."}</p>
            </>
          )}
          {firstRun && (
            <p style={{ marginTop: 12 }}><a className="btn btn-primary btn-sm" href={`#run/${firstRun}`} style={{ textDecoration: "none" }}>Open latest evidence</a></p>
          )}
        </div>
        <div className="kpis">
          <div className="kpi glass-strong"><div className="v">{runsToday.length}</div><div className="l">Checks today (platform + sweep)</div></div>
          <div className="kpi glass-strong"><div className="v">{runsToday.filter((r) => r.result === "FAIL").length}</div><div className="l">Failed runs today</div></div>
          <div className="kpi glass-strong"><div className="v">{open.length}</div><div className="l">Open incidents</div></div>
          <div className="kpi glass-strong"><div className="v">{falsePer100.toFixed(1)}</div><div className="l">False alerts / 100 checks</div></div>
        </div>
      </div>
      <div className="grid g4" style={{ marginBottom: 14 }} aria-label="Monitor health" data-spec="GET /api/overview → health">
        <div className="stat"><div className="top">Last run<span className="chip"><Icon id="i-clock" /></span></div>
          <div className="v num">{h.last_run_at ? clock(h.last_run_at) : "—"}</div>
          {ageMin <= 30 ? <Badge c="b-ok" i="i-check">On schedule</Badge> : <Badge c="b-warn" i="i-minus">No run for {ageMin === Infinity ? "ever" : `${Math.round(ageMin)} min`}</Badge>}
        </div>
        <div className="stat"><div className="top">Monitor now<span className="chip"><Icon id="i-pulse" /></span></div>
          <div className="v">{paused ? "Paused" : status?.state === "running" ? "Running" : "Idle"}</div>
          <span className="small muted">{h.runs_last_hour} runs last hour · {h.monitor_errors} monitor errors</span>
        </div>
        <div className="stat"><div className="top">Login sessions<span className="chip"><Icon id="i-lock" /></span></div>
          <div className="v">{h.logins.length ? `${loggedIn} of ${h.logins.length}` : "None needed"}</div>
          <span className="small muted">{needLogin ? `python check.py --login ${needLogin.target}` : "All saved"}</span>
        </div>
        <div className="stat"><div className="top">Disk used<span className="chip"><Icon id="i-grid" /></span></div>
          <div className="v num">{h.disk_used_pct}%</div>
          <div className={`bar${h.disk_used_pct > 85 ? " low" : ""}`}><i style={{ width: `${h.disk_used_pct}%` }} /></div>
        </div>
      </div>
      <div className="tiles" data-spec="TargetTile[] · targets.yaml + last 12 runs">
        {ov.targets.map((t) => {
          const mine = ov.runs.filter((r) => r.target === t.id);
          const st = STATE[tileState(t, mine, ov.incidents)];
          const last = mine[0];
          const sum = t.auth === "required" && !t.logged_in
            ? `Waiting for login: python check.py --login ${t.id}`
            : last ? last.summary : "Not checked yet";
          return (
            <article key={t.id} className="tile glass" tabIndex={0} role="link" aria-label={`${t.id}, ${st[2]}`}
              onClick={() => onTile(t.id)} onKeyDown={(e) => e.key === "Enter" && onTile(t.id)}>
              <div className="tile-top">
                <div><div className="tile-name">{t.id}</div><div className="type">{t.type} · {t.kind}</div></div>
                <Badge c={st[0]} i={st[1]}>{st[2]}</Badge>
              </div>
              <div className="tile-sum">{sum}</div>
              <div className="strip" aria-label="Last 12 results">
                {mine.slice(0, 12).reverse().map((r) => (
                  <i key={r.id} className={r.result === "FAIL" ? "f" : r.result === "PASS" ? "" : r.result === "BLOCKED" ? "b" : "w"} title={`${r.result} · ${dayTime(r.started_at)}`} />
                ))}
                {Array.from({ length: Math.max(0, 12 - mine.length) }, (_, i) => <i key={`e${i}`} className="b" title="no run" />)}
              </div>
              <div className="tile-foot">
                <span title={last ? dayTime(last.started_at) : ""}><Icon id="i-clock" /> {last ? ago(last.started_at, now) : "never"}</span>
                <button className="btn btn-sm" onClick={(e) => { e.stopPropagation(); toast(RUN_NOW_HELP(t.id)); }}><Icon id="i-play" />Run now</button>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
