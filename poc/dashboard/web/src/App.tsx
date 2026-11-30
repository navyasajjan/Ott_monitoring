// Stream Monitor dashboard: same layout, classes and look as monitor-dashboard-reference.html,
// fed by dashboard/api.py (real runs/ data) instead of sample arrays.
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  ago, clock, dayTime, duration, fpsSeries, getJSON, human, postJSON, stuckWindow,
  counts, type Incident, type Overview, type Result, type Run, type Sample, type Source, type Status, type Sweep,
  type SweepResult, type Target,
} from "./data";

// ---------------------------------------------------------------- small pieces

const Icon = ({ id, cls = "icon" }: { id: string; cls?: string }) => (
  <svg className={cls} aria-hidden="true"><use href={`#${id}`} /></svg>
);

const RES: Record<Result, [string, string]> = {
  PASS: ["b-ok", "i-check"], WARN: ["b-warn", "i-minus"], FAIL: ["b-bad", "i-x"],
  BLOCKED: ["b-idle", "i-lock"], MONITOR_ERROR: ["b-warn", "i-alert"], NOT_AVAILABLE: ["b-idle", "i-clock"],
};
const SOURCE: Record<Source, [string, string, string]> = {
  platform: ["s-platform", "i-target", "Platform"], sweep: ["s-sweep", "i-book", "Catalogue sweep"],
  test: ["s-test", "i-play", "Test stream"], fault: ["s-fault", "i-flask", "Fault lab"],
};
const SourceBadge = ({ s }: { s: Source }) => (
  <span className={`badge ${SOURCE[s][0]}`}><Icon id={SOURCE[s][1]} />{SOURCE[s][2]}</span>
);
type TileState = "ok" | "warn" | "down" | "blocked" | "idle";
const STATE: Record<TileState, [string, string, string]> = {
  ok: ["b-ok", "i-check", "OK"], warn: ["b-warn", "i-minus", "Suspect"], down: ["b-bad", "i-x", "Down"],
  blocked: ["b-idle", "i-lock", "Blocked"], idle: ["b-idle", "i-clock", "Not checked"],
};

const Badge = ({ c, i, children }: { c: string; i: string; children: ReactNode }) => (
  <span className={`badge ${c}`}><Icon id={i} />{children}</span>
);
const ResultBadge = ({ r, extra }: { r: Result; extra?: string }) => (
  <Badge c={RES[r][0]} i={RES[r][1]}>{r === "NOT_AVAILABLE" ? "Not available" : r.replace("_", " ")}{extra ? ` · ${extra}` : ""}</Badge>
);

const REASON_ICON: Record<string, string> = { FROZEN: "i-snow", BLACK: "i-eye", SESSION_EXPIRED: "i-lock", NO_START: "i-play" };
const RUN_NOW_HELP = (t: string) => `Run now comes in the next step. For now: python check.py --target ${t} --no-alert`;

function line(pts: number[], w: number, h: number, max: number, color: string, width = 2) {
  if (pts.length < 2) return null;
  const p = pts.map((v, i) => `${((i / (pts.length - 1)) * w).toFixed(1)},${(h - (Math.min(v, max) / max) * h).toFixed(1)}`).join(" ");
  return <polyline fill="none" stroke={color} strokeWidth={width} strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" points={p} />;
}

function AxisChart({ data, max, color, label, span, shade, aria }: {
  data: number[]; max: number; color: string; label: string; span: number; shade: [number, number] | null; aria: string;
}) {
  const W = 400, H = 120, P = 18, ih = H - P - 6;
  return (
    <svg className="chart" viewBox="0 0 400 120" preserveAspectRatio="none" aria-label={aria} style={{ marginTop: 6 }}>
      <g transform={`translate(${P},6)`}>
        {[0, 1, 2].map((k) => <line key={k} x1="0" x2={W - P} y1={(ih * k) / 2} y2={(ih * k) / 2} stroke="rgba(30,41,59,.08)" />)}
        {shade && span > 0 && (
          <rect x={(shade[0] / span) * (W - P)} y="0" width={((shade[1] - shade[0]) / span) * (W - P)} height={ih} fill="rgba(185,28,28,.08)" />
        )}
        {line(data, W - P, ih, max || 1, color)}
      </g>
      <text x={P} y={H - 2}>0 s</text>
      <text x={W - 34} y={H - 2}>{Math.round(span)} s</text>
      <text x={P + 4} y={16}>{label}</text>
    </svg>
  );
}

const Spark = ({ data, max, color }: { data: number[]; max: number; color: string }) => (
  <svg className="spark" viewBox="0 0 100 30" preserveAspectRatio="none">{line(data, 100, 28, max || 1, color, 1.6)}</svg>
);

type StepState = "done" | "fail" | "cur" | "pend";
type Step = [title: string, detail: string, time: string, state: StepState];

function Steps({ list }: { list: Step[] }) {
  return (
    <ol className="steps">
      {list.map(([t, d, time, s], i) => (
        <li key={i} className={s}>
          <span className="s-ic">{s === "done" ? <Icon id="i-check" /> : s === "fail" ? <Icon id="i-x" /> : null}</span>
          <div><div className="s-t">{t}</div><div className="s-d">{d}</div></div>
          <span className="s-time">{time}</span>
        </li>
      ))}
    </ol>
  );
}

/** What the run did, rebuilt from result.json + samples.json (step events are not recorded yet). */
function runSteps(run: Run, target: Target | undefined, samples: Sample[]): Step[] {
  const has = (...r: string[]) => run.reasons.some((x) => r.includes(x.split(":")[0]));
  const start = run.stats.start_s as number | null | undefined;
  const blackS = run.stats.black_s as number | null | undefined;
  const silS = run.stats.silence_s as number | null | undefined;
  const login = target?.auth === "required";
  return [
    ["Run started", run.id, clock(run.started_at), "done"],
    ["Loaded saved login", login ? "own session file for this site" : "public stream, no login needed", "", login && has("SESSION_EXPIRED") ? "fail" : login ? "done" : "pend"],
    ["Player started", start != null ? `first frame ${start.toFixed(1)} s after opening` : "no picture within 15 s", start != null ? `+${start.toFixed(1)} s` : "", has("NO_START", "PLAYER_ERROR") ? "fail" : "done"],
    ["Watched playback", `${samples.length} samples, one per second`, run.duration_s != null ? `${run.duration_s} s` : "", has("BUFFERING", "FROZEN", "LIVE_STALLED", "LIVE_ENDED") ? "fail" : "done"],
    ["Checked the recording", `black ${blackS != null ? `${blackS.toFixed(1)} s` : "n/a"} · silence ${silS != null ? `${silS.toFixed(1)} s` : "not measured here"}`, "", has("BLACK", "AUDIO_SILENT") ? "fail" : "done"],
    ["Decided result", `${run.result}${run.reasons.length && run.result !== "NOT_AVAILABLE" ? ` · ${run.reasons.join(", ")}` : ""}`, "", run.ok || run.result === "NOT_AVAILABLE" ? "done" : "fail"],
    ["Saved evidence", run.files.join(", ") || "none", "", "done"],
  ];
}

// ---------------------------------------------------------------- app shell

const NAV: [string, string, string][] = [
  ["overview", "i-grid", "Overview"], ["live", "i-live", "Live now"], ["runs", "i-list", "Runs"],
  ["incidents", "i-alert", "Incidents"], ["catalogue", "i-book", "Catalogue"], ["health", "i-pulse", "Health"],
  ["targets", "i-target", "Targets"],
];

const useHash = () => {
  const [hash, setHash] = useState(() => location.hash.slice(1) || "overview");
  useEffect(() => {
    const on = () => { setHash(location.hash.slice(1) || "overview"); window.scrollTo({ top: 0 }); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
};

export default function App() {
  const hash = useHash();
  const [ov, setOv] = useState<Overview | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdate, setLastUpdate] = useState(Date.now());
  const [now, setNow] = useState(Date.now());
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const [dialog, setDialog] = useState(false);
  const [runFilter, setRunFilter] = useState("");

  const toast = useCallback((m: string) => {
    setToastMsg(m);
    window.setTimeout(() => setToastMsg((cur) => (cur === m ? null : cur)), 2600);
  }, []);

  const loadOverview = useCallback(() => {
    getJSON<Overview>("/api/overview")
      .then((o) => { setOv(o); setStatus(o.status); setError(null); setLastUpdate(Date.now()); })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    loadOverview();
    const a = window.setInterval(loadOverview, 10000);
    const b = window.setInterval(() => {
      getJSON<Status>("/api/status").then((s) => { setStatus(s); setLastUpdate(Date.now()); }).catch(() => undefined);
    }, 2000);
    const c = window.setInterval(() => setNow(Date.now()), 1000);
    return () => { clearInterval(a); clearInterval(b); clearInterval(c); };
  }, [loadOverview]);

  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") setDialog(false); };
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, []);

  const control = (action: "pause" | "resume") =>
    postJSON<Status>(`/api/control/${action}`)
      .then((s) => { setStatus(s); toast(action === "pause" ? "Checks paused · logged to audit" : "Checks resumed"); })
      .catch(() => toast("Could not reach the monitor"));

  const view = hash.startsWith("run/") ? "run" : NAV.some((n) => n[0] === hash) ? hash : "overview";
  const navOn = view === "run" ? "runs" : view;
  const fresh = Math.round((now - lastUpdate) / 1000);
  const paused = status?.state === "paused";
  const openInc = ov?.incidents.filter((i) => i.open).length ?? 0;
  const openTarget = (id: string) => { setRunFilter(id); location.hash = "runs"; };

  return (
    <>
      <div className="app">
        <header className="top glass" data-spec="TopBar · .glass · sticky">
          <div className="brand"><span className="brand-mark"><Icon id="i-play" /></span>Stream Monitor</div>
          <span className="env" title="Where this dashboard reads from">POC · runs/</span>
          {status && (paused ? (
            <span className="badge b-idle"><Icon id="i-pause" /><span>Paused · {status.paused_since ? clock(status.paused_since) : ""}</span></span>
          ) : status.state === "running" ? (
            <span className="badge b-ok"><span className="dot live" aria-hidden="true" /><span>Running</span></span>
          ) : (
            <span className="badge b-idle"><Icon id="i-clock" /><span>Idle</span></span>
          ))}
          <div className="spacer" />
          <span className={`fresh${fresh > 30 || error ? " stale" : ""}`} data-spec="stale after 30 s">
            <Icon id="i-refresh" />
            <span>{error ? "Can't reach the API" : fresh < 2 ? "Updated just now" : `Updated ${fresh} s ago`}</span>
          </span>
          <button className="btn btn-sm" onClick={() => (paused ? control("resume") : setDialog(true))}>
            <Icon id={paused ? "i-play" : "i-pause"} /><span>{paused ? "Resume" : "Pause"}</span>
          </button>
        </header>

        <nav className="side glass" aria-label="Main" data-spec="SideNav · hash routes">
          {NAV.map(([id, ic, label]) => (
            <a key={id} href={`#${id}`} aria-current={navOn === id ? "page" : undefined}>
              <Icon id={ic} cls="icon icon-lg" />{label}
              {id === "incidents" && openInc > 0 && <span className="count">{openInc}</span>}
            </a>
          ))}
          <hr />
          <div className="hint">All runs · counts: platform + sweep only</div>
        </nav>

        <main id="main">
          {!ov ? (
            <section className="view on">
              <div className="glass card">
                <h2>{error ? "Can't reach the monitor API" : "Loading…"}</h2>
                {error && <p className="small muted" style={{ margin: 0 }}>Start it from poc/: <span className="mono">uvicorn dashboard.api:app --host 127.0.0.1 --port 8080</span></p>}
              </div>
            </section>
          ) : (
            <>
              {view === "overview" && <OverviewView ov={ov} now={now} onTile={openTarget} toast={toast} />}
              {view === "live" && <LiveView ov={ov} status={status} toast={toast} setStatus={setStatus} />}
              {view === "runs" && <RunsView ov={ov} filter={runFilter} setFilter={setRunFilter} />}
              {view === "run" && <RunView id={hash.slice(4)} ov={ov} toast={toast} reload={loadOverview} />}
              {view === "incidents" && <IncidentsView ov={ov} />}
              {view === "catalogue" && <CatalogueView />}
              {view === "health" && <HealthView ov={ov} status={status} now={now} />}
              {view === "targets" && <TargetsView targets={ov.targets} />}
            </>
          )}
        </main>
      </div>

      <div className={`scrim${dialog ? " on" : ""}`} role="dialog" aria-modal="true" aria-labelledby="dlgTitle" onClick={(e) => e.target === e.currentTarget && setDialog(false)}>
        <div className="dialog glass">
          <h3 id="dlgTitle">Pause all checks?</h3>
          <p>Creates <span className="mono">runs/PAUSE</span>: cron and check.py start no new runs. The run in progress finishes. This is logged to the audit log.</p>
          <div className="row">
            <button className="btn" onClick={() => setDialog(false)}>Cancel</button>
            {dialog && <button className="btn btn-primary" autoFocus onClick={() => { setDialog(false); control("pause"); }}>Pause checks</button>}
          </div>
        </div>
      </div>
      <div className={`toast glass-strong${toastMsg ? " on" : ""}`} role="status" aria-live="polite"><Icon id="i-check" /><span>{toastMsg}</span></div>
    </>
  );
}

// ---------------------------------------------------------------- overview

function tileState(t: Target, runs: Run[], incidents: Incident[]): TileState {
  if (incidents.some((i) => i.open && i.target === t.id)) return "down";
  if (t.auth === "required" && !t.logged_in) return "blocked";
  const last = runs[0];
  if (!last) return "idle";
  if (last.result === "BLOCKED") return "blocked";
  return last.result === "PASS" ? "ok" : "warn";
}

function OverviewView({ ov, now, onTile, toast }: { ov: Overview; now: number; onTile: (id: string) => void; toast: (m: string) => void }) {
  const today = new Date(now).toISOString().slice(0, 10);
  const counted = ov.runs.filter(counts);  // test-stream and fault-lab runs are never counted (D-29)
  const realRuns = counted.filter((r) => ov.targets.some((t) => t.id === r.target));
  const runsToday = counted.filter((r) => r.started_at.slice(0, 10) === today);
  const open = ov.incidents.filter((i) => i.open);
  const labelled = counted.filter((r) => r.label);
  const falsePer100 = labelled.length ? (100 * counted.filter((r) => r.label === "false").length) / counted.length : 0;
  const first = open[0];
  const firstRun = first ? first.runs[first.runs.length - 1] : realRuns.find((r) => !r.ok)?.id;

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

// ---------------------------------------------------------------- live

/** The check's own step log (log.txt), newest line at the bottom. */
function LogPanel({ lines, note }: { lines: string[]; note?: string }) {
  return (
    <div className="glass card" data-spec="CheckLog · log.txt">
      <h2>Check log<span className="sub">{lines.length} lines</span></h2>
      {lines.length ? (
        <pre className="mono small" style={{ margin: 0, maxHeight: 360, overflow: "auto", whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{lines.join("\n")}</pre>
      ) : <p className="small muted" style={{ margin: 0 }}>No log for this run.</p>}
      {note && <p className="small muted" style={{ margin: "8px 0 0" }}>{note}</p>}
    </div>
  );
}

function useRun(id: string | undefined) {
  const [data, setData] = useState<(Run & { samples: Sample[]; log: string[] }) | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    setData(null); setMissing(false);
    if (!id) return;
    getJSON<Run & { samples: Sample[]; log: string[] }>(`/api/runs/${encodeURIComponent(id)}`).then(setData).catch(() => setMissing(true));
  }, [id]);
  return { data, missing };
}

// ---------------------------------------------------------------- start / stop runs (D-48)

function RunPanel({ status, toast, setStatus }: { status: Status | null; toast: (m: string) => void; setStatus: (s: Status) => void }) {
  const [limit, setLimit] = useState(200);
  const [busy, setBusy] = useState(false);
  const job = status?.job ?? null;
  const running = !!job?.running;
  const free = status?.state === "idle" && !running;
  const send = (url: string, body?: unknown, msg?: string) => {
    setBusy(true);
    fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) })
      .then(async (r) => {
        const j = await r.json();
        if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "request refused");
        setStatus(j as Status);
        if (msg) toast(msg);
      })
      .catch((e: Error) => toast(`Not started: ${e.message}`))
      .finally(() => setBusy(false));
  };
  const what = job ? (job.kind === "live" ? "Live TV check" : `Catalogue sweep · ${job.done ?? 0} of ${job.limit} titles`) : "";
  return (
    <div className="glass card" style={{ marginBottom: 14 }} data-spec="RunPanel · POST /api/run/start|stop">
      <h2>Run a check<span className="sub">one at a time · same commands as the terminal</span></h2>
      <div className="row" style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <button className="btn btn-primary" disabled={!free || busy} onClick={() => send("/api/run/start", { kind: "live" }, "Live TV check started · logged to audit")}>
          <Icon id="i-play" /><span>Check live TV</span>
        </button>
        <label className="small" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
          Titles
          <input type="number" min={1} max={200} value={limit} aria-label="How many titles to sweep (1 to 200)"
            onChange={(e) => setLimit(Math.max(1, Math.min(200, Number(e.target.value) || 1)))} style={{ width: 70 }} />
        </label>
        <button className="btn" disabled={!free || busy} onClick={() => send("/api/run/start", { kind: "sweep", limit }, `Sweep of ${limit} titles started · logged to audit`)}>
          <Icon id="i-book" /><span>Sweep next {limit} titles</span>
        </button>
        <button className="btn" disabled={!running || busy} onClick={() => send("/api/run/stop", undefined, "Run stopped · logged to audit")}>
          <Icon id="i-pause" /><span>Stop</span>
        </button>
      </div>
      <p className="small muted" style={{ margin: "8px 0 0" }}>
        {running ? `Running: ${what}. Started ${clock(job!.started_at)}.`
          : job ? `Last run: ${what} · ${job.stopped ? "stopped by hand" : job.exit === 0 ? "finished, no failures" : "finished, some failures or errors (see Runs / Catalogue)"}.`
          : status?.state === "paused" ? "Paused: resume to start a run."
          : status?.state === "running" ? "Another check is running (terminal or cron). Wait for it to finish."
          : "Sweeps stop after the batch; review the results before the next one. Login is done in a terminal: python check.py --login myplex-stag."}
      </p>
      {job && job.log.length > 0 && <div style={{ marginTop: 10 }}><LogPanel lines={job.log} note="Output of the dashboard's run (last 20 lines)." /></div>}
    </div>
  );
}

function LiveView({ ov, status, toast, setStatus }: { ov: Overview; status: Status | null; toast: (m: string) => void; setStatus: (s: Status) => void }) {
  const cur = status?.current;
  const last = ov.runs[0];
  const { data } = useRun(cur ? undefined : last?.id);
  const target = ov.targets.find((t) => t.id === (cur?.target ?? last?.target));
  const samples = data?.samples ?? [];
  const fps = fpsSeries(samples);
  const win = target?.window_s ?? ((cur ?? last)?.source === "sweep" ? 20 : 25);

  const steps: Step[] = cur
    ? [
        ["Run started", cur.id, clock(cur.started_at), "done"],
        ["Running", `${cur.elapsed_s} s so far`, "now", "cur"],
      ]
    : data ? runSteps(data, target, samples) : [];

  return (
    <section className="view on" aria-labelledby="h-live">
      <div className="page-head">
        <div><h1 id="h-live">Live now</h1>
          <p>{cur ? `What the browser is doing this second (${SOURCE[cur.source][2].toLowerCase()}).` : status?.state === "paused" ? "Paused: no new runs start until you resume." : `Idle. Showing the most recent run${last ? ` (${ago(last.started_at)})` : ""}.`}</p></div>
        <div className="actions">
          <span className="badge b-info"><Icon id="i-clock" /><span className="num">{cur ? `${cur.elapsed_s} s` : data?.duration_s != null ? `${data.duration_s} s` : "—"}</span>&nbsp;/ {win} s</span>
        </div>
      </div>
      <RunPanel status={status} toast={toast} setStatus={setStatus} />
      {!cur && !last ? (
        <div className="glass card"><h2>No runs yet</h2><p className="small muted" style={{ margin: 0 }}>Start one from poc/: <span className="mono">python check.py --target control-apple-bipbop --no-alert</span></p></div>
      ) : (
        <div className="live-grid">
          <div className="glass card" data-spec="LiveFrame · shot.png of the run">
            <h2>{cur ? cur.title : last?.title} <SourceBadge s={cur ? cur.source : last!.source} /><span className="sub mono">{cur ? cur.id : last?.id}</span></h2>
            <div className="frame">
              {!cur && last?.files.includes("shot.png") ? (
                <img src={`/evidence/${last.id}/shot.png`} alt="Last screenshot of the player" style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }} />
              ) : (
                <svg viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice" aria-label="No screenshot yet">
                  <rect width="320" height="180" fill="#16324A" />
                </svg>
              )}
              <span className="tag">{cur ? "screenshot after the run" : `screenshot · ${last ? ago(last.started_at) : ""}`}</span>
            </div>
            <p className="small muted" style={{ margin: "8px 0 0" }}>May look black on DRM content. Playback is judged by the frame counter, not this image.</p>
            <div className="progress" aria-hidden="true"><i style={{ width: `${Math.min(100, ((cur ? cur.elapsed_s : data?.duration_s ?? 0) / win) * 100)}%` }} /></div>
            <div className="grid g3" style={{ marginTop: 12 }}>
              <div className="metric glass-strong" data-spec="video.currentTime"><div className="top"><span className="small muted">Playback clock</span><span className="v">{samples.length ? `${samples[samples.length - 1].t.toFixed(1)} s` : "—"}</span></div><Spark data={samples.map((s) => s.t)} max={Math.max(1, ...samples.map((s) => s.t))} color="#0F766E" /></div>
              <div className="metric glass-strong" data-spec="rVFC presentedFrames Δ/s"><div className="top"><span className="small muted">Frames shown / s</span><span className="v">{fps.length ? Math.round(fps[fps.length - 1]) : "—"}</span></div><Spark data={fps} max={Math.max(30, ...fps)} color="#1E293B" /></div>
              <div className="metric glass-strong" data-spec="video.readyState 0–4"><div className="top"><span className="small muted">Player ready (0–4)</span><span className="v">{samples.length ? samples[samples.length - 1].rs : "—"}</span></div><Spark data={samples.map((s) => s.rs)} max={4} color="#0F766E" /></div>
            </div>
          </div>
          <div className="glass card" data-spec="StepTimeline · rebuilt from result.json + samples.json">
            <h2>What Playwright {cur ? "is doing" : "did"}<span className="sub">{steps.length} steps</span></h2>
            <Steps list={steps} />
            {cur && <p className="small muted" style={{ margin: "8px 0 0" }}>Steps and the screenshot appear when the run finishes.</p>}
          </div>
        </div>
      )}
      {(cur || data) && <div style={{ marginTop: 14 }}><LogPanel lines={cur ? cur.log ?? [] : data?.log ?? []} note={cur ? "Last 15 lines, updated every few seconds while the check runs." : undefined} /></div>}
    </section>
  );
}

// ---------------------------------------------------------------- runs

const PAGE = 50;

function RunsView({ ov, filter, setFilter }: { ov: Overview; filter: string; setFilter: (s: string) => void }) {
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

// ---------------------------------------------------------------- catalogue sweep

const SWEEP_RES: Record<SweepResult, [string, string, string]> = {
  PASS: ["b-ok", "i-check", "Pass"], FAIL: ["b-bad", "i-x", "Fail"],
  NOT_AVAILABLE: ["b-idle", "i-clock", "Not available"], ERROR: ["b-warn", "i-alert", "Monitor error"],
};
const TYPE_NAME: Record<string, string> = { movie: "Movie", tvEpisode: "Episode", trailer: "Trailer", shortVideo: "Short" };

function CatalogueView() {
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
      <div className="page-head"><div><h1 id="h-cat">Catalogue</h1>
        <p>Every movie, episode, trailer and short played once for 15 s by <span className="mono">python sweep.py</span>.</p></div></div>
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
              {!rows.length && <tr><td colSpan={6} className="muted">{sw.checked ? "No items match these filters." : "Not swept yet: python sweep.py --limit 10"}</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- run detail

function RunView({ id, ov, toast, reload }: { id: string; ov: Overview; toast: (m: string) => void; reload: () => void }) {
  const { data: run, missing } = useRun(id);
  const [label, setLabel] = useState<string | null>(null);
  useEffect(() => setLabel(run?.label ?? null), [run]);

  if (missing) return (
    <section className="view on"><div className="glass card"><h2>Run not found</h2><p className="small muted" style={{ margin: 0 }}>It may still be running or was cleaned up. <a href="#runs">All runs</a></p></div></section>
  );
  if (!run) return <section className="view on"><div className="glass card"><h2>Loading run…</h2></div></section>;

  const target = ov.targets.find((t) => t.id === run.target);
  const samples = run.samples;
  const span = samples.length ? samples[samples.length - 1].ts : 25;
  const fps = fpsSeries(samples);
  const na = run.result === "NOT_AVAILABLE";  // "not released yet": neutral, never shown as a failure
  const shade = run.ok || na ? null : stuckWindow(samples);
  const sameTarget = ov.runs.filter((r) => r.target === run.target);
  const idx = sameTarget.findIndex((r) => r.id === run.id);
  const newer = idx > 0 ? sameTarget[idx - 1] : undefined;
  const older = idx >= 0 ? sameTarget[idx + 1] : undefined;
  const inc = ov.incidents.find((i) => i.runs.includes(run.id));
  const main = run.reasons[0]?.split(":")[0];
  const netErrors = run.stats.net_errors ?? [];
  const clip = run.files.find((f) => f.startsWith("clip."));

  const save = (l: string) =>
    postJSON(`/api/runs/${encodeURIComponent(run.id)}/label`, { label: l })
      .then(() => { setLabel(l); reload(); toast(`Label saved: ${l === "false" ? "false alarm" : l === "real" ? "real problem" : "not sure"}`); })
      .catch(() => toast("Could not save the label"));

  return (
    <section className="view on" aria-labelledby="h-run">
      <div className="page-head">
        <div>
          <a href="#runs" className="btn btn-ghost btn-sm" style={{ textDecoration: "none", marginLeft: -8 }}><Icon id="i-left" />All runs</a>
          <h1 id="h-run" style={{ marginTop: 6 }}>Run <span className="mono" style={{ fontSize: 18 }}>{run.id}</span></h1>
          <p><SourceBadge s={run.source} /> {run.title}{run.title !== run.target ? ` (${run.target})` : ""} · {dayTime(run.started_at)} IST</p>
        </div>
        <div className="actions">
          {newer && <a className="btn btn-sm" href={`#run/${newer.id}`} style={{ textDecoration: "none" }}>Newer</a>}
          {older && <a className="btn btn-sm" href={`#run/${older.id}`} style={{ textDecoration: "none" }}>Older</a>}
        </div>
      </div>

      <div className="verdict glass" data-spec="VerdictCard · result.json + check.summary()">
        <div className="big-ic" style={run.ok ? { background: "var(--ok-bg)", color: "var(--ok)" } : na ? { background: "var(--idle-bg)", color: "var(--idle)" } : undefined}>
          <Icon id={run.ok ? "i-check" : na ? "i-clock" : REASON_ICON[main ?? ""] ?? "i-x"} cls="icon icon-lg" />
        </div>
        <div>
          <ResultBadge r={run.result} extra={na ? undefined : run.reasons.map((r) => r.split(":")[0]).join(", ") || undefined} />
          <h2 style={{ marginTop: 6 }}>{run.ok ? "Played fine" : na ? "Not released yet: nothing to play" : run.lines[0]}</h2>
          {!na && run.summary !== (run.ok ? "Played fine" : run.lines[0]) && <p>{run.summary}</p>}
        </div>
        <div className="actions" style={{ display: "flex", flexDirection: "column", gap: 6, alignItems: "flex-end" }}>
          {inc ? <span className="small muted">{inc.open ? "Part of an open incident" : "Part of a resolved incident"} ({inc.runs.length} failed runs)</span>
            : na ? <span className="small muted">Not a failure: never counted</span>
            : !run.ok ? <span className="small muted">Single failure: no incident (needs 2 in a row)</span> : null}
          <span className="small muted">{run.duration_s != null ? `Watched ${run.duration_s} s` : ""}</span>
        </div>
      </div>

      <div className="grid g2">
        <div className="glass card" data-spec="RulesFired · plain explanations">
          <h2>{run.ok ? "Why it passed" : na ? "Why it is not a failure" : "Why it failed"}</h2>
          {run.ok ? (
            <div className="rule"><span className="code">PASS</span><div><b>No rule fired.</b><div className="small muted">{run.summary}.</div></div></div>
          ) : na ? (
            <div className="rule"><span className="code">NOT AVAILABLE</span><div><b>The platform showed "not released yet" and never started playback.</b><div className="small muted">The title is not playable on purpose, so it is not counted as a failure or toward incidents.</div></div></div>
          ) : run.reasons.map((r, i) => (
            <div key={r} className="rule"><span className="code">{r.split(":")[0]}</span><div><b>{run.lines[i]}.</b>{r.includes(":") && <div className="small muted mono">{r.split(":").slice(1).join(":")}</div>}</div></div>
          ))}
          {run.stats.suspect && <div className="rule"><span className="code">suspect</span><div><b>Looked odd but not failed.</b><div className="small muted">{run.stats.suspect.map(human).join(", ")}: a still or dark picture alone never fails a run.</div></div></div>}
          <div className="rule"><span className="code">network</span><div><b>{netErrors.length ? `${netErrors.length} media request error${netErrors.length > 1 ? "s" : ""}.` : "No media request errors recorded."}</b>
            {netErrors.slice(0, 3).map((e) => <div key={e} className="small muted mono">{e}</div>)}</div></div>
        </div>
        <div className="glass card" data-spec="Charts · samples.json">
          <h2>Playback over {Math.round(span)} seconds<span className="sub">{shade ? "freeze shaded" : `${samples.length} samples`}</span></h2>
          <AxisChart data={samples.map((s) => s.t)} max={Math.max(1, ...samples.map((s) => s.t))} color="#0F766E" label="Playback clock" span={span} shade={shade} aria="Playback clock over time" />
          <AxisChart data={fps} max={Math.max(30, ...fps)} color="#1E293B" label="Frames shown / s" span={span} shade={shade} aria="Frames shown per second over time" />
          <div className="legend"><span style={{ ["--c" as string]: "#0F766E" }}>Playback clock (s)</span><span style={{ ["--c" as string]: "#1E293B" }}>Frames shown / s</span><span style={{ ["--c" as string]: "rgba(185,28,28,.35)" }}>No new frames</span></div>
        </div>
      </div>

      <div className="grid g2" style={{ marginTop: 14 }}>
        <div className="glass card" data-spec="StepTimeline · rebuilt from result.json + samples.json">
          <h2>What Playwright did<span className="sub">{run.duration_s != null ? `${run.duration_s} s` : ""}</span></h2>
          <Steps list={runSteps(run, target, samples)} />
          <div style={{ marginTop: 14 }}><LogPanel lines={run.log} /></div>
        </div>
        <div className="grid" style={{ alignContent: "start" }}>
          <div className="glass card" data-spec="Evidence · GET /evidence/{run}/{file}">
            <h2>Evidence</h2>
            {clip ? (
              <video src={`/evidence/${run.id}/${clip}`} controls muted preload="metadata" style={{ width: "100%", borderRadius: 8, background: "#0B1220", display: "block" }} />
            ) : run.files.includes("shot.png") ? (
              <div className="thumb" style={{ aspectRatio: "16/9" }}><img src={`/evidence/${run.id}/shot.png`} alt="Screenshot at the end of the run" style={{ width: "100%", height: "100%", objectFit: "cover" }} /><span>shot.png</span></div>
            ) : <p className="small muted">No picture saved for this run.</p>}
            <p className="small muted" style={{ margin: "6px 0 0" }}>{clip ? "Clip kept because the run failed." : "Passing runs keep only a screenshot."}</p>
            <div style={{ display: "flex", gap: 8, margin: "12px 0 10px", flexWrap: "wrap" }}>
              {run.files.map((f) => (
                <a key={f} className="btn btn-sm" href={`/evidence/${run.id}/${f}`} download style={{ textDecoration: "none" }}><Icon id="i-download" />{f}</a>
              ))}
            </div>
            {run.files.includes("trace.zip") && <CopyCmd cmd={`npx playwright show-trace runs/${run.id}/trace.zip`} toast={toast} />}
            <p className="small muted" style={{ margin: "8px 0 0" }}><Icon id="i-lock" cls="icon" /> URLs are saved without query strings (tokens). Login files are never served.</p>
          </div>
          <div className="glass card" data-spec="POST /api/runs/{id}/label">
            <h2>Was this a real problem?</h2>
            <div className="label-row">
              {[["real", "Real problem"], ["false", "False alarm"], ["unsure", "Not sure"]].map(([k, t]) => (
                <button key={k} className="btn btn-sm" aria-pressed={label === k} onClick={() => save(k)}>{t}</button>
              ))}
            </div>
            <p className="small muted" style={{ margin: "8px 0 0" }}>Labels feed the false-alert rate and the test set.</p>
          </div>
        </div>
      </div>
    </section>
  );
}

function CopyCmd({ cmd, toast }: { cmd: string; toast: (m: string) => void }) {
  return (
    <div className="cmd"><code>{cmd}</code>
      <button className="btn btn-sm btn-ghost" aria-label="Copy command"
        onClick={() => (navigator.clipboard ? navigator.clipboard.writeText(cmd) : Promise.reject()).then(() => toast("Command copied"), () => toast("Select the text to copy"))}>
        <Icon id="i-copy" />
      </button>
    </div>
  );
}

// ---------------------------------------------------------------- incidents

function IncidentsView({ ov }: { ov: Overview }) {
  return (
    <section className="view on" aria-labelledby="h-inc">
      <div className="page-head"><div><h1 id="h-inc">Incidents</h1><p>Opened after 2 failed runs in a row; closed by the next pass.</p></div></div>
      <div className="glass card" data-spec="GET /api/overview → incidents">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Status</th><th>Target</th><th>Reason</th><th>Started</th><th>Duration</th><th>Runs</th></tr></thead>
            <tbody>
              {ov.incidents.map((i) => (
                <tr key={i.target + i.started_at} className="click" tabIndex={0}
                  onClick={() => (location.hash = `run/${i.runs[i.runs.length - 1]}`)} onKeyDown={(e) => e.key === "Enter" && (location.hash = `run/${i.runs[i.runs.length - 1]}`)}>
                  <td>{i.open ? <Badge c="b-bad" i="i-alert">Open</Badge> : <Badge c="b-ok" i="i-check">Resolved</Badge>}</td>
                  <td><b>{i.target}</b> <span className="type">{ov.targets.find((t) => t.id === i.target)?.type}</span></td>
                  <td>{i.reason}</td>
                  <td className="num" title={i.started_at}>{dayTime(i.started_at)}</td>
                  <td className="num">{duration(i.started_at, i.ended_at)}</td>
                  <td className="num">{i.runs.length}</td>
                </tr>
              ))}
              {!ov.incidents.length && <tr><td colSpan={6} className="muted">No incidents: no target has failed twice in a row.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- health

function HealthView({ ov, status, now }: { ov: Overview; status: Status | null; now: number }) {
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

// ---------------------------------------------------------------- targets

function TargetsView({ targets }: { targets: Target[] }) {
  return (
    <section className="view on" aria-labelledby="h-tg">
      <div className="page-head"><div><h1 id="h-tg">Targets</h1><p>Read-only view of <span className="mono">targets.yaml</span>. Edit the file, not this page.</p></div></div>
      <div className="glass card" data-spec="targets.yaml via check.load_targets()">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Id</th><th>Type</th><th>Env</th><th>Audio</th><th>Watch</th><th>Auth</th><th>Page</th></tr></thead>
            <tbody>
              {targets.map((t) => (
                <tr key={t.id}>
                  <td className="mono">{t.id}</td><td>{t.type} <span className="type">{t.kind}</span></td><td>{t.env}</td>
                  <td>{t.audio ? "checked" : "off"}</td><td className="num">{t.window_s ?? "—"} s</td>
                  <td>{t.auth === "required" ? (t.logged_in ? <Badge c="b-ok" i="i-check">logged in</Badge> : <Badge c="b-idle" i="i-lock">login needed</Badge>) : "none"}</td>
                  <td className="mono" title={t.url} style={{ maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.url.replace(/^https?:\/\//, "")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
