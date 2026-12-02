import { useState } from "react";
import { sendJSON } from "../api/client";
import { RUN_STATE } from "../constants/labels";
import { Icon } from "./Icon";

/** A run's state word: a running run whose Abort was pressed reads Aborting until the worker has ended it (D-72). */
export const runWord = (state: string, aborting?: boolean | null) =>
  state === "running" && aborting ? RUN_STATE.aborting : RUN_STATE[state] ?? RUN_STATE.error;

/** Cancel (waiting) or Abort (running) one execution, by its queue job (D-72). Only this run stops: its schedule and
 * every other run carry on. Finished items, logs and evidence are kept. Nothing shown once the run has ended. */
export function JobControl({ job, state, aborting, toast }: {
  job: number | null | undefined; state: string; aborting?: boolean | null; toast?: (m: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  if (!job || (state !== "queued" && state !== "running")) return null;
  if (state === "running" && aborting) return <button className="btn btn-sm" disabled aria-live="polite"><Icon id="i-clock" />Aborting…</button>;
  const abort = state === "running";
  const go = () => {
    if (abort && !window.confirm("Abort this run? The item playing now stops and the browser closes; finished items and their evidence are kept. Its schedule carries on.")) return;
    setBusy(true);
    sendJSON("POST", `/api/jobs/${job}/cancel`)
      .then(() => toast?.(abort ? "Aborting: the browser is being closed" : "Cancelled before it started"))
      .catch((e: Error) => (toast ?? window.alert)(e.message)).finally(() => setBusy(false));
  };
  return <button className="btn btn-sm" disabled={busy} onClick={go} title={abort ? "Stop this run now" : "Take it out of the queue"}>
    <Icon id="i-x" />{abort ? "Abort" : "Cancel"}</button>;
}
