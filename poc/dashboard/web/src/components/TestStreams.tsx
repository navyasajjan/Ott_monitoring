import { useCallback, useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import { Badge } from "./Badge";

interface Added { name: string; kind: "hls" | "dash"; url: string; live: boolean; enabled: boolean; note: string | null; created_by: string | null; created_at: string }
interface Streams { can_add: boolean; yaml: { name: string; kind: string; live: boolean; source: string }[]; added: Added[] }

/** Test streams added from the dashboard (D-93), kept in the database: add a public HLS / DASH stream, disable or
 * enable it. Platform targets stay in targets.yaml behind the written OK (Safety 3). Only on test-streams. */
export function TestStreams({ project, toast, onChanged }: { project: string; toast: (m: string) => void; onChanged: () => void }) {
  const [data, setData] = useState<Streams | null>(null);
  const [form, setForm] = useState({ name: "", kind: "hls" as "hls" | "dash", url: "", live: false, note: "" });
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => getJSON<Streams>(`/api/projects/${project}/streams`).then(setData).catch(() => setData(null)), [project]);
  useEffect(() => { load(); }, [load]);
  if (!data?.can_add) return null;
  const done = (msg: string) => (d: Streams) => { setData(d); toast(msg); onChanged(); };
  const add = () => {
    setBusy(true);
    sendJSON<Streams>("POST", `/api/projects/${project}/streams`, { ...form, note: form.note.trim() || null })
      .then(done(`${form.name} added: it is a test target now`)).then(() => setForm({ name: "", kind: "hls", url: "", live: false, note: "" }))
      .catch((e: Error) => toast(e.message)).finally(() => setBusy(false));
  };
  const flip = (s: Added) => sendJSON<Streams>("POST", `/api/projects/${project}/streams/${s.name}/state`, { enabled: !s.enabled })
    .then(done(`${s.name} ${s.enabled ? "disabled" : "enabled"}`)).catch((e: Error) => toast(e.message));
  return (
    <div className="glass card" style={{ marginTop: 14 }} data-spec="GET/POST /api/projects/test-streams/streams">
      <h2>Test streams<span className="sub">public HLS / DASH streams only · checked once before they are saved</span></h2>
      <div className="table-wrap"><table>
        <thead><tr><th>Name</th><th>Type</th><th>Kept in</th><th>URL</th><th>State</th><th><span className="sr-only">Disable</span></th></tr></thead>
        <tbody>
          {data.yaml.map((s) => <tr key={s.name}><td className="mono">{s.name}</td><td>{s.live ? "Live" : "VOD"} <span className="type">{s.kind}</span></td><td className="small muted">targets.yaml ({s.source})</td><td /><td><Badge c="b-ok" i="i-check">On</Badge></td><td /></tr>)}
          {data.added.map((s) => (
            <tr key={s.name}>
              <td className="mono">{s.name}</td><td>{s.live ? "Live" : "VOD"} <span className="type">{s.kind}</span></td>
              <td className="small muted">dashboard{s.created_by ? ` · ${s.created_by}` : ""}</td>
              <td className="mono small" title={s.url} style={{ maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{s.url.replace(/^https:\/\//, "")}</td>
              <td>{s.enabled ? <Badge c="b-ok" i="i-check">On</Badge> : <Badge c="b-idle" i="i-minus">Disabled</Badge>}</td>
              <td><button className="btn btn-sm" onClick={() => flip(s)}>{s.enabled ? "Disable" : "Enable"}</button></td>
            </tr>))}
        </tbody>
      </table></div>
      <div className="run-bar" style={{ flexWrap: "wrap" }}>
        <input aria-label="Stream name" placeholder="name (e.g. bbb-hls)" value={form.name} maxLength={40} style={{ width: 160 }} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <select aria-label="Stream type" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value as "hls" | "dash" })}><option value="hls">HLS (.m3u8)</option><option value="dash">DASH (.mpd)</option></select>
        <input aria-label="Stream URL" placeholder="https://…/master.m3u8 (no ?query)" value={form.url} maxLength={500} style={{ flex: "1 1 300px" }} onChange={(e) => setForm({ ...form, url: e.target.value })} />
        <label className="check small"><input type="checkbox" checked={form.live} onChange={(e) => setForm({ ...form, live: e.target.checked })} />Live</label>
        <input aria-label="Note" placeholder="note (optional)" value={form.note} maxLength={300} style={{ width: 180 }} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        <button className="btn btn-sm btn-primary" disabled={busy || !form.name.trim() || !form.url.trim()} onClick={add}>{busy ? "Checking…" : "Add stream"}</button>
      </div>
      <p className="small muted" style={{ margin: 0 }}>A URL with a query string is refused (it may hold a token). Disabling keeps the stream's past runs; a monitor that lists it reports it as not found until it is enabled again.</p>
    </div>
  );
}
