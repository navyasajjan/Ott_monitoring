import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { sendJSON } from "../api/client";
import type { Monitor, MonitorItem, MonitorOptions, Schedule } from "../api/types";
import { dayTime } from "../utils/format";

type OnFail = "stop" | "continue";
const flip = <T,>(s: Set<T>, v: T, set: (x: Set<T>) => void) => { const n = new Set(s); if (n.has(v)) n.delete(v); else n.add(v); set(n); };
const num = (v: number | "") => (v === "" ? null : v);
export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const HERE = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata";
const ZONES: string[] = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? [HERE];
const TYPES: [Schedule["type"], string][] = [["interval", "Every N minutes"], ["once", "One time"], ["daily", "Daily"], ["weekly", "Weekly"], ["custom", "Custom (days and times)"]];

/** The Overview selection a new schedule starts from: test case ids and flow ids. */
export interface Preset { tests: string[]; flows: number[] }

/** New / edit monitor (D-71), in groups: Where (environment, test account, targets), What (test cases, flows),
 * How long (playback), How often (run once / schedule with Live TV and VOD minutes / continuous), If something fails,
 * Alerts. Targets and accounts follow the environment; the API checks every rule again and says why it refuses. */
export function MonitorEditor({ project, opts, mon, preset, onClose, onSaved }: {
  project: string; opts: MonitorOptions; mon: Monitor | null; preset?: Preset; onClose: () => void; onSaved: (m: Monitor) => void;
}) {
  const items = mon?.items ?? [];
  const checks = items.filter((i): i is Extract<MonitorItem, { kind: "check" }> => i.kind === "check");
  const sweep = items.find((i) => i.kind === "sweep");
  const [name, setName] = useState(mon?.name ?? (preset ? `Schedule · ${preset.tests.length + preset.flows.length} selected` : ""));
  const [env, setEnv] = useState<number | "">(mon?.environment_id ?? opts.environments.find((e) => e.state === "active")?.id ?? "");
  const [acc, setAcc] = useState<number | "">(mon?.account_id ?? "");
  const [targets, setTargets] = useState(new Set(preset ? opts.targets.map((t) => t.id) : checks.map((c) => c.target)));
  const [tests, setTests] = useState(new Set(preset?.tests ?? checks.flatMap((c) => c.tests)));
  const [flows, setFlows] = useState(new Set(preset?.flows ?? items.flatMap((i) => (i.kind === "flow" ? [i.flow] : []))));
  const [batch, setBatch] = useState(sweep?.kind === "sweep" ? sweep.limit : 0);
  const [win, setWin] = useState<number | "">(mon?.window_s ?? "");
  const [mode, setMode] = useState<Monitor["mode"]>(mon?.mode ?? (preset ? "scheduled" : "once"));
  const s0 = mon?.schedule ?? null;
  const [stype, setStype] = useState<Schedule["type"]>(s0?.type ?? (mon?.mode === "scheduled" ? "interval" : "daily"));  // before D-72: every N min
  const [tz, setTz] = useState(s0?.tz ?? HERE);
  const [onceAt, setOnceAt] = useState(s0?.at ?? "");
  const [days, setDays] = useState(new Set(s0?.days ?? [0, 1, 2, 3, 4]));
  const [times, setTimes] = useState<string[]>(s0?.times ?? ["09:00"]);
  const [next, setNext] = useState<{ next: string[]; problem: string | null } | null>(null);
  const [live, setLive] = useState<number | "">(mon?.live_every_min ?? opts.min_interval_min);
  const [vod, setVod] = useState<number | "">(mon?.vod_every_min ?? opts.min_interval_min);
  const [onFail, setOnFail] = useState<OnFail>(items[0]?.on_fail ?? "continue");
  const [slack, setSlack] = useState(mon?.alerts.slack ?? false);
  const [after, setAfter] = useState(mon?.alerts.after ?? 2);
  const [recovery, setRecovery] = useState(mon?.alerts.recovery ?? true);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const envName = opts.environments.find((e) => e.id === env)?.name;
  const inEnv = opts.targets.filter((t) => !envName || t.env === envName);  // the environment decides the targets (D-69)
  const accounts = opts.accounts.filter((a) => !env || a.environment_id == null || a.environment_id === env);
  const needsLogin = inEnv.some((t) => targets.has(t.id) && t.login);
  const hasLive = inEnv.some((t) => t.live && targets.has(t.id));
  const hasVod = inEnv.some((t) => !t.live && targets.has(t.id)) || flows.size > 0;
  const cats = [...new Set(opts.tests.map((t) => t.category))];
  const allTests = tests.size === opts.tests.length;
  const schedule: Schedule = stype === "interval" ? { type: "interval" } : stype === "once" ? { type: "once", tz, at: onceAt }
    : { type: stype, tz, times: stype === "custom" ? times : times.slice(0, 1), ...(stype === "daily" ? {} : { days: [...days].sort() }) };
  const key = JSON.stringify(schedule);
  useEffect(() => {  // the next runs, worked out by the scheduler itself, before saving (D-72)
    if (mode !== "scheduled" || stype === "interval") { setNext(null); return; }
    const t = window.setTimeout(() => sendJSON<{ next: string[]; problem: string | null }>("POST", `/api/projects/${project}/schedule-preview`, { schedule: JSON.parse(key) })
      .then(setNext).catch((e: Error) => setNext({ next: [], problem: e.message })), 300);
    return () => clearTimeout(t);
  }, [key, mode, stype, project]);

  const save = () => {
    const keep = inEnv.filter((t) => targets.has(t.id));
    const pick = opts.tests.filter((t) => tests.has(t.id)).map((t) => t.id);
    const list: MonitorItem[] = [
      ...(pick.length ? keep.map((t) => ({ kind: "check" as const, target: t.id, tests: pick, on_fail: onFail })) : []),
      ...opts.flows.filter((f) => flows.has(f.id)).map((f) => ({ kind: "flow" as const, flow: f.id, on_fail: onFail })),
      ...(batch > 0 ? [{ kind: "sweep" as const, limit: batch, on_fail: onFail }] : []),
    ];
    const body = {
      name, environment_id: num(env), account_id: num(acc), items: list, mode, window_s: num(win),
      live_every_min: mode === "scheduled" && hasLive ? num(live) : null, vod_every_min: mode === "scheduled" && hasVod ? num(vod) : null,
      alerts: { slack, after, recovery }, schedule,
    };
    setBusy(true);
    sendJSON<Monitor>(mon ? "PUT" : "POST", mon ? `/api/monitors/${mon.id}` : `/api/projects/${project}/monitors`, body)
      .then(onSaved).catch((e: Error) => setErr(e.message)).finally(() => setBusy(false));
  };
  const nothing = (!targets.size || !tests.size) && !flows.size && batch <= 0;

  return createPortal(  // outside any card: a card's backdrop-filter would trap the fixed dialog
    <div className="scrim on" role="dialog" aria-modal="true" aria-labelledby="monTitle" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog wide glass">
        <h3 id="monTitle">{mon ? "Edit monitor" : "New monitor"}</h3>
        <label className="field">Name<input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="e.g. Tv9 every 15 min" autoFocus /></label>

        <fieldset className="sect"><legend>Where</legend>
          <div className="grid g2">
            <label className="field">Environment
              <select value={env} onChange={(e) => { setEnv(e.target.value ? Number(e.target.value) : ""); setAcc(""); }}>
                <option value="">Any (each target's own)</option>
                {opts.environments.map((e) => <option key={e.id} value={e.id} disabled={e.state !== "active"}>{e.name}{e.state !== "active" ? ` (${e.state})` : ""}</option>)}
              </select></label>
            <label className="field">Test account
              <select value={acc} onChange={(e) => setAcc(e.target.value ? Number(e.target.value) : "")}>
                <option value="">{needsLogin ? "Each target's saved login" : "None needed"}</option>
                {accounts.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
              </select></label>
          </div>
          <div className="small muted">Targets{envName ? ` in ${envName}` : ""} · {targets.size} selected · checked one at a time</div>
          <div className="pick">{inEnv.length ? inEnv.map((t) => (
            <label key={t.id} className="check"><input type="checkbox" checked={targets.has(t.id)} onChange={() => flip(targets, t.id, setTargets)} />
              <span className="mono">{t.id}</span><span className="muted small">{t.live ? "Live TV" : "VOD"}{t.login ? " · login" : ""}</span></label>
          )) : <p className="small muted" style={{ margin: 0 }}>No target in this environment.</p>}</div>
        </fieldset>

        <fieldset className="sect"><legend>What</legend>
          <div className="small muted">Test cases for the targets · {tests.size} of {opts.tests.length}
            <button type="button" className="btn btn-sm" style={{ marginLeft: 8 }} onClick={() => setTests(allTests ? new Set() : new Set(opts.tests.map((t) => t.id)))}>{allTests ? "Clear" : "Select all"}</button></div>
          <div className="pick">{cats.map((c) => (
            <fieldset key={c}><legend>{c}</legend>{opts.tests.filter((t) => t.category === c).map((t) => (
              <label key={t.id} className="check"><input type="checkbox" checked={tests.has(t.id)} onChange={() => flip(tests, t.id, setTests)} />{t.name}</label>))}</fieldset>))}</div>
          <div className="small muted">Test flows · published only · each on its own target, after the checks</div>
          <div className="pick">{opts.flows.length ? opts.flows.map((f) => (
            <label key={f.id} className="check"><input type="checkbox" checked={flows.has(f.id)} onChange={() => flip(flows, f.id, setFlows)} />{f.name}</label>
          )) : <p className="small muted" style={{ margin: 0 }}>No published flows in this project.</p>}</div>
          {opts.targets.some((t) => t.login) && <label className="field">Catalogue batch (titles, 0 = none)
            <input type="number" min={0} max={200} value={batch} onChange={(e) => setBatch(Math.max(0, Math.min(200, Number(e.target.value) || 0)))} />
            <span className="muted small">at most 200, then it stops for your review · only with Run once</span></label>}
        </fieldset>

        <fieldset className="sect"><legend>How long and how often</legend>
          <label className="field">Playback per target (seconds)
            <input type="number" min={5} max={600} value={win} placeholder="each target's own" onChange={(e) => setWin(e.target.value ? Number(e.target.value) : "")} /></label>
          <div className="row" role="radiogroup" style={{ justifyContent: "flex-start", gap: 14 }}>
            {([["once", "Run once (by hand)"], ["scheduled", "On a schedule"], ["continuous", "Continuous"]] as const).map(([v, l]) => (
              <label key={v} className="check"><input type="radio" name="mode" checked={mode === v} onChange={() => setMode(v)} />{l}</label>))}
          </div>
          {mode === "scheduled" && <div className="grid g2">
            <label className="field">Repeat
              <select value={stype} onChange={(e) => setStype(e.target.value as Schedule["type"])}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
            {stype !== "interval" && <label className="field">Timezone
              <input list="tz-list" value={tz} onChange={(e) => setTz(e.target.value)} /><datalist id="tz-list">{ZONES.map((z) => <option key={z} value={z} />)}</datalist></label>}
          </div>}
          {mode === "scheduled" && stype === "interval" && <div className="grid g2">
            <label className="field">Live TV every (min)<input type="number" min={opts.min_interval_min} value={live} disabled={!hasLive} onChange={(e) => setLive(e.target.value ? Number(e.target.value) : "")} /></label>
            <label className="field">Movies, episodes and flows every (min)<input type="number" min={opts.min_interval_min} value={vod} disabled={!hasVod} onChange={(e) => setVod(e.target.value ? Number(e.target.value) : "")} /></label>
          </div>}
          {mode === "scheduled" && stype === "once" && <label className="field">Date and time
            <input type="datetime-local" value={onceAt} onChange={(e) => setOnceAt(e.target.value)} /></label>}
          {mode === "scheduled" && (stype === "weekly" || stype === "custom") && <div className="row" role="group" aria-label="Days" style={{ justifyContent: "flex-start", gap: 10, flexWrap: "wrap" }}>
            {DAYS.map((d, i) => <label key={d} className="check"><input type="checkbox" checked={days.has(i)} onChange={() => flip(days, i, setDays)} />{d}</label>)}</div>}
          {mode === "scheduled" && ["daily", "weekly", "custom"].includes(stype) && <div className="row" style={{ justifyContent: "flex-start", gap: 8, flexWrap: "wrap" }}>
            {(stype === "custom" ? times : times.slice(0, 1)).map((t, i) => <span key={i} style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
              <input type="time" aria-label={`Time ${i + 1}`} value={t} onChange={(e) => setTimes(times.map((x, j) => (j === i ? e.target.value : x)))} />
              {stype === "custom" && times.length > 1 && <button type="button" className="btn btn-sm" aria-label={`Remove time ${i + 1}`} onClick={() => setTimes(times.filter((_, j) => j !== i))}>×</button>}</span>)}
            {stype === "custom" && times.length < 24 && <button type="button" className="btn btn-sm" onClick={() => setTimes([...times, "18:00"])}>Add a time</button>}</div>}
          {mode === "scheduled" && (stype === "interval"
            ? <p className="small muted" style={{ margin: 0 }}>Next run: as soon as you start it, then {[hasLive && `Live TV every ${live || "?"} min`, hasVod && `the rest every ${vod || "?"} min`].filter(Boolean).join(", ") || "nothing (no items)"}.</p>
            : <p className="small" style={{ margin: 0 }} aria-live="polite">{next?.problem ? <span className="err">{next.problem}</span>
              : next?.next.length ? <>Next runs: {next.next.map((n) => dayTime(n)).join(" · ")} <span className="muted">(your local time)</span></> : <span className="muted">No run left in this schedule.</span>}</p>)}
          {mode !== "once" && <p className="small muted" style={{ margin: 0 }}>Never closer than this project's approved minimum of {opts.min_interval_min} min{mode === "continuous" ? ": runs back to back with that gap" : ""}. A missed slot is skipped, never run twice.</p>}
        </fieldset>

        <fieldset className="sect"><legend>If something fails, and alerts</legend>
          <label className="field">If an item fails
            <select value={onFail} onChange={(e) => setOnFail(e.target.value as OnFail)}>
              <option value="continue">Carry on with the next item</option><option value="stop">Stop: the rest are Blocked</option>
            </select></label>
          <div className="row" style={{ justifyContent: "flex-start", gap: 14, flexWrap: "wrap" }}>
            <label className="check"><input type="checkbox" checked={slack} onChange={(e) => setSlack(e.target.checked)} />Slack alert</label>
            <label className="check">after <input type="number" min={1} max={10} value={after} style={{ width: 60 }} onChange={(e) => setAfter(Math.max(1, Math.min(10, Number(e.target.value) || 1)))} /> failures in a row</label>
            <label className="check"><input type="checkbox" checked={recovery} onChange={(e) => setRecovery(e.target.checked)} />recovery message</label>
          </div>
        </fieldset>

        {err && <p className="err" role="alert">{err}</p>}
        <div className="row">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || !name.trim() || nothing || (mode === "scheduled" && !!next?.problem)} onClick={save}>{mon ? "Save monitor" : "Create monitor"}</button>
        </div>
      </div>
    </div>, document.body);
}
