import type { Sample } from "../api/types";

export const frameCount = (s: Sample) => (s.pf ?? s.frames ?? 0);

/** Frames shown per second between consecutive samples. */
export function fpsSeries(samples: Sample[]): number[] {
  return samples.map((s, i) => {
    if (i === 0) return 0;
    const dt = s.ts - samples[i - 1].ts;
    return dt > 0 ? Math.max(0, (frameCount(s) - frameCount(samples[i - 1])) / dt) : 0;
  });
}

/** Longest stretch (in sample ts) where no frames were shown while not paused; for chart shading. */
export function stuckWindow(samples: Sample[]): [number, number] | null {
  const fps = fpsSeries(samples);
  let best: [number, number] | null = null;
  let start: number | null = null;
  samples.forEach((s, i) => {
    const stuck = i > 0 && fps[i] < 0.5 && !s.paused && frameCount(s) > 0;
    if (stuck && start === null) start = samples[i - 1].ts;
    if ((!stuck || i === samples.length - 1) && start !== null) {
      const end = stuck ? s.ts : samples[i - 1].ts;
      if (!best || end - start > best[1] - best[0]) best = [start, end];
      start = null;
    }
  });
  return best && (best as [number, number])[1] - (best as [number, number])[0] >= 2 ? best : null;
}
