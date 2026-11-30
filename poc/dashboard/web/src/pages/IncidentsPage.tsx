import type { Overview } from "../api/types";
import { Badge } from "../components/Badge";
import { dayTime, duration } from "../utils/format";

export function IncidentsPage({ ov }: { ov: Overview }) {
  return (
    <section className="view on" aria-labelledby="h-inc">
      <div className="page-head"><div><h1 id="h-inc">Incidents</h1><p>Opened after 2 failed runs in a row; closed by the next pass.</p></div></div>
      <div className="glass card" data-spec="GET /api/overview → incidents">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Status</th><th>Target</th><th>Reason</th><th>Started</th><th>Duration</th><th>Runs</th></tr></thead>
            <tbody>
              {ov.incidents.map((i) => (
                <tr key={i.target + i.started_at} className="click" tabIndex={0}
                  onClick={() => (location.hash = `run/${i.runs[i.runs.length - 1]}`)} onKeyDown={(e) => e.key === "Enter" && (location.hash = `run/${i.runs[i.runs.length - 1]}`)}>
                  <td>{i.open ? <Badge c="b-bad" i="i-alert">Open</Badge> : <Badge c="b-ok" i="i-check">Resolved</Badge>}</td>
                  <td><b>{i.target}</b> <span className="type">{ov.targets.find((t) => t.id === i.target)?.type}</span></td>
                  <td>{i.reason}</td>
                  <td className="num" title={i.started_at}>{dayTime(i.started_at)}</td>
                  <td className="num">{duration(i.started_at, i.ended_at)}</td>
                  <td className="num">{i.runs.length}</td>
                </tr>
              ))}
              {!ov.incidents.length && <tr><td colSpan={6} className="muted">No incidents: no target has failed twice in a row.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
