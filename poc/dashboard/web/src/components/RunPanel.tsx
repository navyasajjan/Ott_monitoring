import { useState } from "react";
import type { Status } from "../api/types";
import { Icon } from "./Icon";
import { LogPanel } from "./LogPanel";
import { clock } from "../utils/format";

export function RunPanel({ status, toast, setStatus }: { status: Status | null; toast: (m: string) => void; setStatus: (s: Status) => void }) {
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
  const what = job ? (job.kind === "package" ? `Package run · ${job.limit} target${job.limit === 1 ? "" : "s"}` : job.kind === "live" ? "Live TV check" : `Catalogue sweep · ${job.done ?? 0} of ${job.limit} titles`) : "";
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
