import type { Project } from "../api/types";
import { Badge } from "../components/Badge";
import { dayTime } from "../utils/format";

const STATE: Record<Project["state"], [string, string, string]> = {
  active: ["b-ok", "i-check", "Active"], blocked: ["b-bad", "i-lock", "Blocked"], draft: ["b-idle", "i-minus", "Draft"],
};

/** Landing page (ui.md §2): every configured OTT project. Choosing one sets the context for every other screen. */
export function ProjectsPage({ projects, current, choose }: { projects: Project[] | null; current: string; choose: (id: string) => void }) {
  if (!projects) return <section className="view on"><div className="glass card">Loading…</div></section>;
  const open = (id: string) => { choose(id); location.hash = "project"; };  // details of the project (D-109); the dropdown still switches
  return (
    <section className="view on" aria-labelledby="h-pr">
      <div className="page-head"><div><h1 id="h-pr">Projects</h1>
        <p>Pick a project. Monitors, tests and runs then work inside it. One stream at a time on every project, never an automatic retry on a platform.</p></div></div>
      <div className="grid g3">
        {projects.map((p) => (
          <div key={p.id} className="glass card" style={p.id === current ? { outline: "2px solid var(--accent)" } : undefined}>
            <h2>{p.name}<span className="sub"><Badge c={STATE[p.state][0]} i={STATE[p.state][1]}>{STATE[p.state][2]}</Badge></span></h2>
            <p className="small muted" style={{ margin: "0 0 10px" }}>{p.note}</p>
            <dl className="small" style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "4px 12px", margin: "0 0 12px" }}>
              <dt className="muted">Environment</dt><dd style={{ margin: 0 }}>{p.environment}</dd>
              <dt className="muted">Devices</dt><dd style={{ margin: 0 }}>{p.devices.join(", ")}</dd>
              <dt className="muted">Targets</dt><dd style={{ margin: 0 }}>{p.targets.length ? p.targets.join(", ") : "none"}</dd>
              <dt className="muted">Test flows</dt><dd style={{ margin: 0 }}>{p.flows} ({p.published} published)</dd>
              <dt className="muted">Runs, 24 h</dt><dd style={{ margin: 0 }}>{p.runs_24h}{p.failures_24h ? <> · <b style={{ color: "var(--bad)" }}>{p.failures_24h} failed</b></> : ""}</dd>
              <dt className="muted">Last run</dt><dd style={{ margin: 0 }}>{p.last_run ? dayTime(p.last_run) : "never"}</dd>
            </dl>
            <button className="btn btn-primary btn-sm" onClick={() => open(p.id)} disabled={p.state === "blocked" && !p.flows}
              title={p.state === "blocked" ? "Blocked: nothing runs until the platform's OK is confirmed" : undefined}>
              {p.id === current ? "Open (current)" : "Open project"}
            </button>
          </div>
        ))}
        <div className="glass card" aria-disabled="true">
          <h2>Add new project<span className="sub"><Badge c="b-idle" i="i-clock">Phase P4</Badge></span></h2>
          <p className="small muted" style={{ margin: 0 }}>The onboarding wizard (app details, login, discovery, page and player mapping, smoke test) comes in P4.
            A new platform also needs the platform team's written OK and a non-personal account before anything runs (CLAUDE.md Safety 3).</p>
        </div>
      </div>
    </section>
  );
}
