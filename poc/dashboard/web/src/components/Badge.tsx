import { type ReactNode } from "react";
import type { Result, Source } from "../api/types";
import { Icon } from "./Icon";
import { RES, SOURCE } from "../constants/labels";

export const Badge = ({ c, i, children }: { c: string; i: string; children: ReactNode }) => (
  <span className={`badge ${c}`}><Icon id={i} />{children}</span>
);

export const ResultBadge = ({ r, extra }: { r: Result; extra?: string }) => (
  <Badge c={RES[r][0]} i={RES[r][1]}>{r === "NOT_AVAILABLE" ? "Not available" : r.replace("_", " ")}{extra ? ` · ${extra}` : ""}</Badge>
);

export const SourceBadge = ({ s }: { s: Source }) => (
  <span className={`badge ${SOURCE[s][0]}`}><Icon id={SOURCE[s][1]} />{SOURCE[s][2]}</span>
);
