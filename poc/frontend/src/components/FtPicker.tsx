import { useEffect, useMemo, useState } from "react";
import { getJSON } from "../api/client";
import { Icon } from "./Icon";

/** Functional Tests, "Choose what to test" (D-139): every test case in plain words, grouped like a user thinks of them
 * (journeys, buttons, pages, search, quality checks), with tick boxes, Select all per group, Select everything and
 * search; Run selected / Run everything. Same pattern as the Run screen's picker. */
interface Act { role: string; name: string; value?: string; label?: string; to?: string }
interface Spec { url?: string; from?: string; href?: string; name?: string; path?: Act[]; action?: Act; expect?: { kind: string; to?: string } | string;
  blocked?: string; steps?: Record<string, string>[]; q?: string; template?: string; [k: string]: unknown }
export interface Case { key: string; kind: string; name: string; spec: Spec; last_state: string | null; last_reason: string | null }

export const GROUPS: [string, string, (t: Case) => boolean][] = [
  ["journeys", "User journeys", (t) => t.kind === "flow" || t.kind === "card" || (t.spec.path?.length ?? 0) > 0],
  ["controls", "Buttons & controls", (t) => ["button", "tab", "menu_item", "filter"].includes(t.kind) && !(t.spec.path?.length)],
  ["pages", "Pages & links", (t) => ["page", "link", "redirect", "menu", "template"].includes(t.kind)],
  ["search", "Search", (t) => t.kind === "search"],
  ["quality", "Quality checks", (t) => ["health", "mobile", "a11y", "form", "player"].includes(t.kind)],
];
export const groupOf = (t: Case) => GROUPS.find(([, , f]) => f(t))?.[0] ?? "quality";

/** "/browse.html" -> "Browse", "/" -> "Home", "/movie/*" -> "Movie", "/deep/*" -> "Deep"; Android "/PlayerActivity" -> "Player". */
export const pageName = (tpl?: string) => {
  const s = (tpl ?? "/").split("?")[0].split("/").filter(Boolean)[0];
  if (!s) return "Home";
  const w = s.replace(/\.html?$/, "").replace(/(.)Activity$/, "$1").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[-_]+/g, " ");
  return w.charAt(0).toUpperCase() + w.slice(1);
};
// an Android card's "to" is its list's shape ("list id|item id"), not a page: name the card seen
const step = (a: Act) => a.role === "card" ? (a.to?.includes("|") ? `a card like "${a.name}"` : `a ${pageName(a.to)} card`) : a.role === "combobox" ? `${a.name}: ${a.label ?? a.value}`
  : a.role === "search" ? `search "${a.value}"` : a.name;
const outcome = (e: Spec["expect"]) => typeof e !== "object" || !e ? "" : ({
  navigates: `opens a ${pageName(e.to)} page`, dialog: "opens a box (dialog)", closes: "closes the box", expands: "opens a section",
  content: "changes what is shown", video: "controls the video", any: "does something visible", none: "does something visible" } as Record<string, string>)[e.kind] ?? e.kind;

/** A test in plain words and its steps (for the chips). */
export function plain(t: Case): { title: string; steps: string[]; what: string } {
  const s = t.spec;
  if (s.action) {
    const steps = [pageName(s.url), ...(s.path ?? []).map(step), step(s.action)];
    return { title: steps.join(" → "), steps, what: s.blocked ? "never pressed (safety)" : outcome(s.expect) };
  }
  if (t.kind === "flow") {
    const steps = (s.steps ?? []).map((x) => { const [k, v] = Object.entries(x)[0] ?? ["", ""]; return k === "goto" ? pageName(String(v)) : k === "fill" ? `type "${x.value}"` : k === "do" ? step(v as unknown as Act) : k === "expect_page" ? `see ${pageName(String(v))}` : k.startsWith("expect") ? `see ${v}` : k === "press" ? `press ${v}` : String(v); });
    return { title: t.name.replace(/^Journey: /, ""), steps, what: "every step works" };
  }
  const where = pageName(s.url ?? s.from);
  const at = s.url && s.url !== "/" ? ` (${s.url})` : "";  // tells apart pages of one type (Deep level 1, 2, ...)
  const map: Record<string, [string, string]> = {
    page: [`${where} page opens${at}`, "no error, has content"], link: [`${where} → "${s.name}" link`, "opens a working page, Back returns"],
    redirect: [t.name, "ends on the right page"], menu: [`Site menu on ${where} pages`, "every menu item is there"],
    template: [`${where} page looks like the other ${pageName(s.template)} pages`, "same buttons, heading, video"],
    search: [`Search "${s.q}"`, typeof s.expect === "string" && s.expect ? `finds "${s.expect}"` : "says no results"],
    health: [`${where} page health${at}`, "no errors, failed requests or broken images; opens fast"], mobile: [`${where} page on a phone`, "fits the screen"],
    a11y: [`${where} page accessibility`, "images, buttons and fields have names"], form: [`${where} form`, "refuses empty fields"],
    player: [`Player on ${s.url}`, "plays, pauses, resumes, mutes"], button: [`${where} → "${s.name}"`, "does something visible"],
  };
  const [title, what] = map[t.kind] ?? [t.name, ""];
  return { title, steps: [], what };
}

const RES: Record<string, [string, string]> = { passed: ["b-ok", "Passed"], failed: ["b-bad", "Failed"], error: ["b-bad", "Failed"], skipped: ["b-idle", "Blocked"] };

export function FtPicker({ base, platform, tick, picked, setPicked, disabled }: { base: string; platform: string; tick?: string;
  picked: Set<string>; setPicked: (s: Set<string>) => void; disabled: boolean }) {
  const [rows, setRows] = useState<Case[] | null>(null);
  const [tab, setTab] = useState("journeys");
  const [q, setQ] = useState("");
  const [only, setOnly] = useState("all");
  useEffect(() => { getJSON<Case[]>(`${base}/tests?platform=${platform}`).then(setRows).catch(() => setRows([])); }, [base, platform, tick]);
  const items = useMemo(() => (rows ?? []).map((t) => ({ t, g: groupOf(t), p: plain(t) })), [rows]);
  if (!rows) return <p>Loading…</p>;
  if (!rows.length) return <p className="muted">Nothing yet: press <b>Discover</b> first. It opens the platform like a viewer and lists every journey, button and page it finds.</p>;
  const runnable = (t: Case) => !t.spec.blocked;
  const inTab = items.filter((x) => x.g === tab);
  const shown = inTab.filter((x) => (!q || (x.p.title + " " + x.p.what).toLowerCase().includes(q.toLowerCase()))
    && (only === "all" || (only === "failed" ? ["failed", "error"].includes(x.t.last_state ?? "") : only === "notrun" ? !x.t.last_state : x.t.last_state === only)));
  const ids = (xs: typeof items) => xs.filter((x) => runnable(x.t)).map((x) => x.t.key);
  const allOf = (xs: typeof items) => ids(xs).length > 0 && ids(xs).every((k) => picked.has(k));
  const flip = (keys: string[], on: boolean) => { const n = new Set(picked); keys.forEach((k) => (on ? n.add(k) : n.delete(k))); setPicked(n); };
  const count = (g: string) => items.filter((x) => x.g === g).length;
  const fails = (g: string) => items.filter((x) => x.g === g && ["failed", "error"].includes(x.t.last_state ?? "")).length;
  return (<>
    <div className="tabs" role="tablist" aria-label="What to test">
      {GROUPS.filter(([g]) => count(g)).map(([g, label]) => (
        <button key={g} role="tab" aria-selected={tab === g} className={`btn btn-sm${tab === g ? " on" : ""}`} onClick={() => setTab(g)}>
          {label} ({count(g)}){fails(g) > 0 && <span className="badge b-bad" style={{ marginLeft: 6 }}>{fails(g)} failed</span>}</button>))}
    </div>
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 8 }}>
      <input type="search" placeholder="Search tests" aria-label="Search tests" value={q} onChange={(e) => setQ(e.target.value)} style={{ minWidth: 220 }} />
      <select aria-label="Show" value={only} onChange={(e) => setOnly(e.target.value)}>
        <option value="all">All</option><option value="failed">Failed last time</option><option value="passed">Passed last time</option>
        <option value="skipped">Blocked</option><option value="notrun">Not run yet</option></select>
      <label className="check small"><input type="checkbox" disabled={disabled} checked={allOf(shown)} onChange={() => flip(ids(shown), !allOf(shown))} />
        Select all {q || only !== "all" ? "shown" : "in this tab"} ({ids(shown).length})</label>
      <label className="check small"><input type="checkbox" disabled={disabled} checked={allOf(items)} onChange={() => flip(ids(items), !allOf(items))} />Select everything ({ids(items).length})</label>
      {picked.size > 0 && <button type="button" className="btn btn-sm" onClick={() => setPicked(new Set())}>Clear ({picked.size})</button>}
    </div>
    <div style={{ maxHeight: 460, overflow: "auto", border: "1px solid var(--line, #ddd)", borderRadius: 8 }}>
      {shown.map(({ t, p }) => (
        <div key={t.key} style={{ display: "flex", gap: 10, alignItems: "flex-start", padding: "8px 12px", borderBottom: "1px solid var(--line, #eee)", opacity: runnable(t) ? 1 : 0.6 }}>
          <input type="checkbox" aria-label={`Select ${p.title}`} disabled={disabled || !runnable(t)} checked={picked.has(t.key)} onChange={() => flip([t.key], !picked.has(t.key))}
            style={{ marginTop: 3, width: 16, height: 16 }} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div>{p.steps.length > 1 ? p.steps.map((s, i) => <span key={i}>{i > 0 && <span className="muted"> → </span>}<span className="badge b-info" style={{ fontWeight: 500 }}>{s}</span></span>) : <b style={{ fontWeight: 600 }}>{p.title}</b>}</div>
            <div className="small muted" style={{ marginTop: 3 }}>{p.what ? `Expected: ${p.what}` : ""}{t.last_reason ? ` · last time: ${t.last_reason}` : ""}</div>
          </div>
          {t.last_state ? <span className={`badge ${RES[t.last_state]?.[0] ?? "b-idle"}`}>{RES[t.last_state]?.[1] ?? t.last_state}</span> : <span className="small muted">not run</span>}
          <a className="btn btn-sm" href={`#fttest/${platform}/${encodeURIComponent(t.key)}`}>Details</a>
        </div>))}
      {!shown.length && <p className="small muted" style={{ padding: 12 }}>Nothing matches.</p>}
    </div>
    <p className="small muted" style={{ marginTop: 8 }}><Icon id="i-lock" /> Greyed rows are never pressed on this platform (safety); they show as Blocked.</p>
  </>);
}
