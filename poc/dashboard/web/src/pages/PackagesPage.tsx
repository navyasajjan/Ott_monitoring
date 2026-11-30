import { useEffect, useState } from "react";
import { getJSON, sendJSON } from "../api/client";
import type { Package, Status } from "../api/types";
import { Badge } from "../components/Badge";
import { Icon } from "../components/Icon";
import { PackageEditor } from "../components/PackageEditor";
import { usePackageTargets, useTests } from "../hooks/useTests";
import { dayTime } from "../utils/format";

export const lastLine = (p: Package) => {
  if (!p.last) return "Never run";
  const r = p.last.results, fail = (r.FAIL ?? 0) + (r.MONITOR_ERROR ?? 0), runs = Object.values(r).reduce((a, b) => a + (b ?? 0), 0);
  return `${p.last.state === "running" ? "Running" : `Last run: ${runs} check${runs === 1 ? "" : "s"}, ${fail} failed`} · ${dayTime(p.last.started_at)}`;
};

export function PackagesPage({ status, toast, setStatus }: { status: Status | null; toast: (m: string) => void; setStatus: (s: Status) => void }) {
  const tests = useTests();
  const targets = usePackageTargets();
  const [pkgs, setPkgs] = useState<Package[] | null>(null);
  const [edit, setEdit] = useState<Package | null | "new">(null);
  const [showArchived, setShowArchived] = useState(false);
  const load = () => getJSON<Package[]>("/api/packages").then(setPkgs).catch(() => toast("Could not load packages"));
  useEffect(() => { load(); }, [status?.job?.running]);
  const free = status?.state === "idle" && !status?.job?.running;
  const act = (url: string, body: unknown, msg: string) =>
    sendJSON<Package | Status>("POST", url, body).then((j) => { if ("state" in j) setStatus(j as Status); toast(msg); load(); }).catch((e: Error) => toast(`Not done: ${e.message}`));
  if (!pkgs || !tests) return <section className="view on"><div className="glass card">Loading…</div></section>;
  const shown = pkgs.filter((p) => p.archived === showArchived);
  return (
    <section className="view on" aria-labelledby="h-pk">
      <div className="page-head">
        <div><h1 id="h-pk">Test Packages</h1><p>Groups of tests run on chosen targets. One playback per target checks every test in the package.</p></div>
        <div className="actions"><button className="btn btn-primary" onClick={() => setEdit("new")}>+ Create package</button></div>
      </div>
      <div className="tabs">
        <button className={`btn btn-sm${!showArchived ? " on" : ""}`} onClick={() => setShowArchived(false)}>Active ({pkgs.filter((p) => !p.archived).length})</button>
        <button className={`btn btn-sm${showArchived ? " on" : ""}`} onClick={() => setShowArchived(true)}>Archived ({pkgs.filter((p) => p.archived).length})</button>
      </div>
      {!shown.length && <div className="glass card muted">No {showArchived ? "archived" : "active"} packages.</div>}
      <div className="pkg-grid">
        {shown.map((p) => (
          <div key={p.id} className="glass card pkg">
            <div className="pkg-top"><a href={`#package/${p.id}`} className="pkg-name">{p.name}</a>
              {p.last?.state === "running" && <Badge c="b-info" i="i-play">Running</Badge>}</div>
            <div className="pkg-meta"><span><b>{p.tests.length}</b> tests</span><span><b>{p.targets.length}</b> target{p.targets.length === 1 ? "" : "s"}</span></div>
            <div className="small muted">{lastLine(p)}</div>
            <div className="pkg-actions">
              {!p.archived && <button className="btn btn-sm btn-primary" disabled={!free} title={free ? undefined : "Another run is going or checks are paused"}
                onClick={() => act(`/api/packages/${p.id}/run`, {}, `${p.name} started · logged to audit`)}><Icon id="i-play" /><span>Run</span></button>}
              <a className="btn btn-sm" href={`#package/${p.id}`}>Open</a>
              <button className="btn btn-sm" onClick={() => setEdit(p)}>Edit</button>
              <button className="btn btn-sm" onClick={() => act(`/api/packages/${p.id}/duplicate`, undefined, "Package copied")}>Duplicate</button>
              <button className="btn btn-sm btn-ghost" onClick={() => act(`/api/packages/${p.id}/archive`, { archived: !p.archived }, p.archived ? "Package restored" : "Package archived")}>{p.archived ? "Restore" : "Archive"}</button>
            </div>
          </div>
        ))}
      </div>
      {edit && <PackageEditor pkg={edit === "new" ? null : edit} tests={tests} targets={targets} onClose={() => setEdit(null)}
        onSaved={(p) => { setEdit(null); toast(`Saved ${p.name} · logged to audit`); load(); }} />}
    </section>
  );
}
