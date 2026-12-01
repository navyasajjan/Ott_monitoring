"""Launcher: `python convert.py` (dry run) or `--apply` (backup, then copy packages and pipelines into monitors). Code in monitor/convert.py."""

from monitor.convert import main

if __name__ == "__main__":
    main()
