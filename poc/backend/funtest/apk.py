"""An app's APK (D-144): what it is (package, version, start screen, permissions, Android versions) read with the
Android SDK's aapt2, and installing it on a device with adb. Nothing here opens the app."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path
from typing import Any

from monitor.devices.adb import Adb, AdbError, adb_path


def aapt2() -> str:
    """aapt2 from the newest build-tools next to adb (the Android SDK)."""
    sdk = Path(adb_path()).parent.parent
    found = sorted((sdk / "build-tools").glob("*/aapt2*"), key=lambda f: [int(x) if x.isdigit() else 0 for x in re.split(r"[.-]", f.parent.name)])
    if not found:
        raise AdbError("aapt2 not found: install an Android SDK build-tools package")
    return str(found[-1])


def parse_badging(text: str) -> dict[str, Any]:
    """aapt2 dump badging -> the facts the dashboard shows."""
    one = lambda pat: (m.group(1) if (m := re.search(pat, text, re.M)) else "")  # noqa: E731
    return {"package": one(r"^package: name='([^']+)'"), "version_code": one(r"versionCode='([^']*)'"),
            "version_name": one(r"versionName='([^']*)'"), "label": one(r"^application-label:'([^']*)'"),
            "launch_activity": one(r"^launchable-activity: name='([^']+)'"), "min_sdk": one(r"^(?:minSdkVersion|sdkVersion):'(\d+)'"),
            "target_sdk": one(r"^targetSdkVersion:'(\d+)'"),
            "permissions": sorted(set(re.findall(r"^uses-permission: name='([^']+)'", text, re.M))),
            "abis": (one(r"^native-code: (.*)$").replace("'", "").split() or ["any"]),
            "leanback": "android.software.leanback" in text}  # an Android TV app


def analyse(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.suffix.lower() != ".apk":
        raise ValueError(f"not an APK file: {path}")
    out = subprocess.run([aapt2(), "dump", "badging", str(path)], capture_output=True, text=True, timeout=120)
    if out.returncode != 0 or "package: name=" not in out.stdout:
        raise ValueError(f"aapt2 could not read {path.name}: {out.stderr.strip()[:200]}")
    facts = parse_badging(out.stdout)
    if not facts["launch_activity"]:  # an activity-alias starts the app (badging does not list those): read the manifest
        tree = subprocess.run([aapt2(), "dump", "xmltree", "--file", "AndroidManifest.xml", str(path)], capture_output=True, text=True, timeout=120).stdout
        facts["launch_activity"] = launcher_from_manifest(tree)
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return {**facts, "sha256": h.hexdigest(), "size_mb": round(path.stat().st_size / 1e6, 1), "file": path.name}


def launcher_from_manifest(tree: str, category: str = "LAUNCHER") -> str:
    """The activity (or activity-alias) whose intent filter has category LAUNCHER (a TV app: LEANBACK_LAUNCHER), from
    aapt2 dump xmltree."""
    blocks = re.split(r"\n\s*E: (?=activity(?:-alias)?\b)", tree)
    for b in blocks[1:]:
        b = re.split(r"\n\s*E: (?:activity|service|receiver|provider)\b", b)[0]
        if f"android.intent.category.{category}\"" not in b or re.search(r"android:enabled\([^)]*\)=false", b):
            continue  # not a start screen, or a switched-off alternative (apps swap icons this way)
        if m := re.search(r'A: \S*android:name\([^)]*\)="([^"]+)"', b):
            return m.group(1)
    return launcher_from_manifest(tree, "LEANBACK_LAUNCHER") if category == "LAUNCHER" else ""


def installed_version(serial: str, package: str) -> str | None:
    """versionName of the package on the device, None if it is not installed."""
    out = Adb(serial).shell("dumpsys", "package", package)
    m = re.search(r"versionName=(\S+)", out)
    return m.group(1) if m else None


def is_emulator(serial: str) -> bool:
    return serial.startswith("emulator-") or Adb(serial).shell("getprop", "ro.kernel.qemu").strip() == "1"


def uninstall(serial: str, package: str) -> None:
    """Remove the app and its data (login included) from the device; a person asks for it on the dashboard."""
    Adb(serial).run("uninstall", package, timeout=120)


def install(serial: str, path: Path) -> str:
    """Install or update (keeps the app's data and login: -r); returns the installed versionName. -g grants the app's
    permissions up front: Android's own "Allow ... notifications?" popup belongs to another app and stops Discover."""
    Adb(serial).run("install", "-r", "-g", str(path), timeout=300)
    pkg = analyse(path)["package"]
    return installed_version(serial, pkg) or "?"
