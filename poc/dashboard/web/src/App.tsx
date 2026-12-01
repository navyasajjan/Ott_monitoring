import { useEffect, useState } from "react";
import { postJSON } from "./api/client";
import type { Status } from "./api/types";
import { Icon } from "./components/Icon";
import { PauseDialog } from "./components/PauseDialog";
import { Toast } from "./components/Toast";
import { DEVICES, NAV_MAIN, NAV_OF } from "./constants/labels";
import { useHash } from "./hooks/useHash";
import { useOverview } from "./hooks/useOverview";
import { useProjectChoice, useProjects } from "./hooks/useProjects";
import { useToast } from "./hooks/useToast";
import { ActionsPage } from "./pages/ActionsPage";
import { CataloguePage } from "./pages/CataloguePage";
import { FlowBuilderPage } from "./pages/FlowBuilderPage";
import { FlowDetailPage } from "./pages/FlowDetailPage";
import { FlowRunPage } from "./pages/FlowRunPage";
import { IncidentsPage } from "./pages/IncidentsPage";
import { LivePage } from "./pages/LivePage";
import { OverviewPage } from "./pages/OverviewPage";
import { PackageDetailPage } from "./pages/PackageDetailPage";
import { PackagesPage } from "./pages/PackagesPage";
import { PipelinePage, PipelineRunPage, PipelinesPage } from "./pages/PipelinesPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { RunsPage } from "./pages/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { TestCasesPage } from "./pages/TestCasesPage";
import { clock } from "./utils/format";

const NAV_ICON: Record<string, string> = { overview: "i-pulse", packages: "i-grid", tests: "i-list", pipelines: "i-live", runs: "i-clock", incidents: "i-alert", settings: "i-target" };

export default function App() {
  const hash = useHash();
  const { ov, status, setStatus, error, lastUpdate, now, loadOverview } = useOverview();
  const { toastMsg, toast } = useToast();
  const [dialog, setDialog] = useState(false);
  const [runFilter, setRunFilter] = useState("");
  const [project, chooseProject] = useProjectChoice();
  const projects = useProjects(hash === "projects" ? hash : undefined);

  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") setDialog(false); };
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, []);

  const control = (action: "pause" | "resume") =>
    postJSON<Status>(`/api/control/${action}`)
      .then((s) => { setStatus(s); toast(action === "pause" ? "Checks paused · logged to audit" : "Checks resumed"); })
      .catch(() => toast("Could not reach the monitor"));

  const flowEdit = hash.match(/^flow\/(new|\d+\/edit)$/);
  const view = hash.startsWith("run/") ? "run" : hash.startsWith("package/") ? "package" : flowEdit ? "flow-edit"
    : hash.startsWith("flowrun/") ? "flowrun" : hash.startsWith("flow/") ? "flow" : hash.startsWith("pipelinerun/") ? "pipelinerun"
    : hash.startsWith("pipeline/") ? "pipeline" : NAV_OF[hash] ? hash : "projects";
  const navOn = view === "run" ? "runs" : view === "package" ? "packages" : view.startsWith("flow") ? "tests" : view.startsWith("pipeline") ? "pipelines" : NAV_OF[view];
  const subs = NAV_MAIN.find(([id]) => id === navOn)?.[2] ?? [];
  const current = projects?.find((p) => p.id === project);
  // A run's project: its target's; catalogue sweep runs are aha's, lab runs the test streams'.
  // shortcut: sweep/lab prefixes fixed here, until targets carry the project in the run index
  const inProject = (target: string) => (target.startsWith("sweep-") ? "aha" : target.startsWith("lab-") ? "test-streams"
    : projects?.find((p) => p.targets.includes(target))?.id) === project;
  const pov = ov && projects ? { ...ov, runs: ov.runs.filter((r) => inProject(r.target)), incidents: ov.incidents.filter((i) => inProject(i.target)) } : ov;
  const fresh = Math.round((now - lastUpdate) / 1000);
  const paused = status?.state === "paused";
  const openInc = ov?.incidents.filter((i) => i.open).length ?? 0;
  const openTarget = (id: string) => { setRunFilter(id); location.hash = "runs"; };

  return (
    <>
      <div className="app">
        <nav className="side" aria-label="Main" data-spec="SideNav · grouped as the design mock · hash routes">
          <div className="brand"><span className="brand-mark"><Icon id="i-play" /></span><div>OTT Monitor<small>Stream quality</small></div></div>
          <div className="side-pick">
            <label htmlFor="proj">Project</label>
            <select id="proj" value={project} onChange={(e) => chooseProject(e.target.value)} title="Tests and runs work inside this project">
              {(projects ?? [{ id: project, name: project, state: "active" }]).map((p) => (
                <option key={p.id} value={p.id}>{p.state === "active" ? p.name : `${p.name} (${p.state})`}</option>))}
            </select>
            {current && <small>{current.environment} · {current.devices.join(", ")}</small>}
          </div>
          <div className="nav-group">
            <a href="#projects" aria-current={navOn === "projects" ? "page" : undefined}><Icon id="i-grid" /> All projects</a>
            <div className="nav-label">This project</div>
            {NAV_MAIN.map(([id, label]) => (
              <a key={id} href={`#${id}`} aria-current={navOn === id ? "page" : undefined}>
                <Icon id={NAV_ICON[id]} /> {label}
                {id === "incidents" && openInc > 0 && <span className="count">{openInc}</span>}
              </a>
            ))}
          </div>
          <div className="side-foot">{status?.state === "paused" ? "Checks paused" : "One stream at a time · no retries"}</div>
        </nav>

        <header className="top" data-spec="TopBar · sticky">
          <nav className="crumbs" aria-label="Breadcrumb">
            <a href="#projects">All projects</a>
            {navOn !== "projects" && <><span className="sep">›</span><a href="#overview">{current?.name ?? project}</a>
              <span className="sep">›</span><b>{NAV_MAIN.find(([id]) => id === navOn)?.[1]}</b></>}
          </nav>
          <div className="spacer" />
          <select className="ws" aria-label="Device" defaultValue="Web" title="Only web Chrome exists today">
            {DEVICES.map(([n, on]) => <option key={n} value={n} disabled={!on}>{on ? n : `${n} (not supported yet)`}</option>)}
          </select>
          {current && <span className="env" title="Environment of this project">{current.environment}</span>}
          {status && (paused ? (
            <span className="badge b-idle"><Icon id="i-pause" /><span>Paused · {status.paused_since ? clock(status.paused_since) : ""}</span></span>
          ) : status.state === "running" ? (
            <span className="badge b-ok"><span className="dot live" aria-hidden="true" /><span>Running</span></span>
          ) : (
            <span className="badge b-idle"><Icon id="i-clock" /><span>Idle</span></span>
          ))}
          <span className={`fresh${fresh > 30 || error ? " stale" : ""}`} data-spec="stale after 30 s">
            <Icon id="i-refresh" />
            <span>{error ? "Can't reach the API" : fresh < 2 ? "Updated just now" : `Updated ${fresh} s ago`}</span>
          </span>
          <button className="btn btn-sm" onClick={() => (paused ? control("resume") : setDialog(true))}>
            <Icon id={paused ? "i-play" : "i-pause"} /><span>{paused ? "Resume" : "Pause"}</span>
          </button>
        </header>

        <main id="main">
          {!ov ? (
            <section className="view on">
              <div className="glass card">
                <h2>{error ? "Can't reach the monitor API" : "Loading…"}</h2>
                {error && <p className="small muted" style={{ margin: 0 }}>Start the API: <span className="mono">uvicorn dashboard.api:app --host 127.0.0.1 --port 8080</span></p>}
              </div>
            </section>
          ) : (
            <>
              {subs.length > 1 && (
                <div className="tabs" role="tablist" aria-label="Sub-pages">
                  {subs.map(([id, label]) => <a key={id} role="tab" aria-selected={view === id} className={`btn btn-sm${view === id ? " on" : ""}`} href={`#${id}`}>{label}</a>)}
                </div>
              )}
              {view === "overview" && project !== "aha" && <p className="notice">The Command Center shows platform monitoring (aha). This project's runs are in Run History.</p>}
              {view === "overview" && <OverviewPage ov={ov} status={status} now={now} onTile={openTarget} toast={toast} />}
              {view === "live" && <LivePage ov={ov} status={status} toast={toast} setStatus={setStatus} />}
              {view === "runs" && pov && <RunsPage ov={pov} filter={runFilter} setFilter={setRunFilter} />}
              {view === "run" && <RunDetailPage id={hash.slice(4)} ov={ov} toast={toast} reload={loadOverview} />}
              {view === "incidents" && pov && <IncidentsPage ov={pov} />}
              {view === "catalogue" && <CataloguePage />}
              {view === "settings" && <SettingsPage project={current} targets={ov.targets} />}
              {view === "pipelines" && <PipelinesPage project={project} />}
              {view === "pipeline" && <PipelinePage key={hash} id={hash === "pipeline/new" ? null : Number(hash.slice(9))} project={project} toast={toast} />}
              {view === "pipelinerun" && <PipelineRunPage id={Number(hash.slice(12))} />}
              {view === "projects" && <ProjectsPage projects={projects} current={project} choose={chooseProject} />}
              {view === "tests" && <TestCasesPage project={project} />}
              {view === "actions" && <ActionsPage />}
              {view === "flow-edit" && <FlowBuilderPage key={hash} id={flowEdit![1] === "new" ? null : Number(flowEdit![1].split("/")[0])} project={project} projects={projects} toast={toast} />}
              {view === "flow" && <FlowDetailPage id={Number(hash.slice(5))} toast={toast} />}
              {view === "flowrun" && <FlowRunPage id={Number(hash.slice(8))} />}
              {view === "packages" && <PackagesPage status={status} toast={toast} setStatus={setStatus} />}
              {view === "package" && <PackageDetailPage id={Number(hash.slice(8))} status={status} toast={toast} setStatus={setStatus} />}
            </>
          )}
        </main>
      </div>

      <PauseDialog open={dialog} onClose={() => setDialog(false)} onConfirm={() => { setDialog(false); control("pause"); }} />
      <Toast msg={toastMsg} />
    </>
  );
}
