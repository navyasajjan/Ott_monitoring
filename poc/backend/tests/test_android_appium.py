"""Appium steps (D-127) without a device: app_map selectors become W3C locators, steps run in order and the first
failure stops the rest, and a missing Appium server is a clear error, never a hang."""

from __future__ import annotations

import pytest

from monitor.devices import appium


def test_locators_from_app_map_selectors() -> None:
    assert appium.locator("id:com.app:id/play") == ("id", "com.app:id/play")
    assert appium.locator("desc:Play") == ("accessibility id", "Play")
    using, value = appium.locator('text:Say "hi"')
    assert using == "-android uiautomator" and 'text("Say \\"hi\\"")' in value and "scrollIntoView" in value
    for bad in ("play", "xpath://a", "text:"):
        with pytest.raises(ValueError):
            appium.locator(bad)


class FakeSession:
    def __init__(self, fail_on: str | None = None) -> None:
        self.done: list[str] = []
        self.fail_on = fail_on

    def tap(self, sel: str) -> None:
        if sel == self.fail_on:
            raise appium.AppiumError(f"not found within 15 s: {sel}")
        self.done.append(f"tap {sel}")

    def type(self, sel: str, text: str) -> None:
        self.done.append(f"type {sel}={text}")

    def find(self, sel: str) -> str:
        self.done.append(f"wait {sel}")
        return "el"

    def visible(self, sel: str) -> bool:
        return sel == "text:Open group child"


def test_steps_run_in_order_and_the_first_failure_stops_the_rest() -> None:
    s, said = FakeSession(), []
    appium.run_steps(s, [{"tap": "text:Movies"}, {"type": "id:q", "text": "Tv9"}, {"wait": "text:Tv9"}], said.append)  # type: ignore[arg-type]
    assert s.done == ["tap text:Movies", "type id:q=Tv9", "wait text:Tv9"]
    s = FakeSession(fail_on="text:Play")
    with pytest.raises(appium.AppiumError):
        appium.run_steps(s, [{"tap": "text:Play"}, {"tap": "text:Never"}], said.append)  # type: ignore[arg-type]
    assert s.done == []  # no retry, nothing after the failure (BR-001)
    with pytest.raises(ValueError):
        appium.run_steps(FakeSession(), [{"swipe": "x"}], said.append)  # type: ignore[arg-type]


def test_unless_skips_a_tap_when_its_target_already_shows() -> None:
    s, said = FakeSession(), []
    appium.run_steps(s, [{"tap": "text:Group", "unless": "text:Open group child"}, {"tap": "text:Video"},  # type: ignore[arg-type]
                         {"tap": "text:Other", "unless": "text:Not there"}], said.append)
    assert s.done == ["tap text:Video", "tap text:Other"]  # the open group is not tapped shut
    assert said[0].startswith("skipped")


def test_no_appium_server_is_a_clear_error() -> None:
    with pytest.raises(appium.AppiumError, match="not reachable"):
        with appium.Session("emulator-5554", "a.b", url="http://127.0.0.1:9"):
            pass
