import { useState } from "react";
import { sendJSON } from "../api/client";
import type { Monitor, MonitorItem, MonitorOptions, MonitorRun, MonitorRunItem, Status } from "../api/types";
import { STEP_STATUS } from "../constants/labels";
import { runSelected, useMonitorOptions, useMonitors } from "../hooks/useMonitors";
import { ago, dayTime } from "../utils/format";
import { Badge } from "./Badge";
import { Icon } from "./Icon";
import { JobControl, runWord } from "./JobControl";
import { LogPanel } from "./LogPanel";
import { DAYS, MonitorEditor, type Preset } from "./MonitorEditor";

export const ITEM_STATE: Record<string, [string, string, string]> = {
  ...STEP_STATUS, QUEUED: ["b-idle", "i-clock", "Waiting"], RUNNING: ["b-info", "i-play", "Running"],
  CANCELLED: ["b-idle", "i-x", "Cancelled"], ABORTED: ["b-warn", "i-x", "Aborted"], ERROR: ["b-warn", "i-alert", "Could not run"],
};

export const itemLabel = (it: MonitorItem, opts: MonitorOptions | null, title?: string) =>
  it.kind === "check" ? `${opts?.targets.find((t) => t.id === it.target)?.title ?? it.target} · ${it.tests.length} test${it.tests.length === 1 ? "" : "s"}`
    : it.kind === "flow" ? `Flow: ${opts?.flows.find((f) => f.id === it.flow)?.name ?? `#${it.flow}`}`
      : it.kind === "search" ? `"${it.name}"${[it.type !== "any" && it.type, it.language, it.season && `S${it.season}`, it.episode && `E${it.episode}`].filter(Boolean).map((x) => ` · ${x}`).join("")}`
        : it.kind === "title" ? title ?? `Title #${it.id}` : `Catalogue: ${it.limit} titles`;
/** A monitor's items in one line: checks and flows by name, searched names (D-76) and catalogue titles as counts. */
const itemsLine = (m: Monitor, opts: MonitorOptions) => {
  const named = m.items.filter((i) => i.kind !== "title" && i.kind !== "search");
  const n = m.items.filter((i) => i.kind === "title").length, q = m.items.filter((i) => i.kind === "search").length;
  return [...named.slice(0, 4).map((it) => itemLabel(it, opts)), ...(named.length > 4 ? [`+${named.length - 4} more`] : []),
    ...(q ? [`${q} name${q === 1 ? "" : "s"} by search`] : []), ...(n ? [`${n} title${n === 1 ? "" : "s"}`] : [])].join(" → ");
};

const MON_STATE: Record<Monitor["state"], [string, string, string]> = {
  running: ["b-ok", "i-play", "Running"], paused: ["b-warn", "i-pause", "Paused"], stopped: ["b-idle", "i-minus", "Stopped"],
};
const dayList = (d: number[] = []) => d.length === 7 ? "every day" : d.join() === "0,1,2,3,4" ? "Mon–Fri" : d.map((i) => DAYS[i]).join(", ");
/** How often, in words (D-72): every N minutes keeps separate Live TV and VOD frequencies. */
/** D-122: " · from 9 Dec, 18:00 · until 10 Dec, 06:00" when the schedule has a time window. */
const window_ = (m: Monitor) => `${m.active_from ? ` · from ${dayTime(m.active_from)}` : ""}${m.active_until ? ` · until ${dayTime(m.active_until)}` : ""}`;
const how = (m: Monitor) => how0(m) + (m.mode === "once" ? "" : window_(m));
const how0 = (m: Monitor) => {
  if (m.mode === "once") return "Run by hand";
  if (m.mode === "continuous") return "Continuous";
  const s = m.schedule;
  const tz = s?.tz ? ` (${s.tz})` : "";
  if (!s || s.type === "interval") return [m.live_every_min && `Live TV every ${m.live_every_min} min`, m.vod_every_min && `VOD every ${m.vod_every_min} min`].filter(Boolean).join(" · ");
  if (s.type === "once") return `Once on ${s.at?.replace("T", " ")}${tz}`;
  return `${s.type === "daily" ? "Daily" : dayList(s.days)} at ${(s.times ?? []).join(", ")}${tz}`;
};
const testsOf = (m: Monitor, opts: MonitorOptions) => {
  const ids = [...new Set(m.items.flatMap((i) => (i.kind === "check" || i.kind === "title" || i.kind === "search" ? i.tests : [])))];
  const names = ids.map((id) => opts.tests.find((t) => t.id === id)?.name ?? id);
  return names.length ? `${names.slice(0, 3).join(", ")}${names.length > 3 ? ` +${names.length - 3}` : ""}` : "";
};

/** Overview (D-64, D-71, D-72): pick test cases and flows with checkboxes, then Run now or Schedule; the run in
 * progress with Abort; the schedules with Run now / Pause / Resume / Edit / Duplicate / Delete; the latest runs with
 * Cancel / Abort. The API checks every rule again (pauses, minimum interval, environment, one run at a time). */
export function Monitors({ project, status, toast, targets, extra = [], part, quick = false, titleIds = [] }: {
  project: string; status: Status | null; toast: (m: string) => void; targets?: string[]; extra?: MonitorItem[];
  quick?: boolean;  // Run "Does it play?": a catalogue batch with the built-in playback checks; no test cases to pick
  titleIds?: string[];  // Run "Full test": picked movies / shows, run with the test cases picked here
  part?: "run" | "schedules";  // Run screen: picking and running only; Schedules screen: the saved monitors only; Overview: both
}) {
  const { monitors, runs, reload } = useMonitors(project);
  const opts = useMonitorOptions(project);
  const [edit, setEdit] = useState<Monitor | "new" | null>(null);
  const [preset, setPreset] = useState<Preset | undefined>();
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [chooseOpen, setChooseOpen] = useState(false);  // Run: the test list stays folded; all tests by default
  const [started, setStarted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [archived, setArchived] = useState(false);
  if (!opts) return <div className="glass card">Loading…</div>;
  const tests0 = opts.tests.map((t) => t.id);  // "All tests" on Run = every test case (flows stay a choice)
  if (part === "run" && !started) { setStarted(true); setPicked(new Set(tests0)); }  // all tests by default
  const act = (method: "POST" | "DELETE", url: string, body: unknown, ok: string) =>
    sendJSON(method, url, method === "DELETE" ? undefined : body)
      .then(() => { toast(ok); reload(); }).catch((e: Error) => toast(e.message));
  const list = (monitors ?? []).filter((m) => archived || !m.archived);
  const current = runs.find((r) => r.state === "running") ?? runs.find((r) => r.state === "queued");
  const blocked = status?.state === "paused" ? "All checks are paused (kill switch, top right)" : opts.paused ? "This project is paused (Project Settings)" : "";
  const envOf = (id: number | null) => opts.environments.find((e) => e.id === id)?.name;
  const accOf = (id: number | null) => opts.accounts.find((a) => a.id === id)?.label;

  const choices = [...opts.tests.map((t) => ({ id: t.id, name: t.name, group: t.category })),
    ...opts.flows.map((f) => ({ id: `flow:${f.id}`, name: f.name, group: "Test flows" }))];
  const groups = [...new Set(choices.map((c) => c.group))];
  const all = choices.length > 0 && picked.size === choices.length;
  const flipPick = (id: string) => { const n = new Set(picked); if (n.has(id)) n.delete(id); else n.add(id); setPicked(n); };
  const runNow = () => {
    setBusy(true);
    const tests = [...picked].filter((k) => !k.startsWith("flow:"));
    const titleItems: MonitorItem[] = quick ? [] : titleIds.map((id) => ({ kind: "title" as const, id, tests, on_fail: "continue" as const }));
    runSelected(project, quick ? [] : [...picked], quick ? [] : targets, [...extra, ...titleItems]).then((rid) => toast(`Queued as monitor run #${rid}: it starts when the stream is free`))
      .catch((e: Error) => toast(e.message)).finally(() => { setBusy(false); reload(); });
  };
  const schedule = () => {
    setPreset({ tests: [...picked].filter((k) => !k.startsWith("flow:")), flows: [...picked].filter((k) => k.startsWith("flow:")).map((k) => Number(k.slice(5))),
      ...(titleIds.length ? { titles: titleIds } : {}) });
    setEdit("new");
  };

  const see = part === "run" ? " · see Schedules" : "";
  return (
    <>
      {part !== "schedules" && quick && <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>2. What it checks<span className="sub">the same for every title · no test cases to pick</span></h2>
        <ul className="small" style={{ margin: "0 0 8px", paddingLeft: 18, columns: 2 }}>
          <li>Starts playing within 15 s</li><li>No buffering while it plays</li><li>Picture keeps moving (not frozen)</li>
          <li>Not a black screen</li><li>Has sound</li><li>No player error, stream not refused</li>
          <li>"Not released yet" from aha = Not available, not a fault</li><li>Each title played 20 s, one after another</li>
        </ul>
        {blocked && <p className="notice">{blocked}: nothing starts until it is resumed.</p>}
        <div className="run-bar">
          <button className="btn btn-primary" disabled={busy || !!blocked || !extra.length} onClick={runNow}><Icon id="i-play" />Run now</button>
          <button className="btn" disabled title="A quick check runs by hand only: at most 200 titles, then you look at the results (safety rule)"><Icon id="i-clock" />Schedule…</button>
          <span className="muted small">by hand only · at most 200 per run · results: Catalogue page (Last check) and History</span>
        </div>
      </div>}
      {part === "run" && !quick && <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>2. What to test</h2>
        <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
          <label className="check"><input type="checkbox" checked={tests0.every((id) => picked.has(id))} onChange={() => setPicked(tests0.every((id) => picked.has(id)) ? new Set() : new Set(tests0))} />
            <b>All tests ({tests0.length})</b>{!tests0.every((id) => picked.has(id)) && <span className="small muted"> · {picked.size} chosen</span>}</label>
          <button type="button" className="btn btn-sm" aria-expanded={chooseOpen} onClick={() => setChooseOpen(!chooseOpen)}>{chooseOpen ? "▾ Hide tests" : "▸ Choose tests"}</button>
        </div>
        {chooseOpen && <div className="pick" style={{ marginTop: 10 }}>{groups.map((g) => (
          <fieldset key={g}><legend>{g}</legend>{choices.filter((c) => c.group === g).map((c) => (
            <label key={c.id} className="check"><input type="checkbox" checked={picked.has(c.id)} onChange={() => flipPick(c.id)} />{c.name}</label>))}</fieldset>))}</div>}
        {blocked && <p className="notice">{blocked}: nothing starts until it is resumed.</p>}
        <div className="run-bar">
          <button className="btn btn-primary" disabled={busy || !!blocked || !(targets?.length || titleIds.length || extra.length) || (!picked.size && !extra.length)} onClick={runNow}><Icon id="i-play" />Run now</button>
          <button className="btn" disabled={busy || !picked.size || extra.length > 0} onClick={schedule}
            title={extra.length ? "\"All …\" plays 200 per run by hand only (safety rule): remove it to schedule" : "Choose when and how often, then save"}><Icon id="i-clock" />Schedule…</button>
          <span className="muted small">{!(targets?.length || titleIds.length || extra.length) ? "pick something to play first"
            : `${(targets?.length ?? 0) + titleIds.length ? `${(targets?.length ?? 0) + titleIds.length} picked · ${picked.size} test${picked.size === 1 ? "" : "s"}` : ""}${extra.length ? `${(targets?.length ?? 0) + titleIds.length ? " · " : ""}+ up to 200 from \"All …\"` : ""}`}</span>
        </div>
      </div>}
      {part !== "schedules" && part !== "run" && !quick && <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Test cases and flows<span className="sub">{picked.size} of {choices.length} selected · {targets ? `on ${targets.length} channel${targets.length === 1 ? "" : "s"}${titleIds.length ? ` and ${titleIds.length} title${titleIds.length === 1 ? "" : "s"}` : ""}` : "on every target of the project"}</span>
          <span style={{ flex: 1 }} />
          <label className="check small"><input type="checkbox" checked={all} onChange={() => setPicked(all ? new Set() : new Set(choices.map((c) => c.id)))} />Select all</label></h2>
        <div className="pick">{groups.map((g) => (
          <fieldset key={g}><legend>{g}</legend>{choices.filter((c) => c.group === g).map((c) => (
            <label key={c.id} className="check"><input type="checkbox" checked={picked.has(c.id)} onChange={() => flipPick(c.id)} />{c.name}</label>))}</fieldset>))}
          {!opts.flows.length && <p className="small muted" style={{ margin: 0 }}>No published test flows yet.</p>}</div>
        {blocked && <p className="notice">{blocked}: nothing starts until it is resumed.</p>}
        <div className="run-bar">
          <button className="btn btn-primary" disabled={busy || !!blocked || (!picked.size && !extra.length) || (part === "run" && !(targets?.length || titleIds.length))} onClick={runNow}><Icon id="i-play" />Run now</button>
          <button className="btn" disabled={busy || !picked.size} onClick={schedule} title="Choose when, where and how often, then save"><Icon id="i-clock" />Schedule…</button>
          <span className="muted small">no retries on a platform · streams at once: Project Settings</span>
        </div>
      </div>}

      {part !== "schedules" && current && <div className="glass card" style={{ marginBottom: 14 }}><LiveStrip run={current} status={status} opts={opts} toast={toast}
        next={(() => { const m = monitors?.find((x) => x.id === current.monitor_id); return m?.state === "running" ? [m.next_live_at, m.next_vod_at].filter(Boolean).sort()[0] ?? null : null; })()} /></div>}

      {part !== "run" && <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Schedules and monitors<span className="sub">{list.length}</span>
          <span style={{ flex: 1 }} />
          <label className="check small" style={{ marginRight: 10 }}><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} />Show deleted</label>
          <button className="btn btn-sm" onClick={() => { setPreset(undefined); setEdit("new"); }}><Icon id="i-clock" />New</button></h2>
        {monitors && !list.length && <p className="small muted" style={{ margin: 0 }}>Nothing scheduled yet. Pick test cases above and press Schedule.</p>}
        <div className="mon-list">{list.map((m) => {
          const st = MON_STATE[m.state];
          const waiting = runs.some((r) => r.monitor_id === m.id && (r.state === "queued" || r.state === "running"));
          const next = [m.next_live_at, m.next_vod_at].filter(Boolean).sort()[0];
          const lw = m.last ? runWord(m.last.state) : null;
          const tests = testsOf(m, opts);
          return (
            <article key={m.id} className="mon glass-strong" aria-label={m.name}>
              <div className="mon-top"><div><b>{m.name}</b>{m.archived && <span className="muted small"> · deleted (history kept)</span>}
                <div className="small muted">{how(m)}{m.window_s ? ` · ${m.window_s} s playback` : ""} · {m.alerts.slack ? `Slack after ${m.alerts.after}` : "no Slack"}</div>
                <div className="small muted">{envOf(m.environment_id) ?? "any environment"} · {accOf(m.account_id) ?? "targets' own login"}</div></div>
                <Badge c={st[0]} i={st[1]}>{st[2]}</Badge></div>
              <div className="small mon-items">{tests && <>Tests: {tests} · </>}{itemsLine(m, opts)}</div>
              <div className="small">{lw ? <>Last <Badge c={lw[0]} i={lw[1]}>{lw[2]}</Badge> <a href={`#monitorrun/${m.last!.id}`}>{ago(m.last!.ended_at ?? m.last!.started_at ?? m.last!.created_at)}</a></> : <span className="muted">Never run</span>}
                {m.mode !== "once" && <span className="muted"> · next {m.state === "running" && next ? dayTime(next) : m.state === "running" ? "none left" : "— (not running)"}</span>}</div>
              {!m.archived ? <div className="mon-actions">
                <button className="btn btn-sm btn-primary" disabled={!!blocked || waiting} title={waiting ? "A run of it is waiting or running" : "Run every item once now"}
                  onClick={() => act("POST", `/api/monitors/${m.id}/run`, undefined, `${m.name}: queued`)}><Icon id="i-play" />Run now</button>
                {m.mode !== "once" && m.state === "stopped" && <button className="btn btn-sm" disabled={!!blocked} onClick={() => act("POST", `/api/monitors/${m.id}/state`, { state: "running" }, `${m.name}: started`)}><Icon id="i-clock" />{m.mode === "continuous" ? "Start continuous" : "Start schedule"}</button>}
                {m.state === "running" && <button className="btn btn-sm" onClick={() => act("POST", `/api/monitors/${m.id}/state`, { state: "paused" }, `${m.name}: paused`)}><Icon id="i-pause" />Pause</button>}
                {m.state === "paused" && <button className="btn btn-sm" disabled={!!blocked} onClick={() => act("POST", `/api/monitors/${m.id}/state`, { state: "running" }, `${m.name}: resumed`)}><Icon id="i-play" />Resume</button>}
                {m.state !== "stopped" && <button className="btn btn-sm" onClick={() => act("POST", `/api/monitors/${m.id}/state`, { state: "stopped" }, `${m.name}: stopped`)}><Icon id="i-minus" />Stop schedule</button>}
                <button className="btn btn-sm" onClick={() => { setPreset(undefined); setEdit(m); }}>Edit</button>
                <button className="btn btn-sm" onClick={() => act("POST", `/api/monitors/${m.id}/duplicate`, undefined, `${m.name}: copied (paused)`)}>Duplicate</button>
                <button className="btn btn-sm" onClick={() => window.confirm(`Delete "${m.name}"? It stops and its waiting run is cancelled. Past runs, results and evidence stay in Run > History.`)
                  && act("DELETE", `/api/monitors/${m.id}`, undefined, `${m.name}: deleted (history kept)`)}><Icon id="i-x" />Delete</button>
              </div> : <div className="mon-actions"><button className="btn btn-sm" onClick={() => act("POST", `/api/monitors/${m.id}/archive`, { archived: false }, `${m.name}: restored`)}>Restore</button></div>}
            </article>);
        })}</div>
      </div>}

      {!part && <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Recent runs<a className="sub" href="#runs">all</a></h2>
        {!runs.length ? <p className="small muted" style={{ margin: 0 }}>No runs yet.</p> : runs.slice(0, 8).map((r) => {
          const w = runWord(r.state, r.job_cancel);
          return (
            <div key={r.id} className="sched-row">
              <div><a href={`#monitorrun/${r.id}`}>{r.name}</a> <span className="small muted">#{r.id} · {ago(r.ended_at ?? r.started_at ?? r.created_at)}</span>
                {r.results.note ? <div className="small muted">{r.results.note}</div> : null}</div>
              <Badge c={w[0]} i={w[1]}>{w[2]}</Badge>
              <JobControl job={r.job_id} state={r.state} aborting={r.job_cancel} toast={(t) => { toast(t); reload(); }} />
            </div>);
        })}
      </div>}
      {edit && <MonitorEditor project={project} opts={opts} mon={edit === "new" ? null : edit} preset={edit === "new" ? preset : undefined}
        onClose={() => setEdit(null)} onSaved={(m) => {
          const isNew = edit === "new";
          setEdit(null);
          if (isNew && m.mode !== "once") act("POST", `/api/monitors/${m.id}/state`, { state: "running" }, `Saved and started ${m.name}${see}`);  // refused while paused: says why
          else { toast(`Saved ${m.name}${see}`); reload(); }
        }} />}
    </>
  );
}

/** A monitor run: each item's state with links to its evidence (check) or steps (flow); the log while it plays;
 * Cancel while it waits, Abort while it runs (Aborting until the worker has closed the browser). */
/** Manual Retry (D-90): queues one failed item again. A platform item (aha) asks the person to confirm first. */
/** n = null: Retry all (D-114), every failed or could-not-run item as one new run. */
async function retryItem(run: number, n: number | null, toast?: (m: string) => void) {
  const say = toast ?? ((m: string) => window.alert(m));
  const url = n == null ? `/api/monitor-runs/${run}/retry` : `/api/monitor-runs/${run}/items/${n}/retry`;
  const send = (confirm: boolean) => sendJSON<{ run: number }>("POST", url, { confirm });
  try {
    let r: { run: number };
    try { r = await send(false); } catch (e) {
      const msg = (e as Error).message;
      if (!msg.includes("confirm to queue") || !window.confirm(`${msg}. Queue it?`)) throw e;
      r = await send(true);
    }
    say(`Retry queued as run #${r.run}`);
    window.location.hash = `#monitorrun/${r.run}`;
  } catch (e) { say((e as Error).message); }
}

export function LiveStrip({ run, status, opts, toast, next }: { run: MonitorRun; status: Status | null; opts: MonitorOptions | null; toast?: (m: string) => void; next?: string | null }) {
  const items: MonitorRunItem[] = run.results.items ?? (run.definition.items ?? []).map((item, i) => ({ n: i + 1, kind: item.kind, item, state: "QUEUED" }));
  const finished = items.filter((i) => !["QUEUED", "RUNNING"].includes(i.state)).length;
  const count = (s: string) => items.filter((i) => i.state === s).length;
  const cur = status?.current;
  const w = runWord(run.state, run.job_cancel);
  const now = items.find((i) => i.state === "RUNNING");
  const nowTests = now && "tests" in now.item ? now.item.tests.map((id) => opts?.tests.find((t) => t.id === id)?.name ?? id) : [];
  const step = run.state === "running" && cur?.log?.length ? cur.log[cur.log.length - 1].replace(/^\S+\s+/, "") : "";
  return (
    <div aria-live="polite">
      <div className="mon-top"><b>{run.name}</b><span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>
        <Badge c={w[0]} i={w[1]}>{w[2]}</Badge><JobControl job={run.job_id} state={run.state} aborting={run.job_cancel} toast={toast} /></span></div>
      <div className="progress" aria-label={`${finished} of ${items.length} done`}><i style={{ width: `${(100 * finished) / Math.max(1, items.length)}%` }} /></div>
      {(() => {
        const again = items.filter((i) => ["FAILED", "ERROR"].includes(i.state) && i.kind !== "sweep").length;
        return again > 1 && !["queued", "running"].includes(run.state) &&
          <button className="btn btn-sm btn-primary" style={{ float: "right", whiteSpace: "nowrap" }} onClick={() => retryItem(run.id, null, toast)}>Retry all {again}</button>;
      })()}
      <p className="small" style={{ margin: "4px 0" }}>{finished} done · {items.length - finished} left · {count("PASSED")} passed · {count("FAILED")} failed{count("ERROR") ? ` · ${count("ERROR")} could not run` : ""}
        {next ? <span className="muted"> · next scheduled run {dayTime(next)}</span> : null}</p>
      {now && run.state === "running" && <p className="small" style={{ margin: "0 0 4px" }}><b>Now:</b> {itemLabel(now.item, opts, cur?.title)}
        {nowTests.length > 0 && <span className="muted"> · tests (one playback checks them all): {nowTests.slice(0, 4).join(", ")}{nowTests.length > 4 ? ` +${nowTests.length - 4}` : ""}</span>}
        {step && <><br /><span className="muted mono">step: {step}</span></>}</p>}
      <ol className="strip-items">
        {items.map((r) => {
          const s = ITEM_STATE[r.state] ?? ITEM_STATE.ERROR;
          return (
            <li key={r.n}>
              <Badge c={s[0]} i={s[1]}>{s[2]}</Badge> {itemLabel(r.item, opts, r.title)}
              {r.run_id && <> · <a href={`#run/${r.run_id}`}>evidence</a></>}
              {r.flow_run && <> · <a href={`#flowrun/${r.flow_run}`}>steps</a></>}
              {r.note && <span className="muted small"> · {r.note}</span>}
              {["FAILED", "ERROR"].includes(r.state) && r.kind !== "sweep" && !["queued", "running"].includes(run.state) &&
                <> <button className="btn btn-sm" onClick={() => retryItem(run.id, r.n, toast)}>Retry</button></>}
            </li>
          );
        })}
      </ol>
      {run.results.note && !["queued", "running"].includes(run.state) && <p className="small muted" style={{ margin: 0 }}>{run.results.note}</p>}
      {run.state === "running" && cur && <details><summary className="small">Show log</summary><LogPanel lines={(cur.log ?? []).slice(-15)} note={`${cur.target} · ${cur.elapsed_s} s`} /></details>}
      {run.state === "queued" && <p className="small muted" style={{ margin: 0 }}>Waiting for the worker (one stream at a time).</p>}
      {run.definition.retry_of && <p className="small muted" style={{ margin: 0 }}>Retry of {run.definition.retry_of.items ? `items ${run.definition.retry_of.items.join(", ")}` : `item ${run.definition.retry_of.item}`} of <a href={`#monitorrun/${run.definition.retry_of.run}`}>run #{run.definition.retry_of.run}</a> (started by a person, D-90).</p>}
    </div>
  );
}

/** The project's runs waiting or playing, each with Cancel / Abort (D-72); nothing when none. On Test Cases and Test Flows. */
export function ActiveRuns({ project, toast }: { project: string; toast: (m: string) => void }) {
  const { runs, reload } = useMonitors(project);
  const open = runs.filter((r) => r.state === "queued" || r.state === "running");
  if (!open.length) return null;
  return (
    <div className="glass card" style={{ marginBottom: 14 }} aria-live="polite">
      <h2>Running and waiting<span className="sub">{open.length} · one stream at a time</span></h2>
      {open.map((r) => { const w = runWord(r.state, r.job_cancel); return (
        <div key={r.id} className="sched-row">
          <div><a href={`#monitorrun/${r.id}`}>{r.name}</a> <span className="small muted">#{r.id} · asked {ago(r.created_at)}</span></div>
          <Badge c={w[0]} i={w[1]}>{w[2]}</Badge>
          <JobControl job={r.job_id} state={r.state} aborting={r.job_cancel} toast={(t) => { toast(t); reload(); }} />
        </div>); })}
    </div>
  );
}
