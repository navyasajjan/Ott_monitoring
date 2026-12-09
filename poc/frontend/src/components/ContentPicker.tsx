import { useEffect, useMemo, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Content, ContentItem } from "../api/types";
import { PAGE, TYPE_NAME } from "../constants/labels";
import { dayTime } from "../utils/format";

/** Type tabs: a series or season is listed with Series (it adds its episodes); collections and stories with Other. */
const TABS: [string, string, (t: string) => boolean][] = [
  ["all", "All", () => true], ["live", "Live TV", (t) => t === "live"], ["movie", "Movies", (t) => t === "movie"],
  ["series", "Series", (t) => ["tvSeries", "tvSeason", "microSeries", "microSeason"].includes(t)], ["ep", "Episodes", (t) => t === "tvEpisode"],
  ["trailer", "Trailers", (t) => t === "trailer"], ["short", "Shorts", (t) => t === "shortVideo"],
  ["other", "Other", (t) => !["live", "movie", "tvSeries", "tvSeason", "microSeries", "microSeason", "tvEpisode", "trailer", "shortVideo"].includes(t)],
];
/** The Run screen's plain tabs (2026-12-09): Live TV first, then Movies, Shows (series and their episodes), Trailers, Other. */
const SIMPLE: [string, string, (t: string) => boolean][] = [
  ["live", "Live TV", (t) => t === "live"], ["movie", "Movies", (t) => t === "movie"],
  ["shows", "Shows", (t) => ["tvSeries", "tvSeason", "microSeries", "microSeason", "tvEpisode"].includes(t)], ["trailer", "Trailers", (t) => t === "trailer"],
  ["other", "Other", (t) => !["live", "movie", "trailer", ...["tvSeries", "tvSeason", "microSeries", "microSeason", "tvEpisode"]].includes(t)],
];

/** Pick catalogue titles for a monitor (D-75): search, type tabs, select all shown / clear, pages of 50. Series and
 * seasons are groups: "Add episodes" picks each episode, because Start Watching on a series page plays only one.
 * Selections are stable catalogue ids; the API checks them again. */
export function ContentPicker({ project, picked, setPicked, max, onLoad, tab0, simple = false, allKinds, setAllKinds }: {
  project: string; picked: Set<string>; setPicked: (s: Set<string>) => void; max: number; onLoad?: (c: Content) => void; tab0?: string;
  simple?: boolean;  // Run screen: plain tabs, no file / reload / select-all rows
  allKinds?: Set<string>; setAllKinds?: (s: Set<string>) => void;  // Run: "Select all <kind>" bigger than the room = the whole kind, 200 at a time
}) {
  const [cat, setCat] = useState<Content | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [tab, setTab] = useState(tab0 ?? (simple ? "live" : "all"));
  const tabs = simple ? SIMPLE : TABS;  // tab0: the Run screen opens on its ticked type
  const [onlyPicked, setOnlyPicked] = useState(false);
  const [page, setPage] = useState(0);
  const [note, setNote] = useState("");
  const load = () => getJSON<Content>(`/api/projects/${project}/content`).then((c) => { setCat(c); onLoad?.(c); }).catch((e: Error) => setErr(e.message));
  useEffect(() => { load(); }, [project]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setPage(0), [q, tab, onlyPicked]);
  const byId = useMemo(() => new Map((cat?.items ?? []).map((i) => [i.id, i])), [cat]);

  if (err) return <p className="err">{err}</p>;
  if (!cat) return <p className="small muted">Loading the catalogue…</p>;
  if (!cat.items.length) return <p className="small muted" style={{ margin: 0 }}>This project has no catalogue yet.</p>;

  const needle = q.trim().toLowerCase();
  const fn = (tabs.find((t) => t[0] === tab) ?? tabs[0])[2];
  const shown = cat.items.filter((i) => fn(i.type) && (!needle || i.title.toLowerCase().includes(needle)) && (!onlyPicked || picked.has(i.id)));
  const pages = Math.max(1, Math.ceil(shown.length / PAGE));
  // a kind chosen with "Select all" as a whole (Run): its rows show ticked and greyed, they are all included
  const inWhole = (t: string) => !!allKinds && [...allKinds].some((k) => SIMPLE.find((x) => x[0] === k)?.[2](t));
  const p = Math.min(page, pages - 1);
  const add = (ids: string[]) => {
    const n = new Set(picked);
    ids.forEach((id) => n.add(id));
    if (n.size > max) { setNote(`At most ${max} titles per monitor: ${n.size - max} too many. Narrow the search or split into two monitors.`); return; }
    setNote(""); setPicked(n);
  };
  const drop = (ids: string[]) => { const n = new Set(picked); ids.forEach((id) => n.delete(id)); setNote(""); setPicked(n); };
  const flip = (i: ContentItem) => (picked.has(i.id) ? drop([i.id]) : add([i.id]));
  const free = shown.filter((i) => i.playable && !picked.has(i.id)).map((i) => i.id);
  const reload = () => sendJSON<{ count: number; discovered_at: string; missing: { name: string; ids: string[] }[] }>("POST", `/api/projects/${project}/content/reload`)
    .then((r) => { setNote(`Catalogue read again: ${r.count} titles.${r.missing.length ? ` No longer listed: ${r.missing.map((m) => `${m.name} (${m.ids.length})`).join(", ")}.` : ""}`); load(); })
    .catch((e: Error) => setNote(e.message));
  const parent = (i: ContentItem) => [i.series && byId.get(i.series)?.title, i.season && byId.get(i.season)?.title].filter(Boolean).join(" · ");

  return (
    <div style={{ display: "grid", gap: 8 }}>
      {!simple && <div className="small muted">{cat.items.length.toLocaleString()} discovered · listed {cat.discovered_at ? dayTime(cat.discovered_at) : "—"} ({cat.file})
        <button type="button" className="btn btn-sm" style={{ marginLeft: 8 }} onClick={reload} title="Read the catalogue file again. A new listing from the platform is a separate run that needs approval.">Reload</button></div>}
      <label className="sr-only" htmlFor="cSearch">Search titles</label>
      <input id="cSearch" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search channels, movies, series…" />
      <div className="tabs" role="tablist" style={{ margin: 0 }}>
        {tabs.map(([k, l, f]) => <button key={k} type="button" role="tab" aria-selected={tab === k} className={`btn btn-sm${tab === k ? " on" : ""}`}
          onClick={() => setTab(k)}>{l} <span className="muted">{cat.items.filter((i) => f(i.type)).length}</span></button>)}
      </div>
      <div className="row" style={{ justifyContent: "flex-start", gap: 10, flexWrap: "wrap" }}>
        {simple && (() => {  // one "Select all" for this tab: ticks them if they fit, else the whole kind (200 per run)
          const label = (tabs.find((t) => t[0] === tab) ?? tabs[0])[1];
          const all = cat.items.filter((i) => fn(i.type) && i.playable).map((i) => i.id);
          const whole = allKinds?.has(tab);
          const fits = all.filter((id) => !picked.has(id)).length + picked.size <= max;
          return whole ? <button type="button" className="btn btn-sm btn-primary" onClick={() => { const n = new Set(allKinds); n.delete(tab); setAllKinds?.(n); }}>✓ All {label} ({all.length}) · undo</button>
            : <button type="button" className="btn btn-sm" disabled={!all.length} onClick={() => {
                if (fits) add(all); else { const n = new Set(allKinds); n.add(tab); setAllKinds?.(n); }
              }} title={fits ? "Tick every one" : `More than ${max - picked.size} left: all ${all.length} are checked 200 per run, never-checked first`}>Select all {label} ({all.length})</button>;
        })()}
        {!simple && <><button type="button" className="btn btn-sm" disabled={!free.length || picked.size + free.length > max}
          title={picked.size + free.length > max ? `${free.length} shown: over the limit of ${max}` : ""} onClick={() => add(free)}>Select all shown ({free.length})</button>
        <button type="button" className="btn btn-sm" disabled={!picked.size} onClick={() => drop([...picked])}>Clear all</button>
        <label className="check small"><input type="checkbox" checked={onlyPicked} onChange={(e) => setOnlyPicked(e.target.checked)} />Show selected only</label></>}
        <span className="small" aria-live="polite"><b>{picked.size}</b> of {max} selected</span>
        {pages > 1 && <span className="small muted" style={{ marginLeft: "auto" }}>
          <button type="button" className="btn btn-sm" disabled={p === 0} onClick={() => setPage(p - 1)} aria-label="Previous page">‹</button>
          {" "}page {p + 1} of {pages}{" "}
          <button type="button" className="btn btn-sm" disabled={p >= pages - 1} onClick={() => setPage(p + 1)} aria-label="Next page">›</button></span>}
      </div>
      {note && <p className="small notice" role="status" style={{ margin: 0 }}>{note}</p>}
      {simple && allKinds?.has(tab) && <p className="small notice" role="status" style={{ margin: 0 }}>All {cat.items.filter((i) => fn(i.type) && i.playable).length} {(tabs.find((t) => t[0] === tab) ?? tabs[0])[1].toLowerCase()} are included: up to 200 per Run now, never-checked first. Press "undo" to pick them one by one instead.</p>}
      <div className="pick" style={{ maxHeight: 320 }}>
        {shown.slice(p * PAGE, (p + 1) * PAGE).map((i) => {
          const eps = cat.groups[i.id] ?? [];
          if (["tvSeries", "tvSeason", "microSeries", "microSeason"].includes(i.type)) {
            const inAll = eps.length > 0 && eps.every((e) => picked.has(e));
            const guessed = eps.some((e) => byId.get(e)?.inferred);
            return (
              <div key={i.id} className="check" style={{ justifyContent: "space-between" }}>
                <span><b>{i.title}</b> <span className="muted small">{TYPE_NAME[i.type] ?? i.type} · {eps.length ? `${eps.length} episode${eps.length === 1 ? "" : "s"}${guessed ? " (matched by code name)" : ""}` : "episode list not known"}</span></span>
                <button type="button" className="btn btn-sm" disabled={!eps.length} onClick={() => (inAll ? drop(eps) : add(eps))}>{inAll ? "Remove episodes" : "Add episodes"}</button>
              </div>);
          }
          return (
            <label key={i.id} className="check" title={i.why ?? ""} style={i.playable ? undefined : { opacity: 0.6 }}>
              <input type="checkbox" disabled={!i.playable || inWhole(i.type)} checked={picked.has(i.id) || (i.playable && inWhole(i.type))} onChange={() => flip(i)}
                title={inWhole(i.type) ? "Included in \"All\": undo it to pick one by one" : undefined} />
              <span>{i.title} <span className="muted small">{TYPE_NAME[i.type] ?? i.type}{parent(i) ? ` · ${parent(i)}` : ""}{i.why ? ` · ${i.why}` : ""}</span></span>
            </label>);
        })}
        {!shown.length && <p className="small muted" style={{ margin: 0 }}>Nothing matches.</p>}
      </div>
      {[...picked].some((id) => !byId.has(id)) && <p className="small err" style={{ margin: 0 }}>
        {[...picked].filter((id) => !byId.has(id)).length} saved title(s) are no longer in the catalogue: they will show as "Could not run" until removed.
        <button type="button" className="btn btn-sm" style={{ marginLeft: 8 }} onClick={() => drop([...picked].filter((id) => !byId.has(id)))}>Remove them</button></p>}
    </div>
  );
}
