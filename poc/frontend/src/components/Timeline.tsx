import { useState } from "react";

/** One minute of Live Run (live_watch_minutes): seconds in each state, delay behind live, picture height. */
export interface Minute { minute: string; seconds: Record<string, number>; latency_avg?: number | null; height?: number | null }

const KIND: [string, string, string][] = [  // worst first: [state, colour, words]
  ["stopped", "#dc2626", "stopped"], ["error", "#dc2626", "player error"], ["frozen", "#dc2626", "frozen"], ["no_start", "#dc2626", "didn't start"],
  ["buffering", "#f59e0b", "buffering"], ["no_audio", "#fb923c", "no sound"], ["paused", "#fb923c", "paused"], ["playing", "#22c55e", "playing fine"],
];
const EMPTY = "#eef0f3";
const colour = (s?: Record<string, number>) => (s ? KIND.find(([k]) => s[k])?.[1] ?? EMPTY : EMPTY);
const hm = (ms: number) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const RANGES: [number, string][] = [[60, "Last 1 h"], [360, "Last 6 h"], [1440, "Last 24 h"]];

/** Live Run timeline (D-121): one bar per minute, coloured by the worst thing in it; hover for the details. */
export function Timeline({ minutes }: { minutes: Minute[] }) {
  const [span, setSpan] = useState(60);
  const [at, setAt] = useState<number | null>(null);  // hovered bar
  const byMin = new Map(minutes.map((m) => [Math.floor(Date.parse(m.minute) / 60000), m]));
  const end = Math.floor(Date.now() / 60000);
  const first = end - span + 1;
  const bars = Array.from({ length: span }, (_, k) => first + k);
  const step = span === 60 ? 15 : span === 360 ? 60 : 240;  // time marks every 15 min / 1 h / 4 h
  const marks = bars.filter((m) => m % step === 0);
  const hov = at != null ? byMin.get(at) : undefined;
  const gap = span <= 60 ? 0.22 : span <= 360 ? 0.12 : 0;  // space between bars, in minutes
  return (
    <div>
      <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", marginBottom: 10 }}>
        {RANGES.map(([n, l]) => <button key={n} type="button" className={`btn btn-sm${span === n ? " btn-primary" : ""}`} aria-pressed={span === n} onClick={() => setSpan(n)}>{l}</button>)}
        <span style={{ flex: 1 }} />
        {[["#22c55e", "fine"], ["#f59e0b", "buffering"], ["#fb923c", "no sound / paused"], ["#dc2626", "stopped / frozen / error"], [EMPTY, "not watched"]].map(([c, l]) => (
          <span key={l} className="small muted" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <span style={{ width: 10, height: 10, borderRadius: 3, background: c, border: c === EMPTY ? "1px solid #d1d5db" : undefined }} />{l}</span>))}
      </div>
      <div style={{ position: "relative" }} onMouseLeave={() => setAt(null)}>
        <svg viewBox={`0 0 ${span} 48`} preserveAspectRatio="none" style={{ width: "100%", height: 48, display: "block", cursor: "crosshair" }}
          role="img" aria-label={`${RANGES.find(([n]) => n === span)?.[1]}, one bar per minute`}
          onMouseMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt(first + Math.min(span - 1, Math.max(0, Math.floor(((e.clientX - r.left) / r.width) * span)))); }}>
          {bars.map((m, k) => { const d = byMin.get(m); return (
            <rect key={m} x={k + gap / 2} y={at === m ? 0 : 4} width={1 - gap} height={at === m ? 48 : 40}
              fill={colour(d?.seconds)} opacity={at == null || at === m ? 1 : 0.75} />); })}
        </svg>
        {at != null && (() => {
          const left = ((at - first + 0.5) / span) * 100;
          const secs = hov?.seconds ?? {};
          return (
            <div role="tooltip" className="glass-strong small" style={{ position: "absolute", bottom: 56, left: `${left}%`, transform: `translateX(${left > 80 ? "-90%" : left < 20 ? "-10%" : "-50%"})`,
              padding: "8px 10px", borderRadius: 8, boxShadow: "0 6px 20px rgba(0,0,0,.15)", whiteSpace: "nowrap", pointerEvents: "none", zIndex: 5, background: "#fff" }}>
              <b>{hm(at * 60000)}</b>
              {!hov ? <div className="muted">not watched</div> : <>
                {KIND.filter(([k]) => secs[k]).map(([k, c, w]) => (
                  <div key={k} style={{ display: "flex", alignItems: "center", gap: 6 }}><span style={{ width: 8, height: 8, borderRadius: 2, background: c }} />{secs[k]} s {w}</div>))}
                <div className="muted">{[hov.height && `${hov.height}p`, hov.latency_avg != null && `${Math.round(hov.latency_avg)} s behind live`].filter(Boolean).join(" · ")}</div>
              </>}
            </div>);
        })()}
      </div>
      <div className="small muted" style={{ position: "relative", height: 18, marginTop: 4 }}>
        {marks.map((m) => <span key={m} style={{ position: "absolute", left: `${((m - first) / span) * 100}%`, transform: "translateX(-50%)" }}>{hm(m * 60000)}</span>)}
        <span style={{ position: "absolute", right: 0 }}>now</span>
      </div>
    </div>);
}
