import { useState } from "react";
import type { SearchEntry } from "../api/types";

const TYPES: [SearchEntry["type"], string][] = [["any", "Any type"], ["live", "Live TV"], ["movie", "Movie"], ["series", "Series"], ["episode", "Episode"]];
const blank = (name: string): SearchEntry => ({ name, type: "any", language: null, season: null, episode: null });
const n = (v: string) => (v ? Math.max(1, Number(v)) : null);

/** What a search monitor watches (D-76): names typed or pasted one per line, each searched for in the app like a
 * viewer would, every round. Optional hints (type, language, season, episode) tell same-named results apart; the
 * monitor never just takes the first result. */
export function SearchEntries({ entries, setEntries, languages, max }: {
  entries: SearchEntry[]; setEntries: (e: SearchEntry[]) => void; languages: string[]; max: number;
}) {
  const [paste, setPaste] = useState("");
  const [note, setNote] = useState("");
  const add = () => {
    const have = new Set(entries.map((e) => e.name.toLowerCase()));
    const fresh = paste.split("\n").map((s) => s.trim().replace(/\s+/g, " ")).filter((s) => s && !have.has(s.toLowerCase()) && (have.add(s.toLowerCase()), true));
    const room = max - entries.length;
    setNote(fresh.length > room ? `At most ${max} names per monitor: ${fresh.length - room} not added.` : "");
    setEntries([...entries, ...fresh.slice(0, Math.max(0, room)).map(blank)]);
    setPaste("");
  };
  const set = (i: number, patch: Partial<SearchEntry>) => setEntries(entries.map((e, j) => (j === i ? { ...e, ...patch } : e)));

  return (
    <div style={{ display: "grid", gap: 8 }}>
      <label className="field" style={{ display: "grid", gap: 4 }}>Channel, movie, series or episode names · one per line
        <textarea rows={4} style={{ width: "100%", boxSizing: "border-box" }} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder={"Tv9 Telugu\nAadi Shambhala\nChef Mantra Project K"} /></label>
      <div className="row" style={{ justifyContent: "flex-start", gap: 10 }}>
        <button type="button" className="btn btn-sm" disabled={!paste.trim()} onClick={add}>Add names</button>
        <span className="small" aria-live="polite"><b>{entries.length}</b> of {max}</span>
        {entries.length > 0 && <button type="button" className="btn btn-sm" onClick={() => setEntries([])}>Remove all</button>}
      </div>
      {note && <p className="small notice" role="status" style={{ margin: 0 }}>{note}</p>}
      {entries.length > 0 && <div className="pick" style={{ maxHeight: 320 }}>
        {entries.map((e, i) => (
          <div key={i} className="row" style={{ justifyContent: "flex-start", gap: 6, flexWrap: "wrap" }}>
            <input aria-label={`Name ${i + 1}`} value={e.name} maxLength={120} style={{ flex: "1 1 180px" }} onChange={(x) => set(i, { name: x.target.value })} />
            <select aria-label={`Type of ${e.name}`} value={e.type} onChange={(x) => set(i, { type: x.target.value as SearchEntry["type"] })}>
              {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
            <select aria-label={`Language of ${e.name}`} value={e.language ?? ""} onChange={(x) => set(i, { language: x.target.value || null })}>
              <option value="">Any language</option>{languages.map((l) => <option key={l} value={l}>{l[0].toUpperCase() + l.slice(1)}</option>)}</select>
            {(e.type === "series" || e.type === "episode") && <input aria-label={`Season of ${e.name}`} type="number" min={1} max={99} placeholder="Season"
              style={{ width: 80 }} value={e.season ?? ""} onChange={(x) => set(i, { season: n(x.target.value) })} />}
            {e.type === "episode" && <input aria-label={`Episode of ${e.name}`} type="number" min={1} max={9999} placeholder="Episode"
              style={{ width: 84 }} value={e.episode ?? ""} onChange={(x) => set(i, { episode: n(x.target.value) })} />}
            <button type="button" className="btn btn-sm" aria-label={`Remove ${e.name}`} onClick={() => setEntries(entries.filter((_, j) => j !== i))}>×</button>
          </div>))}
      </div>}
      <p className="small muted" style={{ margin: 0 }}>Each round the monitor opens the app, searches for every name, opens the one matching result and plays it.
        Several results with the same name stop as "Several results match" until a type, language or season tells them apart.</p>
    </div>
  );
}
