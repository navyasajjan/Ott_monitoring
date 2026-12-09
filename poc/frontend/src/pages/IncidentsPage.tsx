import { Fragment, useState } from "react";
import { LiveIncidents } from "../components/LiveIncidents";
import { sendJSON } from "../api/client";
import type { Incident, IncidentAction, Overview } from "../api/types";
import { Badge } from "../components/Badge";
import { dayTime, duration } from "../utils/format";

const STATUS: Record<Incident["status"], [string, string, string]> = {
  open: ["b-bad", "i-alert", "Open"], acknowledged: ["b-warn", "i-eye", "Acknowledged"],
  resolved_by_hand: ["b-info", "i-check", "Resolved by hand"], resolved: ["b-ok", "i-check", "Resolved"],
};
const DID: Record<IncidentAction, string> = {
  acknowledge: "acknowledged", resolve: "resolved by hand", reopen: "reopened", false_alarm: "marked false alarm", real: "marked a real problem", note: "noted",
};

/** Incidents (D-92): opened after 2 failed runs in a row, closed by the next pass. People acknowledge, resolve by hand,
 * mark a false alarm (labels all its runs) and keep notes; none of that changes a run's result or the alerts. */
export function IncidentsPage({ ov, toast, reload, project }: { ov: Overview; toast: (m: string) => void; reload: () => void; project: string }) {
  const [openKey, setOpenKey] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const act = (i: Incident, action: IncidentAction) => {
    setBusy(true);
    sendJSON("POST", `/api/incidents/${encodeURIComponent(i.key)}/action`, { action, note: note.trim() || null })
      .then(() => { toast(`${i.title ?? i.target}: ${DID[action]}`); setNote(""); reload(); })
      .catch((e: Error) => toast(e.message)).finally(() => setBusy(false));
  };
  return (
    <section className="view on" aria-labelledby="h-inc">
      <div className="page-head"><div><h1 id="h-inc">Incidents</h1>
        <p>Opened after 2 failed runs in a row; closed by the next pass. Acknowledge one you are looking at, resolve it by hand, or mark a false alarm (labels all its runs). Alerts and results do not change.</p></div></div>
      <LiveIncidents project={project} />
      <div className="glass card" data-spec="GET /api/overview → incidents · POST /api/incidents/{key}/action">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Status</th><th>Target</th><th>Reason</th><th>Started</th><th>Duration</th><th>Runs</th><th><span className="sr-only">Handle</span></th></tr></thead>
            <tbody>
              {ov.incidents.map((i) => {
                const s = STATUS[i.status] ?? STATUS.open;
                const on = openKey === i.key;
                return (
                  <Fragment key={i.key}>
                    <tr>
                      <td><Badge c={s[0]} i={s[1]}>{s[2]}</Badge>{i.false_alarm && <> <Badge c="b-idle" i="i-minus">False alarm</Badge></>}</td>
                      <td><b title={i.target}>{i.title ?? i.target}</b> <span className="type">{ov.targets.find((t) => t.id === i.target)?.type}</span></td>
                      <td>{i.reason}</td>
                      <td className="num" title={i.started_at}>{dayTime(i.started_at)}</td>
                      <td className="num">{duration(i.started_at, i.ended_at)}</td>
                      <td className="num"><a href={`#run/${i.runs[i.runs.length - 1]}`} title="The latest failed run">{i.runs.length}</a></td>
                      <td><button className="btn btn-sm" aria-expanded={on} onClick={() => { setOpenKey(on ? null : i.key); setNote(""); }}>{on ? "Close" : "Handle"}</button></td>
                    </tr>
                    {on && (
                      <tr><td colSpan={7}>
                        <div style={{ display: "grid", gap: 8 }}>
                          <label className="small" htmlFor={`note-${i.key}`}>Note (optional, saved with the action)</label>
                          <textarea id={`note-${i.key}`} rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} placeholder="What you found or did" />
                          <div className="run-bar">
                            {i.status === "open" && <button className="btn btn-sm" disabled={busy} onClick={() => act(i, "acknowledge")}>Acknowledge</button>}
                            {(i.status === "open" || i.status === "acknowledged") && <button className="btn btn-sm" disabled={busy} onClick={() => act(i, "resolve")}>Resolve by hand</button>}
                            {i.status === "resolved_by_hand" && <button className="btn btn-sm" disabled={busy} onClick={() => act(i, "reopen")}>Reopen</button>}
                            {i.false_alarm !== true && <button className="btn btn-sm" disabled={busy} onClick={() => act(i, "false_alarm")}>False alarm</button>}
                            {i.false_alarm !== false && <button className="btn btn-sm" disabled={busy} onClick={() => act(i, "real")}>Real problem</button>}
                            <button className="btn btn-sm" disabled={busy || !note.trim()} onClick={() => act(i, "note")}>Add note</button>
                          </div>
                          {i.history?.length ? (
                            <ol className="small" style={{ margin: 0 }}>
                              {i.history.map((h, n) => <li key={n}>{dayTime(h.at)} · {h.by ?? "someone"} {DID[h.action]}{h.note ? `: ${h.note}` : ""}</li>)}
                            </ol>) : <p className="small muted" style={{ margin: 0 }}>Nobody has acted on it yet.</p>}
                        </div>
                      </td></tr>
                    )}
                  </Fragment>
                );
              })}
              {!ov.incidents.length && <tr><td colSpan={7} className="muted">No incidents: no target has failed twice in a row.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
