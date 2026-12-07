"""What people did about an incident (D-92): acknowledge, resolve by hand, reopen, false alarm / real, notes.

Incidents themselves are worked out from the runs (dashboard.services.readers.incidents, the same 2-fails rule as
the alerts); this module only stores and reads the people's side, in incident_events (migration 009)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from monitor import db

ACTIONS = ("acknowledge", "resolve", "reopen", "false_alarm", "real", "note")


def add(key: str, action: str, note: str | None, user: str | None) -> None:
    db.connect().execute("INSERT INTO incident_events (incident, action, note, by_user) VALUES (%s,%s,%s,%s)",
                         (key, action, note or None, user))


def _local(at: datetime) -> datetime:
    return at.astimezone().replace(tzinfo=None)  # run times are local and naive


def with_actions(incs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each incident with acknowledged / resolved_by_hand / false_alarm / notes and one status:
    resolved (a pass closed it), resolved_by_hand (no failed run since), acknowledged, open."""
    keys = [i["key"] for i in incs]
    rows = db.connect().execute("SELECT * FROM incident_events WHERE incident = ANY(%s) ORDER BY id", (keys,)).fetchall() if keys else []
    out = []
    for i in incs:
        ack = hand = None
        false_alarm: bool | None = None
        notes = []
        for r in (r for r in rows if r["incident"] == i["key"]):
            who = {"by": r["by_user"], "at": _local(r["at"]).isoformat(timespec="seconds")}
            if r["action"] == "acknowledge":
                ack = who
            elif r["action"] == "resolve":
                hand = {**who, "_at": _local(r["at"])}
            elif r["action"] == "reopen":
                hand = None
            elif r["action"] in ("false_alarm", "real"):
                false_alarm = r["action"] == "false_alarm"
            if r["note"] or r["action"] != "note":
                notes.append({**who, "action": r["action"], "note": r["note"]})
        failed_since = hand and datetime.fromisoformat(i.get("last_at") or i["started_at"]) > hand["_at"]
        status = ("resolved" if not i["open"] else "resolved_by_hand" if hand and not failed_since
                  else "acknowledged" if ack else "open")
        out.append({**i, "status": status, "acknowledged": ack, "false_alarm": false_alarm, "history": notes,
                    "resolved_by_hand": hand and {k: v for k, v in hand.items() if k != "_at"}})
    return out
