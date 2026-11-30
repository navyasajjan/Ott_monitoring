import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { PkgTarget, TestDef } from "../api/types";

/** The test registry from the backend (monitor/registry.py); loaded once. */
export const useTests = () => {
  const [tests, setTests] = useState<TestDef[] | null>(null);
  useEffect(() => { getJSON<TestDef[]>("/api/tests").then(setTests).catch(() => setTests([])); }, []);
  return tests;
};

/** Every target in targets.yaml a package may use (names only). */
export const usePackageTargets = () => {
  const [targets, setTargets] = useState<PkgTarget[]>([]);
  useEffect(() => { getJSON<PkgTarget[]>("/api/package-targets").then(setTargets).catch(() => setTargets([])); }, []);
  return targets;
};
