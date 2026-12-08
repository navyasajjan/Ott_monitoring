import { useEffect, useState } from "react";
import { getJSON } from "../api/client";
import type { ActionSpec, Project } from "../api/types";

/** The project every screen works in (P1): remembered in this browser, aha by default. */
export const useProjectChoice = () => {
  const [project, setProject] = useState(() => localStorage.getItem("project") || "aha");
  const choose = (id: string) => { localStorage.setItem("project", id); setProject(id); };
  return [project, choose] as const;
};

export const useProjects = (refresh?: unknown) => {
  const [projects, setProjects] = useState<Project[] | null>(null);
  useEffect(() => { getJSON<Project[]>("/api/projects").then(setProjects).catch(() => setProjects([])); }, [refresh]);
  return projects;
};

/** The Action Library (GET /api/actions); loaded once. */
export const useActions = () => {
  const [actions, setActions] = useState<ActionSpec[] | null>(null);
  useEffect(() => { getJSON<ActionSpec[]>("/api/actions").then(setActions).catch(() => setActions([])); }, []);
  return actions;
};
