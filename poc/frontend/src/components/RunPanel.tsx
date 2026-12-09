import { useState } from "react";
import type { Job, Project, Status } from "../api/types";
import { WRITE_HEADERS } from "../api/client";
import { Icon } from "./Icon";
import { LogPanel } from "./LogPanel";
import { clock } from "../utils/format";

const name = (kind: Job["kind"], limit: number, done?: number | null) =>
  kind === "catalogue" ? "Catalogue: get latest" : kind === "monitor" ? "Monitor run" : kind === "login" ? "Login window" : kind === "flow" ? "Test flow run" : kind === "live" ? "Live TV check"
    : done == null ? `Title check · ${limit} titles` : `Title check · ${done} of ${limit} titles`;

const ENDED: Record<string, string> = {
  cancelled: "cancelled before it started", aborted: "aborted", failed: "could not run", queued: "waiting",
};

export function RunPanel({ status, toast, setStatus, project }: { status: Status | null; toast: (m: string) => void; setStatus: (s: Status) => void; project?: Project }) {
  const [busy, setBusy] = useState(false);
  const job = status?.job ?? null;
  const running = !!job?.running;
  const free = status?.state !== "paused" && !project?.paused;
  const send = (url: string, body?: unknown, msg?: string) => {
    setBusy(true);
    fetch(url, { method: "POST", headers: WRITE_HEADERS, body: body === undefined ? undefined : JSON.stringify(body) })
      .then(async (r) => {
        const j = await r.json();
        if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "request refused");
        setStatus(j as Status);
        if (msg) toast(msg);
      })
      .catch((e: Error) => toast(`Not done: ${e.message}`))
      .finally(() => setBusy(false));
  };
  const what = job ? name(job.kind, job.limit, job.done) : "";
  const outcome = job ? ENDED[job.state] ?? (job.exit === 0 ? "finished, no failures" : "finished, some failures or errors (see Runs / Catalogue)") : "";
  return (
    <div className="glass card" style={{ marginBottom: 14 }} data-spec="RunPanel · POST /api/run/stop, /api/jobs/{id}/cancel">
      <h2>{running ? "Running now" : "Run queue"}<span className="sub">{running ? "the run playing now; Stop ends it" : "nothing playing now · start runs on the Run tab"}</span></h2>
      <div className="row" style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <button className="btn" disabled={!running || busy || job!.stopping} onClick={() => send("/api/run/stop", undefined, "Stopping the run · logged to audit")}>
          <Icon id="i-x" /><span>{job?.stopping ? "Stopping…" : "Stop this run"}</span>
        </button>
      </div>
      {job && !job.worker_running && (
        <p className="notice" role="alert" style={{ marginTop: 8 }}>
          The worker is not running, so queued runs will wait. Start it in a terminal: <span className="mono">python -m monitor.worker</span> (in poc/backend).
        </p>
      )}
      <p className="small muted" style={{ margin: "8px 0 0" }}>
        {running ? `Running: ${what}. Started ${clock(job!.started_at!)}.`
          : job?.state === "queued" ? `Waiting: ${what}.`
          : job ? `Last run: ${what} · ${outcome}${job.note && (job.state === "failed" || job.state === "aborted") ? ` (${job.note})` : ""}.`
          : status?.state === "paused" ? "Paused: resume to queue a run."
          : "Nothing is running. Start a run on the Run tab."}
        {status?.state === "running" && !running ? " Another check is running (terminal or cron); queued runs start after it." : ""}
      </p>
      {job && job.queued.length > 0 && (
        <ul className="small" style={{ margin: "8px 0 0", paddingLeft: 18 }} aria-label="Waiting runs">
          {job.queued.map((q) => (
            <li key={q.id}>
              {name(q.kind, q.limit)} · asked {clock(q.created_at)}{" "}
              <button className="btn btn-sm" disabled={busy} onClick={() => send(`/api/jobs/${q.id}/cancel`, undefined, "Waiting run cancelled · logged to audit")}>Cancel</button>
            </li>
          ))}
        </ul>
      )}
      {job && job.log.length > 0 && <div style={{ marginTop: 10 }}><LogPanel lines={job.log} note="Output of the dashboard's run (last 20 lines)." /></div>}
    </div>
  );
}
