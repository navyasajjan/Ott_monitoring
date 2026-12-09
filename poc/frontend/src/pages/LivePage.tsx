import type { Overview, Project, Sample, Status } from "../api/types";
import { SourceBadge } from "../components/Badge";
import { Spark } from "../components/Charts";
import { Icon } from "../components/Icon";
import { LogPanel } from "../components/LogPanel";
import { RunPanel } from "../components/RunPanel";
import { Step, Steps, runSteps } from "../components/Steps";
import { SOURCE } from "../constants/labels";
import { useRun } from "../hooks/useRun";
import { ago, clock } from "../utils/format";
import { fpsSeries } from "../utils/samples";

export function LivePage({ ov, status, toast, setStatus, project }: { ov: Overview; status: Status | null; toast: (m: string) => void; setStatus: (s: Status) => void; project?: Project }) {
  const cur = status?.current;
  const last = ov.runs[0];
  const { data } = useRun(cur ? undefined : last?.id);
  const target = ov.targets.find((t) => t.id === (cur?.target ?? last?.target));
  const samples = data?.samples ?? [];
  const fps = fpsSeries(samples);
  const lastS = samples[samples.length - 1] as Sample | undefined;
  const win = target?.window_s ?? ((cur ?? last)?.source === "sweep" ? 20 : 25);

  const steps: Step[] = cur
    ? [
        ["Run started", cur.id, clock(cur.started_at), "done"],
        ["Running", `${cur.elapsed_s} s so far`, "now", "cur"],
      ]
    : data ? runSteps(data, target, samples) : [];

  return (
    <section className="view on" aria-labelledby="h-live">
      <div className="page-head">
        <div><h1 id="h-live">Playing now</h1>
          <p>{cur ? `What the browser is doing this second (${SOURCE[cur.source][2].toLowerCase()}).` : status?.state === "paused" ? "Paused: no new runs start until you resume." : `Nothing from the run queue is playing now. Below is the last run${last ? ` (${ago(last.started_at)})` : ""}.`}</p>
          {(status?.watching ?? 0) > 0 && <p className="small" style={{ margin: "4px 0 0" }}><span className="live-dot" aria-hidden="true" />Live Run: {status!.watching} playing non-stop · <a href="#livetv">open Live Run</a></p>}</div>
        <div className="actions">
          <span className="badge b-info"><Icon id="i-clock" /><span className="num">{cur ? `${cur.elapsed_s} s` : data?.duration_s != null ? `${data.duration_s} s` : "—"}</span>&nbsp;/ {win} s</span>
        </div>
      </div>
      <RunPanel status={status} toast={toast} setStatus={setStatus} project={project} />
      {!cur && !last ? (
        <div className="glass card"><h2>No runs yet</h2><p className="small muted" style={{ margin: 0 }}>Start one: <span className="mono">python -m monitor.cli.check --target control-apple-bipbop --no-alert</span></p></div>
      ) : (
        <div className="live-grid">
          <div className="glass card" data-spec="LiveFrame · shot.png of the run">
            <h2>{cur ? cur.title : last?.title} <SourceBadge s={cur ? cur.source : last!.source} /><span className="sub mono">{cur ? cur.id : last?.id}</span></h2>
            <div className="frame">
              {!cur && last?.files.includes("shot.png") ? (
                <img src={`/evidence/${last.id}/shot.png`} alt="Last screenshot of the player" style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }} />
              ) : (
                <svg viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice" aria-label="No screenshot yet">
                  <rect width="320" height="180" fill="#000000" />
                </svg>
              )}
              <span className="tag">{cur ? "screenshot after the run" : `screenshot · ${last ? ago(last.started_at) : ""}`}</span>
            </div>
            <p className="small muted" style={{ margin: "8px 0 0" }}>May look black on DRM content. Playback is judged by the frame counter, not this image.</p>
            <div className="progress" aria-hidden="true"><i style={{ width: `${Math.min(100, ((cur ? cur.elapsed_s : data?.duration_s ?? 0) / win) * 100)}%` }} /></div>
            <div className="grid g3" style={{ marginTop: 12 }}>
              <div className="metric glass-strong" data-spec="video.currentTime"><div className="top"><span className="small muted">Playback clock</span><span className="v">{lastS?.t != null ? `${lastS.t.toFixed(1)} s` : "—"}</span></div><Spark data={samples.map((s) => s.t ?? 0)} max={Math.max(1, ...samples.map((s) => s.t ?? 0))} color="#6AA6DA" /></div>
              <div className="metric glass-strong" data-spec="rVFC presentedFrames Δ/s"><div className="top"><span className="small muted">Frames shown / s</span><span className="v">{fps.length ? Math.round(fps[fps.length - 1]) : "—"}</span></div><Spark data={fps} max={Math.max(30, ...fps)} color="#000000" /></div>
              <div className="metric glass-strong" data-spec="video.readyState 0–4"><div className="top"><span className="small muted">Player ready (0–4)</span><span className="v">{lastS?.rs ?? "—"}</span></div><Spark data={samples.map((s) => s.rs ?? 0)} max={4} color="#6AA6DA" /></div>
            </div>
          </div>
          <div className="glass card" data-spec="StepTimeline · rebuilt from result.json + samples.json">
            <h2>What Playwright {cur ? "is doing" : "did"}<span className="sub">{steps.length} steps</span></h2>
            <Steps list={steps} />
            {cur && <p className="small muted" style={{ margin: "8px 0 0" }}>Steps and the screenshot appear when the run finishes.</p>}
          </div>
        </div>
      )}
      {(cur || data) && <div style={{ marginTop: 14 }}><LogPanel lines={cur ? cur.log ?? [] : data?.log ?? []} note={cur ? "Last 15 lines, updated every few seconds while the check runs." : undefined} /></div>}
    </section>
  );
}
