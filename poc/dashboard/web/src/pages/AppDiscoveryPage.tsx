import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import { Badge } from "../components/Badge";

interface AppMap { pages: Record<string, string>; elements: Record<string, string>; facts: Record<string, string>; unverified: string[] }

/** App Discovery (plan v2 M6, D-67): what the monitor knows about this project's app, read-only (app_map.yaml).
 * Nothing is crawled: discovering new pages would be platform load and needs its own OK. */
export function AppDiscoveryPage({ project }: { project: string }) {
  const [map, setMap] = useState<AppMap | null>(null);
  useEffect(() => { getJSON<AppMap>(`/api/projects/${project}/app-map`).then(setMap).catch(() => setMap(null)); }, [project]);
  const mark = (k: string) => map?.unverified.includes(k) ? <Badge c="b-warn" i="i-minus">Unverified</Badge> : <Badge c="b-ok" i="i-check">Seen</Badge>;
  const rows = map ? [
    ...Object.entries(map.pages).map(([k, v]) => [k, "Page", v] as const),
    ...Object.entries(map.elements).map(([k, v]) => [k, "Element", v] as const),
    ...Object.entries(map.facts).map(([k, v]) => [k, "Player / text", v] as const),
  ] : [];
  return (
    <section className="view on" aria-labelledby="h-ad">
      <div className="page-head"><div><h1 id="h-ad">App Discovery</h1>
        <p>The pages, elements and player facts test flows can use, from <span className="mono">app_map.yaml</span>. Read-only.</p></div></div>
      <div className="glass card">
        {!map ? <p className="small muted">Loading…</p> : !rows.length ? <p className="small muted" style={{ margin: 0 }}>This project plays in our own player: no app pages to map.</p> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Name</th><th>Kind</th><th>Where / selector</th><th /></tr></thead>
            <tbody>{rows.map(([k, kind, v]) => (
              <tr key={`${kind}${k}`}><td className="mono">{k}</td><td className="small">{kind}</td><td className="mono small" style={{ wordBreak: "break-all" }}>{v}</td><td>{mark(k)}</td></tr>))}</tbody>
          </table></div>
        )}
      </div>
    </section>
  );
}
