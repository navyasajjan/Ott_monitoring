import { useCallback, useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Project, Schedule, Status } from "../api/types";
import { Badge } from "../components/Badge";
import { runWord } from "../components/JobControl";
import { DAYS } from "../components/MonitorEditor";
import { Monitors } from "../components/Monitors";
import { dayTime } from "../utils/format";

export interface ScheduleRow {
  id: number; project: string; name: string; state: "running" | "paused" | "stopped"; mode: string; schedule: Schedule;
  live_every_min: number | null; vod_every_min: number | null; project_held: boolean; next: string[];
  last: { id: number; state: string; created_at: string; ended_at: string | null } | null;
}

const STATE: Record<ScheduleRow["state"], [string, string, string]> = {
  running: ["b-ok", "i-check", "Running"], paused: ["b-warn", "i-pause", "Paused"], stopped: ["b-idle", "i-minus", "Stopped"],
};

/** "Daily 06:00, 18:00 (UTC)", "Live TV every 30 min · VOD every 60 min", "Back to back". */
export function when(r: ScheduleRow): string {
  if (r.mode === "continuous") return "Back to back (never closer than the project's minimum)";
  const s = r.schedule;
  const tz = s.tz ? ` (${s.tz})` : "";
  if (s.type === "once") return `Once at ${s.at?.replace("T", " ")}${tz}`;
  if (s.type === "daily") return `Daily ${(s.times ?? []).join(", ")}${tz}`;
  if (s.type === "weekly" || s.type === "custom") return `${(s.days ?? []).map((d) => DAYS[d]).join(", ")} ${(s.times ?? []).join(", ")}${tz}`;
  return [r.live_every_min && `Live TV every ${r.live_every_min} min`, r.vod_every_min && `VOD every ${r.vod_every_min} min`].filter(Boolean).join(" · ") || "No interval set";
}

/** The current project's saved monitors (make, edit, run, pause, delete), then every scheduled monitor of every project
 * (Phase 3): when it runs next, its last run, Pause / Resume / Stop. */
export function SchedulesPage({ project, current, status, toast }: { project: string; current?: Project; status: Status | null; toast: (m: string) => void }) {
  const [rows, setRows] = useState<ScheduleRow[] | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => getJSON<ScheduleRow[]>("/api/schedules").then((r) => { setRows(r); setErr(""); }).catch((e: Error) => setErr(e.message)), []);
  useEffect(() => { load(); const t = window.setInterval(load, 15000); return () => clearInterval(t); }, [load]);
  const set = (r: ScheduleRow, state: ScheduleRow["state"], word: string) =>
    sendJSON("POST", `/api/monitors/${r.id}/state`, { state }).then(() => { toast(`${r.name}: ${word}`); load(); }).catch((e: Error) => toast(e.message));
  return (
    <section className="view on" aria-labelledby="h-sch">
      <div className="page-head"><div><h1 id="h-sch">Schedules</h1>
        <p>Saved monitors of {current?.name ?? project}, then every scheduled monitor of every project. A missed slot is skipped, never caught up.</p></div></div>
      <Monitors key={project} project={project} status={status} toast={(m) => { toast(m); load(); }} part="schedules" />
      <div className="glass card">
        <h2>All projects</h2>
        {err && <p className="notice">{err}</p>}
        {!rows ? <p className="small muted">Loading…</p> : !rows.length ? <p className="small muted" style={{ margin: 0 }}>No scheduled monitors yet. Make one with Schedule… on a project's Overview.</p> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Project</th><th>Monitor</th><th>When</th><th>State</th><th>Next runs</th><th>Last run</th><th><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>{rows.map((r) => {
              const s = STATE[r.state];
              const w = r.last && runWord(r.last.state);
              return (
                <tr key={r.id}>
                  <td>{r.project}</td>
                  <td><b>{r.name}</b> <span className="small muted">#{r.id}</span></td>
                  <td className="small">{when(r)}</td>
                  <td><Badge c={s[0]} i={s[1]}>{s[2]}</Badge>{r.project_held && <div className="small muted">project paused or not active: nothing runs</div>}</td>
                  <td className="small">{r.next.length ? r.next.map((t) => <div key={t}>{dayTime(t)}</div>) : <span className="muted">—</span>}</td>
                  <td className="small">{r.last && w ? <><a href={`#monitorrun/${r.last.id}`}>#{r.last.id}</a> <Badge c={w[0]} i={w[1]}>{w[2]}</Badge><div className="muted">{dayTime(r.last.ended_at ?? r.last.created_at)}</div></> : <span className="muted">never</span>}</td>
                  <td style={{ whiteSpace: "nowrap" }}>
                    {r.state === "running" && <button className="btn btn-sm" onClick={() => set(r, "paused", "paused")}>Pause</button>}
                    {r.state !== "running" && <button className="btn btn-sm" disabled={r.project_held} onClick={() => set(r, "running", "running again")}>{r.state === "paused" ? "Resume" : "Start"}</button>}
                    {r.state !== "stopped" && <> <button className="btn btn-sm" onClick={() => set(r, "stopped", "stopped")}>Stop</button></>}
                  </td>
                </tr>
              );
            })}</tbody>
          </table></div>
        )}
      </div>
    </section>
  );
}
