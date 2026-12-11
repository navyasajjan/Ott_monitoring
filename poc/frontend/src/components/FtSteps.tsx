import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import { dayTime } from "../utils/format";

/** Functional Tests (D-138): a test's steps as a flow (chips coloured by status) and as a table (what was done, the
 * Playwright call, time, picture of the screen after it), the check with expected vs actual, and the failure point. */
export interface Step { n: number; text: string; call: string; status: string; ms: number; has_shot: boolean; expected?: string; actual?: string }

const STEP: Record<string, [string, string]> = {
  passed: ["b-ok", "Passed"], failed: ["b-bad", "Failed"], blocked: ["b-idle", "Blocked"], "not reached": ["b-idle", "Not reached"],
  running: ["b-info", "Running"],
};
const chip = (s: string) => STEP[s] ?? ["b-idle", s];

export function FlowChips({ steps }: { steps: Step[] }) {
  return (
    <ol aria-label="Flow" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6, listStyle: "none", padding: 0, margin: "0 0 10px" }}>
      {steps.map((s, i) => (
        <li key={s.n} style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <span className={`badge ${chip(s.status)[0]}`} title={`${chip(s.status)[1]}${s.call ? " · " + s.call : ""}`}
            style={s.status === "failed" ? { outline: "2px solid currentColor", outlineOffset: 2 } : undefined}>
            {s.n}. {s.text === "check" ? "Check" : s.text}</span>
          {i < steps.length - 1 && <span aria-hidden="true" className="muted">→</span>}
        </li>))}
    </ol>
  );
}

export function StepsTable({ base, resultId, steps }: { base: string; resultId: number; steps: Step[] }) {
  const failAt = steps.find((s) => s.status === "failed");
  return (<>
    <FlowChips steps={steps} />
    {failAt && <p className="small" style={{ margin: "0 0 8px" }}><b>Failure point:</b> step {failAt.n} ({failAt.text === "check" ? "the check" : failAt.text})</p>}
    <div className="table-wrap"><table className="tbl"><thead><tr><th>#</th><th>Step</th><th>Playwright</th><th>Time</th><th>Status</th><th>Screen after</th></tr></thead><tbody>
      {steps.map((s) => (
        <tr key={s.n} style={s.status === "failed" ? { background: "var(--bad-bg, rgba(200,0,0,.06))" } : undefined}>
          <td>{s.n}</td>
          <td>{s.text === "check" ? <><b>Check</b><div className="small"><span className="muted">Expected:</span> {s.expected || "—"}</div>
            <div className="small"><span className="muted">Actual:</span> {s.actual || "—"}</div></> : s.text}</td>
          <td className="mono small" style={{ wordBreak: "break-all" }}>{s.call}</td>
          <td className="small mono">{s.ms ? `${(s.ms / 1000).toFixed(1)} s` : ""}</td>
          <td><span className={`badge ${chip(s.status)[0]}`}>{chip(s.status)[1]}</span></td>
          <td>{s.has_shot && <a href={`${base}/results/${resultId}/steps/${s.n}`} target="_blank" rel="noreferrer">
            <img src={`${base}/results/${resultId}/steps/${s.n}`} alt={`Screen after step ${s.n}`} loading="lazy" style={{ width: 120, borderRadius: 4, display: "block" }} /></a>}</td>
        </tr>))}
    </tbody></table></div>
  </>);
}

interface Detail { key: string; kind: string; name: string; spec: Record<string, unknown>; first_seen: string;
  last: { id: number; run_id: number; state: string; reason: string; expected: string; actual: string; seconds: number; at: string; log: string[]; steps: Step[]; has_shot: boolean; has_video?: boolean; device?: string | null; has_log?: boolean } | null;
  history: { id: number; run_id: number; state: string; reason: string; at: string; seconds: number }[] }

/** One test case: its flow and steps from the last run, expected vs actual, log, failure picture and recent history. */
export function TestDetail({ base, platform, testKey, onClose }: { base: string; platform: string; testKey: string; onClose: () => void }) {
  const [d, setD] = useState<Detail | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { setD(null); getJSON<Detail>(`${base}/tests/${testKey}?platform=${platform}`).then(setD).catch((e: Error) => setErr(e.message)); }, [base, platform, testKey]);
  return (
    <div className="glass card" style={{ marginTop: 14 }} role="region" aria-label="Test case">
      <h2>{d ? d.name : "Test case"}<span style={{ flex: 1 }} /><button className="btn btn-sm" onClick={onClose}>Close</button></h2>
      {err && <p className="notice">{err}</p>}
      {!d ? !err && <p>Loading…</p> : (<>
        <p className="small muted" style={{ marginTop: 0 }}>Written {dayTime(d.first_seen)}{typeof d.spec.screen === "string" ? ` · screen: ${d.spec.screen}` : ""}</p>
        {!d.last ? <p className="muted">Not run yet.</p> : (<>
          <p className="small">Last run #{d.last.run_id} · {dayTime(d.last.at)} · {d.last.seconds} s{d.last.reason ? ` · ${d.last.reason}` : ""}</p>
          {d.last.steps?.length ? <StepsTable base={base} resultId={d.last.id} steps={d.last.steps} /> : (
            <div className="grid g2"><div><div className="small muted">Expected</div>{d.last.expected || "—"}</div><div><div className="small muted">Actual</div>{d.last.actual || "—"}</div></div>)}
          {d.last.has_video && <FailureVideo src={`${base}/results/${d.last.id}/video`} />}
          {d.last.has_log && <p className="small" style={{ marginTop: 10 }}><a href={`${base}/results/${d.last.id}/devicelog`} target="_blank" rel="noreferrer">App log from {d.last.device ?? "the device"}</a> (crashes and errors, secrets hidden)</p>}
          {d.last.has_shot && <><div className="small muted" style={{ marginTop: 10 }}>Screen at the failure</div>
            <a href={`${base}/results/${d.last.id}/shot`} target="_blank" rel="noreferrer"><img src={`${base}/results/${d.last.id}/shot`} alt="Screen at the failure" style={{ maxWidth: 480, borderRadius: 8 }} /></a></>}
          <details style={{ marginTop: 10 }}><summary className="small">Log ({d.last.log?.length ?? 0} lines)</summary>
            <pre className="mono small log" style={{ whiteSpace: "pre-wrap", margin: "6px 0 0", padding: 10, borderRadius: 8 }}>{(d.last.log ?? []).join("\n")}</pre></details>
        </>)}
        {d.history.length > 1 && <><div className="small muted" style={{ marginTop: 10 }}>Last {d.history.length} runs</div>
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>{d.history.map((h) => (
            <span key={h.id} className={`badge ${chip(h.state === "skipped" ? "blocked" : h.state === "error" ? "failed" : h.state)[0]}`} title={`${dayTime(h.at)}${h.reason ? " · " + h.reason : ""}`}>#{h.run_id}</span>))}</div></>}
      </>)}
    </div>
  );
}

/** The short recording of a failed test (D-140): what the browser did up to the failure. */
export function FailureVideo({ src }: { src: string }) {
  return (<div style={{ marginTop: 10 }}><div className="small muted">Video of the failed test</div>
    <video controls preload="metadata" src={src} style={{ maxWidth: 560, width: "100%", borderRadius: 8, background: "#000", display: "block" }} /></div>);
}
