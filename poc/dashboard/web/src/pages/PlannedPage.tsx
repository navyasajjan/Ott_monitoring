import { Badge } from "../components/Badge";

/** A page from the design mock that is not built yet. Says so plainly; shows no numbers. */
export function PlannedPage({ title, phase, what }: { title: string; phase: number; what: string }) {
  return (
    <section className="view on" aria-labelledby="h-pl">
      <div className="page-head"><div><h1 id="h-pl">{title}</h1><p>Not built yet.</p></div></div>
      <div className="glass card">
        <h2>What this page will do <Badge c="b-idle" i="i-clock">Phase {phase}</Badge></h2>
        <p style={{ margin: 0 }}>{what}</p>
        <p className="small muted" style={{ margin: "10px 0 0" }}>Plan: <span className="mono">docs/pipeline-plan.md</span></p>
      </div>
    </section>
  );
}
