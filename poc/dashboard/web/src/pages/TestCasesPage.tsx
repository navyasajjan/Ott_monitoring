import { useState } from "react";
import { Badge } from "../components/Badge";
import { TESTS, TEST_STATUS, type TestStatus } from "../constants/tests";

const CATS = ["All", ...new Set(TESTS.map((t) => t[1]))];

export function TestCasesPage() {
  const [cat, setCat] = useState("All");
  const rows = TESTS.filter((t) => cat === "All" || t[1] === cat);
  const n = (s: TestStatus) => TESTS.filter((t) => t[2] === s).length;
  return (
    <section className="view on" aria-labelledby="h-tc">
      <div className="page-head"><div><h1 id="h-tc">Test Cases</h1><p>What the monitor can check today. Nothing here is marked built unless the engine has the rule and its tests.</p></div></div>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        {(["built", "shadow", "partial", "none"] as TestStatus[]).map((s) => (
          <div key={s} className="glass card"><div className="small muted">{TEST_STATUS[s][2]}</div><div className="kpi-v">{s === "none" ? n("none") + n("blocked") : n(s)}</div></div>
        ))}
      </div>
      <div className="tabs" role="tablist">
        {CATS.map((c) => <button key={c} role="tab" aria-selected={cat === c} className={`btn btn-sm${cat === c ? " on" : ""}`} onClick={() => setCat(c)}>{c}</button>)}
      </div>
      <div className="glass card">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Test</th><th>Category</th><th>Status</th><th>Result codes / note</th></tr></thead>
            <tbody>
              {rows.map(([name, c, s, note]) => (
                <tr key={name}>
                  <td>{name}</td><td className="muted">{c}</td>
                  <td><Badge c={TEST_STATUS[s][0]} i={TEST_STATUS[s][1]}>{TEST_STATUS[s][2]}</Badge></td>
                  <td className="mono small">{note || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
