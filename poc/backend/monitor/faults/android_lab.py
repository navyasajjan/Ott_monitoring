"""Our own lab streams for the Android emulator (D-127): a small HTTP server on this PC's loopback that serves the
lab folder (faults/streams.py live_source) and can break it on purpose. The emulator reaches 127.0.0.1 of this PC
as 10.0.2.2, so nothing is open to the network. Nothing here touches a platform (D-35)."""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from monitor.faults.streams import LAB_DIR, LAB_READ_WAIT_S, LAB_TYPES

EMULATOR_HOST = "10.0.2.2"  # the emulator's name for this PC's 127.0.0.1
MODES = ("ok", "block_playlist", "delay_segments")
SEGMENT_DELAY_S = 10  # delay_segments: every segment after the first FIRST_FREE comes this late (a slow CDN)
FIRST_FREE = 3


def read_file(f: Path) -> bytes | None:
    """A lab file, waiting out ffmpeg's playlist swap (temp file + rename); None if it is really gone."""
    for _ in range(10):
        with contextlib.suppress(OSError):
            return f.read_bytes()
        time.sleep(LAB_READ_WAIT_S / 10)
    return None


def _handler(folder: Path, mode: str) -> type[BaseHTTPRequestHandler]:
    served = {"segments": 0}

    class Lab(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (http.server's name)
            try:
                self._answer()
            except ConnectionError:  # the player hung up mid-answer (it moved on, or the check ended): nothing to do
                pass

        def _answer(self) -> None:
            f = folder / self.path.split("?")[0].rsplit("/", 1)[-1]
            if mode == "block_playlist" and f.suffix == ".m3u8":
                return self.send_error(503)  # an origin outage
            if f.suffix == ".ts":
                served["segments"] += 1
                if mode == "delay_segments" and served["segments"] > FIRST_FREE:
                    time.sleep(SEGMENT_DELAY_S)
            body = read_file(f)
            if body is None:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", LAB_TYPES.get(f.suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:  # quiet: the check's own log says what happened
            pass

    return Lab


@contextlib.contextmanager
def serve(mode: str = "ok", folder: Path = LAB_DIR) -> Iterator[str]:
    """Serve the lab folder on 127.0.0.1 (a free port) until the block ends; yields the playlist URL as the
    emulator sees it."""
    if mode not in MODES:
        raise ValueError(f"unknown lab mode {mode!r}")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(folder, mode))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://{EMULATOR_HOST}:{server.server_address[1]}/live.m3u8"
    finally:
        server.shutdown()
        server.server_close()
