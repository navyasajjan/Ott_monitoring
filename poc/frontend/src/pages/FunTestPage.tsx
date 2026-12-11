import { useCallback, useEffect, useRef, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import { FtJourneys, JourneyFlow } from "../components/FtJourneys";
import { FtPicker } from "../components/FtPicker";
import { TestDetail, type Step } from "../components/FtSteps";
import { Icon } from "../components/Icon";
import { dayTime } from "../utils/format";
import { downloadLines, stamp } from "../utils/download";

/** Functional testing (D-134): explore a platform, turn what it finds into test cases, run them and show each result.
 * All rules (what never to click, forms, playback, approval) live in config/platforms/<name>.yaml. */
type State = "queued" | "running" | "passed" | "failed" | "aborted" | "cancelled" | "error";
interface Run { id: number; platform: string; kind: "discover" | "test" | "gaps"; state: State; total: number; done: number; passed: number; failed: number;
  errors: number; skipped: number; lanes: number | null; note: string | null; parent_run: number | null; created_at: string; started_at: string | null;
  ended_at: string | null; pct: number; by_who: string | null }
interface Platform { name: string; title: string; base_url: string; why_not: string | null; parallel: number; max_pages: number;
  tests: Record<string, number>; test_count: number; last_run: Run | null; safety: { never_click: string; forms: string | boolean; playback: boolean };
  device: "web" | "android"; package?: string; devices?: Dev[]; app?: App | null; staging_only?: boolean }
interface Dev { serial: string; emulator: boolean; allowed: boolean; installed: string | null }
interface App { id: number; version_name: string; version_code: string; facts: { size_mb?: number; launcher?: string; staging?: boolean }; added_at: string }
interface Result { id: number; test_key: string; kind: string; name: string; state: string; reason: string; expected: string; actual: string;
  has_shot: boolean; has_video?: boolean; log: string[]; seconds: number; change?: Change; steps?: Step[] }
type Change = "" | "new_failure" | "still_failing" | "fixed" | "new_test";
interface Page { id: number; url: string; final_url: string; status: number | null; title: string; depth: number; error: string | null; has_shot: boolean }
interface Detail extends Run { results: Result[]; pages: Page[]; compared_with: number | null; changes: Partial<Record<Change, number>> }

const BADGE: Record<string, string> = { passed: "b-ok", failed: "b-bad", error: "b-warn", skipped: "b-idle", queued: "b-info", running: "b-info", aborted: "b-idle", cancelled: "b-idle" };
const WORD: Record<string, string> = { passed: "Passed", failed: "Failed", error: "Error", skipped: "Skipped", queued: "Waiting", running: "Running", aborted: "Aborted", cancelled: "Cancelled" };
const CHANGE: Record<string, [string, string]> = { new_failure: ["b-bad", "New failure"], still_failing: ["b-warn", "Still failing"], fixed: ["b-ok", "Fixed"], new_test: ["b-info", "New test"] };
const KIND: Record<string, string> = { tab: "Tab", menu_item: "Menu item", filter: "Filter", card: "Content card", health: "Page health", screen: "Screen opens", launch: "App start", rotation: "Rotate", back: "Back button", template: "Same as its type", menu: "Site menu", mobile: "Phone screen", a11y: "Accessibility", page: "Page opens", link: "Link", button: "Button", form: "Form", search: "Search", redirect: "Redirect", player: "Player", flow: "User journey" };
/** What one lane of a run is: a Chrome browser on web, a phone or emulator on Android. */
const laneWord = (p: Platform | null) => p?.device === "android" ? "device" : "browser";
const live = (r: Run | null) => !!r && (r.state === "queued" || r.state === "running");
const pill = (s: string | null) => s ? <span className={`badge ${BADGE[s] ?? "b-idle"}`}>{WORD[s] ?? s}</span> : <span className="muted small">not run</span>;

/** Sub-pages (D-140, D-142): funtest = Run tests, ftcases = Test cases, ftjourneys = User journeys, ftcoverage = Coverage, fthistory = History. */
export function FunTestPage({ project, toast, view = "funtest", testRef }: { project: string; toast: (m: string) => void; view?: string;
  testRef?: [string, string] }) {
  const base = `/api/projects/${project}/funtest`;
  const [plats, setPlats] = useState<Platform[] | null>(null);
  const [name, setName] = useState("");
  const [runId, setRunId] = useState<number | null>(null);
  const [run, setRun] = useState<Detail | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const p = plats?.find((x) => x.name === name) ?? null;
  useEffect(() => { if (testRef) setName(testRef[0]); }, [testRef?.[0]]);  // eslint-disable-line react-hooks/exhaustive-deps

  const loadPlats = useCallback(() => getJSON<{ platforms: Platform[] }>(base).then((d) => {
    setPlats(d.platforms); setErr("");
    setName((n) => n || d.platforms[0]?.name || "");
  }).catch((e: Error) => setErr(e.message)), [base]);
  useEffect(() => { loadPlats(); }, [loadPlats]);
  useEffect(() => { if (p && runId === null && p.last_run) setRunId(p.last_run.id); }, [p, runId]);

  const loadRun = useCallback(() => runId === null ? Promise.resolve() :
    getJSON<Detail>(`${base}/runs/${runId}`).then(setRun).catch((e: Error) => setErr(e.message)), [base, runId]);
  useEffect(() => { setRun(null); loadRun(); }, [loadRun]);
  // live progress: every 2 s while the run waits or plays
  useEffect(() => {
    if (!live(run)) return;
    const t = setInterval(() => { loadRun(); }, 2000);
    return () => clearInterval(t);
  }, [run, loadRun]);
  useEffect(() => { if (run && !live(run)) loadPlats(); }, [run?.state]);  // eslint-disable-line react-hooks/exhaustive-deps

  const start = async (kind: "discover" | "test" | "gaps", extra: object = {}) => {
    setBusy(true);
    try {
      const r = await sendJSON<Run>("POST", `${base}/runs`, { platform: name, kind, ...extra });
      setRunId(r.id);
      toast(`${{ discover: "Discover", test: "Test run", gaps: "Fill gaps" }[kind]} #${r.id} queued`);
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const abort = async () => {
    if (!run) return;
    try { await sendJSON("POST", `${base}/runs/${run.id}/abort`); toast(run.state === "queued" ? "Cancelled" : "Aborting: tests already playing finish, the rest are skipped"); loadRun(); }
    catch (e) { toast((e as Error).message); }
  };

  return (
    <section className="view on" aria-labelledby="h-ft">
      <div className="page-head"><div><h1 id="h-ft">Functional tests</h1>
        <p>Checks that the platform works the way a viewer uses it: every journey, button, page and search. Find what to test, pick what you want, run it.</p></div></div>
      {err && <p className="notice">{err}</p>}
      {!plats ? <div className="glass card">Loading…</div> : !plats.length ? <div className="glass card">No platform set up for this project. Add one in <span className="mono">config/platforms/</span>.</div> : (<>
        <div className="tabs" role="tablist" aria-label="Platform">
          {plats.map((x) => <button key={x.name} role="tab" aria-selected={x.name === name} className={`btn btn-sm${x.name === name ? " on" : ""}`}
            onClick={() => { setName(x.name); setRunId(x.last_run?.id ?? null); setPicked(new Set()); }}>{x.title}</button>)}
        </div>
        {view === "funtest" && p && <div className="glass card" style={{ marginBottom: 14 }}>
          <h2>1. Find what to test<span className="sub">{p.base_url}</span></h2>
          <p className="small muted" style={{ marginTop: 0 }}>Discover opens {p.title} like a viewer with up to {p.parallel} {laneWord(p)}s, tries every safe button, tab, menu,
            filter and card, follows where they lead, and writes a test for each thing it finds. Never pressed: <span className="mono">{p.safety.never_click}</span>.</p>
          {p.why_not && <p className="notice small"><Icon id="i-lock" /> {p.why_not}</p>}
          {p.device === "android" && <AppCard base={base} p={p} locked={!!p.why_not || live(run)} toast={toast} reload={loadPlats} />}
          <div className="run-bar" style={{ flexWrap: "wrap", borderTop: 0, paddingTop: 0 }}>
            <button className="btn btn-sm" disabled={busy || !!p.why_not || live(run)} onClick={() => start("discover")}><Icon id="i-eye" /> Discover</button>
            <span className="small muted">{p.test_count ? `${p.test_count} tests found so far` : "Nothing found yet"}</span>
          </div>
        </div>}
        {view === "funtest" && p && <div className="glass card" style={{ marginBottom: 14 }}>
          <h2>2. Choose what to test<span className="sub">{picked.size} selected</span></h2>
          <FtPicker base={base} platform={p.name} tick={run?.state} picked={picked} setPicked={setPicked} disabled={!!p.why_not} />
          <div className="run-bar" style={{ flexWrap: "wrap" }}>
            <button className="btn btn-sm btn-primary" disabled={busy || !!p.why_not || live(run) || !picked.size}
              onClick={() => start("test", { keys: [...picked] })}><Icon id="i-play" /> Run selected ({picked.size})</button>
            <button className="btn btn-sm" disabled={busy || !!p.why_not || live(run) || !p.test_count} onClick={() => start("test")}><Icon id="i-play" /> Run everything ({p.test_count})</button>
            {run && run.kind !== "discover" && !live(run) && run.failed + run.errors > 0 &&
              <button className="btn btn-sm" disabled={busy || !!p.why_not} onClick={() => start("test", { rerun_failed_of: run.id })}><Icon id="i-refresh" /> Rerun failed ({run.failed + run.errors})</button>}
            {live(run) && <button className="btn btn-sm" onClick={abort}><Icon id="i-x" /> {run!.state === "queued" ? "Cancel" : "Abort"}</button>}
          </div>
        </div>}
        {view === "funtest" && <h2 style={{ margin: "6px 0 10px" }}>3. Results</h2>}
        {(view === "funtest" || ((view === "ftjourneys" || view === "ftcases" || view === "fttest") && live(run))) && run &&
          <div key={`run-${run.id}`}><RunCard run={run} lane={laneWord(p)} /><LiveView base={base} run={run} lane={laneWord(p)} /></div>}
        {view === "funtest" && <Results key={`results-${run?.id ?? 0}`} base={base} run={run} />}
        {(view === "ftjourneys" || view === "ftcases") && p && <FtJourneys key={view} base={base} platform={p.name} tick={run?.state} busy={busy || live(run) || !!p.why_not}
          onRun={(keys) => start("test", { keys })} all={view === "ftcases"} />}
        {view === "fttest" && testRef && <div>
          <button className="btn btn-sm" style={{ marginBottom: 10 }} onClick={() => history.length > 1 ? history.back() : (location.hash = "ftcases")}>← Back</button>
          <JourneyFlow key={`${testRef[1]}-${run?.state}`} base={base} platform={testRef[0]} testKey={testRef[1]} busy={busy || live(run) || !!p?.why_not}
            onRun={() => start("test", { keys: [testRef[1]] })} onEdit={() => { location.hash = "ftjourneys"; }} onCopy={() => { location.hash = "ftjourneys"; }}
            onDeleted={() => history.back()} /></div>}
        {view === "ftcoverage" && p && <Cov base={base} platform={p.name} tick={run?.state} busy={busy || live(run)} fill={() => start("gaps")} />}
        {view === "fthistory" && p && <History base={base} platform={p.name} pick={(id) => { setRunId(id); location.hash = "funtest"; }} tick={run?.state} />}
      </>)}
    </section>
  );
}

/** What the run is doing now: each browser's screen (a picture every second, red dot = the mouse) and the run log,
 * both updated every second while it plays; after it ends, the last pictures and the whole log stay. */
function LiveView({ base, run, lane }: { base: string; run: Run; lane: string }) {
  const [lines, setLines] = useState<string[]>([]);
  const [shots, setShots] = useState<{ browser: number; age_s: number }[]>([]);
  const [tick, setTick] = useState(0);
  const [follow, setFollow] = useState(true);
  const next = useRef(0);
  const box = useRef<HTMLPreElement>(null);
  const on = live(run);
  useEffect(() => {
    let stop = false;
    const pull = () => Promise.all([
      getJSON<{ lines: string[]; next: number }>(`${base}/runs/${run.id}/log?after=${next.current}`).then((d) => {
        if (stop) return;
        if (d.next < next.current) { next.current = 0; setLines([]); return; }
        next.current = d.next;
        if (d.lines.length) setLines((old) => [...old, ...d.lines].slice(-5000));
      }),
      getJSON<{ browser: number; age_s: number }[]>(`${base}/runs/${run.id}/live`).then((x) => { if (!stop) { setShots(x); setTick((n) => n + 1); } }),
    ]).catch(() => undefined);
    pull();
    const t = on ? setInterval(pull, 1000) : undefined;
    return () => { stop = true; if (t) clearInterval(t); };
  }, [base, run.id, on]);
  useEffect(() => { if (follow && box.current) box.current.scrollTop = box.current.scrollHeight; }, [lines, follow]);
  return (
    <div className="glass card" style={{ marginBottom: 14 }}>
      <h2>{on && <span className="live-dot" aria-hidden="true" />}{on ? "Live now" : "Last screens and log"}
        <span className="sub">{on ? `live video of each ${lane}${lane === "browser" ? " · red dot = the mouse" : ""} · the log updates every second` : "the run has ended"}</span></h2>
      {shots.length ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))", gap: 10, marginBottom: 12 }}>
          {shots.map((x) => (
            <figure key={x.browser} style={{ margin: 0 }}>
              <a href={on ? `${base}/runs/${run.id}/live/${x.browser}/stream` : `${base}/runs/${run.id}/live/${x.browser}?t=${tick}`} target="_blank" rel="noreferrer">
                {/* live: Chrome's own screencast as video (D-140); ended: the last screen */}
                <img src={on ? `${base}/runs/${run.id}/live/${x.browser}/stream` : `${base}/runs/${run.id}/live/${x.browser}?t=${tick}`} alt={`${lane} ${x.browser} screen`}
                  style={{ width: "100%", aspectRatio: "16 / 10", objectFit: "cover", borderRadius: 8, background: "#111", display: "block" }} /></a>
              <figcaption className="small muted" style={{ textTransform: "capitalize" }}>{lane} {x.browser}{on ? ` · ${x.age_s < 3 ? "live" : `${Math.round(x.age_s)} s ago`}` : ""}</figcaption>
            </figure>))}
        </div>) : <p className="small muted">{on ? "Waiting for the first picture…" : "No pictures for this run."}</p>}
      <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
        <b className="small">Run log</b><span className="small muted">{lines.length} lines</span><span style={{ flex: 1 }} />
        <label className="small"><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow</label>
        <button type="button" className="btn btn-sm" disabled={!lines.length} onClick={() => navigator.clipboard?.writeText(lines.join(String.fromCharCode(10)))}><Icon id="i-copy" />Copy</button>
        <button type="button" className="btn btn-sm" disabled={!lines.length} onClick={() => downloadLines(`functional-run-${run.id}-${stamp()}.txt`, lines)}><Icon id="i-download" />Download</button>
      </div>
      <pre ref={box} className="mono small log" style={{ margin: 0, padding: "12px 14px", borderRadius: 8, height: 280, overflow: "auto", whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
        {lines.length ? lines.join(String.fromCharCode(10)) : on ? "Starting…" : "No log for this run (runs before the live log was added have none)."}</pre>
    </div>
  );
}

function RunCard({ run, lane }: { run: Run; lane: string }) {
  return (
    <div className="glass card" style={{ marginBottom: 14 }}>
      <h2>{live(run) && <span className="live-dot" aria-hidden="true" />}{{ discover: "Discover", test: "Test run", gaps: "Fill gaps" }[run.kind]} #{run.id} {pill(run.state)}
        <span className="sub">{dayTime(run.created_at)}{run.parent_run ? ` · rerun of the failed tests of #${run.parent_run}` : ""}{run.lanes ? ` · ${run.lanes} ${lane}${run.lanes > 1 ? "s" : ""} at once` : ""}</span></h2>
      {run.kind !== "discover" && <>
        <div className="progress" role="progressbar" aria-valuenow={run.pct} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${run.pct}%` }} /></div>
        <div className="kpis" style={{ gridTemplateColumns: "repeat(5,1fr)", marginTop: 10 }}>
          {([["Done", `${run.done} / ${run.total}`], ["Passed", run.passed], ["Failed", run.failed], ["Errors", run.errors], ["Skipped", run.skipped]] as const).map(([l, v]) =>
            <div key={l} className="kpi glass-strong"><div className="v">{v}</div><div className="l">{l}</div></div>)}
        </div></>}
      {run.note && <p className="small muted" style={{ marginTop: 8 }}>{run.note}</p>}
    </div>
  );
}

function Results({ base, run }: { base: string; run: Detail | null }) {
  const [only, setOnly] = useState(run?.changes?.new_failure ? "new_failure" : "problems");
  const [kind, setKind] = useState("");
  if (!run) return <div className="glass card muted">No run yet: press Discover, then Run all tests.</div>;
  if (run.kind === "discover") return <div className="glass card muted">This was a Discover run: what it found is in step 2 (Choose what to test) and in Coverage.</div>;
  const cats = Object.entries(run.results.reduce<Record<string, [number, number]>>((m, r) => {
    const c = m[r.kind] ?? (m[r.kind] = [0, 0]); c[r.state === "failed" || r.state === "error" ? 1 : 0] += 1; return m; }, {}));
  const rows = run.results.filter((r) => !kind || r.kind === kind).filter((r) => only === "all" || (only === "problems" ? r.state === "failed" || r.state === "error"
    : only === "new_failure" || only === "fixed" ? r.change === only : r.state === only));
  const ch = run.changes ?? {};
  return (
    <div className="glass card">
      <p className="small muted" style={{ marginTop: 0 }}>{run.compared_with
        ? <>Regression against run #{run.compared_with}: <b>{ch.new_failure ?? 0} new failures</b> · {ch.still_failing ?? 0} still failing · {ch.fixed ?? 0} fixed · {ch.new_test ?? 0} new tests</>
        : "First full run of this platform: the next run will be compared with this one."}</p>
      {cats.length > 1 && <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(130px, 1fr))", gap: 8, marginBottom: 12 }}>
        {cats.map(([k, [ok, bad]]) => <button key={k} type="button" aria-pressed={kind === k} className={`kpi glass-strong${kind === k ? " on" : ""}`}
          style={{ textAlign: "left", cursor: "pointer", outline: kind === k ? "2px solid currentColor" : undefined }} onClick={() => setKind(kind === k ? "" : k)}>
          <div className="v">{ok + bad}</div><div className="l">{KIND[k] ?? k}</div><div className="small">{bad ? <span className="badge b-bad">{bad} failed</span> : <span className="muted">all ok</span>}</div></button>)}
      </div>}
      <div className="tabs" role="tablist" aria-label="Show">
        {[["new_failure", `New failures (${ch.new_failure ?? 0})`], ["problems", "Failed and errors"], ["fixed", `Fixed (${ch.fixed ?? 0})`], ["passed", "Passed"], ["skipped", "Skipped"], ["all", "All"]].map(([k, l]) =>
          <button key={k} role="tab" aria-selected={only === k} className={`btn btn-sm${only === k ? " on" : ""}`} onClick={() => setOnly(k)}>{l}</button>)}
      </div>
      {!rows.length ? <p className="muted">{live(run) ? "Waiting for results…" : "Nothing here."}</p> : (
        <div className="table-wrap"><table className="tbl"><thead><tr><th>Result</th><th>Since last run</th><th>Type</th><th>Test</th><th>Why</th><th>Time</th></tr></thead><tbody>
          {rows.map((r) => (
            <tr key={r.id} onClick={() => { location.hash = `fttest/${run.platform}/${encodeURIComponent(r.test_key)}`; }} style={{ cursor: "pointer" }} title="Open this test">
              <td>{pill(r.state)}</td><td>{r.change && CHANGE[r.change] ? <span className={`badge ${CHANGE[r.change][0]}`}>{CHANGE[r.change][1]}</span> : ""}</td><td className="small">{KIND[r.kind] ?? r.kind}</td><td>{r.name}</td><td className="small">{r.reason}</td><td className="small mono">{r.seconds} s</td></tr>))}
        </tbody></table></div>)}
    </div>
  );
}

interface MapTest { key: string; kind: string; name: string; result: string; reason: string | null; result_id: number | null }
interface MapPage { id: number; url: string; template: string; title: string; status: number | null; error: boolean; load_s: number | null; js_errors: number;
  bad_requests: number; broken_images: number; no_alt: number; unnamed: number; unlabeled: number; has_shot: boolean; open_error: string | null;
  health: Record<string, string | null>; tests: MapTest[]; controls: number }
interface MapCtl { id: number; page: string; template: string; screen: string; label: string; explore: string; outcome: string; state: string; test: MapTest | null; browser: number }
interface CovMap { discover_run: number | null; pages: MapPage[]; controls: MapCtl[]; flows: { screen: string; steps: number; url: string | null; tests: MapTest[] }[];
  gaps: { not_tried: MapCtl[]; page_types: { template: string; example: string }[] }; counts: Record<string, number> & { tests_by_result: Record<string, number> } }

const RES: Record<string, string> = { passed: "b-ok", failed: "b-bad", blocked: "b-idle", "not run": "b-info", "not tried": "b-warn", "no test": "b-warn" };
const res = (s: string | null | undefined) => s ? <span className={`badge ${RES[s] ?? "b-idle"}`}>{s[0].toUpperCase() + s.slice(1)}</span> : <span className="muted small">—</span>;

/** Coverage (D-138): what Discover found and how it is tested, page by page and control by control; gaps can be filled. */
function Cov({ base, platform, tick, fill, busy }: { base: string; platform: string; tick?: string; fill: () => void; busy: boolean }) {
  const [c, setC] = useState<CovMap | null>(null);
  const [err, setErr] = useState("");
  const [sub, setSub] = useState<"health" | "pages" | "controls" | "flows" | "gaps">("health");
  const [page, setPage] = useState<string | null>(null);
  const [test, setTest] = useState<string | null>(null);
  useEffect(() => { getJSON<CovMap>(`${base}/coverage/map?platform=${platform}`).then((x) => { setC(x); setErr(""); }).catch((e: Error) => setErr(e.message)); }, [base, platform, tick]);
  if (err) return <div className="glass card notice">{err}</div>;
  if (!c) return <div className="glass card">Loading…</div>;
  if (!c.discover_run) return <div className="glass card muted">No Discover yet: press Discover.</div>;
  const n = c.counts;
  const tried = (n.passed ?? 0) + (n.failed ?? 0) + (n["not run"] ?? 0) + (n["no test"] ?? 0);
  const sel = c.pages.find((x) => x.url === page);
  const openTest = (k: string) => setTest(test === k ? null : k);
  const tests = (ts: MapTest[]) => ts.length ? <ul style={{ margin: 0, paddingLeft: 16 }}>{ts.map((t) => <li key={t.key} className="small">
    <button type="button" className="btn btn-sm" style={{ padding: "0 6px", marginRight: 6 }} onClick={() => openTest(t.key)}>{res(t.result)}</button>{t.name}</li>)}</ul> : <span className="muted small">no test</span>;
  return (<>
    <div className="kpis" style={{ gridTemplateColumns: "repeat(5,1fr)", marginBottom: 14 }}>
      {([["Pages found", n.pages, `${n.screens} screens`], ["Controls found", n.controls, `${tried} tried · ${n.blocked ?? 0} blocked · ${n["not tried"] ?? 0} not tried`],
        ["Test cases", n.tests, `${n.tests_by_result.passed} passed · ${n.tests_by_result.failed} failed`], ["Blocked", n.tests_by_result.blocked, "safety: never pressed"],
        ["Gaps", (n["not tried"] ?? 0) + c.gaps.page_types.length, "controls not tried + page types not opened"]] as const).map(([l, v, sub2]) =>
        <div key={l} className="kpi glass-strong"><div className="v">{v ?? 0}</div><div className="l">{l}</div><div className="small muted">{sub2}</div></div>)}
    </div>
    <div className="tabs" role="tablist" aria-label="Coverage view">
      {([["health", "Page Health"], ["pages", "Pages"], ["controls", "Controls"], ["flows", "Flows"], ["gaps", `Gaps (${(n["not tried"] ?? 0) + c.gaps.page_types.length})`]] as const).map(([k, l]) =>
        <button key={k} role="tab" aria-selected={sub === k} className={`btn btn-sm${sub === k ? " on" : ""}`} onClick={() => { setSub(k); setPage(null); setTest(null); }}>{l}</button>)}
    </div>
    {sub === "health" && <div className="glass card"><div className="table-wrap"><table className="tbl"><thead><tr><th>Page</th><th>Type</th><th>Status</th><th>Opens in</th>
      <th>Browser errors</th><th>Failed requests</th><th>Broken images</th><th>Unnamed</th><th>Page</th><th>Health</th><th>Phone</th><th>Access.</th></tr></thead><tbody>
      {c.pages.map((x) => <tr key={x.id} onClick={() => { setSub("pages"); setPage(x.url); }} style={{ cursor: "pointer" }}>
        <td className="mono small">{x.url}</td><td className="small">{x.template}</td>
        <td>{x.open_error ? <span className="badge b-bad">did not open</span> : x.error ? <span className="badge b-bad">{x.status} error page</span> : <span className="small">{x.status}</span>}</td>
        <td className="small">{x.load_s != null ? `${x.load_s} s` : "—"}</td><td>{x.js_errors || ""}</td><td>{x.bad_requests || ""}</td><td>{x.broken_images || ""}</td>
        <td className="small">{x.no_alt + x.unnamed + x.unlabeled || ""}</td>
        <td>{res(x.health.page)}</td><td>{res(x.health.health)}</td><td>{res(x.health.mobile)}</td><td>{res(x.health.a11y)}</td></tr>)}
    </tbody></table></div><p className="small muted">Click a page to see its controls, test cases and evidence.</p></div>}
    {sub === "pages" && <div className="glass card">
      {!sel ? <div className="table-wrap"><table className="tbl"><thead><tr><th>Page</th><th>Title</th><th>Controls</th><th>Test cases</th><th>Passed</th><th>Failed</th><th>Blocked</th></tr></thead><tbody>
        {c.pages.map((x) => <tr key={x.id} onClick={() => setPage(x.url)} style={{ cursor: "pointer" }}><td className="mono small">{x.url}</td><td>{x.title}</td><td>{x.controls}</td>
          <td>{x.tests.length}</td><td>{x.tests.filter((t) => t.result === "passed").length}</td><td>{x.tests.filter((t) => t.result === "failed").length}</td>
          <td>{x.tests.filter((t) => t.result === "blocked").length}</td></tr>)}
      </tbody></table></div> : (<>
        <h2><button className="btn btn-sm" onClick={() => setPage(null)}>← All pages</button>&nbsp;{sel.url}<span className="sub">{sel.title} · {sel.template}</span></h2>
        {sel.has_shot && <a href={`${base}/pages/${sel.id}/shot`} target="_blank" rel="noreferrer"><img src={`${base}/pages/${sel.id}/shot`} alt={`Screen of ${sel.url}`} style={{ maxWidth: 360, borderRadius: 8 }} /></a>}
        <h3 className="small" style={{ marginTop: 12 }}>Controls on this page</h3>
        <div className="table-wrap"><table className="tbl"><thead><tr><th>Control</th><th>Screen</th><th>What it did in Discover</th><th>Coverage</th><th>Test</th></tr></thead><tbody>
          {c.controls.filter((x) => x.page === sel.url.split("?")[0]).map((x) => <tr key={x.id}><td>{x.label}</td><td className="small">{x.screen}</td><td className="small">{x.outcome}</td>
            <td>{res(x.state)}</td><td>{x.test && <button className="btn btn-sm" onClick={() => openTest(x.test!.key)}>Open</button>}</td></tr>)}
        </tbody></table></div>
        <h3 className="small" style={{ marginTop: 12 }}>Test cases for this page</h3>{tests(sel.tests)}
      </>)}
    </div>}
    {sub === "controls" && <div className="glass card"><div className="table-wrap"><table className="tbl"><thead><tr><th>Control</th><th>Screen</th><th>What it did in Discover</th><th>Coverage</th><th>Browser</th><th>Test</th></tr></thead><tbody>
      {c.controls.map((x) => <tr key={x.id}><td>{x.label}</td><td className="small">{x.screen}</td><td className="small">{x.outcome}</td><td>{res(x.state)}</td><td className="small">{x.browser}</td>
        <td>{x.test && <button className="btn btn-sm" onClick={() => openTest(x.test!.key)}>Open</button>}</td></tr>)}
    </tbody></table></div></div>}
    {sub === "flows" && <div className="glass card"><div className="table-wrap"><table className="tbl"><thead><tr><th>Flow (how to reach the screen)</th><th>Steps</th><th>Test cases</th></tr></thead><tbody>
      {c.flows.map((f, i) => <tr key={i}><td>{f.screen}</td><td>{f.steps}</td><td>{tests(f.tests)}</td></tr>)}
    </tbody></table></div></div>}
    {sub === "gaps" && <div className="glass card">
      <p style={{ marginTop: 0 }}>Gaps are what the last Discover found but did not try (its budget ran out) and page types it saw links to but never opened. <b>Fill gaps</b> explores only those, writes their test cases and runs them.</p>
      <button className="btn btn-sm btn-primary" disabled={busy || !((n["not tried"] ?? 0) + c.gaps.page_types.length)} onClick={fill}><Icon id="i-refresh" /> Fill gaps</button>
      <h3 className="small" style={{ marginTop: 12 }}>Controls not tried ({c.gaps.not_tried.length})</h3>
      {c.gaps.not_tried.length ? <ul>{c.gaps.not_tried.map((x) => <li key={x.id} className="small">{x.label} <span className="muted">on {x.screen}</span></li>)}</ul> : <p className="small muted">None: every control found was tried or blocked.</p>}
      <h3 className="small">Page types not opened ({c.gaps.page_types.length})</h3>
      {c.gaps.page_types.length ? <ul>{c.gaps.page_types.map((x) => <li key={x.template} className="small">{x.template} <span className="muted">e.g. {x.example}</span></li>)}</ul> : <p className="small muted">None.</p>}
    </div>}
    {test && <TestDetail base={base} platform={platform} testKey={test} onClose={() => setTest(null)} />}
  </>);
}

function History({ base, platform, pick, tick }: { base: string; platform: string; pick: (id: number) => void; tick?: string }) {
  const [rows, setRows] = useState<Run[] | null>(null);
  useEffect(() => { getJSON<Run[]>(`${base}/runs?platform=${platform}`).then(setRows).catch(() => setRows([])); }, [base, platform, tick]);
  if (!rows) return <div className="glass card">Loading…</div>;
  if (!rows.length) return <div className="glass card muted">No runs yet.</div>;
  return (
    <div className="glass card"><div className="table-wrap"><table className="tbl"><thead><tr><th>#</th><th>What</th><th>When</th><th>Result</th><th>Counts</th><th /></tr></thead><tbody>
      {rows.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.kind === "discover" ? "Discover" : r.kind === "gaps" ? "Fill gaps" : r.parent_run ? `Rerun failed of #${r.parent_run}` : "Test run"}</td>
        <td className="small">{dayTime(r.created_at)}</td><td>{pill(r.state)}</td>
        <td className="small">{r.kind !== "discover" ? `${r.passed} passed · ${r.failed} failed · ${r.errors} errors · ${r.skipped} skipped` : r.note}</td>
        <td><button className="btn btn-sm" onClick={() => pick(r.id)}>Open</button></td></tr>)}
    </tbody></table></div></div>
  );
}

/** Android (D-144): the app under test, which APK is registered, and its version on each connected device.
 * Registering only reads the APK; Install puts it on one emulator (real phones only when the platform allows them). */
function AppCard({ base, p, locked, toast, reload }: { base: string; p: Platform; locked: boolean; toast: (m: string) => void; reload: () => void }) {
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [pct, setPct] = useState<number | null>(null);
  // XMLHttpRequest, not fetch: it reports upload progress (an OTT app is 50-150 MB)
  const upload = (file: File) => new Promise<void>((ok, bad) => {
    const x = new XMLHttpRequest();
    x.open("POST", `${base}/apps/upload?platform=${encodeURIComponent(p.name)}&name=${encodeURIComponent(file.name)}`);
    x.setRequestHeader("X-Monitor-Request", "1");
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.upload.onprogress = (e) => { if (e.lengthComputable) setPct(Math.round((e.loaded / e.total) * 100)); };
    x.onload = () => { if (x.status < 300) return ok();
      let d = `refused (${x.status})`; try { d = JSON.parse(x.responseText).detail ?? d; } catch { /* not JSON */ } bad(new Error(d)); };
    x.onerror = () => bad(new Error("upload failed: the server did not answer"));
    x.send(file);
  });
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); toast(ok); reload(); } catch (e) { toast((e as Error).message); } finally { setBusy(false); setPct(null); }
  };
  const a = p.app;
  const needMark = !!(a && p.staging_only && !a.facts.staging);  // D-145: production is never tested
  return (
    <div className="glass-strong" style={{ padding: 12, borderRadius: 8, margin: "8px 0 12px" }}>
      <div className="small"><b>App</b> <span className="mono">{p.package}</span>{a ? <> · APK {a.version_name} ({a.version_code}){a.facts.size_mb ? ` · ${a.facts.size_mb} MB` : ""}</> : <span className="muted"> · no APK registered yet</span>}</div>
      <div className="run-bar" style={{ flexWrap: "wrap", borderTop: 0, padding: "8px 0 0" }}>
        <label className={`btn btn-sm btn-primary${busy ? " disabled" : ""}`} style={{ cursor: busy ? "default" : "pointer" }}>
          <Icon id="i-download" /> {pct !== null ? `Uploading… ${pct} %` : "Upload APK"}
          <input type="file" accept=".apk,application/vnd.android.package-archive" disabled={busy} style={{ display: "none" }} aria-label="Upload an APK file"
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) act(() => upload(f), `${f.name} uploaded, read and registered`); }} /></label>
        <span className="small muted">or its path on this computer:</span>
        <input style={{ flex: 1, minWidth: 260 }} placeholder="APK file on this computer, e.g. C:\\apks\\app.apk" aria-label="APK file path"
          value={path} onChange={(e) => setPath(e.target.value)} />
        <button className="btn btn-sm" disabled={busy || path.trim().length < 5} onClick={() => act(() => sendJSON("POST", `${base}/apps`, { platform: p.name, path }), "APK read and registered")}>Register APK</button>
      </div>
      {a && p.staging_only && <label className="small" style={{ display: "block", marginTop: 8 }}>
        <input type="checkbox" checked={!!a.facts.staging} disabled={busy || !!a.facts.staging}
          onChange={() => act(() => sendJSON("POST", `${base}/apps/${a.id}/staging`, {}), "Marked as the staging build: Install is on")} />{" "}
        <b>This is the staging build</b> <span className="muted">(only staging may be tested; the production app never)</span></label>}
      <div className="table-wrap" style={{ marginTop: 8 }}><table className="tbl"><thead><tr><th>Device</th><th>Kind</th><th>App on it</th><th /></tr></thead><tbody>
        {!p.devices?.length ? <tr><td colSpan={4} className="small muted">No phone or emulator connected (adb devices is empty).</td></tr> : p.devices.map((d) =>
          <tr key={d.serial}><td className="mono small">{d.serial}</td><td className="small">{d.emulator ? "Emulator" : "Real phone"}{d.allowed ? "" : " · not allowed"}</td>
            <td className="small">{d.installed ?? <span className="muted">not installed</span>}</td>
            <td>{a && d.allowed && <button className="btn btn-sm" disabled={busy || locked || needMark} title={needMark ? "Tick \"This is the staging build\" first" : undefined} onClick={() => act(() => sendJSON("POST", `${base}/apps/${a.id}/install`, { serial: d.serial }),
              `Installed ${a.version_name} on ${d.serial}`)}>{d.installed ? "Update" : "Install"} {a.version_name}</button>}{" "}
              {d.installed && d.allowed && <button className="btn btn-sm" disabled={busy || live(p.last_run)} title="Remove the app and its login from this device (needed before a build signed with another key)"
                onClick={() => window.confirm(`Remove ${p.package} ${d.installed} and its login from ${d.serial}?`) && act(() => sendJSON("POST", `${base}/apps/uninstall`, { platform: p.name, serial: d.serial }),
                  `Removed ${p.package} from ${d.serial}`)}>Uninstall</button>}</td></tr>)}
      </tbody></table></div>
      {p.devices?.some((d) => d.installed) && <p className="small muted" style={{ margin: "8px 0 0" }}>
        Not logged in yet? Open the app in the emulator window and log in there (you type the OTP). It stays logged in for every run.</p>}
    </div>
  );
}
