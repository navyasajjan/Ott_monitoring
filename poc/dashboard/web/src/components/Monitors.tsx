import { useState } from "react";
import { sendJSON } from "../api/client";
import type { Monitor, MonitorItem, MonitorOptions, MonitorRun, MonitorRunItem, Status } from "../api/types";
import { RUN_STATE, STEP_STATUS } from "../constants/labels";
import { useMonitorOptions, useMonitors } from "../hooks/useMonitors";
import { ago, clock } from "../utils/format";
import { Badge } from "./Badge";
import { Icon } from "./Icon";
import { LogPanel } from "./LogPanel";

const ITEM_STATE: Record<string, [string, string, string]> = {
  ...STEP_STATUS, QUEUED: ["b-idle", "i-clock", "Waiting"], RUNNING: ["b-info", "i-play", "Running"],
  CANCELLED: ["b-idle", "i-x", "Cancelled"], ERROR: ["b-warn", "i-alert", "Could not run"],
};
const RUN_NOW = "Run now";  // the one reusable run-once monitor per project

export const itemLabel = (it: MonitorItem, opts: MonitorOptions | null) =>
  it.kind === "check" ? `${it.target} · ${it.tests.length} test${it.tests.length === 1 ? "" : "s"}`
    : it.kind === "flow" ? `Flow: ${opts?.flows.find((f) => f.id === it.flow)?.name ?? `#${it.flow}`}` : `Catalogue: ${it.limit} titles`;

const word = (s: string) => RUN_STATE[s] ?? RUN_STATE.error;

/** Overview (plan v2 M3, simplified on request, D-64): pick test cases, then Run now or Schedule. Everything else
 * uses defaults (all targets of the project, each target's playback length, no Slack, carry on after a failure).
 * The API checks every safety rule again (targets of this project, minimum interval, paused, one run at a time). */
export function Monitors({ project, status, toast }: { project: string; status: Status | null; toast: (m: string) => void }) {
  const { monitors, runs, reload } = useMonitors(project);
  const opts = useMonitorOptions(project);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [liveEvery, setLiveEvery] = useState<number | "">("");
  const [vodEvery, setVodEvery] = useState<number | "">("");
  const [busy, setBusy] = useState(false);
  if (!opts) return <div className="glass card">Loading…</div>;

  const tests = [...opts.tests.map((t) => ({ id: t.id, name: t.name })), ...opts.flows.map((f) => ({ id: `flow:${f.id}`, name: `${f.name} (flow)` }))];
  const all = picked.size === tests.length;
  const flip = (id: string) => { const n = new Set(picked); if (n.has(id)) n.delete(id); else n.add(id); setPicked(n); };
  const hasLive = opts.targets.some((t) => t.live);
  const hasVod = opts.targets.some((t) => !t.live) || opts.flows.some((f) => picked.has(`flow:${f.id}`));
  const live = liveEvery === "" ? opts.min_interval_min : liveEvery;  // Live TV and VOD each have their own interval
  const vod = vodEvery === "" ? opts.min_interval_min : vodEvery;
  const items = (): MonitorItem[] => {
    const checks = opts.tests.filter((t) => picked.has(t.id)).map((t) => t.id);
    return [
      ...(checks.length ? opts.targets.map((t) => ({ kind: "check" as const, target: t.id, tests: checks, on_fail: "continue" as const })) : []),
      ...opts.flows.filter((f) => picked.has(`flow:${f.id}`)).map((f) => ({ kind: "flow" as const, flow: f.id, on_fail: "continue" as const })),
    ];
  };
  const fail = (e: Error) => toast(e.message);
  const done = () => { setBusy(false); reload(); };

  const runNow = () => {
    setBusy(true);
    const body = { name: RUN_NOW, items: items(), mode: "once" };
    const mine = monitors?.find((m) => m.name === RUN_NOW && m.mode === "once" && !m.archived);
    (mine ? sendJSON<Monitor>("PUT", `/api/monitors/${mine.id}`, body) : sendJSON<Monitor>("POST", `/api/projects/${project}/monitors`, body))
      .then((m) => sendJSON("POST", `/api/monitors/${m.id}/run`))
      .then(() => toast("Queued: it starts when the stream is free")).catch(fail).finally(done);
  };
  const schedule = () => {
    setBusy(true);
    const n = picked.size;
    sendJSON<Monitor>("POST", `/api/projects/${project}/monitors`, {
      name: [hasLive && `Live TV every ${live} min`, hasVod && `VOD every ${vod} min`].filter(Boolean).join(", ") + ` · ${n} test${n === 1 ? "" : "s"}`,
      items: items(), mode: "scheduled", live_every_min: hasLive ? live : null, vod_every_min: hasVod ? vod : null,
    }).then((m) => sendJSON("POST", `/api/monitors/${m.id}/state`, { state: "running" }))
      .then(() => toast("Scheduled")).catch(fail).finally(done);
  };
  const act = (url: string, body: unknown, ok: string) => sendJSON("POST", url, body).then(() => { toast(ok); reload(); }).catch(fail);

  const scheduled = (monitors ?? []).filter((m) => m.mode !== "once" && !m.archived);
  const current = runs.find((r) => r.state === "running") ?? runs.find((r) => r.state === "queued");
  const paused = status?.state === "paused" || opts.paused;

  return (
    <>
      <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Test cases<span className="sub">{picked.size} of {tests.length} selected</span>
          <span style={{ flex: 1 }} />
          <button className="btn btn-sm" onClick={() => setPicked(all ? new Set() : new Set(tests.map((t) => t.id)))}>{all ? "Clear" : "Select all"}</button></h2>
        <div className="test-grid">
          {tests.map((t) => <label key={t.id} className="check"><input type="checkbox" checked={picked.has(t.id)} onChange={() => flip(t.id)} />{t.name}</label>)}
        </div>
        {status?.state === "paused" && <p className="notice">All checks are paused (kill switch): resume them at the top right to run.</p>}
        {opts.paused && <p className="notice">This project is paused: resume it in <a href="#settings">Project Settings</a> to run.</p>}
        <div className="run-bar">
          <button className="btn btn-primary" disabled={busy || paused || !picked.size} onClick={runNow}><Icon id="i-play" />Run now</button>
          <span className="muted small">or</span>
          <button className="btn" disabled={busy || paused || !picked.size} onClick={schedule}><Icon id="i-clock" />Schedule</button>
          {hasLive && <label className="check small">Live TV every
            <input type="number" min={opts.min_interval_min} value={liveEvery} placeholder={String(opts.min_interval_min)} style={{ width: 70 }}
              onChange={(e) => setLiveEvery(e.target.value ? Number(e.target.value) : "")} /> min</label>}
          {hasVod && <label className="check small">VOD every
            <input type="number" min={opts.min_interval_min} value={vodEvery} placeholder={String(opts.min_interval_min)} style={{ width: 70 }}
              onChange={(e) => setVodEvery(e.target.value ? Number(e.target.value) : "")} /> min</label>}
          <span className="muted small">on {opts.targets.length === 1 ? opts.targets[0].id : `${opts.targets.length} targets`}</span>
        </div>
      </div>

      {current && <div className="glass card" style={{ marginBottom: 14 }}><LiveStrip run={current} status={status} opts={opts} /></div>}

      <div className="grid g2" style={{ marginBottom: 14 }}>
        <div className="glass card">
          <h2>Scheduled<span className="sub">{scheduled.length}</span></h2>
          {!scheduled.length ? <p className="small muted" style={{ margin: 0 }}>Nothing scheduled.</p> : scheduled.map((m) => {
            const next = [m.next_live_at, m.next_vod_at].filter(Boolean).sort()[0];
            return (
              <div key={m.id} className="sched-row">
                <div><b>{m.name}</b><div className="small muted">{m.state === "running" ? (next ? `next ${clock(next)}` : "starting") : "paused"}</div></div>
                {m.state === "running"
                  ? <button className="btn btn-sm" onClick={() => act(`/api/monitors/${m.id}/state`, { state: "paused" }, "Paused")}><Icon id="i-pause" />Pause</button>
                  : <button className="btn btn-sm" onClick={() => act(`/api/monitors/${m.id}/state`, { state: "running" }, "Resumed")}><Icon id="i-play" />Resume</button>}
                <button className="btn btn-sm" onClick={() => act(`/api/monitors/${m.id}/archive`, { archived: true }, "Schedule removed")}><Icon id="i-x" />Remove</button>
              </div>
            );
          })}
        </div>
        <div className="glass card">
          <h2>Recent runs<a className="sub" href="#monitorruns">all</a></h2>
          {!runs.length ? <p className="small muted" style={{ margin: 0 }}>No runs yet.</p> : runs.slice(0, 6).map((r) => (
            <div key={r.id} className="sched-row">
              <div><a href={`#monitorrun/${r.id}`}>{r.name}</a><div className="small muted">{ago(r.ended_at ?? r.started_at ?? r.created_at)}</div></div>
              <Badge c={word(r.state)[0]} i={word(r.state)[1]}>{word(r.state)[2]}</Badge>
            </div>
          ))}
        </div>
      </div>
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
