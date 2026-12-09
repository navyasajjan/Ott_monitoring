"""Where a check plays (D-127): `web` (Chrome, monitor/playback/browser.py, unchanged) or `android` (an emulator
or phone, monitor/devices/android.py). `ios` is reserved for later. A target without `device:` is web, so every
existing target, test and run keeps working exactly as before."""

from __future__ import annotations

from typing import Any

DEVICES = ("web", "android")  # ios later: same interface, Appium's XCUITest driver


def device_of(target: dict[str, Any]) -> str:
    """The device a target plays on: its `device:`, else web. An unknown value is refused, never guessed."""
    d = target.get("device") or "web"
    if d not in DEVICES:
        raise ValueError(f"target {target.get('name')}: device {d!r} is not one of {', '.join(DEVICES)}")
    return d
