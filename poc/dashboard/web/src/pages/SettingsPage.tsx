import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { AppMapNames, Project } from "../api/types";
import { Badge } from "../components/Badge";

/** Project Settings (ui.md §2 item 7): the project's facts, its targets and the page/element names its flows may use.
 * Read-only here: targets.yaml and app_map.yaml stay the homes (CLAUDE.md); editing for new projects comes with onboarding. */
export function SettingsPage({ project }: { project: Project | undefined }) {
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
    </section>
  );
}
