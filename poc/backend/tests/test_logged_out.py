"""The platform shows its logged-out page instead of the play button (aha: "Create your aha experience", 2026-12-08
run #79/#80): a clear "Login expired" result that blocks the rest of the run, never a 20 s monitor timeout."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from monitor import sweep
from monitor.cli import runmonitor
from monitor.detection.rules import Verdict
from monitor.playback import browser


class Page:
    def __init__(self, body: str) -> None:
        self.body = body

    def locator(self, sel: str):
        async def click(timeout=None):
            raise TimeoutError("Locator.click: Timeout 20000ms exceeded.")

        async def inner_text():
            return self.body
        return SimpleNamespace(click=click, inner_text=inner_text)


def play(body: str):
    said: list[str] = []
    return SimpleNamespace(target={"kind": "page", "play_selector": "button"}, page=Page(body), say=said.append,
                           shadow=[]), said


def test_the_logged_out_page_is_a_login_problem_not_a_timeout() -> None:
    p, said = play(f"aha {browser.APP['logged_out']} Telugu Tamil")
    with pytest.raises(browser.LoggedOut):
        asyncio.run(browser.start_playback(p, {}))
    assert "logged out" in said[-1]


def test_a_missing_button_on_a_normal_page_still_fails_as_before(monkeypatch) -> None:
    async def read_page(page, app):
        return {"page": "a movie page", "dialog": ""}
    monkeypatch.setattr(browser.availability, "read_page", read_page)
    p, _ = play("a movie page")
    with pytest.raises(TimeoutError):
        asyncio.run(browser.start_playback(p, {}))


def test_run_rows_and_title_checks_say_log_in_again(tmp_path) -> None:
    v = Verdict(False, ["SESSION_EXPIRED"], {"logged_out": True, "start_s": None})
    (tmp_path / "result.json").write_text(json.dumps({"ok": False, "reasons": v.reasons, "stats": v.stats}))
    r = runmonitor.check_result([], {"out": str(tmp_path), "ok": False, "reasons": v.reasons})
    assert r["state"] == "ERROR" and r["note"] == browser.LOGGED_OUT and r["login_expired"] is True  # later items blocked
    assert sweep.classify(v, False) == ("ERROR", "login expired: log in again")


def test_the_run_log_line_is_plain_words() -> None:
    """Active Runs 2026-12-09: the log showed a raw dump of every number (ad requests, steps ...). Now one plain line."""
    from monitor.runner import result_line
    assert result_line(Verdict(True, [], {"start_s": 9.01, "stall_total_s": 0.0})) == "PASS · first picture 9.0 s · no stalls"
    assert result_line(Verdict(False, ["MONITOR_ERROR:TimeoutError"], {})) == "COULD NOT RUN: TimeoutError · no picture"
    assert result_line(Verdict(False, ["BUFFERING"], {"start_s": 4.0, "stall_total_s": 6.2, "stall_max_s": 6.2})).startswith("FAIL: ")
