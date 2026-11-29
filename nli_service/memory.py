"""This process's memory, with the standard library only (P-10): GET /health reports it, so the 450 MB line can be read
on the host itself. The same reading as backend/evals/memory_probe.py."""

from __future__ import annotations

import os
import sys
from pathlib import Path

MB = 1024 * 1024


def memory_bytes() -> tuple[int, int]:
    """(peak, now): the peak so far and the memory now (the working set on Windows; elsewhere the max resident set, and
    the resident set from /proc where there is one). The kernel updates the max resident set lazily, so it can read a
    little below the resident set now: the peak is then the reading now, never less."""
    if sys.platform == "win32":
        return _windows()
    import resource

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak = int(rss if sys.platform == "darwin" else rss * 1024)
    try:
        pages = int(Path("/proc/self/statm").read_text(encoding="ascii").split()[1])
        now = pages * os.sysconf("SC_PAGE_SIZE")
        return max(peak, now), now
    except (OSError, ValueError, IndexError):
        return peak, peak


def _windows() -> tuple[int, int]:
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]  # Windows only
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    read = kernel.K32GetProcessMemoryInfo
    read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    read.restype = wintypes.BOOL
    if not read(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise OSError(ctypes.get_last_error(), "GetProcessMemoryInfo failed")  # type: ignore[attr-defined,unused-ignore]  # Windows only
    return int(counters.PeakWorkingSetSize), int(counters.WorkingSetSize)


def memory_mb() -> dict[str, float]:
    """The two readings in MB, or none when this platform can't give them."""
    try:
        peak, now = memory_bytes()
    except (OSError, ImportError, AttributeError):
        return {}
    return {"peak_mb": round(peak / MB, 1), "now_mb": round(now / MB, 1)}
