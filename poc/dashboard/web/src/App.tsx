import { useEffect, useState } from "react";
import { postJSON } from "./api/client";
import type { Status } from "./api/types";
import { Icon } from "./components/Icon";
import { PauseDialog } from "./components/PauseDialog";
import { Toast } from "./components/Toast";
import { DEVICES, NAV, NAV_GROUPS, PLANNED, PLATFORMS } from "./constants/labels";
import { useHash } from "./hooks/useHash";
import { useOverview } from "./hooks/useOverview";
import { useToast } from "./hooks/useToast";
import { CataloguePage } from "./pages/CataloguePage";
import { HealthPage } from "./pages/HealthPage";
import { IncidentsPage } from "./pages/IncidentsPage";
import { LivePage } from "./pages/LivePage";
import { OverviewPage } from "./pages/OverviewPage";
import { PackageDetailPage } from "./pages/PackageDetailPage";
import { PackagesPage } from "./pages/PackagesPage";
import { PlannedPage } from "./pages/PlannedPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { RunsPage } from "./pages/RunsPage";
import { TargetsPage } from "./pages/TargetsPage";
import { TestCasesPage } from "./pages/TestCasesPage";
import { clock } from "./utils/format";

export default function App() {
  const hash = useHash();
  const { ov, status, setStatus, error, lastUpdate, now, loadOverview } = useOverview();
  const { toastMsg, toast } = useToast();
  const [dialog, setDialog] = useState(false);
  const [runFilter, setRunFilter] = useState("");

  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") setDialog(false); };
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, []);

  const control = (action: "pause" | "resume") =>
    postJSON<Status>(`/api/control/${action}`)
      .then((s) => { setStatus(s); toast(action === "pause" ? "Checks paused · logged to audit" : "Checks resumed"); })
      .catch(() => toast("Could not reach the monitor"));

  const view = hash.startsWith("run/") ? "run" : hash.startsWith("package/") ? "package" : NAV.some((n) => n[0] === hash) ? hash : "overview";
  const navOn = view === "run" ? "runs" : view === "package" ? "packages" : view;
  const fresh = Math.round((now - lastUpdate) / 1000);
  const paused = status?.state === "paused";
  const openInc = ov?.incidents.filter((i) => i.open).length ?? 0;
  const openTarget = (id: string) => { setRunFilter(id); location.hash = "runs"; };

  return (
    <>
      <div className="app">
        <nav className="side" aria-label="Main" data-spec="SideNav · grouped as the design mock · hash routes">
          <div className="brand"><span className="brand-mark"><Icon id="i-play" /></span><div>OTT Monitor<small>Quality operations</small></div></div>
          {NAV_GROUPS.map(([group, items]) => (
            <div key={group} className="nav-group">
              <div className="nav-label">{group}</div>
              {items.map(([id, label]) => (
                <a key={id} href={`#${id}`} aria-current={navOn === id ? "page" : undefined}>
                  {label}
                  {PLANNED[id] && <span className="soon" title="Not built yet">soon</span>}
                  {id === "incidents" && openInc > 0 && <span className="count">{openInc}</span>}
                </a>
              ))}
            </div>
          ))}
        </nav>

        <header className="top" data-spec="TopBar · sticky">
          <strong>Workspace</strong>
          <select className="ws" aria-label="Platform" defaultValue="Aha" title="Only Aha (staging) is cleared for runs">
            {PLATFORMS.map(([n, on, why]) => <option key={n} value={n} disabled={!on}>{on ? n : `${n} (${why})`}</option>)}
          </select>
          <select className="ws" aria-label="Device" defaultValue="Web" title="Only web Chrome exists today">
            {DEVICES.map(([n, on]) => <option key={n} value={n} disabled={!on}>{on ? n : `${n} (not supported yet)`}</option>)}
          </select>
          <span className="env" title="Where this dashboard reads from">POC · runs/</span>
          {status && (paused ? (
            <span className="badge b-idle"><Icon id="i-pause" /><span>Paused · {status.paused_since ? clock(status.paused_since) : ""}</span></span>
          ) : status.state === "running" ? (
            <span className="badge b-ok"><span className="dot live" aria-hidden="true" /><span>Running</span></span>
          ) : (
            <span className="badge b-idle"><Icon id="i-clock" /><span>Idle</span></span>
          ))}
          <div className="spacer" />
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
                {error && <p className="small muted" style={{ margin: 0 }}>Start it from poc/: <span className="mono">uvicorn dashboard.api:app --host 127.0.0.1 --port 8080</span></p>}
              </div>
            </section>
          ) : (
            <>
              {view === "overview" && <OverviewPage ov={ov} now={now} onTile={openTarget} toast={toast} />}
              {view === "live" && <LivePage ov={ov} status={status} toast={toast} setStatus={setStatus} />}
              {view === "runs" && <RunsPage ov={ov} filter={runFilter} setFilter={setRunFilter} />}
              {view === "run" && <RunDetailPage id={hash.slice(4)} ov={ov} toast={toast} reload={loadOverview} />}
              {view === "incidents" && <IncidentsPage ov={ov} />}
              {view === "catalogue" && <CataloguePage />}
              {view === "health" && <HealthPage ov={ov} status={status} now={now} />}
              {view === "targets" && <TargetsPage targets={ov.targets} />}
              {view === "tests" && <TestCasesPage />}
              {view === "packages" && <PackagesPage status={status} toast={toast} setStatus={setStatus} />}
              {view === "package" && <PackageDetailPage id={Number(hash.slice(8))} status={status} toast={toast} setStatus={setStatus} />}
              {PLANNED[view] && <PlannedPage title={NAV.find((n) => n[0] === view)![1]} phase={PLANNED[view][0]} what={PLANNED[view][1]} />}
            </>
          )}
        </main>
      </div>

      <PauseDialog open={dialog} onClose={() => setDialog(false)} onConfirm={() => { setDialog(false); control("pause"); }} />
      <Toast msg={toastMsg} />
    </>
  );
}
