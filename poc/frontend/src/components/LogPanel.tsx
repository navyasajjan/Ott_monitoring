import { downloadLines, stamp } from "../utils/download";
import { Icon } from "./Icon";

/** The check's own step log (log.txt), newest line at the bottom, with Copy and Download. */
export function LogPanel({ lines, note, name = "check-log" }: { lines: string[]; note?: string; name?: string }) {
  const copy = () => navigator.clipboard?.writeText(lines.join(String.fromCharCode(10)));
  return (
    <div className="glass card" data-spec="CheckLog · log.txt">
      <h2>Check log<span className="sub">{lines.length} lines</span>
        <span style={{ flex: 1 }} />
        <button type="button" className="btn btn-sm" disabled={!lines.length} aria-label="Copy the log" onClick={copy}><Icon id="i-copy" />Copy</button>
        <button type="button" className="btn btn-sm" style={{ marginLeft: 6 }} disabled={!lines.length} aria-label="Download the log"
          onClick={() => downloadLines(`${name}-${stamp()}.txt`, lines)}><Icon id="i-download" />Download</button></h2>
      {lines.length ? (
        <pre className="mono small log" style={{ margin: 0, padding: "12px 14px", borderRadius: 8, maxHeight: 360, overflow: "auto", whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{lines.join("\n")}</pre>
      ) : <p className="small muted" style={{ margin: 0 }}>No log for this run.</p>}
      {note && <p className="small muted" style={{ margin: "8px 0 0" }}>{note}</p>}
    </div>
  );
}
