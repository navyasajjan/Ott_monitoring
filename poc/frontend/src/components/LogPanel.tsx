
/** The check's own step log (log.txt), newest line at the bottom. */
export function LogPanel({ lines, note }: { lines: string[]; note?: string }) {
  return (
    <div className="glass card" data-spec="CheckLog · log.txt">
      <h2>Check log<span className="sub">{lines.length} lines</span></h2>
      {lines.length ? (
        <pre className="mono small log" style={{ margin: 0, padding: "12px 14px", borderRadius: 8, maxHeight: 360, overflow: "auto", whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{lines.join("\n")}</pre>
      ) : <p className="small muted" style={{ margin: 0 }}>No log for this run.</p>}
      {note && <p className="small muted" style={{ margin: "8px 0 0" }}>{note}</p>}
    </div>
  );
}
