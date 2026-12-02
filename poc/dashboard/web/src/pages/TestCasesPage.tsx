import { useState } from "react";
import type { TestStatus } from "../api/types";
import { Badge } from "../components/Badge";
import { TEST_STATUS } from "../constants/labels";
import { useTests } from "../hooks/useTests";

const RUNNABLE: TestStatus[] = ["built", "shadow", "partial"];  // registry.RUNNABLE

/** Detection rules (every rule the registry knows, read-only). Runnable Test Cases are cards: CardsPage (D-70). */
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
