import { useEffect, useState } from "react";
import { sendJSON } from "../api/client";
import type { Project, Target } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { TestStreams } from "../components/TestStreams";

/** Project Settings (plan v2 M6, D-67): the project's facts and targets (read-only: targets.yaml stays their home)
 * and its minimum interval between scheduled runs (editable, with the platform team's OK). App map: App Discovery. */
export function SettingsPage({ project, targets, toast, onChanged }: { project: Project | undefined; targets: Target[]; toast: (m: string) => void; onChanged: () => void }) {
  const [every, setEvery] = useState(project?.min_interval_min ?? 15);
  const [many, setMany] = useState(project?.streams_at_once ?? 1);  // items of one run playing at once (D-109)
  useEffect(() => { if (project) { setEvery(project.min_interval_min); setMany(project.streams_at_once ?? 1); } }, [project]);
  const saveMany = (n: number) => {  // saved the moment it is picked (logged); back to the saved value if refused
    setMany(n);
    sendJSON("PUT", `/api/projects/${project?.id}/streams`, { streams_at_once: n })
      .then(() => { toast(`Streams at once: ${n} (saved, logged)`); onChanged(); })
      .catch((e: Error) => { setMany(project?.streams_at_once ?? 1); toast(`Not changed: ${e.message}`); });
  };
  const save = () => sendJSON("PUT", `/api/projects/${project?.id}/settings`, { min_interval_min: every })
    .then(() => { toast(`Minimum interval: ${every} min (logged)`); onChanged(); }).catch((e: Error) => toast(e.message));
  // Resume needs the project id typed again and a reason; the API checks both (D-74). Pause stays one click.
  const [resuming, setResuming] = useState(false);
  const [confirm, setConfirm] = useState("");
  const [reason, setReason] = useState("");
  const setPaused = (paused: boolean) => sendJSON("POST", `/api/projects/${project?.id}/pause`, paused ? { paused } : { paused, confirm, reason })
    .then(() => { toast(paused ? "Project paused: nothing of it runs" : "Project resumed (logged with your reason)"); setResuming(false); setConfirm(""); setReason(""); onChanged(); })
    .catch((e: Error) => toast(e.message));
  const canResume = confirm.trim() === project?.id && reason.trim().length >= 5;
  if (!project) return <section className="view on"><div className="glass card">Loading…</div></section>;
  return (
    <section className="view on" aria-labelledby="h-st">
      <div className="page-head"><div><h1 id="h-st">Project Settings · {project.name}</h1>
        <p>What this project is, where it runs, and how often it may be checked. Targets live in <span className="mono">targets.yaml</span>.</p></div></div>
      <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Monitoring of this project<span className="sub">{project.paused
          ? <Badge c="b-warn" i="i-pause">Paused</Badge> : <Badge c="b-ok" i="i-play">Allowed to run</Badge>}</span>
          <span style={{ flex: 1 }} />
          {project.paused
            ? !resuming && <button className="btn btn-sm" onClick={() => setResuming(true)}><Icon id="i-play" />Resume project…</button>
            : <button className="btn btn-sm" onClick={() => setPaused(true)}><Icon id="i-pause" />Pause project</button>}</h2>
        {project.paused && resuming && (
          <div className="run-bar" style={{ borderTop: 0, paddingTop: 0, flexWrap: "wrap" }}>
            <span className="small">Type <b className="mono">{project.id}</b> to confirm:</span>
            <input value={confirm} onChange={(e) => setConfirm(e.target.value)} aria-label="Type the project id to confirm" style={{ width: 140 }} maxLength={80} />
            <input value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Reason for resuming" placeholder="Reason (e.g. platform OK for today's test)" style={{ flex: "1 1 260px" }} maxLength={300} />
            <button className="btn btn-sm" disabled={!canResume} onClick={() => setPaused(false)}><Icon id="i-play" />Resume</button>
            <button className="btn btn-sm" onClick={() => { setResuming(false); setConfirm(""); setReason(""); }}>Cancel</button>
          </div>)}
        <p className="small muted" style={{ margin: 0 }}>Paused: nothing of this project is scheduled, queued or run, and a waiting run is cancelled. Other projects keep running. The Pause button at the top right stops every project.</p>
      </div>
      <div className="grid g2">
        <div className="glass card">
          <h2>Project<span className="sub"><Badge c={project.state === "active" ? "b-ok" : "b-bad"} i={project.state === "active" ? "i-check" : "i-lock"}>{project.state}</Badge></span></h2>
          <dl className="small" style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "6px 14px", margin: 0 }}>
            <dt className="muted">Id</dt><dd className="mono" style={{ margin: 0 }}>{project.id}</dd>
            <dt className="muted">Environment</dt><dd style={{ margin: 0 }}>{project.environment}</dd>
            <dt className="muted">Devices</dt><dd style={{ margin: 0 }}>{project.devices.join(", ")}</dd>
            <dt className="muted">Approval</dt><dd style={{ margin: 0 }}>{project.note}</dd>
            <dt className="muted">Limits</dt><dd style={{ margin: 0 }}>
              <label style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>Streams at once
                <select value={many} aria-label="Streams at once" title="More than 1 only with the platform team's written OK; every change is logged"
                  onChange={(e) => saveMany(Number(e.target.value))}>{[1, 2, 3, 4].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
              <span className="muted"> · {many === 1 ? "one at a time" : `each in its own Chrome`} · no automatic retry on a platform · at most 200 catalogue titles per run</span></dd>
            <dt className="muted">Targets</dt><dd style={{ margin: 0 }}>{project.targets.map((t) => <span key={t}>{targets.find((x) => x.id === t)?.title ?? t} </span>)}{!project.targets.length && "none"}</dd>
          </dl>
        </div>
        <div className="glass card">
          <h2>Minimum interval<span className="sub">between two scheduled runs</span></h2>
          <p className="small muted" style={{ marginTop: 0 }}>Change this only with the platform team's OK. Never under 5 min; every change is logged.</p>
          <div className="run-bar" style={{ borderTop: 0, paddingTop: 0 }}>
            <input type="number" min={5} max={1440} value={every} style={{ width: 90 }} onChange={(e) => setEvery(Number(e.target.value))} /> min
            <button className="btn btn-sm" disabled={every === project.min_interval_min} onClick={save}>Save</button>
          </div>
        </div>
      </div>
      <div className="glass card" style={{ marginTop: 14 }} data-spec="targets.yaml via check.load_targets()">
        <h2>Targets<span className="sub">read-only · edit targets.yaml</span></h2>
        <div className="table-wrap"><table>
          <thead><tr><th>Id</th><th>Type</th><th>Env</th><th>Audio</th><th>Watch</th><th>Login</th><th>Page</th></tr></thead>
          <tbody>
            {targets.filter((t) => project.targets.includes(t.id)).map((t) => (
              <tr key={t.id}>
                <td title={t.id}>{t.title ?? t.id}</td><td>{t.type} <span className="type">{t.kind}</span></td><td>{t.env}</td>
                <td>{t.audio ? "checked" : "off"}</td><td className="num">{t.window_s ?? "—"} s</td>
                <td>{t.auth === "required" ? (t.logged_in ? <Badge c="b-ok" i="i-check">logged in</Badge> : <Badge c="b-idle" i="i-lock">login needed</Badge>) : "none"}</td>
                <td className="mono" title={t.url} style={{ maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.url.replace(/^https?:\/\//, "")}</td>
              </tr>))}
          </tbody>
        </table></div>
        {!project.targets.length && <p className="small muted" style={{ margin: 0 }}>No targets in this project yet.</p>}
      </div>
      <TestStreams project={project.id} toast={toast} onChanged={onChanged} />
    </section>
  );
}
