import type { ActionSpec } from "../api/types";
import { Badge } from "../components/Badge";
import { useActions } from "../hooks/useProjects";

const KIND: Record<string, string> = { page: "platform pages", hls: "HLS test streams", dash: "DASH test streams" };
const NEED: Record<string, string> = { page: "an open app", playing: "playback watched first" };

/** The Action Library (ui.md §6): every step a test flow can use, from GET /api/actions. */
export function ActionsPage() {
  const actions = useActions();
  if (!actions) return <section className="view on"><div className="glass card">Loading…</div></section>;
  const groups = [...new Set(actions.map((a) => a.group))];
  return (
    <section className="view on" aria-labelledby="h-al">
      <div className="page-head"><div><h1 id="h-al">Action Library</h1>
        <p>The building blocks of test flows. New combinations need no code; a new kind of step is engineering work with its own test.
          Pages and elements are names from the project's app map, never raw selectors.</p></div></div>
      {groups.map((g) => (
        <div key={g} className="glass card" style={{ marginBottom: 14 }}>
          <h2>{g}<span className="sub">{actions.filter((a) => a.group === g).length} actions</span></h2>
          <div className="table-wrap"><table>
            <thead><tr><th>Action</th><th>What it does</th><th>Parameters</th><th>Works on</th><th>Needs</th></tr></thead>
            <tbody>{actions.filter((a) => a.group === g).map((a: ActionSpec) => (
              <tr key={a.id}>
                <td>{a.title}<div className="mono small muted">{a.id}</div>{a.asserts && <Badge c="b-info" i="i-check">Checks</Badge>}</td>
                <td className="small">{a.note}</td>
                <td className="small">{Object.entries(a.params.properties ?? {}).map(([k, p]) => (
                  <div key={k}><span className="mono">{k}</span>{a.params.required?.includes(k) ? " *" : ""} <span className="muted">{p.description ?? ""}</span></div>
                ))}{!Object.keys(a.params.properties ?? {}).length && <span className="muted">none</span>}</td>
                <td className="small">{a.kinds.map((k) => KIND[k] ?? k).join(", ")}</td>
                <td className="small muted">{a.needs.map((n) => NEED[n] ?? n).join(", ") || "—"}</td>
              </tr>))}</tbody>
          </table></div>
        </div>
      ))}
    </section>
  );
}
