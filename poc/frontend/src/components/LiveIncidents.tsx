import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import { Badge } from "./Badge";
import { ago, dayTime } from "../utils/format";

interface Inc { id: number; key: string; title: string; kind: string; words: string; why: string | null; started_at: string;
  ended_at: string | null; seconds: number; open: boolean; has_shot: boolean }
const long = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);

/** Incidents page: Live Run problems that lasted 30 s or more (the alert rule), open while they go on (D-124). */
export function LiveIncidents({ project }: { project: string }) {
  const [rows, setRows] = useState<Inc[] | null>(null);
  useEffect(() => {
    const load = () => getJSON<Inc[]>(`/api/projects/${project}/live-watch/incidents?days=7`).then(setRows).catch(() => setRows([]));
    load();
    const t = window.setInterval(load, 10000);
    return () => clearInterval(t);
  }, [project]);
  if (!rows) return null;
  return (
    <div className="glass card" style={{ marginBottom: 14 }}>
      <h2>Live Run incidents<span className="sub">last 7 days · a stop, freeze, error, didn't start or buffering lasting 30 s or more · <a href="#livetv">open Live Run</a></span></h2>
      {!rows.length ? <p className="small muted" style={{ margin: 0 }}>No Live Run incidents: nothing watched had a problem lasting 30 s or more.</p> : (
        <div className="table-wrap"><table>
          <thead><tr><th>Status</th><th>Item</th><th>What happened</th><th>Why</th><th>Started</th><th>How long</th><th>Screenshot</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.id}>
              <td>{r.open ? <Badge c="b-bad" i="i-alert">Open</Badge> : <Badge c="b-ok" i="i-check">Resolved</Badge>}</td>
              <td><b>{r.title}</b></td>
              <td>{r.words}</td>
              <td className="small muted">{r.why ?? "—"}</td>
              <td className="small">{dayTime(r.started_at)}<div className="muted">{ago(r.started_at)}</div></td>
              <td className="mono">{long(r.seconds)}{r.open ? " so far" : ""}</td>
              <td>{r.has_shot ? <a href={`/api/projects/${project}/live-watch/shot/${r.id}`} target="_blank" rel="noreferrer">open</a> : "—"}</td>
            </tr>))}</tbody>
        </table></div>)}
    </div>);
}
