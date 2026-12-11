"""The Android driver of Functional Tests (D-144): one device, one Appium (UiAutomator2) session, plus adb.

It gives the explorer and the test runner what the browser gives them on the web, in the same shapes:
- controls(): what a user can tap now (role, name, in_nav, in_form, card + where it is), read from the screen's layout;
- state(): what the screen shows (its screen, title, text, dialogs, selected tabs, checked boxes, video, controls), the
  keys funtest.actions.fingerprint / outcome use, so "same screen" and "what a tap did" mean the same as on the web;
- act(): tap a control again by its role and name (a content card: the first card of the same list and kind, because
  titles change), scrolling down a little if it is below the screen;
- home(): the app from its start screen (stopped first, so every test starts the same), back(), rotate();
- health(): is the app still in front, did it crash or freeze ("not responding"), its log lines since a moment;
- pictures from UiAutomator2's own JPEG stream (small, scaled; also the dashboard's live view), a screen recording per
  test (adb screenrecord) kept only when the test fails.

An app's screen has no address: it is app://<package>/<screen class>; one screen class can show many screens (a
single-activity app), which the fingerprint (controls, dialogs, selected tabs) tells apart.
Safety: taps only, never types into forms unless a test says so, never clears the app's data or uninstalls it."""

from __future__ import annotations

import contextlib
import re
import subprocess
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from monitor.devices import readings
from monitor.devices.adb import Adb, AdbError, devices
from monitor.devices.appium import APPIUM_URL, AppiumError, Session

SYSTEM_PORT, MJPEG_PORT = 8200, 9200   # + lane: each device its own UiAutomator2 and picture-stream port
SETTLE_S = 1.2                          # after a tap, like the web's SETTLE_MS
LIST_CLASSES = ("RecyclerView", "ListView", "GridView", "ExpandableListView", "ViewPager", "HorizontalScrollView", "ScrollView")
TAB_PARENTS = ("TabLayout", "TabWidget", "BottomNavigationView", "NavigationBarView", "NavigationRailView")
# header / tab bar / bottom menu ids; not AppCompat's action_bar_root, the frame every screen sits in
NAV_IDS = re.compile(r"toolbar|action_?bar(?!_root|_overlay|_activity_content)|bottom_?nav|navigation(?!BarBackground)|tab_?bar|/tabs$", re.I)
# a header (Authorization, Cookie): everything after it; a key=value (token, password ...): the value
SECRET_HEADER = re.compile(r"((?:proxy-)?authorization|set-cookie|cookie)(\s*[:=]\s*).*$", re.I)
SECRET = re.compile(r"(bearer|token|access_token|refresh_token|password|passwd|otp|secret|api[_-]?key|session[_-]?id|sid)([\"'=: ]+)[^\s\"',&]+", re.I)


class DeviceGone(RuntimeError):
    """The device went offline: its lane stops and its remaining tests go to the other devices."""


def _bounds(s: str) -> tuple[int, int, int, int]:
    m = re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", s or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0, 0)  # type: ignore[return-value]


def _short(cls: str) -> str:
    return cls.rsplit(".", 1)[-1]


def _texts(e: ET.Element) -> list[str]:
    """The words inside a control, without those of controls nested in it (a row's own Download button is not part
    of the row's name)."""
    out: list[str] = []

    def walk(x: ET.Element, top: bool) -> None:
        if not top and x.get("clickable") == "true":
            return
        if t := (x.get("text") or x.get("content-desc") or "").strip():
            out.append(t)
        for c in x:
            walk(c, False)
    walk(e, True)
    return out


def _rid(e: ET.Element) -> str:
    return (e.get("resource-id") or "").split("/")[-1]


def _name(e: ET.Element) -> str:
    own = (e.get("text") or e.get("content-desc") or "").strip()
    if own:
        return re.sub(r"\s+", " ", own)[:80]
    inner = _texts(e)[:2]
    if inner:
        return re.sub(r"\s+", " ", " · ".join(inner))[:80]
    return _rid(e).replace("_", " ").strip()[:80]  # a nameless control: its id (e.g. "download button"), flagged by a11y


def parse(xml: str) -> tuple[ET.Element, dict[ET.Element, ET.Element]]:
    root = ET.fromstring(xml.encode("utf-8"))
    return root, {c: p for p in root.iter() for c in p}


def controls_from(xml: str, package: str) -> list[dict[str, Any]]:
    """Every control of the app a user can tap now (the same shape as the web's ACTIONS_JS)."""
    root, parent = parse(xml)
    out: list[dict[str, Any]] = []
    for e in root.iter():
        if (e.get("package") != package or e.get("clickable") != "true" or e.get("enabled") == "false"
                or e.get("displayed") == "false"):
            continue
        x1, y1, x2, y2 = _bounds(e.get("bounds", ""))
        if x2 - x1 < 4 or y2 - y1 < 4:
            continue
        ups, p = [], parent.get(e)
        while p is not None:
            ups.append(p)
            p = parent.get(p)
        cls = _short(e.tag)
        box = parent.get(e)
        in_list = box is not None and any(k in _short(box.tag) for k in LIST_CLASSES) and len(list(box)) >= 3
        if "EditText" in cls:
            role = "input"
        elif "Tab" in cls or any(any(k in _short(u.tag) for k in TAB_PARENTS) for u in ups[:3]):
            role = "tab"
        elif in_list:
            role = "card"
        else:
            role = "button"
        if role == "tab" and e.get("selected") == "true":
            continue  # the tab already open: nothing to try (as on the web)
        if e.get("checked") == "true" and any(k in cls for k in ("RadioButton", "CheckedTextView")):
            continue  # the option already chosen: choosing it again changes nothing
        shape = ""
        if role == "card":  # which kind of item in which list: titles change, the kind does not
            first = next((x for x in e.iter() if x.get("text")), e)
            shape = f"{_rid(box)}|{_rid(e) or _rid(first) or _short(e.tag)}"
        out.append({"role": role, "name": _name(e), "in_nav": role == "tab" or any(NAV_IDS.search(u.get("resource-id") or "") for u in ups),
                    "in_form": role == "input", "in_dialog": False, "card": role == "card", "to": shape,
                    "bounds": [x1, y1, x2, y2], "image": "Image" in cls or (not _texts(e) and any("Image" in _short(x.tag) for x in e.iter())),
                    "named": bool((e.get("text") or e.get("content-desc") or "").strip() or _texts(e))})
    return [c for c in out if c["name"]]


def state_from(xml: str, package: str, screen: str, size: tuple[int, int] = (0, 0)) -> dict[str, Any]:
    """What the screen shows (the keys actions.fingerprint / outcome read). screen: the screen class (activity);
    size: the device screen (w, h): an app window clearly smaller than it is a dialog."""
    root, _ = parse(xml)
    mine = [e for e in root.iter() if e.get("package") == package and e.get("displayed") != "false"]
    texts = [t for e in mine if (t := (e.get("text") or "").strip())]
    bar = next((e for e in mine if NAV_IDS.search(e.get("resource-id") or "")), None)
    title = next((t for t in (_texts(bar) if bar is not None else [])), texts[0] if texts else "")
    w, h = size
    dialog = 0
    if w and h:
        for c in root:  # the top-level windows of the app
            x1, y1, x2, y2 = _bounds(c.get("bounds", ""))
            if c.get("package") == package and (x1 > 4 or x2 < w - 4 or (y2 - y1) < 0.6 * h):  # not edge to edge
                dialog += 1
    ctl = controls_from(xml, package)
    return {"url": f"app://{package}/{screen}", "title": title[:120], "text": "\n".join(texts)[:6000],
            "links": sum(1 for c in ctl if c["card"]), "expanded": "", "hidden": 0, "dialogs": dialog,
            "selected": "|".join(sorted(_name(e) for e in mine if e.get("selected") == "true"))[:400],
            "selects": "|".join(sorted(_name(e) for e in mine if e.get("checked") == "true"))[:400],
            "videos": ",".join(_short(e.tag) for e in mine if _short(e.tag) in ("SurfaceView", "TextureView")),
            "controls": sorted({c["name"] for c in ctl if not c["card"]})[:80], "_controls": ctl}


def front_package(xml: str) -> str:
    """The package of the top window in a layout ('' if none)."""
    root, _ = parse(xml)
    return next((c.get("package") or "" for c in root if c.get("package")), "")


def screen_class(activity: str, package: str) -> str:
    """.PlayerActivity / com.app.ui.PlayerActivity -> PlayerActivity (the screen's class, no package)."""
    a = activity.strip()
    if a.startswith(package + "."):
        a = a[len(package):]
    return a.lstrip(".").rsplit(".", 1)[-1] or "App"


def redact(line: str) -> str:
    """App logs can carry tokens or cookies: never keep them (CLAUDE.md 8)."""
    line = SECRET_HEADER.sub(lambda m: f"{m.group(1)}{m.group(2)}[hidden]", line)
    return SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}[hidden]", line)


class Frames(threading.Thread):
    """Reads UiAutomator2's JPEG picture stream and keeps the newest frame (pictures, live view)."""

    def __init__(self, port: int, live: Path | None) -> None:
        super().__init__(daemon=True)
        self.port, self.live, self.jpeg, self.at, self.stop = port, live, b"", 0.0, threading.Event()

    def run(self) -> None:
        last_write = 0.0
        while not self.stop.is_set():
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}", timeout=10) as r:
                    buf = b""
                    while not self.stop.is_set():
                        chunk = r.read(16384)
                        if not chunk:
                            break
                        buf += chunk
                        a = buf.find(b"\xff\xd8")
                        b = buf.find(b"\xff\xd9", a + 2) if a >= 0 else -1
                        if a >= 0 and b > a:
                            self.jpeg, self.at, buf = buf[a:b + 2], time.time(), buf[b + 2:]
                            if self.live and time.time() - last_write > 0.5:
                                last_write = time.time()
                                tmp = self.live.with_suffix(".tmp")
                                tmp.write_bytes(self.jpeg)
                                try:
                                    tmp.replace(self.live)
                                except OSError:  # Windows: the API is reading it right now
                                    pass
            except Exception:  # noqa: BLE001  # the stream restarts with the session: try again shortly
                time.sleep(1)


SPLASH_MAX_S = 30  # aha: logo ~15 s on a cold emulator before its home page has anything to tap

class Droid:
    def __init__(self, p: dict[str, Any], serial: str, lane: int = 1, live: Path | None = None) -> None:
        self.p, self.serial, self.lane, self.live = p, serial, lane, live
        self.pkg, self.seen = p["package"], ""  # seen: the layout act() last waited for
        self.adb = Adb(serial)
        self.s: Session | None = None
        self.frames: Frames | None = None
        self.rec: subprocess.Popen[bytes] | None = None
        self.launch = p.get("activity") or ""
        self.density = 160
        self.dims = (0, 0)
        self.rec_file = ""

    # ---- session ------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self.serial not in devices():
            raise DeviceGone(f"{self.serial} is not connected")
        if not self.launch:  # the app's start screen, from the device's own package manager
            out = self.adb.shell("cmd", "package", "resolve-activity", "--brief", self.pkg).strip().splitlines()
            if not out or "/" not in out[-1]:
                raise AppiumError(f"{self.pkg} is not installed on {self.serial}")
            self.launch = out[-1].split("/", 1)[1]
        m = re.search(r"(\d+)", self.adb.shell("wm", "density"))
        self.density = int(m.group(1)) if m else 160
        self.dims = self.size()
        self.s = Session(self.serial, self.pkg, self.launch, url=self.p.get("appium_url") or APPIUM_URL,
                         extra={"appium:systemPort": SYSTEM_PORT + self.lane, "appium:mjpegServerPort": MJPEG_PORT + self.lane})
        self.s.__enter__()
        # small pictures; and do not wait for an idle screen (a playing video is never idle) before reading it
        self.s.settings({"mjpegScalingFactor": 40, "mjpegServerScreenshotQuality": 55, "mjpegServerFramerate": 4, "waitForIdleTimeout": 300})
        self.frames = Frames(MJPEG_PORT + self.lane, self.live)
        self.frames.start()

    def stop(self) -> None:
        self.record_stop(None)
        if self.frames:
            self.frames.stop.set()
        if self.s:
            self.s.__exit__()
            self.s = None

    def restart(self) -> None:
        """Recovery: a new session (the old one broke); DeviceGone if the device itself is gone."""
        self.stop()
        self.start()

    @property
    def alive(self) -> bool:
        return self.s is not None

    # ---- reading the screen ---------------------------------------------------------------------------------------
    def xml(self) -> str:
        assert self.s is not None
        return self.s.source()

    def screen(self) -> str:
        assert self.s is not None
        return screen_class(self.s.activity(), self.pkg)

    def state(self) -> dict[str, Any]:
        return state_from(self.xml(), self.pkg, self.screen(), self.dims)

    def settle(self, max_s: float = 6.0) -> str:
        """Wait until the screen stops changing (two equal layouts in a row), at most max_s; returns the last layout read."""
        end, last = time.time() + max_s, ""
        while True:
            raw = self.xml()
            now = re.sub(r'text="[^"]*\d[^"]*"', "", raw)  # a ticking clock or position is not "still changing"
            if now == last or time.time() > end:
                return raw
            last = now
            time.sleep(0.4)

    def foreground(self) -> str:
        """The package of the window in front now, from the screen layout (a dialog counts as its app; a crash
        message as "android"); '' if the screen cannot be read (asked again: a screen change can leave nothing for a
        moment)."""
        for _ in range(4):
            with contextlib.suppress(Exception):
                if pkg := front_package(self.xml()):
                    return pkg
            time.sleep(0.5)
        return ""

    # ---- doing --------------------------------------------------------------------------------------------------
    def home(self) -> float:
        """Stop the app and start it on its start screen; returns how long Android says the start took (s)."""
        self.adb.shell("am", "force-stop", self.pkg)
        out = self.adb.shell("am", "start", "-W", "-n", f"{self.pkg}/{self.launch}", timeout=60)
        m = re.search(r"TotalTime: (\d+)", out)
        end = time.time() + SPLASH_MAX_S
        while not controls_from(self.settle(), self.pkg) and time.time() < end:
            time.sleep(0.5)  # a splash screen (a still logo, nothing to tap) is not the start screen yet
        return int(m.group(1)) / 1000 if m else 0.0

    def find(self, a: dict[str, Any], scrolls: int = 3) -> dict[str, Any]:
        for i in range(scrolls + 1):
            ctl = controls_from(self.xml(), self.pkg)
            if a["role"] == "card":
                hit = next((c for c in ctl if c["card"] and c["to"] == a["to"]), None)
            else:
                hit = next((c for c in ctl if c["role"] == a["role"] and c["name"] == a["name"]), None) or \
                    next((c for c in ctl if c["name"] == a["name"]), None)
            if hit:
                return hit
            if i < scrolls:  # it may be further down the list
                w, h = self.size()
                self.adb.shell("input", "swipe", str(w // 2), str(int(h * 0.75)), str(w // 2), str(int(h * 0.35)), "300")
                time.sleep(0.6)
        what = f"a content card of the kind seen in Discover ({a['to']})" if a["role"] == "card" else f"\"{a['name']}\" ({a['role']})"
        raise LookupError(f"{what} is not on the screen")

    def act(self, a: dict[str, Any]) -> None:
        if a["role"] == "key":
            self.key(a["name"])
            return
        c = self.find(a)
        x1, y1, x2, y2 = c["bounds"]
        self.adb.shell("input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
        time.sleep(SETTLE_S)
        self.seen = self.settle(4)

    def after(self) -> tuple[str, dict[str, Any] | None]:
        """Which app is in front after act() and, if it is ours, its state, both from the layout act() waited for:
        each layout read takes 1-2 s and a player's controls hide again after ~5 s, so reading again would miss them."""
        xml, self.seen = self.seen, ""
        front = front_package(xml) if xml else ""
        if not front:  # the screen was changing hands: ask again
            front = self.foreground()
            return front, self.state() if front == self.pkg else None
        return front, state_from(xml, self.pkg, self.screen(), self.dims) if front == self.pkg else None

    def type(self, text: str) -> None:
        """Type into the field that has the focus (spaces as %s, the way adb input wants them)."""
        self.adb.shell("input", "text", re.sub(r"[^\w.@ -]", "", text).replace(" ", "%s"))

    KEYS = {"back": "4", "enter": "66", "play": "126", "pause": "127", "home": "3", "search": "84"}

    def key(self, name: str) -> None:
        self.adb.shell("input", "keyevent", self.KEYS[name.lower()])
        time.sleep(SETTLE_S)

    def back(self) -> None:
        self.key("back")
        self.settle(4)

    def rotate(self, landscape: bool) -> None:
        assert self.s is not None
        self.s._call("POST", f"/session/{self.s.sid}/orientation", {"orientation": "LANDSCAPE" if landscape else "PORTRAIT"})
        time.sleep(SETTLE_S)

    def size(self) -> tuple[int, int]:
        m = re.search(r"(\d+)x(\d+)", self.adb.shell("wm", "size").splitlines()[-1])
        return (int(m.group(1)), int(m.group(2))) if m else (1080, 1920)

    def dp(self, px: int) -> float:
        return px * 160 / self.density

    # ---- playback (the monitor's own reading of Android's media session, D-127) ------------------------------------
    def playback(self) -> tuple[int | None, float]:
        st = readings.session_state(self.adb.shell("dumpsys", "media_session"), self.pkg)
        return (st["state"], readings.position_s(st, self.adb.uptime_ms())) if st else (None, 0.0)

    # ---- evidence -----------------------------------------------------------------------------------------------
    def picture(self, path: Path, fresh_after: float | None = None) -> None:
        """A small JPEG of the screen now (from the picture stream); a full-size PNG from adb if the stream is down."""
        t = fresh_after if fresh_after is not None else time.time()
        end = time.time() + 1.5
        while self.frames and self.frames.at < t and time.time() < end:
            time.sleep(0.05)
        if self.frames and self.frames.jpeg and self.frames.at >= t - 0.3:
            path.write_bytes(self.frames.jpeg)
        else:
            self.adb.screenshot(path)

    def mark(self) -> str:
        """The device clock now, the way logcat -T reads it."""
        return self.adb.shell("date", "+%m-%d %H:%M:%S.000").strip()

    def logs(self, since: str, limit: int = 400) -> list[str]:
        """The app's own log lines since `since` (its process ids), crashes and freezes included, secrets hidden."""
        pids = set(self.adb.shell("pidof", self.pkg).split()) if self.pkg else set()
        out = self.adb.shell("logcat", "-d", "-b", "main,crash,system", "-v", "threadtime", "-T", since, timeout=30).splitlines()
        keep = [ln for ln in out if (len(f := ln.split()) > 3 and f[2] in pids) or self.pkg in ln]
        return [redact(ln)[:400] for ln in keep[-limit:]]

    def health(self, since: str) -> list[str]:
        """This app's crashes and freezes since `since` ([] when healthy). A crash report names the process on the line
        after "FATAL EXCEPTION" ("Process: <package>"); a freeze is "ANR in <package>". Other apps' crashes and our
        own app restarts (force-stop) do not count."""
        out = self.adb.shell("logcat", "-d", "-b", "crash,system", "-v", "brief", "-T", since, timeout=30).splitlines()
        bad: list[str] = []
        for i, ln in enumerate(out):
            if f"Process: {self.pkg}," in ln:
                bad += out[i:i + 3]  # the process line, then the exception and where it happened
            elif f"ANR in {self.pkg}" in ln:
                bad += out[i:i + 2]
        return [redact(ln.strip())[:300] for ln in bad[:10]]

    def record_start(self, name: str) -> None:
        """A screen recording of this test (stops by itself after 170 s; Android caps it at 180 s)."""
        self.record_stop(None)
        self.rec_file = f"/sdcard/ft-{self.lane}-{name}.mp4"
        w, h = self.size()
        size = f"{(w // 2) // 2 * 2}x{(h // 2) // 2 * 2}"
        self.rec = subprocess.Popen([self.adb.exe, "-s", self.serial, "shell", "screenrecord", "--time-limit", "170", "--size", size,
                                     "--bit-rate", "1500000", self.rec_file], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def record_stop(self, keep: Path | None) -> Path | None:
        """Stop the recording; keep it at `keep` (an .mp4) or throw it away."""
        if not self.rec:
            return None
        rec, self.rec = self.rec, None
        try:
            self.adb.shell("pkill", "-2", "screenrecord")  # SIGINT: screenrecord finishes the file properly
        except AdbError:
            pass
        try:
            rec.wait(timeout=8)
        except subprocess.TimeoutExpired:
            rec.kill()
        time.sleep(0.5)
        got = None
        try:
            if keep is not None:
                self.adb.pull(self.rec_file, keep)
                got = keep if keep.is_file() and keep.stat().st_size > 0 else None
        except AdbError:
            got = None
        try:
            self.adb.shell("rm", "-f", self.rec_file)
        except AdbError:
            pass
        return got


def online(p: dict[str, Any]) -> list[str]:
    """The devices this platform may use now: its listed serials (or every one adb sees), emulators only unless the
    platform allows real phones."""
    try:
        seen = devices()
    except AdbError:
        return []
    want = [s for s in (p.get("devices") or seen) if s in seen]
    return want if p.get("real_devices") else [s for s in want if s.startswith("emulator-")]
