"""Daily log files (D-120): what a long-running program prints also goes to runs/logs/<name>-YYYY-MM-DD.log, a new
file each day, so a crash at 3 a.m. leaves a record. Old files are removed by monitor/cleanup.py (LOG_DAYS)."""

from __future__ import annotations

import sys
import time
from typing import Any, TextIO

from monitor import config


class Daily:
    def __init__(self, name: str, screen: TextIO) -> None:
        self.name, self.screen = name, screen

    def path(self) -> Any:
        return config.RUNS / "logs" / f"{self.name}-{time.strftime('%Y-%m-%d')}.log"

    def write(self, text: str) -> int:
        self.screen.write(text)
        try:
            p = self.path()
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as f:
                f.write(text)
        except OSError:  # a full or locked disk must never stop the program
            pass
        return len(text)

    def flush(self) -> None:
        self.screen.flush()

    def __getattr__(self, attr: str) -> Any:  # isatty, encoding, reconfigure ... as the screen has them
        return getattr(self.screen, attr)


def tee(name: str) -> None:
    """Send this program's prints and errors to the screen and to today's log file."""
    sys.stdout = Daily(name, sys.stdout)  # type: ignore[assignment]
    sys.stderr = Daily(name, sys.stderr)  # type: ignore[assignment]
