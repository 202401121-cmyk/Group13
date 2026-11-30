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
