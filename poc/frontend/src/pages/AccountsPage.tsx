import { useCallback, useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { ago } from "../utils/format";

interface Account { target: string; title?: string; account: string; logged_in: boolean; saved_at: string | null; expired_at?: string | null }

/** Logins & Test Accounts (plan v2 M5, D-66): is a session saved, and a Log in button. The OTP is typed only in the
 * browser window that opens (CLAUDE.md Safety 7); nothing secret comes through the dashboard. */
export function AccountsPage({ project, toast }: { project: string; toast: (m: string) => void }) {
  const [rows, setRows] = useState<Account[] | null>(null);
  const load = useCallback(() => { getJSON<Account[]>(`/api/projects/${project}/accounts`).then(setRows).catch(() => setRows([])); }, [project]);
  useEffect(() => { load(); const t = window.setInterval(load, 5000); return () => clearInterval(t); }, [load]);
  const login = (t: string) => sendJSON("POST", `/api/projects/${project}/accounts/${t}/login`)
    .then(() => toast("A browser window opens on this computer: type the OTP there, then close the window"))
    .catch((e: Error) => toast(e.message));
  return (
    <section className="view on" aria-labelledby="h-acc">
      <div className="page-head"><div><h1 id="h-acc">Logins & Test Accounts</h1>
        <p>Log in once per account. A browser window opens with the email filled in: you type the OTP there and close the window only when the app shows you logged in. Expired means a check found the site logged out after this login was saved.</p></div></div>
      <div className="glass card">
        {!rows ? <p className="small muted">Loading…</p> : !rows.length ? <p className="small muted" style={{ margin: 0 }}>No target in this project needs a login.</p> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Account</th><th>Target</th><th>Session</th><th /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.target}>
                <td>{r.account}</td><td className="small" title={r.target}>{r.title ?? r.target}</td>
                <td>{r.expired_at ? <><Badge c="b-bad" i="i-lock">Expired: log in again</Badge> <span className="small muted">seen {ago(r.expired_at)}</span></>
                  : r.logged_in ? <><Badge c="b-ok" i="i-check">Saved</Badge> <span className="small muted">{ago(r.saved_at)}</span></> : <Badge c="b-warn" i="i-lock">Not logged in</Badge>}</td>
                <td><button className={`btn btn-sm${r.expired_at || !r.logged_in ? " btn-primary" : ""}`} onClick={() => login(r.target)}><Icon id="i-lock" />Log in</button></td>
              </tr>))}</tbody>
          </table></div>
        )}
      </div>
    </section>
  );
}
