import { useState } from "react";
import { sendJSON } from "../api/client";
import type { Monitor, MonitorItem, MonitorOptions, MonitorRun, MonitorRunItem, Status } from "../api/types";
import { RUN_STATE, STEP_STATUS } from "../constants/labels";
import { useMonitorOptions, useMonitors } from "../hooks/useMonitors";
import { ago, clock } from "../utils/format";
import { Badge } from "./Badge";
import { Icon } from "./Icon";
import { LogPanel } from "./LogPanel";
import { MonitorEditor } from "./MonitorEditor";

const ITEM_STATE: Record<string, [string, string, string]> = {
  ...STEP_STATUS, QUEUED: ["b-idle", "i-clock", "Waiting"], RUNNING: ["b-info", "i-play", "Running"],
  CANCELLED: ["b-idle", "i-x", "Cancelled"], ERROR: ["b-warn", "i-alert", "Could not run"],
};

export const itemLabel = (it: MonitorItem, opts: MonitorOptions | null) =>
  it.kind === "check" ? `${it.target} · ${it.tests.length} test${it.tests.length === 1 ? "" : "s"}`
    : it.kind === "flow" ? `Flow: ${opts?.flows.find((f) => f.id === it.flow)?.name ?? `#${it.flow}`}` : `Catalogue: ${it.limit} titles`;

const word = (s: string) => RUN_STATE[s] ?? RUN_STATE.error;

const MON_STATE: Record<Monitor["state"], [string, string, string]> = {
  running: ["b-ok", "i-play", "Running"], paused: ["b-warn", "i-pause", "Paused"], stopped: ["b-idle", "i-minus", "Stopped"],
};
const how = (m: Monitor) => m.mode === "once" ? "Run once, by hand" : m.mode === "continuous" ? "Continuous"
  : [m.live_every_min && `Live TV every ${m.live_every_min} min`, m.vod_every_min && `VOD every ${m.vod_every_min} min`].filter(Boolean).join(" · ");

/** Overview (D-71): the project's monitors, each set up in full (environment, account, targets, tests, flows,
 * playback, Live TV / VOD frequency, alerts) and run once, scheduled or continuous, with Pause / Resume / Stop;
 * the run in progress and the latest runs. The API checks every rule again (pauses, minimum interval, environment). */
export function Monitors({ project, status, toast }: { project: string; status: Status | null; toast: (m: string) => void }) {
  const { monitors, runs, reload } = useMonitors(project);
  const opts = useMonitorOptions(project);
  const [edit, setEdit] = useState<Monitor | "new" | null>(null);
  const [archived, setArchived] = useState(false);
  if (!opts) return <div className="glass card">Loading…</div>;
  const act = (url: string, body: unknown, ok: string) => sendJSON("POST", url, body).then(() => { toast(ok); reload(); }).catch((e: Error) => toast(e.message));
  const list = (monitors ?? []).filter((m) => archived || !m.archived);
  const current = runs.find((r) => r.state === "running") ?? runs.find((r) => r.state === "queued");
  const blocked = status?.state === "paused" ? "All checks are paused (kill switch, top right)" : opts.paused ? "This project is paused (Project Settings)" : "";
  const envOf = (id: number | null) => opts.environments.find((e) => e.id === id)?.name;
  const accOf = (id: number | null) => opts.accounts.find((a) => a.id === id)?.label;

  return (
    <>
      <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Monitors<span className="sub">{list.length} · one stream at a time · no retries on a platform</span>
          <span style={{ flex: 1 }} />
          <label className="check small" style={{ marginRight: 10 }}><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} />Show archived</label>
          <button className="btn btn-primary btn-sm" onClick={() => setEdit("new")}><Icon id="i-play" />New monitor</button></h2>
        {blocked && <p className="notice">{blocked}: nothing starts until it is resumed.</p>}
        {monitors && !list.length && <p className="small muted" style={{ margin: 0 }}>No monitors yet. Create one, or run test cases straight from the Test Cases page.</p>}
        <div className="mon-list">{list.map((m) => {
          const st = MON_STATE[m.state];
          const waiting = runs.some((r) => r.monitor_id === m.id && (r.state === "queued" || r.state === "running"));
          const next = [m.next_live_at, m.next_vod_at].filter(Boolean).sort()[0];
          const lw = m.last ? (RUN_STATE[m.last.state] ?? RUN_STATE.error) : null;
          return (
            <article key={m.id} className="mon glass-strong" aria-label={m.name}>
              <div className="mon-top"><div><b>{m.name}</b>{m.archived && <span className="muted small"> · archived</span>}
                <div className="small muted">{how(m)}{m.window_s ? ` · ${m.window_s} s playback` : ""} · {m.alerts.slack ? `Slack after ${m.alerts.after}` : "no Slack"}</div>
                <div className="small muted">{envOf(m.environment_id) ?? "any environment"} · {accOf(m.account_id) ?? "targets' own login"}</div></div>
                <Badge c={st[0]} i={st[1]}>{st[2]}</Badge></div>
              <div className="small mon-items">{m.items.slice(0, 4).map((it) => itemLabel(it, opts)).join(" → ")}{m.items.length > 4 ? ` → +${m.items.length - 4} more` : ""}</div>
              <div className="small">{lw ? <>Last <Badge c={lw[0]} i={lw[1]}>{lw[2]}</Badge> <a href={`#monitorrun/${m.last!.id}`}>{ago(m.last!.ended_at ?? m.last!.started_at ?? m.last!.created_at)}</a></> : <span className="muted">Never run</span>}
                {m.state === "running" && next ? <span className="muted"> · next {clock(next)}</span> : null}</div>
              {!m.archived ? <div className="mon-actions">
                <button className="btn btn-sm btn-primary" disabled={!!blocked || waiting} title={waiting ? "A run of it is waiting or running" : "Run every item once now"}
                  onClick={() => act(`/api/monitors/${m.id}/run`, undefined, `${m.name}: queued`)}><Icon id="i-play" />Run once</button>
                {m.mode !== "once" && m.state === "stopped" && <button className="btn btn-sm" disabled={!!blocked} onClick={() => act(`/api/monitors/${m.id}/state`, { state: "running" }, `${m.name}: started`)}><Icon id="i-clock" />{m.mode === "continuous" ? "Start continuous" : "Start schedule"}</button>}
                {m.state === "running" && <button className="btn btn-sm" onClick={() => act(`/api/monitors/${m.id}/state`, { state: "paused" }, `${m.name}: paused`)}><Icon id="i-pause" />Pause</button>}
                {m.state === "paused" && <button className="btn btn-sm" disabled={!!blocked} onClick={() => act(`/api/monitors/${m.id}/state`, { state: "running" }, `${m.name}: resumed`)}><Icon id="i-play" />Resume</button>}
                {m.state !== "stopped" && <button className="btn btn-sm" onClick={() => act(`/api/monitors/${m.id}/state`, { state: "stopped" }, `${m.name}: stopped`)}><Icon id="i-x" />Stop</button>}
                <button className="btn btn-sm" onClick={() => setEdit(m)}>Edit</button>
                <button className="btn btn-sm" onClick={() => act(`/api/monitors/${m.id}/archive`, { archived: true }, `${m.name}: archived`)}>Archive</button>
              </div> : <div className="mon-actions"><button className="btn btn-sm" onClick={() => act(`/api/monitors/${m.id}/archive`, { archived: false }, `${m.name}: restored`)}>Restore</button></div>}
            </article>);
        })}</div>
      </div>

      {current && <div className="glass card" style={{ marginBottom: 14 }}><LiveStrip run={current} status={status} opts={opts} /></div>}

      <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Recent runs<a className="sub" href="#monitorruns">all</a></h2>
        {!runs.length ? <p className="small muted" style={{ margin: 0 }}>No runs yet.</p> : runs.slice(0, 8).map((r) => (
          <div key={r.id} className="sched-row">
            <div><a href={`#monitorrun/${r.id}`}>{r.name}</a> <span className="small muted">#{r.id} · {ago(r.ended_at ?? r.started_at ?? r.created_at)}</span>
              {r.results.note ? <div className="small muted">{r.results.note}</div> : null}</div>
            <Badge c={word(r.state)[0]} i={word(r.state)[1]}>{word(r.state)[2]}</Badge>
          </div>))}
      </div>
      {edit && <MonitorEditor project={project} opts={opts} mon={edit === "new" ? null : edit} onClose={() => setEdit(null)}
        onSaved={(m) => { setEdit(null); toast(`Saved ${m.name}`); reload(); }} />}
    </>
  );
}

/** A monitor run: each item's state with links to its evidence (check) or steps (flow); the log while it plays. */
export function LiveStrip({ run, status, opts }: { run: MonitorRun; status: Status | null; opts: MonitorOptions | null }) {
  const items: MonitorRunItem[] = run.results.items ?? (run.definition.items ?? []).map((item, i) => ({ n: i + 1, kind: item.kind, item, state: "QUEUED" }));
  const finished = items.filter((i) => !["QUEUED", "RUNNING"].includes(i.state)).length;
  const cur = status?.current;
  return (
    <div aria-live="polite">
      <div className="mon-top"><b>{run.name}</b><Badge c={word(run.state)[0]} i={word(run.state)[1]}>{word(run.state)[2]}</Badge></div>
      <div className="progress" aria-label={`${finished} of ${items.length} done`}><i style={{ width: `${(100 * finished) / Math.max(1, items.length)}%` }} /></div>
      <ol className="strip-items">
        {items.map((r) => {
          const s = ITEM_STATE[r.state] ?? ITEM_STATE.ERROR;
          return (
            <li key={r.n}>
              <Badge c={s[0]} i={s[1]}>{s[2]}</Badge> {itemLabel(r.item, opts)}
              {r.run_id && <> · <a href={`#run/${r.run_id}`}>evidence</a></>}
              {r.flow_run && <> · <a href={`#flowrun/${r.flow_run}`}>steps</a></>}
              {r.note && <span className="muted small"> · {r.note}</span>}
            </li>
          );
        })}
      </ol>
      {run.state === "running" && cur && <details><summary className="small">Show log</summary><LogPanel lines={(cur.log ?? []).slice(-15)} note={`${cur.target} · ${cur.elapsed_s} s`} /></details>}
      {run.state === "queued" && <p className="small muted" style={{ margin: 0 }}>Waiting for the worker (one stream at a time).</p>}
    </div>
  );
}
