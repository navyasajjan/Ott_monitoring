import { useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Execution, FlowRow, Package, Status, TestResult } from "../api/types";
import { Badge, ResultBadge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { PackageEditor } from "../components/PackageEditor";
import { RUN_STATE, TEST_RESULT, TEST_STATUS } from "../constants/labels";
import { usePackageTargets, useTests } from "../hooks/useTests";
import { dayTime } from "../utils/format";

const STATE: Record<Execution["state"], [string, string, string]> = {
  queued: ["b-idle", "i-clock", "Waiting"], running: ["b-info", "i-play", "Running"],
  cancelled: ["b-idle", "i-x", "Stopped"], failed: ["b-bad", "i-alert", "Failed to run"], finished: ["b-ok", "i-check", "Finished"], incomplete: ["b-warn", "i-minus", "Incomplete (stopped or skipped)"],
};

export function PackageDetailPage({ id, status, toast, setStatus }: { id: number; status: Status | null; toast: (m: string) => void; setStatus: (s: Status) => void }) {
  const tests = useTests();
  const targets = usePackageTargets();
  const [pkg, setPkg] = useState<Package | null | undefined>(undefined);
  const [execs, setExecs] = useState<Execution[]>([]);
  const [selTests, setSelTests] = useState<Set<string>>(new Set());
  const [selTargets, setSelTargets] = useState<Set<string>>(new Set());
  const [edit, setEdit] = useState(false);
  const [flows, setFlows] = useState<Record<string, FlowRow>>({});
  useEffect(() => { getJSON<FlowRow[]>("/api/flows").then((f) => setFlows(Object.fromEntries(f.map((x) => [`flow:${x.id}`, x])))).catch(() => setFlows({})); }, [id]);
  const load = () => {
    getJSON<Package[]>("/api/packages").then((all) => setPkg(all.find((p) => p.id === id) ?? null)).catch(() => setPkg(null));
    getJSON<Execution[]>(`/api/executions?package=${id}`).then(setExecs).catch(() => setExecs([]));
  };
  useEffect(load, [id, status?.job?.running, status?.state]);
  if (pkg === undefined || !tests) return <section className="view on"><div className="glass card">Loading…</div></section>;
  if (pkg === null) return <section className="view on"><div className="glass card"><h2>Package not found</h2><a href="#packages">All packages</a></div></section>;

  const free = status?.state !== "paused";  // runs queue up behind each other (B2)
  const byId = Object.fromEntries(tests.map((t) => [t.id, t]));
  const last = execs[0];
  const flip = (s: Set<string>, v: string, set: (x: Set<string>) => void) => { const n = new Set(s); if (n.has(v)) n.delete(v); else n.add(v); set(n); };
  const run = (body: { tests?: string[]; targets?: string[] }, msg: string) =>
    sendJSON<Status>("POST", `/api/packages/${id}/run`, body).then((s) => { setStatus(s); toast(msg); load(); }).catch((e: Error) => toast(`Not queued: ${e.message}`));
  const lastResult = (tid: string): TestResult | null => {
    const c = last?.tests[tid];
    return !c ? null : c.FAIL ? "FAIL" : c.PASS ? "PASS" : c.CLEAR ? "CLEAR" : "NOT_RUN";
  };

  return (
    <section className="view on" aria-labelledby="h-pd">
      <a href="#packages" className="btn btn-ghost btn-sm back"><Icon id="i-left" />All packages</a>
      <div className="page-head">
        <div><h1 id="h-pd">{pkg.name}</h1><p>{pkg.tests.length} tests on {pkg.targets.length} target{pkg.targets.length === 1 ? "" : "s"} · one playback per target{pkg.archived ? " · archived" : ""}</p></div>
        <div className="actions">
          <button className="btn" onClick={() => setEdit(true)}>Edit</button>
          {!pkg.archived && <button className="btn btn-primary" disabled={!free} onClick={() => run({}, `${pkg.name} queued · logged to audit`)}><Icon id="i-play" /><span>Run all</span></button>}
        </div>
      </div>
      {!free && <p className="notice">Checks are paused. Resume to run.</p>}

      <div className="grid g2">
        <div className="glass card">
          <h2>Tests<span className="sub">result in the last run</span></h2>
          <div className="table-wrap"><table>
            <thead><tr><th aria-label="Select" /><th>Test</th><th>Status</th><th>Last run</th></tr></thead>
            <tbody>{pkg.tests.map((tid) => { const t = byId[tid]; const f = flows[tid]; const r = lastResult(tid); return f ? (
              <tr key={tid}>
                <td><input type="checkbox" aria-label={`Select ${f.name}`} checked={selTests.has(tid)} onChange={() => flip(selTests, tid, setSelTests)} /></td>
                <td><a href={`#flow/${f.id}`}>{f.name}</a><div className="small muted">Test flow · v{f.published ?? "?"} on {f.definition.target}</div></td>
                <td><Badge c="b-info" i="i-play">Test flow</Badge></td>
                <td>{r ? <Badge c={TEST_RESULT[r][0]} i={TEST_RESULT[r][1]}>{TEST_RESULT[r][2]}</Badge> : <span className="muted">—</span>}</td>
              </tr>) : t && (
              <tr key={tid}>
                <td><input type="checkbox" aria-label={`Select ${t.name}`} checked={selTests.has(tid)} onChange={() => flip(selTests, tid, setSelTests)} /></td>
                <td>{t.name}<div className="small muted">{t.category}</div></td>
                <td><Badge c={TEST_STATUS[t.status][0]} i={TEST_STATUS[t.status][1]}>{TEST_STATUS[t.status][2]}</Badge></td>
                <td>{r ? <Badge c={TEST_RESULT[r][0]} i={TEST_RESULT[r][1]}>{TEST_RESULT[r][2]}</Badge> : <span className="muted">—</span>}</td>
              </tr>); })}</tbody>
          </table></div>
        </div>
        <div className="glass card">
          <h2>Targets<span className="sub">checked one at a time</span></h2>
          <div className="table-wrap"><table>
            <thead><tr><th aria-label="Select" /><th>Target</th><th>Type</th></tr></thead>
            <tbody>{pkg.targets.map((n) => (
              <tr key={n}>
                <td><input type="checkbox" aria-label={`Select ${n}`} checked={selTargets.has(n)} onChange={() => flip(selTargets, n, setSelTargets)} /></td>
                <td className="mono">{n}</td><td className="muted">{targets.find((t) => t.id === n)?.type ?? "removed from targets.yaml"}</td>
              </tr>))}</tbody>
          </table></div>
          {!pkg.archived && <div className="run-sel">
            <span className="small muted">{selTests.size || "All"} test{selTests.size === 1 ? "" : "s"} · {selTargets.size || "all"} target{selTargets.size === 1 ? "" : "s"}</span>
            <button className="btn btn-sm" disabled={!free || (!selTests.size && !selTargets.size)}
              onClick={() => run({ tests: selTests.size ? [...selTests] : undefined, targets: selTargets.size ? [...selTargets] : undefined }, "Selected run queued · logged to audit")}>Run selected</button>
          </div>}
        </div>
      </div>

      <div className="glass card" style={{ marginTop: 14 }}>
        <h2>Run history<span className="sub">{execs.length} package run{execs.length === 1 ? "" : "s"}</span></h2>
        {!execs.length ? <p className="muted" style={{ margin: 0 }}>Not run yet.</p> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Started</th><th>State</th><th>Checks</th><th>Results</th></tr></thead>
            <tbody>{execs.map((e) => (
              <tr key={e.id}>
                <td className="num">{dayTime(e.started_at)}</td>
                <td><Badge c={STATE[e.state][0]} i={STATE[e.state][1]}>{STATE[e.state][2]}</Badge></td>
                <td className="small">{e.runs.length} of {e.targets.length} target{e.targets.length === 1 ? "" : "s"} · {Object.keys(e.tests).length} tests</td>
                <td><div className="run-list">{e.runs.map((r) => (
                  <a key={r.id} href={`#run/${r.id}`} title={r.summary}><ResultBadge r={r.result} /> <span className="mono small">{r.target}</span></a>
                ))}{(e.flows ?? []).map((fr) => (
                  <a key={`f${fr.id}`} href={`#flowrun/${fr.id}`} title={`${fr.name} v${fr.version}`}><Badge c={RUN_STATE[fr.state][0]} i={RUN_STATE[fr.state][1]}>{RUN_STATE[fr.state][2]}</Badge> <span className="small">{fr.name}</span></a>
                ))}{!e.runs.length && !(e.flows ?? []).length && <span className="muted small">no check finished yet</span>}</div></td>
              </tr>))}</tbody>
          </table></div>
        )}
      </div>
      {edit && <PackageEditor pkg={pkg} tests={tests} targets={targets} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); toast("Saved · logged to audit"); load(); }} />}
    </section>
  );
}
