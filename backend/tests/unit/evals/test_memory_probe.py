"""evals/memory_probe.py: a process's memory from the standard library alone. On Windows it reads the working set
through kernel32 (S6-10 removed the type: ignores there: mypy checks that block for Windows only)."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from evals.memory_probe import memory_bytes

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="kernel32 is Windows's")


@windows_only
def test_on_windows_the_peak_and_the_working_set_come_from_kernel32() -> None:
    peak, now = memory_bytes()
    assert peak >= now > 0


class _Call:
    """A kernel32 function: its types can be set, and it answers `answer`."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.argtypes: Any = None
        self.restype: Any = None

    def __call__(self, *_: Any) -> Any:
        return self.answer


class _Kernel:
    def __init__(self) -> None:
        self.GetCurrentProcess = _Call(-1)
        self.K32GetProcessMemoryInfo = _Call(0)  # the read fails


@windows_only
def test_on_windows_a_failed_read_raises_with_the_systems_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes

    monkeypatch.setattr(ctypes, "WinDLL", lambda *_, **__: _Kernel())
    with pytest.raises(OSError, match="GetProcessMemoryInfo failed"):
        memory_bytes()


class _Reads(_Call):
    """kernel32's K32GetProcessMemoryInfo that fills in the counters it is given and succeeds."""

    def __call__(self, _process: Any, counters: Any, _size: Any) -> Any:
        counters._obj.PeakWorkingSetSize = 300 * 1024 * 1024
        counters._obj.WorkingSetSize = 200 * 1024 * 1024
        return 1


class _ReadingKernel(_Kernel):
    def __init__(self) -> None:
        super().__init__()
        self.K32GetProcessMemoryInfo = _Reads(1)


def _as_windows(monkeypatch: pytest.MonkeyPatch, kernel: _Kernel) -> None:
    """The Windows branch on any platform: sys.platform says win32 and kernel32 is a fake (CI measures on Linux)."""
    import ctypes

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_, **__: kernel, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)


def test_the_windows_branch_reads_the_peak_and_the_working_set(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_windows(monkeypatch, _ReadingKernel())
    assert memory_bytes() == (300 * 1024 * 1024, 200 * 1024 * 1024)


def test_the_windows_branch_raises_when_the_read_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_windows(monkeypatch, _Kernel())
    with pytest.raises(OSError, match="GetProcessMemoryInfo failed"):
        memory_bytes()
