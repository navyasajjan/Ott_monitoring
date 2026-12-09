import { toIso, toLocal } from "../utils/when";

/** Start / stop, in plain choices (D-122): Start Now or at a time; Stop when I stop it, after N hours, or at a time.
 * A date box shows only for "At a time…". windowIso() turns the choice into the API's start / end at the moment it is sent. */
export interface Win { start: "now" | "at"; startAt: string; stop: string; stopAt: string }  // stop: "never" | "at" | hours
export const winOf = (from?: string | null, until?: string | null): Win =>
  ({ start: from ? "at" : "now", startAt: toLocal(from), stop: until ? "at" : "never", stopAt: toLocal(until) });
export function windowIso(w: Win): { start_at: string | null; end_at: string | null } {
  const start = w.start === "at" ? toIso(w.startAt) : null;
  const base = start ? Date.parse(start) : Date.now();
  const end = w.stop === "never" ? null : w.stop === "at" ? toIso(w.stopAt) : new Date(base + Number(w.stop) * 3600_000).toISOString();
  return { start_at: start, end_at: end };
}

export function WhenRange({ win, setWin, hours = [1, 2, 4, 8, 24], stopWord = "When I stop it" }: {
  win: Win; setWin: (w: Win) => void; hours?: number[]; stopWord?: string;
}) {
  const box = { display: "inline-flex", gap: 6, alignItems: "center", flexWrap: "wrap" as const };
  return (
    <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "center" }}>
      <label className="small" style={box}>Start
        <select value={win.start} onChange={(e) => setWin({ ...win, start: e.target.value as Win["start"] })}>
          <option value="now">Now</option><option value="at">At a time…</option></select>
        {win.start === "at" && <input type="datetime-local" aria-label="Start at" value={win.startAt} onChange={(e) => setWin({ ...win, startAt: e.target.value })} />}
      </label>
      <label className="small" style={box}>Stop
        <select value={win.stop} onChange={(e) => setWin({ ...win, stop: e.target.value })}>
          <option value="never">{stopWord}</option>
          {hours.map((h) => <option key={h} value={String(h)}>after {h >= 24 && h % 24 === 0 ? `${h / 24} day${h === 24 ? "" : "s"}` : `${h} hour${h === 1 ? "" : "s"}`}</option>)}
          <option value="at">At a time…</option></select>
        {win.stop === "at" && <input type="datetime-local" aria-label="Stop at" value={win.stopAt} min={win.startAt || undefined} onChange={(e) => setWin({ ...win, stopAt: e.target.value })} />}
      </label>
    </div>);
}
