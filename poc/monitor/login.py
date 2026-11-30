"""Manual login: a human logs in (types the OTP) in a visible Chrome."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
from pathlib import Path

from monitor import config
from monitor.checks import account
from monitor.config import state_path
from monitor.evidence import clean_url


async def login(name: str) -> None:
    """Open the target's page in a visible Chrome; a human logs in; the session is saved."""
    from playwright.async_api import async_playwright

    target = next(t for t in config.load_targets() if t["name"] == name)
    state = state_path(target)
    state.parent.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.getenv("CHROME_CHANNEL", "chrome"), headless=False)
        ctx = await browser.new_context()
        page = await ctx.new_page()
        await page.goto(target.get("login_url", target["url"]))
        email = os.getenv("LOGIN_EMAIL")
        if email:  # convenience only: the human still clicks "send OTP" and types the code (no OTP automation)
            box = page.locator("input[type=email], input[name*=mail i], input[placeholder*=mail i]").first
            with contextlib.suppress(Exception):
                await box.fill(email, timeout=5000)
        # Saves go to a temp file; the real session file is replaced only at the end, so a half-done
        # login never overwrites a good session while the window is still open.
        tmp = state.with_name(state.name + ".tmp")
        tmp.unlink(missing_ok=True)
        url = page.url

        async def keep_saving() -> None:
            nonlocal url
            while ctx.pages:  # the newest tab is the channel page
                with contextlib.suppress(Exception):
                    url = ctx.pages[-1].url
                    await ctx.storage_state(path=str(tmp))
                    tmp.chmod(0o600)
                await asyncio.sleep(2)

        saver = asyncio.create_task(keep_saving())
        try:
            await asyncio.to_thread(input, "Log in, open the channel to monitor, then press Enter here... ")
        except EOFError:  # no terminal (e.g. started from Claude Code): finish when the window is closed
            print("Log in (type the OTP), open the channel to monitor, then close the browser window.", flush=True)
            await saver
        with contextlib.suppress(Exception):  # last save; if the window is already closed the 2-s save stands
            url = ctx.pages[-1].url if ctx.pages else url
            await ctx.storage_state(path=str(tmp))
        saver.cancel()
        with contextlib.suppress(Exception):
            await browser.close()
    if not swap_state(tmp, state):
        print("Nothing saved (the window closed before the page loaded). The old session file is unchanged.")
        return
    account.mark_login(state)  # TC-A3: when this login started
    print(f"Channel page: {clean_url(url)}  (put this in targets.yaml as url)")
    print(f"Session saved to {state} (previous one kept as {state.name}.bak). Never commit or share these files.")


def swap_state(tmp: Path, state: Path) -> bool:
    """Make the new login the session file (chmod 600); keep the old one as .bak. False if nothing was saved."""
    if not tmp.exists():
        return False
    tmp.chmod(0o600)
    if state.exists():
        shutil.copy2(state, state.with_name(state.name + ".bak"))
    os.replace(tmp, state)
    return True
