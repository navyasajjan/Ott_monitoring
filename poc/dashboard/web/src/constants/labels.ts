import type { Result, Source, SweepResult } from "../api/types";

/** Only these count toward failures, incidents and health (D-29). */
export const counts = (r: { source: Source }) => r.source === "platform" || r.source === "sweep";

export const RES: Record<Result, [string, string]> = {
  PASS: ["b-ok", "i-check"], WARN: ["b-warn", "i-minus"], FAIL: ["b-bad", "i-x"],
  BLOCKED: ["b-idle", "i-lock"], MONITOR_ERROR: ["b-warn", "i-alert"], NOT_AVAILABLE: ["b-idle", "i-clock"],
};

export const SOURCE: Record<Source, [string, string, string]> = {
  platform: ["s-platform", "i-target", "Platform"], sweep: ["s-sweep", "i-book", "Catalogue sweep"],
  test: ["s-test", "i-play", "Test stream"], fault: ["s-fault", "i-flask", "Fault lab"],
};

export const STATE: Record<TileState, [string, string, string]> = {
  ok: ["b-ok", "i-check", "OK"], warn: ["b-warn", "i-minus", "Suspect"], down: ["b-bad", "i-x", "Down"],
  blocked: ["b-idle", "i-lock", "Blocked"], idle: ["b-idle", "i-clock", "Not checked"],
};

export type TileState = "ok" | "warn" | "down" | "blocked" | "idle";

export const REASON_ICON: Record<string, string> = { FROZEN: "i-snow", BLACK: "i-eye", SESSION_EXPIRED: "i-lock", NO_START: "i-play" };

export const NAV: [string, string, string][] = [
  ["overview", "i-grid", "Overview"], ["live", "i-live", "Live now"], ["runs", "i-list", "Runs"],
  ["incidents", "i-alert", "Incidents"], ["catalogue", "i-book", "Catalogue"], ["health", "i-pulse", "Health"],
  ["targets", "i-target", "Targets"],
];

export const SWEEP_RES: Record<SweepResult, [string, string, string]> = {
  PASS: ["b-ok", "i-check", "Pass"], FAIL: ["b-bad", "i-x", "Fail"],
  NOT_AVAILABLE: ["b-idle", "i-clock", "Not available"], ERROR: ["b-warn", "i-alert", "Monitor error"],
};

export const TYPE_NAME: Record<string, string> = { movie: "Movie", tvEpisode: "Episode", trailer: "Trailer", shortVideo: "Short" };

export const PAGE = 50;

export const RUN_NOW_HELP = (t: string) => `Run now comes in the next step. For now: python check.py --target ${t} --no-alert`;
