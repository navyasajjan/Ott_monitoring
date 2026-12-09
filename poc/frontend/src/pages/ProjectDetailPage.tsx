import { useCallback, useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Result } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { RES } from "../constants/labels";
import { ago, dayTime } from "../utils/format";

interface LastRun { id: string; started_at: string; result: Result; summary: string }
interface Account { id: number; label: string; email: string | null; target: string | null; logged_in: boolean; saved_at: string | null; expired_at?: string | null; can_log_in: boolean }
interface Env { id: number; name: string; base_url: string | null; state: string; accounts: Account[]; last_run: LastRun | null; streams_at_once: number | null }
interface Target { name: string; title: string; env: string; kind: string; last_run: LastRun | null; runs: number }
interface Details { project: { id: string; name: string; state: string; note: string }; environments: Env[]; targets: Target[] }

const FIELD = { display: "grid", gap: 4, marginTop: 10 } as const;  // label above a full-width field

const Last = ({ r }: { r: LastRun | null }) => r
  ? <a href={`#run/${r.id}`} className="small"><Badge c={(RES[r.result] ?? RES.WARN)[0]} i={(RES[r.result] ?? RES.WARN)[1]}>{r.result.replace("_", " ")}</Badge> {dayTime(r.started_at)}</a>
  : <span className="small muted">never</span>;

/** One project (D-109): its environments with their test accounts and last run, and the last run of each target.
 * Emails come masked; a new environment is always added blocked (CLAUDE.md Safety 3); no password or OTP is asked. */
export function ProjectDetailPage({ project, toast }: { project: string; toast: (m: string) => void }) {
  const [d, setD] = useState<Details | null>(null);
  const [env, setEnv] = useState({ name: "production", base_url: "" });
  const [acc, setAcc] = useState({ environment: "", label: "", email: "" });
  const load = useCallback(() => { getJSON<Details>(`/api/projects/${project}/details`).then(setD).catch((e: Error) => toast(e.message)); }, [project, toast]);
  useEffect(() => { load(); const t = window.setInterval(load, 10000); return () => clearInterval(t); }, [load]);
  const send = (url: string, body: unknown, done: string, reset: () => void) => sendJSON<Details>("POST", url, body)
    .then((x) => { setD(x); reset(); toast(done); }).catch((e: Error) => toast(e.message));
  const login = (t: string) => sendJSON("POST", `/api/projects/${project}/accounts/${t}/login`)
    .then(() => toast("A browser window opens on this computer: type the OTP there, then close the window"))
    .catch((e: Error) => toast(e.message));
  // D-128: an environment's own limit; empty = the project's (production: 1 until the platform team agrees to more)
  const setStreams = (e: Env, v: string) => sendJSON<Details>("PUT", `/api/projects/${project}/environments/${e.name}/streams`,
    { streams_at_once: v ? Number(v) : null }).then((x) => { setD(x); toast(`${e.name}: streams at once ${v || "as the project"}`); })
    .catch((err: Error) => toast(err.message));
  if (!d) return <section className="view on"><div className="glass card">Loading…</div></section>;
  const envNames = d.environments.map((e) => e.name);

  return (
    <section className="view on" aria-labelledby="h-pd">
      <div className="page-head"><div><h1 id="h-pd">{d.project.name}</h1><p>{d.project.note}</p></div>
        <div className="actions"><a className="btn btn-primary btn-sm" style={{ whiteSpace: "nowrap" }} href="#tests"><Icon id="i-play" />Go to Tests</a></div></div>

      <h2 className="small muted" style={{ textTransform: "uppercase", letterSpacing: ".06em" }}>Environments</h2>
      <div className="grid g2" style={{ marginBottom: 14 }}>
        {d.environments.map((e) => (
          <div key={e.id} className="glass card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <h3 style={{ margin: 0, textTransform: "capitalize" }}>{e.name}</h3>
              {e.state === "active" ? <Badge c="b-ok" i="i-check">Active</Badge> : <Badge c="b-idle" i="i-lock">Blocked: no platform OK yet</Badge>}
            </div>
            <div className="small muted" style={{ margin: "6px 0 10px" }}>{e.base_url ?? "no site address"} · last run <Last r={e.last_run} /></div>
            <label className="small" style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}
              title="Change only with the platform team's written OK; every change is logged">
              Streams at once
              <select value={e.streams_at_once ?? ""} onChange={(ev) => setStreams(e, ev.target.value)}>
                <option value="">{e.name === "production" ? "1 (production default)" : "Same as the project"}</option>
                {[1, 2, 3, 4].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
            {e.accounts.length ? (
              <div className="table-wrap"><table>
                <thead><tr><th>Test account</th><th>Email</th><th>Login</th><th /></tr></thead>
                <tbody>{e.accounts.map((a) => (
                  <tr key={a.id}>
                    <td>{a.label}</td><td className="mono small">{a.email ?? "in .env"}</td>
                    <td>{a.expired_at ? <><Badge c="b-bad" i="i-lock">Expired: log in again</Badge> <span className="small muted">seen {ago(a.expired_at)}</span></>
                  : a.logged_in ? <><Badge c="b-ok" i="i-check">Saved</Badge> <span className="small muted">{ago(a.saved_at)}</span></> : <Badge c="b-warn" i="i-lock">Not logged in</Badge>}</td>
                    <td>{a.can_log_in && a.target
                      ? <button className="btn btn-sm" style={{ whiteSpace: "nowrap" }} onClick={() => login(a.target!)}><Icon id="i-lock" />Log in</button>
                      : <span className="small muted" title="Log in works only on an active environment with a target">—</span>}</td>
                  </tr>))}</tbody>
              </table></div>
            ) : <div className="small muted">No test account yet.</div>}
          </div>
        ))}
      </div>

      <h2 className="small muted" style={{ textTransform: "uppercase", letterSpacing: ".06em" }}>Targets · last run on each</h2>
      <div className="glass card" style={{ marginBottom: 14 }}>
        {d.targets.length ? <div className="table-wrap"><table>
          <thead><tr><th>Target</th><th>Environment</th><th>Type</th><th>Last run</th><th>What happened</th><th>Runs</th></tr></thead>
          <tbody>{d.targets.map((t) => (
            <tr key={t.name}>
              <td>{t.title}<div className="mono small muted">{t.name}</div></td><td className="small">{t.env}</td>
              <td className="small">{t.kind}</td><td><Last r={t.last_run} /></td>
              <td className="small muted">{t.last_run?.summary ?? "—"}</td><td className="small">{t.runs}</td>
            </tr>))}</tbody>
        </table></div> : <div className="small muted">No targets in this project.</div>}
      </div>

      <div className="grid g2">
        <form className="glass card" onSubmit={(ev) => { ev.preventDefault(); send(`/api/projects/${project}/environments`, env, `Environment ${env.name} added as Blocked`, () => setEnv({ name: "production", base_url: "" })); }}>
          <h3 style={{ marginTop: 0 }}>Add environment</h3>
          <p className="small muted">Added as <b>Blocked</b>: nothing runs on it until the platform team's OK is confirmed in writing (Safety 3).</p>
          <label className="small" style={FIELD}>Name<input value={env.name} onChange={(e) => setEnv({ ...env, name: e.target.value.toLowerCase() })} placeholder="production" required /></label>
          <label className="small" style={FIELD}>Site address<input value={env.base_url} onChange={(e) => setEnv({ ...env, base_url: e.target.value })} placeholder="https://www.example.com" required /></label>
          <button className="btn btn-primary btn-sm" style={{ marginTop: 10 }}>Add environment</button>
        </form>
        <form className="glass card" onSubmit={(ev) => { ev.preventDefault(); send(`/api/projects/${project}/test-accounts`, { ...acc, environment: acc.environment || envNames[0] }, `Account ${acc.label} added`, () => setAcc({ environment: "", label: "", email: "" })); }}>
          <h3 style={{ marginTop: 0 }}>Add test account</h3>
          <p className="small muted">A non-personal account. Only the email is kept (in secrets/, shown masked); you type the OTP yourself when logging in. No password.</p>
          <label className="small" style={FIELD}>Environment<select value={acc.environment || envNames[0] || ""} onChange={(e) => setAcc({ ...acc, environment: e.target.value })}>{envNames.map((n) => <option key={n}>{n}</option>)}</select></label>
          <label className="small" style={FIELD}>Name<input value={acc.label} onChange={(e) => setAcc({ ...acc, label: e.target.value })} placeholder="Prod tester 1" required maxLength={60} /></label>
          <label className="small" style={FIELD}>Email<input type="email" value={acc.email} onChange={(e) => setAcc({ ...acc, email: e.target.value })} placeholder="qa-account@company.com" required autoComplete="off" /></label>
          <button className="btn btn-primary btn-sm" style={{ marginTop: 10 }} disabled={!envNames.length}>Add account</button>
        </form>
      </div>
    </section>
  );
}
