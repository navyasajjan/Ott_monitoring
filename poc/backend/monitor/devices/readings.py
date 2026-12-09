"""Turn Android's own reports into the 1 s samples decide() already reads (D-127). Pure: text in, dicts out, unit
tested with real dumpsys output (tests/test_android_readings.py).

Web sample field <- Android source
  t        playback position, s    <- media session PlaybackState position (+ time since it was updated, while playing)
  paused   player paused           <- PlaybackState PAUSED(2) / STOPPED(1)
  ended    playback ended          <- PlaybackState STOPPED(1) after it played
  err      player error            <- PlaybackState ERROR(7), with its message
  rs       ready state 0-4         <- 4 playing/paused, 2 buffering, 0 none (same meaning as HTMLMediaElement)
  pf       frames shown so far     <- SurfaceFlinger frame times of the video layer (works on DRM: no pixels read)
"""

from __future__ import annotations

import re
from typing import Any

# android.media.session.PlaybackState numbers
STOPPED, PAUSED, PLAYING, BUFFERING, ERROR = 1, 2, 3, 6, 7

_STATE = re.compile(
    r"state=PlaybackState \{state=(?:[A-Z_]+\()?(\d+)\)?, position=(-?\d+), buffered position=(-?\d+), "
    r"speed=([\d.]+), updated=(\d+).*?error=(.*?)\}")


def session_state(dump: str, package: str) -> dict[str, Any] | None:
    """The newest PlaybackState of `package` in `dumpsys media_session`, or None if the app has no session yet."""
    best = None
    for start in re.finditer(rf"^\s*package={re.escape(package)}\s*$", dump, re.M):  # one per session of the app
        nxt = re.search(r"^\s*package=", dump[start.end():], re.M)
        block = dump[start.end(): start.end() + nxt.start()] if nxt else dump[start.end():]
        if m := _STATE.search(block):
            st = {"state": int(m[1]), "position_ms": int(m[2]), "buffered_ms": int(m[3]), "speed": float(m[4]),
                  "updated_ms": int(m[5]), "error": None if m[6].strip() in ("null", "") else m[6].strip()}
            if best is None or st["updated_ms"] > best["updated_ms"]:
                best = st
    return best


def position_s(st: dict[str, Any], now_ms: int) -> float:
    """Playback position now: the reported one, moved on by the time since it was reported while playing
    (players report position only when something changes)."""
    pos = st["position_ms"]
    if st["state"] == PLAYING and now_ms > st["updated_ms"]:
        pos += (now_ms - st["updated_ms"]) * st["speed"]
    return round(max(pos, 0) / 1000, 3)


def frame_times(latency: str) -> list[int]:
    """Present times (ns) from `dumpsys SurfaceFlinger --latency <layer>`: line 1 is the refresh period, then one
    line per frame `desired actual ready`; 0 or INT64_MAX means not yet presented."""
    out = []
    for line in latency.splitlines()[1:]:
        cols = line.split()
        if len(cols) == 3 and cols[1].isdigit() and 0 < int(cols[1]) < 2**63 - 1:
            out.append(int(cols[1]))
    return out


def video_layer(layers: str, package: str) -> str | None:
    """Name of the layer that receives the app's video frames, from `dumpsys SurfaceFlinger --list`, exactly as
    `--latency` wants it. Android 14+ prints `RequestedLayerState{<name> parentId=...}` and the frames arrive on the
    SurfaceView's `(BLAST)` child, named with its `#id` (seen on Android 17, 2026-12-09); older versions print the
    bare SurfaceView name. The Background helper layer never has frames."""
    names = []
    for line in layers.splitlines():
        m = re.match(r"\s*RequestedLayerState\{(.+?) parentId=", line)
        name = (m[1] if m else line).strip()
        if "SurfaceView" in name and package in name and not name.startswith("Background"):
            names.append(name)
    blast = [n for n in names if "(BLAST)" in n]
    return (blast or names or [None])[-1]


class FrameCounter:
    """Counts frames shown, across reads of SurfaceFlinger's rolling list of the last ~128 frame times."""

    def __init__(self) -> None:
        self.total, self.newest, self.first = 0, 0, 0

    def add(self, times: list[int]) -> int:
        fresh = [t for t in times if t > self.newest]
        if fresh:
            self.total += len(fresh)
            self.first = self.first or min(fresh)
            self.newest = max(fresh)
        return self.total

    @property
    def clock_s(self) -> float | None:
        """Seconds from the first frame shown to the newest one: a playback clock for apps without a media
        session. It stops when frames stop, so a stall and a freeze both read as BUFFERING there."""
        return round((self.newest - self.first) / 1e9, 3) if self.total else None


def sample(ts: float, st: dict[str, Any] | None, now_ms: int, frames: int | None, played: bool,
           frame_clock: float | None = None) -> dict[str, Any]:
    """One 1 s sample in the web shape (see the module doc). `played`: the player has been PLAYING before, so a later
    STOPPED means the stream ended rather than never started. Without a media session the clock comes from the frames
    (`frame_clock`, FrameCounter.clock_s); with neither there is no video yet: {"ts"} alone, as on web."""
    if st is None:
        if frame_clock is None:
            return {"ts": ts}
        return {"ts": ts, "t": frame_clock, "paused": False, "ended": False, "rs": 4, "err": None, "frames": None,
                "pf": frames, "seek_end": None, "state": None, "clock": "frames"}
    s = st["state"]
    # a live stream reports position -1 (unknown) at speed 0 (Media3, seen 2026-12-09): then the frames are the clock
    live_unknown = st["position_ms"] < 0
    t = (frame_clock or 0.0) if live_unknown else position_s(st, now_ms)
    return {
        **({"clock": "frames"} if live_unknown else {}),
        "ts": ts, "t": t, "paused": s in (PAUSED, STOPPED) and not (s == STOPPED and played),
        "ended": s == STOPPED and played, "rs": 4 if s in (PLAYING, PAUSED) else 2 if s == BUFFERING else 0,
        "err": f"PLAYER_ERROR_{st['error'] or 'UNKNOWN'}"[:120] if s == ERROR else None,
        "frames": None, "pf": frames, "seek_end": None, "state": s,
    }


def video_rect(dump: str, layer: str) -> dict[str, int] | None:
    """Where the video layer is on screen, from the full `dumpsys SurfaceFlinger`: `Layer [n] <name>` then
    `bounds={left,top,bottom,right}` (Android 17, 2026-12-09). Black and freeze are judged inside it only, as on web,
    so the app's own controls or text over the rest of the screen never hide a black picture. None if not found."""
    m = re.search(rf"Layer \[\d+\] {re.escape(layer)}\s*\n(?:.*\n){{0,3}}?\s*bounds=\{{(-?\d+),(-?\d+),(-?\d+),(-?\d+)\}}", dump)
    if not m:
        return None
    left, top, bottom, right = (int(v) for v in m.groups())
    return {"x": left, "y": top, "w": right - left, "h": bottom - top} if right > left and bottom > top else None
