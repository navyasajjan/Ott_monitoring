import type { CardItem } from "../api/types";
import { Badge } from "./Badge";
import { Icon } from "./Icon";

/** Result words for cards and journeys. Built-in tests: CLEAR = no problem found (not proof of a pass, D-51). */
export const RESULT: Record<string, [string, string, string]> = {
  CLEAR: ["b-ok", "i-check", "No problem found"], FAIL: ["b-bad", "i-x", "Failed"], PASSED: ["b-ok", "i-check", "Passed"],
  FAILED: ["b-bad", "i-x", "Failed"], ERROR: ["b-warn", "i-alert", "Could not run"], CANCELLED: ["b-idle", "i-x", "Cancelled"],
  QUEUED: ["b-idle", "i-clock", "Waiting"], RUNNING: ["b-info", "i-play", "Running"], BLOCKED: ["b-idle", "i-lock", "Blocked"],
  NOT_RUN: ["b-idle", "i-minus", "Not run"], SKIPPED: ["b-idle", "i-minus", "Skipped"], NOT_TESTED: ["b-warn", "i-alert", "Not tested"],
};
export const word = (r: string | null) => RESULT[r ?? ""] ?? ["b-idle", "i-minus", r ?? "No runs yet"];
const good = (r: string) => r === "CLEAR" || r === "PASSED";

/** One Test Case or Test Flow card (D-70): select, open its journey, run it. Numbers come from real runs only. */
export function TestCard({ c, selected, onSelect, onRun }: { c: CardItem; selected: boolean; onSelect: () => void; onRun: () => void }) {
  const open = `#journey/${c.kind}/${c.id}`;
  const rate = c.pass_rate;
  return (
    <article className={`tcard glass${selected ? " on" : ""}`} aria-label={c.name}>
      <div className="tcard-top">
        <Icon id={c.kind === "flow" ? "i-live" : "i-flask"} />
        <label className="tcard-pick" title="Select"><input type="checkbox" checked={selected} onChange={onSelect} aria-label={`Select ${c.name}`} /></label>
      </div>
      <a className="tcard-name" href={open}>{c.name}</a>
      <div className="small muted">{c.category} · {c.steps} step{c.steps === 1 ? "" : "s"}{c.last_duration_s != null ? ` · ${Math.round(c.last_duration_s)} s last` : ""}</div>
      {c.description && <p className="small tcard-desc">{c.description}</p>}
      {c.stages && <div className="small muted tcard-stages">{c.stages.join(" → ")}</div>}
      <div className="tcard-rate">
        <div className="small muted">{c.kind === "flow" ? "Pass rate" : "No problem found"}{c.runs ? ` · ${c.runs} run${c.runs === 1 ? "" : "s"}` : ""}</div>
        <div className="tcard-num">{rate == null ? "—" : `${rate}%`}</div>
        <div className="bar"><i style={{ width: `${rate ?? 0}%` }} /></div>
      </div>
      <div className="strip" aria-label="Last 10 results">
        {[...c.recent].reverse().map((r, i) => <i key={i} className={good(r.result) ? "" : r.result === "FAIL" || r.result === "FAILED" ? "f" : "w"} title={`${word(r.result)[2]} · ${r.at.replace("T", " ")}`} />)}
        {Array.from({ length: Math.max(0, 10 - c.recent.length) }, (_, i) => <i key={`e${i}`} className="b" title="no run" />)}
      </div>
      <div className="tcard-foot">
        <Badge c={word(c.last_result)[0]} i={word(c.last_result)[1]}>{word(c.last_result)[2]}</Badge>
        <span style={{ flex: 1 }} />
        <a className="btn btn-sm" href={open}>View journey</a>
        <button className="btn btn-sm btn-primary" disabled={c.kind === "flow" && !c.published} title={c.kind === "flow" && !c.published ? "Publish the flow first" : "Run it once now"} onClick={onRun}><Icon id="i-play" />Run</button>
      </div>
    </article>
  );
}
