import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { TestDef } from "../api/types";

/** The test registry from the backend (monitor/registry.py); loaded once. */
export const useTests = () => {
  const [tests, setTests] = useState<TestDef[] | null>(null);
  useEffect(() => { getJSON<TestDef[]>("/api/tests").then(setTests).catch(() => setTests([])); }, []);
  return tests;
};
