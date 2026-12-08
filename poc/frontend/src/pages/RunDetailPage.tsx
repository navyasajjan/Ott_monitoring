import { useEffect, useState } from "react";
import { postJSON } from "../api/client";
import type { Overview } from "../api/types";
import { ResultBadge, SourceBadge } from "../components/Badge";
import { AxisChart } from "../components/Charts";
import { CopyCmd } from "../components/CopyCmd";
import { Icon } from "../components/Icon";
import { LogPanel } from "../components/LogPanel";
import { Steps, runSteps } from "../components/Steps";
import { REASON_ICON } from "../constants/labels";
import { useRun } from "../hooks/useRun";
import { dayTime, human } from "../utils/format";
import { fpsSeries, stuckWindow } from "../utils/samples";

export function RunDetailPage({ id, ov, toast, reload }: { id: string; ov: Overview; toast: (m: string) => void; reload: () => void }) {
  const { data: run, missing } = useRun(id);
  const [label, setLabel] = useState<string | null>(null);
  useEffect(() => setLabel(run?.label ?? null), [run]);

  if (missing) return (
    <section className="view on"><div className="glass card"><h2>Run not found</h2><p className="small muted" style={{ margin: 0 }}>It may still be running or was cleaned up. <a href="#runs">All runs</a></p></div></section>
  );
  if (!run) return <section className="view on"><div className="glass card"><h2>Loading run…</h2></div></section>;

  const target = ov.targets.find((t) => t.id === run.target);
  const samples = run.samples;
  const span = samples.length ? samples[samples.length - 1].ts : 25;
  const fps = fpsSeries(samples);
  const na = run.result === "NOT_AVAILABLE";  // "not released yet": neutral, never shown as a failure
  const shade = run.ok || na ? null : stuckWindow(samples);
  const sameTarget = ov.runs.filter((r) => r.target === run.target);
  const idx = sameTarget.findIndex((r) => r.id === run.id);
  const newer = idx > 0 ? sameTarget[idx - 1] : undefined;
  const older = idx >= 0 ? sameTarget[idx + 1] : undefined;
  const inc = ov.incidents.find((i) => i.runs.includes(run.id));
  const main = run.reasons[0]?.split(":")[0];
  const netErrors = run.stats.net_errors ?? [];
  const clip = run.files.find((f) => f.startsWith("clip."));

  const save = (l: string) =>
    postJSON(`/api/runs/${encodeURIComponent(run.id)}/label`, { label: l })
      .then(() => { setLabel(l); reload(); toast(`Label saved: ${l === "false" ? "false alarm" : l === "real" ? "real problem" : "not sure"}`); })
      .catch(() => toast("Could not save the label"));

  return (
    <section className="view on" aria-labelledby="h-run">
      <div className="page-head">
        <div>
          <a href="#runs" className="btn btn-ghost btn-sm" style={{ textDecoration: "none", marginLeft: -8 }}><Icon id="i-left" />All runs</a>
          <h1 id="h-run" style={{ marginTop: 6 }}>Run <span className="mono" style={{ fontSize: 18 }}>{run.id}</span></h1>
          <p><SourceBadge s={run.source} /> {run.title}{run.title !== run.target ? ` (${run.target})` : ""} · {dayTime(run.started_at)} IST</p>
        </div>
        <div className="actions">
          {newer && <a className="btn btn-sm" href={`#run/${newer.id}`} style={{ textDecoration: "none" }}>Newer</a>}
          {older && <a className="btn btn-sm" href={`#run/${older.id}`} style={{ textDecoration: "none" }}>Older</a>}
        </div>
      </div>

      <div className="verdict glass" data-spec="VerdictCard · result.json + check.summary()">
        <div className="big-ic" style={run.ok ? { background: "var(--ok-bg)", color: "var(--ok)" } : na ? { background: "var(--idle-bg)", color: "var(--idle)" } : undefined}>
          <Icon id={run.ok ? "i-check" : na ? "i-clock" : REASON_ICON[main ?? ""] ?? "i-x"} cls="icon icon-lg" />
        </div>
        <div>
          <ResultBadge r={run.result} extra={na ? undefined : run.reasons.map((r) => r.split(":")[0]).join(", ") || undefined} />
          <h2 style={{ marginTop: 6 }}>{run.ok ? "Played fine" : na ? "Not released yet: nothing to play" : run.lines[0]}</h2>
          {!na && run.summary !== (run.ok ? "Played fine" : run.lines[0]) && <p>{run.summary}</p>}
          {run.rejudge && <p className="small muted">Under rule {run.rejudge.rule} this run would be {run.rejudge.new.ok ? "PASS" : run.rejudge.new.reasons.join(", ")}. The result above is what the monitor recorded at the time.</p>}
        </div>
        <div className="actions" style={{ display: "flex", flexDirection: "column", gap: 6, alignItems: "flex-end" }}>
          {inc ? <span className="small muted">{inc.open ? "Part of an open incident" : "Part of a resolved incident"} ({inc.runs.length} failed runs)</span>
            : na ? <span className="small muted">Not a failure: never counted</span>
            : !run.ok ? <span className="small muted">Single failure: no incident (needs 2 in a row)</span> : null}
          <span className="small muted">{run.duration_s != null ? `Watched ${run.duration_s} s` : ""}</span>
        </div>
      </div>

      <div className="grid g2">
        <div className="glass card" data-spec="RulesFired · plain explanations">
          <h2>{run.ok ? "Why it passed" : na ? "Why it is not a failure" : "Why it failed"}</h2>
          {run.ok ? (
            <div className="rule"><span className="code">PASS</span><div><b>No rule fired.</b><div className="small muted">{run.summary}.</div></div></div>
          ) : na ? (
            <div className="rule"><span className="code">NOT AVAILABLE</span><div><b>The platform showed "not released yet" and never started playback.</b><div className="small muted">The title is not playable on purpose, so it is not counted as a failure or toward incidents.</div></div></div>
          ) : run.reasons.map((r, i) => (
            <div key={r} className="rule"><span className="code">{r.split(":")[0]}</span><div><b>{run.lines[i]}.</b>{r.includes(":") && <div className="small muted mono">{r.split(":").slice(1).join(":")}</div>}</div></div>
          ))}
          {run.stats.suspect && <div className="rule"><span className="code">suspect</span><div><b>Looked odd but not failed.</b><div className="small muted">{run.stats.suspect.map(human).join(", ")}: a still or dark picture alone never fails a run.</div></div></div>}
          <div className="rule"><span className="code">network</span><div><b>{netErrors.length ? `${netErrors.length} media request error${netErrors.length > 1 ? "s" : ""}.` : "No media request errors recorded."}</b>
            {netErrors.slice(0, 3).map((e) => <div key={e} className="small muted mono">{e}</div>)}</div></div>
        </div>
        <div className="glass card" data-spec="Charts · samples.json">
          <h2>Playback over {Math.round(span)} seconds<span className="sub">{shade ? "freeze shaded" : `${samples.length} samples`}</span></h2>
          <AxisChart data={samples.map((s) => s.t ?? 0)} max={Math.max(1, ...samples.map((s) => s.t ?? 0))} color="#6AA6DA" label="Playback clock" span={span} shade={shade} aria="Playback clock over time" />
          <AxisChart data={fps} max={Math.max(30, ...fps)} color="#000000" label="Frames shown / s" span={span} shade={shade} aria="Frames shown per second over time" />
          <div className="legend"><span style={{ ["--c" as string]: "#6AA6DA" }}>Playback clock (s)</span><span style={{ ["--c" as string]: "#000000" }}>Frames shown / s</span><span style={{ ["--c" as string]: "#E1E5AC" }}>No new frames</span></div>
        </div>
      </div>

      <div className="grid g2" style={{ marginTop: 14 }}>
        <div className="glass card" data-spec="StepTimeline · rebuilt from result.json + samples.json">
          <h2>What Playwright did<span className="sub">{run.duration_s != null ? `${run.duration_s} s` : ""}</span></h2>
          <Steps list={runSteps(run, target, samples)} />
          <div style={{ marginTop: 14 }}><LogPanel lines={run.log} /></div>
        </div>
        <div className="grid" style={{ alignContent: "start" }}>
          <div className="glass card" data-spec="Evidence · GET /evidence/{run}/{file}">
            <h2>Evidence</h2>
            {clip ? (
              <video src={`/evidence/${run.id}/${clip}`} controls muted preload="metadata" style={{ width: "100%", borderRadius: 8, background: "#000000", display: "block" }} />
            ) : run.files.includes("shot.png") ? (
              <div className="thumb" style={{ aspectRatio: "16/9" }}><img src={`/evidence/${run.id}/shot.png`} alt="Screenshot at the end of the run" style={{ width: "100%", height: "100%", objectFit: "cover" }} /><span>shot.png</span></div>
            ) : <p className="small muted">No picture saved for this run.</p>}
            <p className="small muted" style={{ margin: "6px 0 0" }}>{clip ? "Clip kept because the run failed." : "Passing runs keep only a screenshot."}</p>
            <div style={{ display: "flex", gap: 8, margin: "12px 0 10px", flexWrap: "wrap" }}>
              {run.files.map((f) => (
                <a key={f} className="btn btn-sm" href={`/evidence/${run.id}/${f}`} download style={{ textDecoration: "none" }}><Icon id="i-download" />{f}</a>
              ))}
            </div>
            {run.files.includes("trace.zip") && <CopyCmd cmd={`npx playwright show-trace runs/${run.id}/trace.zip`} toast={toast} />}
            <p className="small muted" style={{ margin: "8px 0 0" }}><Icon id="i-lock" cls="icon" /> URLs are saved without query strings (tokens). Login files are never served.</p>
          </div>
          <div className="glass card" data-spec="POST /api/runs/{id}/label">
            <h2>Was this a real problem?</h2>
            <div className="label-row">
              {[["real", "Real problem"], ["false", "False alarm"], ["unsure", "Not sure"]].map(([k, t]) => (
                <button key={k} className="btn btn-sm" aria-pressed={label === k} onClick={() => save(k)}>{t}</button>
              ))}
            </div>
            <p className="small muted" style={{ margin: "8px 0 0" }}>Labels feed the false-alert rate and the test set.</p>
          </div>
        </div>
      </div>
    </section>
  );
}
