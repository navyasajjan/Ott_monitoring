import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { Run, Sample } from "../api/types";

export function useRun(id: string | undefined) {
  const [data, setData] = useState<(Run & { samples: Sample[]; log: string[] }) | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    setData(null); setMissing(false);
    if (!id) return;
    getJSON<Run & { samples: Sample[]; log: string[] }>(`/api/runs/${encodeURIComponent(id)}`).then(setData).catch(() => setMissing(true));
  }, [id]);
  return { data, missing };
}
