import type { PipelineStage, StageState } from "../api/types";

const W = 190, GAP_X = 60, GAP_Y = 18, PAD = 10;
const COLOR: Record<string, string> = { PASSED: "var(--ok)", FAILED: "var(--bad)", BLOCKED: "var(--idle)", CANCELLED: "var(--idle)", RUNNING: "var(--accent)", QUEUED: "var(--line)" };

/** The pipeline as stages in columns (a stage sits right of what it waits for) with arrows for "after".
 * Drawn from the saved definition, so the picture is the workflow that runs (ui.md §8: not decorative). */
export function PipelineDiagram({ stages, depth, states, names }: {
  stages: PipelineStage[]; depth: Record<string, number>; states?: Record<string, StageState>; names?: Record<string, string>;
}) {
  if (!stages.length) return <p className="small muted" style={{ margin: 0 }}>No stages yet.</p>;
  const h = (s: PipelineStage) => 44 + 16 * s.items.length;
  const pos: Record<string, { x: number; y: number; h: number }> = {};
  const colY: Record<number, number> = {};
  for (const s of stages) {
    const c = depth[s.id] ?? 0;
    const y = colY[c] ?? PAD;
    pos[s.id] = { x: PAD + c * (W + GAP_X), y, h: h(s) };
    colY[c] = y + h(s) + GAP_Y;
  }
  const width = PAD * 2 + (Math.max(...Object.values(depth), 0) + 1) * (W + GAP_X) - GAP_X;
  const height = Math.max(...Object.values(colY), 60) + PAD;
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" style={{ maxWidth: width, display: "block" }} role="img"
      aria-label={`Pipeline with ${stages.length} stages: ${stages.map((s) => `${s.name}${s.after.length ? ` after ${s.after.join(", ")}` : ""}`).join("; ")}`}>
      <defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(--ink-3)" /></marker></defs>
      {stages.flatMap((s) => s.after.filter((a) => pos[a]).map((a) => {
        const f = pos[a], t = pos[s.id];
        return <path key={`${a}-${s.id}`} d={`M${f.x + W},${f.y + 22} C${f.x + W + GAP_X / 2},${f.y + 22} ${t.x - GAP_X / 2},${t.y + 22} ${t.x},${t.y + 22}`}
          fill="none" stroke="var(--ink-3)" strokeWidth="1.3" strokeDasharray={stages.find((x) => x.id === a)?.on_fail === "continue" ? "4 3" : undefined} markerEnd="url(#arr)" />;
      }))}
      {stages.map((s) => {
        const p = pos[s.id], st = states?.[s.id];
        return (
          <g key={s.id} transform={`translate(${p.x},${p.y})`}>
            <rect width={W} height={p.h} rx="6" fill="#FBFBF8" stroke={st ? COLOR[st] : "var(--line)"} strokeWidth={st ? 2 : 1} />
            <text x="10" y="18" fontSize="12.5" fontWeight="600" fill="var(--ink)">{s.name.slice(0, 24)}</text>
            <text x="10" y="34" fontSize="10.5" fill={st ? COLOR[st] : "var(--ink-3)"}>{st ?? s.id}{s.on_fail === "continue" ? " · carries on if it fails" : ""}</text>
            {s.items.map((it, i) => (
              <text key={i} x="10" y={52 + 16 * i} fontSize="11" fill="var(--ink-2)">{it.kind === "flow" ? "▶" : "▦"} {(names?.[`${it.kind}:${it.id}`] ?? `${it.kind} ${it.id}`).slice(0, 26)}</text>
            ))}
          </g>
        );
      })}
    </svg>
  );
}
