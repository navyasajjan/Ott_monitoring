"""Slack alerts: text, plus screenshot and clip with a bot token."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any


def slack(text: str, evidence: Path | None = None) -> None:
    """Post to Slack. With a bot token, also upload the screenshot and clip; else text only."""
    token, channel = os.getenv("SLACK_BOT_TOKEN"), os.getenv("SLACK_CHANNEL_ID")
    files = [p for p in (evidence.glob("*") if evidence else []) if p.suffix in (".png", ".mp4", ".webm")]
    if token and channel and files:
        ids = []
        for p in files:
            data = p.read_bytes()
            r = _slack_api("files.getUploadURLExternal", token, {"filename": p.name, "length": len(data)}, form=True)
            urllib.request.urlopen(urllib.request.Request(r["upload_url"], data=data, method="POST"), timeout=60)
            ids.append({"id": r["file_id"], "title": p.name})
        _slack_api("files.completeUploadExternal", token,
                   {"files": ids, "channel_id": channel, "initial_comment": text})
        return
    hook = os.getenv("SLACK_WEBHOOK_URL")
    if not hook:
        print("  (no Slack configured) " + text)
        return
    body = json.dumps({"text": text + (f"\nEvidence on VM: `{evidence}`" if evidence else "")}).encode()
    urllib.request.urlopen(urllib.request.Request(hook, body, {"Content-Type": "application/json"}), timeout=30)


def _slack_api(method: str, token: str, payload: dict[str, Any], form: bool = False) -> dict[str, Any]:
    from urllib.parse import urlencode

    body = urlencode(payload).encode() if form else json.dumps(payload).encode()
    ctype = "application/x-www-form-urlencoded" if form else "application/json; charset=utf-8"
    req = urllib.request.Request(f"https://slack.com/api/{method}", body,
                                 {"Authorization": f"Bearer {token}", "Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=30) as resp:
        r: dict[str, Any] = json.load(resp)
    if not r.get("ok"):
        raise RuntimeError(f"Slack {method}: {r.get('error')}")
    return r
