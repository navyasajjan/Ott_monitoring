import type { Status } from "../api/types";
import { Monitors } from "../components/Monitors";

/** Overview: select test cases, then run now or schedule (plan v2 M3, simplified on request, D-64). */
export function OverviewPage({ project, status, toast }: { project: string; status: Status | null; toast: (m: string) => void }) {
  return (
    <section className="view on" aria-labelledby="h-ov">
      <div className="page-head"><div><h1 id="h-ov">Overview</h1><p>Select test cases, then run them now or on a schedule.</p></div></div>
      <Monitors project={project} status={status} toast={toast} />
    </section>
  );
}
