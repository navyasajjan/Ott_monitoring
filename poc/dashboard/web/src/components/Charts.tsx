export function line(pts: number[], w: number, h: number, max: number, color: string, width = 2) {
  if (pts.length < 2) return null;
  const p = pts.map((v, i) => `${((i / (pts.length - 1)) * w).toFixed(1)},${(h - (Math.min(v, max) / max) * h).toFixed(1)}`).join(" ");
  return <polyline fill="none" stroke={color} strokeWidth={width} strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" points={p} />;
}

export function AxisChart({ data, max, color, label, span, shade, aria }: {
  data: number[]; max: number; color: string; label: string; span: number; shade: [number, number] | null; aria: string;
}) {
  const W = 400, H = 120, P = 18, ih = H - P - 6;
  return (
    <svg className="chart" viewBox="0 0 400 120" preserveAspectRatio="none" aria-label={aria} style={{ marginTop: 6 }}>
      <g transform={`translate(${P},6)`}>
        {[0, 1, 2].map((k) => <line key={k} x1="0" x2={W - P} y1={(ih * k) / 2} y2={(ih * k) / 2} stroke="rgba(30,41,59,.08)" />)}
        {shade && span > 0 && (
          <rect x={(shade[0] / span) * (W - P)} y="0" width={((shade[1] - shade[0]) / span) * (W - P)} height={ih} fill="rgba(185,28,28,.08)" />
        )}
        {line(data, W - P, ih, max || 1, color)}
      </g>
      <text x={P} y={H - 2}>0 s</text>
      <text x={W - 34} y={H - 2}>{Math.round(span)} s</text>
      <text x={P + 4} y={16}>{label}</text>
    </svg>
  );
}

export const Spark = ({ data, max, color }: { data: number[]; max: number; color: string }) => (
  <svg className="spark" viewBox="0 0 100 30" preserveAspectRatio="none">{line(data, 100, 28, max || 1, color, 1.6)}</svg>
);
