"""Taps and waits in an Android app through Appium (D-127): a tiny W3C WebDriver client on the standard library (no
new dependency, CLAUDE.md 10). Used for apps that must be navigated like a viewer (the aha app, M5); a test player
that opens straight on a stream needs no Appium.

Selectors come from app_map.android.yaml only (CLAUDE.md 11):
  text:<words>   the visible text, scrolled into view if the screen scrolls
  id:<res-id>    the Android resource id, e.g. com.app:id/play
  desc:<label>   the accessibility label (content-description)
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

APPIUM_URL = os.getenv("APPIUM_URL", "http://127.0.0.1:4723")
FIND_WAIT_S = 15


class AppiumError(RuntimeError):
    """Appium is not running, the session failed, or an element was not found in time."""


def locator(selector: str) -> tuple[str, str]:
    """app_map selector -> W3C (using, value)."""
    kind, _, value = selector.partition(":")
    if not value:
        raise ValueError(f"selector {selector!r} must be text:..., id:... or desc:...")
    if kind == "id":
        return "id", value
    if kind == "desc":
        return "accessibility id", value
    if kind == "text":
        quoted = json.dumps(value)  # a Java string literal: quotes and backslashes escaped
        return ("-android uiautomator", "new UiScrollable(new UiSelector().scrollable(true)).scrollIntoView("
                f"new UiSelector().text({quoted}))")
    raise ValueError(f"selector kind {kind!r} is not text, id or desc")


class Session:
    """One Appium session on one device; use as a context manager so the session always ends."""

    def __init__(self, serial: str, package: str, activity: str | None = None, url: str = APPIUM_URL,
                 extra: dict[str, Any] | None = None) -> None:
        """extra: more capabilities, e.g. appium:systemPort so several devices run at once (Functional Tests, D-144)."""
        self.url, self.sid = url.rstrip("/"), ""
        self.caps = {"platformName": "Android", "appium:automationName": "UiAutomator2", "appium:udid": serial,
                     "appium:appPackage": package, "appium:noReset": True, "appium:newCommandTimeout": 120,
                     **({"appium:appActivity": activity} if activity else {}), **(extra or {})}

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 60) -> Any:
        req = urllib.request.Request(f"{self.url}{path}", method=method, headers={"Content-Type": "application/json"},
                                     data=json.dumps(body or {}).encode() if method == "POST" else None)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}").get("value")
        except urllib.error.HTTPError as e:
            value = json.loads(e.read() or b"{}").get("value") or {}
            raise AppiumError(f"{value.get('error', e.code)}: {str(value.get('message', ''))[:200]}") from e
        except urllib.error.URLError as e:
            raise AppiumError(f"Appium is not reachable at {self.url} (start it: appium --address 127.0.0.1)") from e

    def __enter__(self) -> Session:
        self.sid = self._call("POST", "/session", {"capabilities": {"alwaysMatch": self.caps}}, timeout=180)["sessionId"]
        return self

    def __exit__(self, *exc: object) -> None:
        if self.sid:
            try:
                self._call("DELETE", f"/session/{self.sid}", timeout=30)
            except AppiumError:
                pass  # the session is already gone: nothing left to close
            self.sid = ""

    def find(self, selector: str, wait_s: float = FIND_WAIT_S) -> str:
        """The element's id, polling until it shows; AppiumError after wait_s."""
        using, value = locator(selector)
        end = time.monotonic() + wait_s
        while True:
            try:
                el = self._call("POST", f"/session/{self.sid}/element", {"using": using, "value": value})
                return next(iter(el.values()))
            except AppiumError:
                if time.monotonic() >= end:
                    raise AppiumError(f"not found within {wait_s:.0f} s: {selector}") from None
                time.sleep(0.5)

    def tap(self, selector: str, wait_s: float = FIND_WAIT_S) -> None:
        self._call("POST", f"/session/{self.sid}/element/{self.find(selector, wait_s)}/click")

    def type(self, selector: str, text: str, wait_s: float = FIND_WAIT_S) -> None:
        self._call("POST", f"/session/{self.sid}/element/{self.find(selector, wait_s)}/value", {"text": text})

    def source(self) -> str:
        """The screen's layout as XML (every element with its text, label, id, bounds and flags)."""
        return self._call("GET", f"/session/{self.sid}/source")

    def activity(self) -> str:
        return self._call("GET", f"/session/{self.sid}/appium/device/current_activity") or ""

    def settings(self, values: dict[str, Any]) -> None:
        self._call("POST", f"/session/{self.sid}/appium/settings", {"settings": values})

    def visible(self, selector: str) -> bool:
        try:
            self.find(selector, wait_s=0)
            return True
        except AppiumError:
            return False


def run_steps(s: Session, steps: list[dict[str, str]], say: Any) -> None:
    """Viewer steps from app_map.android.yaml, in order: {tap: sel} | {type: sel, text: words} | {wait: sel}.
    `unless: sel` on any step skips it when sel is already on screen (a list group the app remembers as open would
    close again on a tap). The first step that fails stops the rest (no retry, BR-001)."""
    for step in steps:
        if step.get("unless") and s.visible(step["unless"]):
            say(f"skipped (already showing {step['unless']})")
            continue
        if "tap" in step:
            s.tap(step["tap"])
            say(f"tapped {step['tap']}")
        elif "type" in step:
            s.type(step["type"], step["text"])
            say(f"typed into {step['type']}")
        elif "wait" in step:
            s.find(step["wait"])
            say(f"saw {step['wait']}")
        else:
            raise ValueError(f"unknown step {step}")
