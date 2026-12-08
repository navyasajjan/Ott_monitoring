import { useCallback, useEffect, useMemo, useState } from "react";
import { getJSON } from "../api/client";
import type { CardItem } from "../api/types";
import { Icon } from "../components/Icon";
import { ActiveRuns } from "../components/Monitors";
import { TestCard } from "../components/TestCard";
import { runSelected } from "../hooks/useMonitors";

const LAST = [["all", "Any last result"], ["fail", "Last run failed"], ["ok", "Last run fine"], ["none", "Never run"]] as const;

const TYPES = [["all", "All types"], ["test", "Built-in"], ["flow", "Flows"]] as const;

/** Tests: built-in test cases and test flows as one list of cards (D-70, merged in D-107): search, filters,
 * select one / all, run the selection once now. The numbers are from this project's real runs (GET /api/projects/{p}/cards). */
export function CardsPage({ project, only, toast }: { project: string; only: (typeof TYPES)[number][0]; toast: (m: string) => void }) {
  const [all, setAll] = useState<CardItem[] | null>(null);
  const [type, setType] = useState(only);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("All");
  const [last, setLast] = useState<(typeof LAST)[number][0]>("all");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    getJSON<{ tests: CardItem[]; flows: CardItem[] }>(`/api/projects/${project}/cards`)
      .then((r) => setAll([...r.tests, ...r.flows])).catch(() => setAll([]));
  }, [project]);
  useEffect(() => { load(); setPicked(new Set()); }, [load]);

  const cats = useMemo(() => ["All", ...new Set((all ?? []).map((c) => c.category))], [all]);
  const shown = (all ?? []).filter((c) => (type === "all" || c.kind === type) && (cat === "All" || c.category === cat)
    && (!q || `${c.name} ${c.description} ${c.category}`.toLowerCase().includes(q.toLowerCase()))
    && (last === "all" || (last === "none" ? !c.last_result : last === "fail" ? ["FAIL", "FAILED", "ERROR"].includes(c.last_result ?? "") : ["CLEAR", "PASSED"].includes(c.last_result ?? ""))));
  const runnable = shown.filter((c) => c.kind === "test" || c.published);
  const allOn = runnable.length > 0 && runnable.every((c) => picked.has(c.key));
  const flip = (k: string) => { const n = new Set(picked); if (n.has(k)) n.delete(k); else n.add(k); setPicked(n); };
  const run = (keys: string[]) => {
    setBusy(true);
    runSelected(project, keys).then((rid) => { toast(`Queued as monitor run #${rid}`); location.hash = `monitorrun/${rid}`; })
      .catch((e: Error) => toast(e.message)).finally(() => setBusy(false));
  };

  return (
    <section className="view on" aria-labelledby="h-cards">
      <div className="page-head"><div><h1 id="h-cards">Tests</h1>
        <p>Built-in checks run on every playback. Flows are your own journeys, made in the builder; publish one to run it.</p></div>
        <div className="actions"><a className="btn btn-primary btn-sm" style={{ whiteSpace: "nowrap" }} href="#flow/new"><Icon id="i-play" />New flow</a></div></div>
      <ActiveRuns project={project} toast={toast} />
      <div className="glass card" style={{ marginBottom: 14 }}>
        <div className="run-bar" style={{ borderTop: 0, paddingTop: 0 }}>
          <input type="search" placeholder="Search tests…" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: "1 1 220px" }} aria-label="Search" />
          <select value={type} onChange={(e) => setType(e.target.value as typeof type)} aria-label="Type">{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category">{cats.map((c) => <option key={c}>{c}</option>)}</select>
          <select value={last} onChange={(e) => setLast(e.target.value as typeof last)} aria-label="Last result">{LAST.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        </div>
        <div className="run-bar">
          <label className="check"><input type="checkbox" checked={allOn} onChange={() => setPicked(allOn ? new Set() : new Set(runnable.map((c) => c.key)))} />Select all{shown.length !== (all ?? []).length ? " shown" : ""}</label>
          <span className="muted small">{picked.size} selected · {shown.length} of {(all ?? []).length} shown</span>
          <span style={{ flex: 1 }} />
          <button className="btn btn-primary btn-sm" disabled={busy || !picked.size} onClick={() => run([...picked])}><Icon id="i-play" />Run selected</button>
        </div>
      </div>
      {!all ? <div className="glass card">Loading…</div> : !all.length ? (
        <div className="glass card small muted">No tests in this project yet. <a href="#flow/new">Create one</a>, or switch project (top left).</div>
      ) : !shown.length ? <div className="glass card small muted">Nothing matches the search or filters.</div> : (
        <div className="tcards">{shown.map((c) => <TestCard key={c.key} c={c} selected={picked.has(c.key)} onSelect={() => flip(c.key)} onRun={() => run([c.key])} />)}</div>
      )}
    </section>
  );
}
