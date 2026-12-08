"""A login window closed while the site still shows its logged-out page never replaces a working login (2026-12-08:
job 88 closed after 9 s, no OTP typed, and the saved aha login became a logged-out one)."""

from __future__ import annotations

import asyncio
import builtins
import json
from pathlib import Path
from types import SimpleNamespace

import playwright.async_api
import pytest

from monitor import config
from monitor import login as login_mod
from monitor.playback import player_api

OUT = player_api.load_app_map()["logged_out"]


def fake_playwright(body: str):
    class Ctx:
        def __init__(self) -> None:
            page = SimpleNamespace(url="https://x/", goto=self._noop,
                                   locator=lambda sel: SimpleNamespace(inner_text=self._body, first=None))
            self.pages = [page]
            self.page = page

        async def _noop(self, *a, **k):
            return None

        async def _body(self, timeout=None):
            return body

        async def new_page(self):
            return self.page

        async def storage_state(self, path: str):
            Path(path).write_text(json.dumps({"cookies": [], "who": body[:10]}))
            self.pages = []  # the person closes the window after the first save

    ctx = Ctx()

    async def new_context():
        return ctx

    async def close():
        return None

    async def launch(**k):
        return SimpleNamespace(new_context=new_context, close=close)

    class PW:
        async def __aenter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(launch=launch))

        async def __aexit__(self, *a):
            return None
    return PW


@pytest.fixture()
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    state = tmp_path / "state.json"
    state.write_text('{"good": "old login"}')
    monkeypatch.setattr(config, "load_targets", lambda *a, **k: [{"name": "x", "url": "https://x/", "state": str(state)}])
    monkeypatch.delenv("LOGIN_EMAIL", raising=False)
    monkeypatch.setattr(builtins, "input", lambda *a: (_ for _ in ()).throw(EOFError()))
    monkeypatch.setattr(login_mod.account, "mark_login", lambda s: None)
    return state


def test_closed_while_logged_out_keeps_the_old_login(setup: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(playwright.async_api, "async_playwright", fake_playwright(f"aha {OUT} Telugu"))
    asyncio.run(login_mod.login("x"))
    assert setup.read_text() == '{"good": "old login"}' and not setup.with_name("state.json.tmp").exists()


def test_a_finished_login_is_saved(setup: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(playwright.async_api, "async_playwright", fake_playwright("aha Home Movies Shows"))
    asyncio.run(login_mod.login("x"))
    assert "old login" not in setup.read_text() and setup.with_name("state.json.bak").read_text() == '{"good": "old login"}'
