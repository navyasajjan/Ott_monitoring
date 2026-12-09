import { useEffect, useRef, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import { Badge } from "../components/Badge";
import { ContentPicker } from "../components/ContentPicker";
import { Timeline, type Minute } from "../components/Timeline";
import { downloadLines, stamp } from "../utils/download";
import { Icon } from "../components/Icon";
import { ago, dayTime } from "../utils/format";
import { WhenRange, type Win, winOf, windowIso } from "../components/WhenRange";

interface Ev { id: number; kind: string; started_at: string; ended_at: string | null; seconds: number | null; detail: Record<string, unknown>; has_shot: boolean }
interface Watcher { id: number; alive: boolean; state: string; started_at: string; last_beat: string; ended_at: string | null; note: string | null }
interface Item { id: number; kind: string; ref: string; key: string; title: string; added_at: string; start_at: string | null; end_at: string | null; watcher: Watcher | null }
interface Watch {
  screens: number; watch_screens: number; list: Item[]; ended: { title: string; note: string | null }[];
  channels: { ref: string; title: string; why_not: string | null }[]; can_add: string | null;
  key?: string; title?: string; watcher?: Watcher | null; problem_now?: Ev | null; minutes?: Minute[]; events?: Ev[];
  day?: { fine_pct: number | null; buffering_events: number; buffering_s: number; longest_stall_s: number; delay_avg_s: number | null };
}

/** Plain words for each state and event (D-119, D-121). */
const WORD: Record<string, [string, string, string]> = {
  playing: ["b-ok", "i-check", "Playing fine"], buffering: ["b-warn", "i-clock", "Buffering"], frozen: ["b-bad", "i-x", "Frozen picture"],
  no_audio: ["b-warn", "i-minus", "No sound"], paused: ["b-warn", "i-pause", "Paused"], stopped: ["b-bad", "i-x", "Stream stopped"],
  error: ["b-bad", "i-x", "Player error"], quality: ["b-info", "i-minus", "Quality changed"], reconnect: ["b-warn", "i-refresh", "Reconnecting"],
  replay: ["b-info", "i-refresh", "Played again from the start"], restart: ["b-idle", "i-refresh", "Fresh Chrome (daily)"],
  monitor_down: ["b-idle", "i-alert", "Monitor down (our side)"], login_expired: ["b-bad", "i-lock", "Login expired"],
  starting: ["b-idle", "i-clock", "Starting"], no_start: ["b-bad", "i-x", "Didn't start in 30 s"], ended: ["b-idle", "i-minus", "Not watching"],
};
const NL = String.fromCharCode(10);  // one log line per line
const secs = (s: number | null | undefined) => (s == null ? "—" : s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${s} s`);
const stateOf = (w: Watcher | null | undefined, problem?: Ev | null) => (w?.alive ? problem?.kind ?? w.state : w ? "ended" : "starting");

/** Live TV (D-119, D-121): what plays non-stop (up to the project's streams at once, one kept free), each in its own
 * Chrome; for the one picked: state now, the last 24 h, a minute-by-minute timeline and every event. */
export function LiveTvPage({ project, toast }: { project: string; toast: (m: string) => void }) {
  const [key, setKey] = useState<string | undefined>();
  const [w, setW] = useState<Watch | null>(null);
  const [adding, setAdding] = useState(false);
  const [picked, setPicked] = useState(new Set<string>());
  const [n, setN] = useState(0);
  const [win, setWin] = useState<Win>(winOf());  // D-122: when the next added item starts / stops
  const [log, setLog] = useState<string[]>([]);
  const [clock, setClock] = useState(Date.now());  // ticks every second: "last check 3 s ago" counts up live
  useEffect(() => { const t = window.setInterval(() => setClock(Date.now()), 1000); return () => clearInterval(t); }, []);
  const logBox = useRef<HTMLPreElement>(null);
  useEffect(() => {
    let live = true;
    const load = () => getJSON<Watch>(`/api/projects/${project}/live-watch${key ? `?key=${encodeURIComponent(key)}` : ""}`)
      .then((d) => live && setW(d)).catch(() => undefined);
    load();
    const t = window.setInterval(load, 5000);
    return () => { live = false; clearInterval(t); };
  }, [project, key, n]);

  const shownKey = key ?? w?.key;
  useEffect(() => {  // the watched item's own log lines, every 2 s, newest at the bottom
    if (!shownKey) { setLog([]); return; }
    let live = true;
    const load = () => getJSON<{ lines: string[] }>(`/api/projects/${project}/live-watch/log?key=${encodeURIComponent(shownKey)}`)
      .then((r) => live && setLog(r.lines)).catch(() => undefined);
    load();
    const t = window.setInterval(load, 2000);
    return () => { live = false; clearInterval(t); };
  }, [project, shownKey]);
  const atEnd = useRef(true);  // follow the newest line unless the reader scrolled up to read
  useEffect(() => { const b = logBox.current; if (b && atEnd.current) b.scrollTop = b.scrollHeight; }, [log]);

  if (!w) return <section className="view on"><div className="glass card">Loading…</div></section>;
  const free = w.watch_screens - w.list.length;
  const add = (kind: "target" | "title", ref: string) => sendJSON("POST", `/api/projects/${project}/live-watch/list`, { kind, ref, ...windowIso(win) })
    .then(() => { toast("Added: it starts playing within a few seconds"); setN(n + 1); })
    .catch((e: Error) => toast(`Not added: ${e.message}`));
  const addPicked = async () => { for (const id of picked) await add("title", id); setPicked(new Set()); setAdding(false); };
  const stop = (it: Item) => sendJSON("DELETE", `/api/projects/${project}/live-watch/list/${it.id}`)
    .then(() => { toast(`Stopped watching ${it.title}`); setN(n + 1); }).catch((e: Error) => toast(e.message));
  const d = w.day;
  const [c, i, word] = WORD[stateOf(w.watcher, w.problem_now)] ?? ["b-idle", "i-minus", "?"];

  return (
    <section className="view on" aria-labelledby="h-ltv">
      <div className="page-head"><div><h1 id="h-ltv">Live Run</h1>
        <p>Pick a channel, movie or show to play non-stop. Each one plays in its own Chrome; every second is checked, and each problem is noted with when it started, how long it lasted and what the page showed.</p></div></div>

      <div className="glass card" style={{ marginBottom: 14 }}>
        <h2>Watching non-stop<span className="sub">{w.list.length} of {w.watch_screens} screens · {w.screens} streams at once, 1 kept free for scheduled runs</span></h2>
        {!w.list.length && <p className="small muted" style={{ margin: "0 0 8px" }}>Nothing is being watched. Add a live channel, movie or show below.</p>}
        {w.list.map((it) => { const [ic, ii, iw] = WORD[stateOf(it.watcher)] ?? ["b-idle", "i-minus", "?"]; return (
          <div key={it.id} className="sched-row" style={{ cursor: "pointer", background: it.key === w.key ? "rgba(0,0,0,0.03)" : undefined }} onClick={() => setKey(it.key)}>
            <div><b>{it.title}</b> <span className="small muted">· {it.watcher?.alive ? `since ${ago(it.watcher.started_at)}` : it.start_at && Date.parse(it.start_at) > Date.now() ? `starts ${dayTime(it.start_at)}` : "starting…"}
              {it.end_at && ` · until ${dayTime(it.end_at)}`}</span></div>
            <span className="small" style={{ whiteSpace: "nowrap" }}><span className={`live-dot${it.watcher?.alive ? "" : " off"}`} aria-hidden="true" />{it.watcher?.alive ? "LIVE" : "off"}</span>
            <Badge c={ic} i={ii}>{iw}</Badge>
            <button className="btn btn-sm" onClick={(e) => { e.stopPropagation(); stop(it); }}><Icon id="i-x" />Stop</button>
          </div>); })}
        {free > 0 ? (<>
          <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <WhenRange win={win} setWin={setWin} />
          </div>
          <div style={{ marginTop: 8, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            {w.channels.filter((ch) => !w.list.some((it) => it.kind === "target" && it.ref === ch.ref)).map((ch) => (
              <button key={ch.ref} className="btn btn-sm btn-primary" disabled={!!ch.why_not} title={ch.why_not ?? undefined} onClick={() => add("target", ch.ref)}>
                <Icon id="i-play" />Watch {ch.title} (live)</button>))}
            <button className="btn btn-sm" onClick={() => setAdding(!adding)}><Icon id="i-book" />{adding ? "Close" : "Add a movie or show"}</button>
          </div></>) : <p className="small muted" style={{ margin: "8px 0 0" }}>{w.can_add ?? "All watch screens are in use: stop one to add another."}</p>}
        {adding && free > 0 && <div style={{ marginTop: 10 }}>
          <ContentPicker project={project} picked={picked} setPicked={setPicked} max={free} />
          <button className="btn btn-primary btn-sm" style={{ marginTop: 8 }} disabled={!picked.size} onClick={addPicked}><Icon id="i-play" />Watch {picked.size || ""} picked</button>
        </div>}
        {w.ended.length > 0 && <p className="small muted" style={{ margin: "10px 0 0" }}>Stopped lately: {w.ended.map((e) => `${e.title}${e.note ? ` (${e.note})` : ""}`).join(" · ")}</p>}
      </div>

      {w.key && <>
        <div className="grid g2" style={{ marginBottom: 14 }}>
          <div className="glass card">
            <h2><span className={`live-dot${w.watcher?.alive ? "" : " off"}`} aria-hidden="true" />{w.title}
              <span className="sub">{w.watcher?.alive ? "LIVE · checked every second" : "not playing"}</span></h2>
            {w.watcher?.alive && <img src={`/api/projects/${project}/live-watch/now/${encodeURIComponent(w.key!)}?t=${Math.floor(clock / 10000)}`} alt={`${w.title} now`}
              style={{ width: "100%", maxHeight: 220, objectFit: "contain", background: "#000", borderRadius: 8, marginBottom: 8 }}
              onError={(e) => { (e.target as HTMLImageElement).style.display = "none"; }} />}
            <p style={{ margin: 0, fontSize: 18 }}><Badge c={c} i={i}>{word}</Badge>
              {w.watcher?.alive && <span className="small muted"> · since {ago(w.problem_now?.started_at ?? w.watcher.started_at)} · last check {Math.max(0, Math.round((clock - Date.parse(w.watcher.last_beat)) / 1000))} s ago</span>}</p>
            {w.problem_now?.detail?.why ? <p className="notice small" style={{ margin: "6px 0 0" }}>Why: {String(w.problem_now.detail.why)}</p> : null}
            {w.watcher?.alive && <p className="small muted" style={{ margin: "4px 0 0" }}>picture updates every 10 s · protected (DRM) video may show black here while it plays fine</p>}
            {w.watcher && !w.watcher.alive && w.watcher.note && <p className="small muted" style={{ margin: "6px 0 0" }}>{w.watcher.note}</p>}
          </div>
          <div className="glass card">
            <h2>Last 24 hours</h2>
            <div className="kpis" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(110px, 1fr))" }}>
              <div className="kpi glass-strong"><div className="v">{d?.fine_pct ?? "—"}{d?.fine_pct != null && "%"}</div><div className="l">playing fine</div></div>
              <div className="kpi glass-strong"><div className="v">{d?.buffering_events ?? 0}</div><div className="l">buffering events</div></div>
              <div className="kpi glass-strong"><div className="v">{secs(d?.buffering_s)}</div><div className="l">total buffering</div></div>
              <div className="kpi glass-strong"><div className="v">{secs(d?.longest_stall_s)}</div><div className="l">longest stall</div></div>
              <div className="kpi glass-strong"><div className="v">{secs(d?.delay_avg_s)}</div><div className="l">behind live (avg)</div></div>
            </div>
          </div>
        </div>
        <div className="glass card" style={{ marginBottom: 14 }}>
          <h2>Timeline<span className="sub">one bar per minute · hover a bar for its details</span></h2>
          <Timeline minutes={w.minutes ?? []} />
        </div>
        <div className="glass card" style={{ marginBottom: 14 }}>
          <h2>Log<span className="sub">{w.title} · checked every second · a status line every 10 s, and at once when something happens</span>
            <span style={{ flex: 1 }} />
            <button className="btn btn-sm" aria-label="Copy the log" disabled={!log.length}
              onClick={() => (navigator.clipboard ? navigator.clipboard.writeText(log.join(NL)) : Promise.reject()).then(() => toast(`Log copied (${log.length} lines)`), () => toast("Select the text to copy"))}>
              <Icon id="i-copy" />Copy</button>
            <button className="btn btn-sm" style={{ marginLeft: 6 }} aria-label="Download the log" disabled={!log.length}
              onClick={() => downloadLines(`live-run-${w.title}-${stamp()}.txt`, log)}><Icon id="i-download" />Download</button></h2>
          <pre ref={logBox} onScroll={(e) => { const b = e.currentTarget; atEnd.current = b.scrollHeight - b.scrollTop - b.clientHeight < 40; }} className="mono small" style={{ maxHeight: 320, overflow: "auto", margin: 0, padding: 10, background: "#0b0f14", color: "#e5e7eb", borderRadius: 8, whiteSpace: "pre-wrap" }}>
            {log.length ? log.join(NL) : "No log lines yet."}</pre>
        </div>
        <div className="glass card">
          <h2>Events<span className="sub">{(w.events ?? []).length} in the last 24 h</span></h2>
          {!(w.events ?? []).length ? <p className="small muted" style={{ margin: 0 }}>No events yet.</p> : (
            <div className="table-wrap"><table>
              <thead><tr><th>When</th><th>What</th><th>How long</th><th>Details</th><th>Screenshot</th></tr></thead>
              <tbody>{(w.events ?? []).map((e) => { const [ec, ei, ew] = WORD[e.kind] ?? ["b-idle", "i-minus", e.kind]; return (
                <tr key={e.id}>
                  <td className="mono small">{dayTime(e.started_at)}</td>
                  <td><Badge c={ec} i={ei}>{ew}</Badge></td>
                  <td className="mono">{e.ended_at && e.seconds != null ? secs(e.seconds) : ["quality", "replay", "reconnect", "restart", "monitor_down", "login_expired"].includes(e.kind) ? "—" : "still going"}</td>
                  <td className="small muted">{e.kind === "quality" ? `${e.detail.from}p → ${e.detail.to}p` : e.detail.why ? String(e.detail.why) : e.detail.wait_s ? `waits ${e.detail.wait_s} s (try ${e.detail.try})` : "—"}</td>
                  <td>{e.has_shot ? <a href={`/api/projects/${project}/live-watch/shot/${e.id}`} target="_blank" rel="noreferrer">open</a> : "—"}</td>
                </tr>); })}</tbody>
            </table></div>)}
        </div>
      </>}
    </section>
  );
}
