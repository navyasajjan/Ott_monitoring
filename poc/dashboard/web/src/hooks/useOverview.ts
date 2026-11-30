import { useCallback, useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { Overview, Status } from "../api/types";

/** Polls the API: overview every 10 s, status every 2 s, a clock tick every second. */
export function useOverview() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdate, setLastUpdate] = useState(Date.now());
  const [now, setNow] = useState(Date.now());

  const loadOverview = useCallback(() => {
    getJSON<Overview>("/api/overview")
      .then((o) => { setOv(o); setStatus(o.status); setError(null); setLastUpdate(Date.now()); })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    loadOverview();
    const a = window.setInterval(loadOverview, 10000);
    const b = window.setInterval(() => {
      getJSON<Status>("/api/status").then((s) => { setStatus(s); setLastUpdate(Date.now()); }).catch(() => undefined);
    }, 2000);
    const c = window.setInterval(() => setNow(Date.now()), 1000);
    return () => { clearInterval(a); clearInterval(b); clearInterval(c); };
  }, [loadOverview]);

  return { ov, status, setStatus, error, lastUpdate, now, loadOverview };
}
