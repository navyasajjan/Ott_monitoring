"""A thin wrapper around adb (Android Debug Bridge) for one device. No state beyond the serial; every call has a
timeout so a hung emulator never hangs the worker."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path

TIMEOUT_S = 30


class AdbError(RuntimeError):
    """adb is missing, the device is gone, or a command failed."""


def adb_path() -> str:
    """adb from ANDROID_HOME / ANDROID_SDK_ROOT, else Android Studio's default SDK, else PATH."""
    roots = [os.getenv("ANDROID_HOME"), os.getenv("ANDROID_SDK_ROOT")]
    if os.getenv("LOCALAPPDATA"):  # Windows: Android Studio's default SDK folder
        roots.append(str(Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk"))
    for root in filter(None, roots):
        for name in ("adb.exe", "adb"):
            if (p := Path(root) / "platform-tools" / name).exists():
                return str(p)
    if found := shutil.which("adb"):
        return found
    raise AdbError("adb not found: install Android platform-tools or set ANDROID_HOME")


def devices() -> list[str]:
    """Serials of the devices adb sees as ready (`device` state; offline / unauthorized ones are left out)."""
    out = subprocess.run([adb_path(), "devices"], capture_output=True, text=True, timeout=TIMEOUT_S).stdout
    return [cols[0] for line in out.splitlines()[1:] if len(cols := line.split()) == 2 and cols[1] == "device"]


class Adb:
    """adb commands for one device serial, e.g. emulator-5554."""

    def __init__(self, serial: str) -> None:
        self.serial, self.exe = serial, adb_path()

    def run(self, *args: str, timeout: float = TIMEOUT_S) -> bytes:
        try:
            done = subprocess.run([self.exe, "-s", self.serial, *args], capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            raise AdbError(f"adb {args[0]} timed out after {timeout:.0f} s on {self.serial}") from e
        if done.returncode != 0:
            raise AdbError(f"adb {args[0]} failed on {self.serial}: {done.stderr.decode(errors='replace').strip()[:200]}")
        return done.stdout

    def shell(self, *args: str, timeout: float = TIMEOUT_S) -> str:
        """Run a command on the device. Every argument is quoted: the device's shell would otherwise split a value
        with spaces or brackets (a layer name, a stream URL with &)."""
        cmd = " ".join(shlex.quote(a) for a in args)
        return self.run("shell", cmd, timeout=timeout).decode("utf-8", "replace")

    def screenshot(self, path: Path) -> None:
        path.write_bytes(self.run("exec-out", "screencap", "-p"))

    def pull(self, remote: str, local: Path, timeout: float = 120) -> None:
        self.run("pull", remote, str(local), timeout=timeout)

    def uptime_ms(self) -> int:
        """Milliseconds since the device booted: the clock media session times are written in."""
        return int(float(self.shell("cat", "/proc/uptime").split()[0]) * 1000)
