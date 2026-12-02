import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { FlowRow, TestStatus } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { RUN_STATE, TEST_STATUS, VERSION_STATE } from "../constants/labels";
import { useTests } from "../hooks/useTests";
import { dayTime } from "../utils/format";

const RUNNABLE: TestStatus[] = ["built", "shadow", "partial"];  // registry.RUNNABLE

/** Test Flows (plan v2 §4): the user-made flows of the current project, built from the Action Library, no code. */
export function FlowsPage({ project }: { project: string }) {
  const [flows, setFlows] = useState<FlowRow[] | null>(null);
  useEffect(() => { getJSON<FlowRow[]>(`/api/flows?project=${encodeURIComponent(project)}`).then(setFlows).catch(() => setFlows([])); }, [project]);
  return (
    <section className="view on" aria-labelledby="h-fl">
      <div className="page-head"><div><h1 id="h-fl">Test Flows</h1><p>Step-by-step journeys in one browser session (open the app, go to Movies, play, check subtitles …). Publish one, then add it to a monitor.</p></div></div>
    <div className="glass card" style={{ marginBottom: 14 }}>
      <h2>Flows<span className="sub">project {project} · made in the dashboard</span>
        <a className="btn btn-primary btn-sm" href="#flow/new" style={{ marginLeft: 8 }}><Icon id="i-play" /><span>New test flow</span></a></h2>
      {!flows ? <p className="muted small">Loading…</p> : !flows.length ? (
        <p className="muted small" style={{ margin: 0 }}>No flows yet. A flow is a list of steps from the Action Library (open the app, go to Movies, check cards show, watch playback, check subtitles …), validated before it runs.</p>
      ) : (
        <div className="table-wrap"><table>
          <thead><tr><th>Flow</th><th>Target</th><th>Latest version</th><th>Published</th><th>Last run</th></tr></thead>
          <tbody>{flows.map((f) => (
            <tr key={f.id} style={f.archived ? { opacity: 0.55 } : undefined}>
              <td><a href={`#flow/${f.id}`}>{f.name}</a>{f.archived && <span className="muted small"> · archived</span>}
                <div className="small muted">{f.definition.steps.length} steps{f.definition.tags?.length ? ` · ${f.definition.tags.join(", ")}` : ""}</div></td>
              <td className="mono small">{f.definition.target}</td>
              <td>v{f.version} <Badge c={VERSION_STATE[f.state][0]} i={VERSION_STATE[f.state][1]}>{VERSION_STATE[f.state][2]}</Badge></td>
              <td className="small">{f.published ? `v${f.published}` : "—"}</td>
              <td>{f.last ? <a href={`#flowrun/${f.last.id}`}><Badge c={RUN_STATE[f.last.state][0]} i={RUN_STATE[f.last.state][1]}>{RUN_STATE[f.last.state][2]}</Badge>
                <span className="small muted"> {dayTime(f.last.created_at)}</span></a> : <span className="muted small">never</span>}</td>
            </tr>))}</tbody>
        </table></div>
      )}
    </div>
    </section>
  );
}

/** Test Cases (runnable: what a monitor can pick) or Detection rules (every rule the registry knows, read-only). */
export function TestCasesPage({ rules }: { rules: boolean }) {
  const all = useTests();
  const [cat, setCat] = useState("All");
  if (!all) return <section className="view on"><div className="glass card">Loading…</div></section>;
  const tests = rules ? all : all.filter((t) => RUNNABLE.includes(t.status));
  const cats = ["All", ...new Set(tests.map((t) => t.category))];
  const rows = tests.filter((t) => cat === "All" || t.category === cat);
  const n = (...s: TestStatus[]) => tests.filter((t) => s.includes(t.status)).length;
  return (
    <section className="view on" aria-labelledby="h-tc">
      <div className="page-head"><div><h1 id="h-tc">{rules ? "Detection rules" : "Test Cases"}</h1><p>{rules
        ? "Every rule the engine knows, built or not. Read-only: a rule is marked built only when the engine has its code and tests."
        : "The checks you can pick in a monitor. Each one passes or fails on its own result codes; the others are not run."}</p></div></div>
      {rules && <div className="grid g4" style={{ marginBottom: 14 }}>
        {([["Built", n("built")], ["Shadow (no alert)", n("shadow")], ["Partly built", n("partial")], ["Not built or not possible", n("none", "blocked")]] as [string, number][]).map(([l, v]) => (
          <div key={l} className="glass card"><div className="small muted">{l}</div><div className="kpi-v">{v}</div></div>
        ))}
      </div>}
      <div className="tabs" role="tablist">
        {cats.map((c) => <button key={c} role="tab" aria-selected={cat === c} className={`btn btn-sm${cat === c ? " on" : ""}`} onClick={() => setCat(c)}>{c}</button>)}
      </div>
      <div className="glass card">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Test</th><th>Category</th><th>Status</th><th>Result codes</th><th>Note</th></tr></thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id}>
                  <td>{t.name}</td><td className="muted">{t.category}</td>
                  <td><Badge c={TEST_STATUS[t.status][0]} i={TEST_STATUS[t.status][1]}>{TEST_STATUS[t.status][2]}</Badge></td>
                  <td className="mono small">{t.codes.join(", ") || "—"}</td>
                  <td className="small muted">{t.note || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
