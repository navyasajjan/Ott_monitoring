import type { Target } from "../api/types";
import { Badge } from "../components/Badge";

export function TargetsPage({ targets }: { targets: Target[] }) {
  return (
    <section className="view on" aria-labelledby="h-tg">
      <div className="page-head"><div><h1 id="h-tg">Targets</h1><p>Read-only view of <span className="mono">targets.yaml</span>. Edit the file, not this page.</p></div></div>
      <div className="glass card" data-spec="targets.yaml via check.load_targets()">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Id</th><th>Type</th><th>Env</th><th>Audio</th><th>Watch</th><th>Auth</th><th>Page</th></tr></thead>
            <tbody>
              {targets.map((t) => (
                <tr key={t.id}>
                  <td className="mono">{t.id}</td><td>{t.type} <span className="type">{t.kind}</span></td><td>{t.env}</td>
                  <td>{t.audio ? "checked" : "off"}</td><td className="num">{t.window_s ?? "—"} s</td>
                  <td>{t.auth === "required" ? (t.logged_in ? <Badge c="b-ok" i="i-check">logged in</Badge> : <Badge c="b-idle" i="i-lock">login needed</Badge>) : "none"}</td>
                  <td className="mono" title={t.url} style={{ maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.url.replace(/^https?:\/\//, "")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
