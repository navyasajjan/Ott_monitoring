import type { Status } from "../api/types";
import { Monitors } from "../components/Monitors";

/** Overview: the project's monitors (D-71). */
export function OverviewPage({ project, status, toast }: { project: string; status: Status | null; toast: (m: string) => void }) {
  return (
    <section className="view on" aria-labelledby="h-ov">
      <div className="page-head"><div><h1 id="h-ov">Overview</h1><p>Set up what to watch, where and how often; run it once, on a schedule or continuously.</p></div></div>
      <Monitors project={project} status={status} toast={toast} />
    </section>
  );
}
