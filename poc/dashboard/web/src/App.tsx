import { useEffect, useState } from "react";
import { getJSON, postJSON } from "./api/client";
import type { Status } from "./api/types";
import { Icon } from "./components/Icon";
import { PauseDialog } from "./components/PauseDialog";
import { Toast } from "./components/Toast";
import { DEVICES, NAV_MAIN, NAV_OF } from "./constants/labels";
import { useHash } from "./hooks/useHash";
import { useOverview } from "./hooks/useOverview";
import { useProjectChoice, useProjects } from "./hooks/useProjects";
import { useToast } from "./hooks/useToast";
import { AccountsPage } from "./pages/AccountsPage";
import { ActionsPage } from "./pages/ActionsPage";
import { AppDiscoveryPage } from "./pages/AppDiscoveryPage";
import { CataloguePage } from "./pages/CataloguePage";
import { FlowBuilderPage } from "./pages/FlowBuilderPage";
import { FlowDetailPage } from "./pages/FlowDetailPage";
import { FlowRunPage } from "./pages/FlowRunPage";
import { IncidentsPage } from "./pages/IncidentsPage";
import { SchedulesPage } from "./pages/SchedulesPage";
import { ReportsPage } from "./pages/ReportsPage";
import { LivePage } from "./pages/LivePage";
import { OverviewPage } from "./pages/OverviewPage";
import { MonitorRunPage, MonitorRunsPage } from "./pages/MonitorRunsPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { RunsPage } from "./pages/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { TestCasesPage } from "./pages/TestCasesPage";
import { CardsPage } from "./pages/CardsPage";
import { JourneyPage } from "./pages/JourneyPage";
import { clock } from "./utils/format";

const NAV_ICON: Record<string, string> = { overview: "i-pulse", tests: "i-list", flows: "i-live", runs: "i-clock", incidents: "i-alert", reports: "i-download", discovery: "i-eye", logins: "i-lock", settings: "i-target" };

export default function App() {
  const hash = useHash();
  const { ov, status, setStatus, error, lastUpdate, now, loadOverview } = useOverview();
  const { toastMsg, toast } = useToast();
  const [dialog, setDialog] = useState(false);
  const [runFilter, setRunFilter] = useState("");
  const [project, chooseProject] = useProjectChoice();
  const [projTick, setProjTick] = useState(0);  // reload projects after a pause / setting change
  const projects = useProjects(`${hash === "projects"}-${projTick}`);

  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") setDialog(false); };
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, []);

  const control = (action: "pause" | "resume") =>
    postJSON<Status>(`/api/control/${action}`)
      .then((s) => { setStatus(s); toast(action === "pause" ? "Checks paused · logged to audit" : "Checks resumed"); })
      .catch(() => toast("Could not reach the monitor"));

  // Old package / pipeline links open the monitor they were converted into (D-62, D-65).
  useEffect(() => {
    const old = hash.match(/^(package|pipeline|pipelinerun)\/(\d+)$/);
    if (!old) return;
    if (old[1] === "pipelinerun") { location.hash = "monitorruns"; return; }
    getJSON<{ id: number; project: string }>(`/api/monitors/legacy/${old[1]}:${old[2]}`)
      .then((m) => { chooseProject(m.project); toast(`Packages and pipelines are now monitors: opened monitor ${m.id}`); location.hash = "overview"; })
      .catch(() => { toast("That package or pipeline no longer exists"); location.hash = "overview"; });
  }, [hash]);  // eslint-disable-line react-hooks/exhaustive-deps

  const flowEdit = hash.match(/^flow\/(new|\d+\/edit)$/);
  const journey = hash.match(/^journey\/(test|flow)\/(.+)$/);
  const view = hash.startsWith("run/") ? "run" : hash.startsWith("monitorrun/") ? "monitorrun" : journey ? "journey" : flowEdit ? "flow-edit"
    : hash.startsWith("flowrun/") ? "flowrun" : hash.startsWith("flow/") ? "flow" : NAV_OF[hash] ? hash : "projects";
  const navOn = view === "run" || view === "monitorrun" ? "runs" : view === "journey" ? (journey![1] === "test" ? "tests" : "flows")
    : view.startsWith("flow") ? "flows" : NAV_OF[view];
  const subs = NAV_MAIN.find(([id]) => id === navOn)?.[2] ?? [];
  const current = projects?.find((p) => p.id === project);
  // A run's project: its target's; catalogue sweep runs are aha's, lab runs the test streams'.
  // shortcut: sweep/lab prefixes fixed here, until targets carry the project in the run index
  const inProject = (target: string) => (target.startsWith("sweep-") ? "aha" : target.startsWith("lab-") ? "test-streams"
    : projects?.find((p) => p.targets.includes(target))?.id) === project;
  const pov = ov && projects ? { ...ov, runs: ov.runs.filter((r) => inProject(r.target)), incidents: ov.incidents.filter((i) => inProject(i.target)),
    targets: ov.targets.filter((t) => current?.targets.includes(t.id)) } : ov;
  const fresh = Math.round((now - lastUpdate) / 1000);
  const paused = status?.state === "paused";
  const openInc = ov?.incidents.filter((i) => i.status === "open" || i.status === "acknowledged").length ?? 0;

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
            <a href="#projects" aria-current={view === "projects" ? "page" : undefined}><Icon id="i-grid" /> All projects</a>
            <a href="#schedules" aria-current={view === "schedules" ? "page" : undefined}><Icon id="i-clock" /> Schedules</a>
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
          {current?.paused && <a className="badge b-warn" href="#settings" title="Nothing of this project runs until it is resumed"><Icon id="i-pause" /><span>Project paused</span></a>}
          {status?.health && !status.health.db && (
            <span className="badge b-bad" role="alert" title="Start Docker Desktop, then docker compose up -d in poc/. Nothing can be queued or scheduled."><Icon id="i-alert" /><span>Database down</span></span>)}
          {status?.health?.worker === false && (
            <a className="badge b-warn" href="#live" role="alert" title="Queued and scheduled runs wait until it runs: python worker.py in poc/"><Icon id="i-alert" /><span>Worker stopped</span></a>)}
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
              {view === "overview" && <OverviewPage project={project} status={status} toast={toast} />}
              {view === "live" && <LivePage ov={ov} status={status} toast={toast} setStatus={setStatus} project={current} />}
              {view === "runs" && pov && <RunsPage ov={pov} filter={runFilter} setFilter={setRunFilter} />}
              {view === "run" && <RunDetailPage id={hash.slice(4)} ov={ov} toast={toast} reload={loadOverview} />}
              {view === "incidents" && pov && <IncidentsPage ov={pov} toast={toast} reload={loadOverview} />}
              {view === "catalogue" && <CataloguePage />}
              {view === "discovery" && <AppDiscoveryPage project={project} />}
              {view === "logins" && <AccountsPage project={project} toast={toast} />}
              {view === "settings" && <SettingsPage project={current} targets={ov.targets} toast={toast} onChanged={() => setProjTick((n) => n + 1)} />}
              {view === "monitorruns" && <MonitorRunsPage project={project} />}
              {view === "monitorrun" && <MonitorRunPage id={Number(hash.slice(11))} project={project} status={status} />}
              {view === "schedules" && <SchedulesPage toast={toast} />}
              {view === "reports" && <ReportsPage key={project} project={project} />}
              {view === "projects" && <ProjectsPage projects={projects} current={project} choose={chooseProject} />}
              {view === "tests" && <CardsPage key="t" project={project} kind="test" toast={toast} />}
              {view === "rules" && <TestCasesPage rules />}
              {view === "flows" && <CardsPage key="f" project={project} kind="flow" toast={toast} />}
              {view === "journey" && <JourneyPage key={hash} project={project} kind={journey![1] as "test" | "flow"} id={journey![2]} status={status} toast={toast} />}
              {view === "actions" && <ActionsPage />}
              {view === "flow-edit" && <FlowBuilderPage key={hash} id={flowEdit![1] === "new" ? null : Number(flowEdit![1].split("/")[0])} project={project} projects={projects} toast={toast} />}
              {view === "flow" && <FlowDetailPage id={Number(hash.slice(5))} toast={toast} />}
              {view === "flowrun" && <FlowRunPage id={Number(hash.slice(8))} />}
            </>
          )}
        </main>
      </div>

      <PauseDialog open={dialog} onClose={() => setDialog(false)} onConfirm={() => { setDialog(false); control("pause"); }} />
      <Toast msg={toastMsg} />
    </>
  );
}
