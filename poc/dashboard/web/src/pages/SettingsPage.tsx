import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { AppMapNames, Project, Target } from "../api/types";
import { Badge } from "../components/Badge";

/** Project Settings (ui.md §2 item 7): the project's facts, its targets and the page/element names its flows may use.
 * Read-only here: targets.yaml and app_map.yaml stay the homes (CLAUDE.md); editing for new projects comes with onboarding. */
export function SettingsPage({ project, targets }: { project: Project | undefined; targets: Target[] }) {
  const [names, setNames] = useState<AppMapNames | null>(null);
  const page = project?.targets[0];
  useEffect(() => { if (page) getJSON<AppMapNames>(`/api/app-map?target=${encodeURIComponent(page)}`).then(setNames).catch(() => setNames(null)); }, [page]);
  if (!project) return <section className="view on"><div className="glass card">Loading…</div></section>;
  return (
    <section className="view on" aria-labelledby="h-st">
      <div className="page-head"><div><h1 id="h-st">Project Settings · {project.name}</h1>
        <p>What this project is, where it runs and what its flows may name. Targets live in <span className="mono">targets.yaml</span>, pages and elements in <span className="mono">app_map.yaml</span>.</p></div></div>
      <div className="grid g2">
        <div className="glass card">
          <h2>Project<span className="sub"><Badge c={project.state === "active" ? "b-ok" : "b-bad"} i={project.state === "active" ? "i-check" : "i-lock"}>{project.state}</Badge></span></h2>
          <dl className="small" style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "6px 14px", margin: 0 }}>
            <dt className="muted">Id</dt><dd className="mono" style={{ margin: 0 }}>{project.id}</dd>
            <dt className="muted">Environment</dt><dd style={{ margin: 0 }}>{project.environment}</dd>
            <dt className="muted">Devices</dt><dd style={{ margin: 0 }}>{project.devices.join(", ")}</dd>
            <dt className="muted">Approval</dt><dd style={{ margin: 0 }}>{project.note}</dd>
            <dt className="muted">Limits</dt><dd style={{ margin: 0 }}>one stream at a time · no automatic retry on a platform · catalogue batches of at most 200</dd>
            <dt className="muted">Targets</dt><dd style={{ margin: 0 }}>{project.targets.map((t) => <span key={t} className="mono">{t} </span>)}{!project.targets.length && "none"}</dd>
          </dl>
        </div>
        <div className="glass card">
          <h2>Pages and elements<span className="sub">names a flow may use</span></h2>
          {!names || names.kind !== "page" ? <p className="small muted" style={{ margin: 0 }}>Test streams play in our own player: no pages or elements to name.</p> : (
            <div className="table-wrap"><table>
              <thead><tr><th>Name</th><th>Kind</th><th>Where / selector</th></tr></thead>
              <tbody>
                {Object.entries(names.nav).map(([k, v]) => <tr key={`n${k}`}><td className="mono">{k}</td><td className="small">page</td><td className="mono small">{v}</td></tr>)}
                {Object.entries(names.elements).map(([k, v]) => <tr key={`e${k}`}><td className="mono">{k}</td><td className="small">element</td><td className="mono small">{v}</td></tr>)}
              </tbody>
            </table></div>
          )}
        </div>
      </div>
      <div className="glass card" style={{ marginTop: 14 }} data-spec="targets.yaml via check.load_targets()">
        <h2>Targets<span className="sub">read-only · edit targets.yaml</span></h2>
        <div className="table-wrap"><table>
          <thead><tr><th>Id</th><th>Type</th><th>Env</th><th>Audio</th><th>Watch</th><th>Login</th><th>Page</th></tr></thead>
          <tbody>
            {targets.filter((t) => project.targets.includes(t.id)).map((t) => (
              <tr key={t.id}>
                <td className="mono">{t.id}</td><td>{t.type} <span className="type">{t.kind}</span></td><td>{t.env}</td>
                <td>{t.audio ? "checked" : "off"}</td><td className="num">{t.window_s ?? "—"} s</td>
                <td>{t.auth === "required" ? (t.logged_in ? <Badge c="b-ok" i="i-check">logged in</Badge> : <Badge c="b-idle" i="i-lock">login needed</Badge>) : "none"}</td>
                <td className="mono" title={t.url} style={{ maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.url.replace(/^https?:\/\//, "")}</td>
              </tr>))}
          </tbody>
        </table></div>
        {!project.targets.length && <p className="small muted" style={{ margin: 0 }}>No targets in this project yet.</p>}
      </div>
    </section>
  );
}
