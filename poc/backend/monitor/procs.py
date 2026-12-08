"""Who owns a lock or a runner (D-73): a process is named by its id AND its start time, so a process id reused by
an unrelated program after a crash or reboot never matches. Standard library only (ctypes on Windows, /proc on
Linux). Used to free a stale lock only when its owner has ended, and to end only our own orphaned runner."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


def ident(pid: int) -> str | None:
    """The start time of a running process as an opaque string; None if it is not running."""
    if pid <= 0:
        return None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION: reads, never changes it
        if not h:
            return None
        try:
            code = wintypes.DWORD()
            if not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:  # 259 = STILL_ACTIVE
                return None
            t = [wintypes.FILETIME() for _ in range(4)]
            if not k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
                return None
            return str((t[0].dwHighDateTime << 32) | t[0].dwLowDateTime)
        finally:
            k.CloseHandle(h)
    try:  # Linux: field 22 of /proc/<pid>/stat is the start time; a zombie has ended
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return None if fields[0] == "Z" else fields[19]
    except (OSError, IndexError):
        return None


def me() -> str:
    """This process, as written into a lock or a runner file: '<pid> <start time>'."""
    return f"{os.getpid()} {ident(os.getpid())}"


def running(owner: str) -> bool | None:
    """True if the process named by '<pid> <start time>' still runs, False if it ended; None if `owner` is not
    in that form (an old empty lock: the caller falls back to its age)."""
    try:
        pid, start = owner.split()
        return ident(int(pid)) == start
    except ValueError:
        return None


def kill_tree(pid: int) -> None:
    """End this process and its children (check.py's Chrome too), nothing else."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)
    else:
        try:
            os.killpg(pid, 15)  # the runner was started in its own session: its group is only its tree
        except ProcessLookupError:
            pass
