import type { Run, Sample, Target } from "../api/types";
import { Icon } from "./Icon";
import { clock } from "../utils/format";

export type StepState = "done" | "fail" | "cur" | "pend";

export type Step = [title: string, detail: string, time: string, state: StepState];

export function Steps({ list }: { list: Step[] }) {
  return (
    <ol className="steps">
      {list.map(([t, d, time, s], i) => (
        <li key={i} className={s}>
          <span className="s-ic">{s === "done" ? <Icon id="i-check" /> : s === "fail" ? <Icon id="i-x" /> : null}</span>
          <div><div className="s-t">{t}</div><div className="s-d">{d}</div></div>
          <span className="s-time">{time}</span>
        </li>
      ))}
    </ol>
  );
}

/** Stall seconds as QoE readings, shown even when under the fail limit (D-85); older runs lack them. */
function stalls(run: Run): string {
  const up = run.stats.startup_stall_s as number | undefined;
  const mid = run.stats.mid_stall_s as number | undefined;
  return up == null && mid == null ? "" : ` · stalled ${(up ?? 0).toFixed(1)} s at start-up, ${(mid ?? 0).toFixed(1)} s mid-playback`;
}

/** Where the start-up time went (D-89): page, DRM (CDM + licence + keys), player (to the first frame). */
function parts(run: Run): string {
  const u = run.stats.startup as Record<string, number | null> | undefined;
  if (!u) return "";
  const p = [["page", u.page_s], ["DRM", u.drm_s], ["player", u.player_s]].filter(([, v]) => v != null);
  return p.length ? ` · ${p.map(([k, v]) => `${k} ${(v as number).toFixed(1)} s`).join(", ")}` : "";
}

/** What the run did, rebuilt from result.json + samples.json (step events are not recorded yet). */
export function runSteps(run: Run, target: Target | undefined, samples: Sample[]): Step[] {
  const has = (...r: string[]) => run.reasons.some((x) => r.includes(x.split(":")[0]));
  const start = run.stats.start_s as number | null | undefined;
  const blackS = run.stats.black_s as number | null | undefined;
  const silS = run.stats.silence_s as number | null | undefined;
  const login = target?.auth === "required";
  return [
    ["Run started", run.id, clock(run.started_at), "done"],
    ["Loaded saved login", login ? "own session file for this site" : "public stream, no login needed", "", login && has("SESSION_EXPIRED") ? "fail" : login ? "done" : "pend"],
    ["Player started", (start != null ? `first frame ${start.toFixed(1)} s after opening` : `no picture within ${(run.stats.start_limit_s as number | undefined) ?? 15} s`) + parts(run), start != null ? `+${start.toFixed(1)} s` : "", has("NO_START", "PLAYER_ERROR") ? "fail" : "done"],
    ["Watched playback", `${samples.length} samples, one per second${stalls(run)}`, run.duration_s != null ? `${run.duration_s} s` : "", has("BUFFERING", "FROZEN", "LIVE_STALLED", "LIVE_ENDED") ? "fail" : "done"],
    ["Checked the recording", `black ${blackS != null ? `${blackS.toFixed(1)} s` : "n/a"} · silence ${silS != null ? `${silS.toFixed(1)} s` : "not measured here"}`, "", has("BLACK", "AUDIO_SILENT") ? "fail" : "done"],
    ["Decided result", `${run.result}${run.reasons.length && run.result !== "NOT_AVAILABLE" ? ` · ${run.reasons.join(", ")}` : ""}`, "", run.ok || run.result === "NOT_AVAILABLE" ? "done" : "fail"],
    ["Saved evidence", run.files.join(", ") || "none", "", "done"],
  ];
}
