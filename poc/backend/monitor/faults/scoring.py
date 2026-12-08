"""PRD-07 eval numbers from fault-test rows (pure)."""

from __future__ import annotations

import math
from typing import Any

from monitor.faults.cases import caught


def healthy_rate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Raw false FAILs per 100 checks, and false alerts = a case failing 2 runs in a row (DOWN after 2)."""
    false_fails = sum(not r["caught"] for r in rows)
    false_alerts, streak = 0, {}
    for r in rows:  # rows are in run order; a case's runs are one round apart, like cron runs
        streak[r["case"]] = 0 if r["caught"] else streak.get(r["case"], 0) + 1
        false_alerts += streak[r["case"]] == 2
    per_100 = round(100 * false_fails / len(rows), 2) if rows else None
    return {"checks": len(rows), "false_fails": false_fails, "per_100": per_100, "false_alerts": false_alerts,
            "gate": None if per_100 is None else per_100 <= 1}  # None = not measured in this run


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """PRD-07 numbers from eval rows (pure, unit tested).

    Fault rows (expect set): runs, caught, catch rate, p95 detection seconds, gate rate >= 0.90.
    Healthy rows (expect None) are scored in two groups: "healthy" = our local lab stream (the clean
    control, gated), and "real_world" = public internet test streams (shown, not gated: their CDN hiccups
    are real stalls, not monitor bugs).
    """
    faults: dict[str, dict[str, Any]] = {}
    for name in dict.fromkeys(r["case"] for r in rows if r["expect"]):
        mine = [r for r in rows if r["case"] == name]
        caught = sum(r["caught"] for r in mine)
        hits = sorted(r["detect_s"] for r in mine if r["caught"] and r["detect_s"] is not None)
        p95 = hits[max(0, math.ceil(0.95 * len(hits)) - 1)] if hits else None  # nearest rank
        rate = round(caught / len(mine), 3)
        faults[name] = {"runs": len(mine), "caught": caught, "rate": rate, "p95_detect_s": p95,
                        "gate": rate >= 0.90}
    ok_rows = [r for r in rows if not r["expect"]]
    return {"faults": faults, "healthy": healthy_rate([r for r in ok_rows if r["lab"]]),
            "real_world": healthy_rate([r for r in ok_rows if not r["lab"]])}
