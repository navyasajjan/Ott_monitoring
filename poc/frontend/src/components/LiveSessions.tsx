import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import { Badge } from "./Badge";
import { ago, dayTime } from "../utils/format";

interface Session { id: number; key: string; title: string; started_at: string; ended_at: string | null; alive: boolean; watched_s: number;
  fine_pct: number | null; problems: Record<string, number>; note: string | null }
const WORDS: Record<string, string> = { no_start: "didn't start", buffering: "buffering", frozen: "frozen", no_audio: "no sound",
  paused: "paused", stopped: "stopped", error: "player error" };
const long = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(1, Math.round(s / 60))} min`);

/** History: every Live Run session (one watched item from start to end), newest first (D-121). */
export function LiveSessions({ project }: { project: string }) {
  const [rows, setRows] = useState<Session[] | null>(null);
  useEffect(() => {
    const load = () => getJSON<Session[]>(`/api/projects/${project}/live-watch/sessions?limit=30`).then(setRows).catch(() => setRows([]));
    load();
    const t = window.setInterval(load, 15000);
    return () => clearInterval(t);
  }, [project]);
  if (!rows || !rows.length) return null;
  return (
    <div className="glass card" style={{ marginBottom: 14 }}>
      <h2>Live Run sessions<span className="sub">each watched item from start to end · <a href="#livetv">open Live Run</a></span></h2>
      <div className="table-wrap"><table>
        <thead><tr><th>Item</th><th>Started</th><th>Ended</th><th>Watched</th><th>Playing fine</th><th>Problems</th><th>Why it ended</th></tr></thead>
        <tbody>{rows.map((r) => {
          const probs = Object.entries(r.problems).map(([k, n]) => `${n} ${WORDS[k] ?? k}`).join(" · ");
          return (
            <tr key={r.id}>
              <td><b>{r.title}</b></td>
              <td className="small">{dayTime(r.started_at)}</td>
              <td className="small">{r.alive ? <span><span className="live-dot" aria-hidden="true" />playing now</span> : r.ended_at ? ago(r.ended_at) : "—"}</td>
              <td className="mono">{long(r.watched_s)}</td>
              <td>{r.fine_pct == null ? "—" : <Badge c={r.fine_pct >= 99 ? "b-ok" : r.fine_pct >= 90 ? "b-warn" : "b-bad"} i={r.fine_pct >= 99 ? "i-check" : "i-alert"}>{r.fine_pct}%</Badge>}</td>
              <td className="small">{probs || <span className="muted">none</span>}</td>
              <td className="small muted">{r.alive ? "—" : r.note ?? "—"}</td>
            </tr>);
        })}</tbody>
      </table></div>
    </div>);
}
