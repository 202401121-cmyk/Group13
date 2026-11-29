"""The memory /health reports (P-10), on this platform and, with fakes, on the others."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import memory


def test_this_process_reports_a_peak_at_least_its_memory_now() -> None:
    found = memory.memory_mb()
    assert found["peak_mb"] >= found["now_mb"] > 0


def _linux(monkeypatch: pytest.MonkeyPatch, platform: str, maxrss: int) -> None:
    fake = ModuleType("resource")
    fake.RUSAGE_SELF = 0  # type: ignore[attr-defined]
    fake.getrusage = lambda _: SimpleNamespace(ru_maxrss=maxrss)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "resource", fake)
    monkeypatch.setattr(memory.sys, "platform", platform)
    monkeypatch.setattr(memory.os, "sysconf", lambda _: 4096, raising=False)


def test_on_linux_the_peak_is_the_max_resident_set_and_now_comes_from_proc(monkeypatch: pytest.MonkeyPatch) -> None:
    _linux(monkeypatch, "linux", 400 * 1024)  # kilobytes on Linux
    monkeypatch.setattr(Path, "read_text", lambda self, encoding="": "999 25600 0")
    assert memory.memory_bytes() == (400 * 1024 * 1024, 25600 * 4096)


def test_on_linux_a_max_resident_set_that_lags_behind_now_is_raised_to_now(monkeypatch: pytest.MonkeyPatch) -> None:
    _linux(monkeypatch, "linux", 77 * 1024)  # the kernel updates the max resident set lazily (CI read 77.7 < 77.8 MB)
    monkeypatch.setattr(Path, "read_text", lambda self, encoding="": "999 19968 0")  # 78 MB resident now
    assert memory.memory_bytes() == (19968 * 4096, 19968 * 4096)


def test_on_macos_the_peak_is_in_bytes_and_without_proc_now_is_the_peak(monkeypatch: pytest.MonkeyPatch) -> None:
    _linux(monkeypatch, "darwin", 5_000_000)

    def missing(self: Path, encoding: str = "") -> str:
        raise OSError("no /proc")

    monkeypatch.setattr(Path, "read_text", missing)
    assert memory.memory_bytes() == (5_000_000, 5_000_000)


def test_a_platform_that_cannot_say_gives_no_readings(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> tuple[int, int]:
        raise OSError("no counters")

    monkeypatch.setattr(memory, "memory_bytes", broken)
    assert memory.memory_mb() == {}


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows counters")
def test_windows_counters_that_cannot_be_read_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes

    class Kernel:
        class GetCurrentProcess:
            restype = None

            def __new__(cls) -> int:  # type: ignore[misc]
                return 0

        class K32GetProcessMemoryInfo:
            argtypes: list[object] = []  # noqa: RUF012
            restype = None

            def __new__(cls, *_: object) -> int:  # type: ignore[misc]
                return 0

    monkeypatch.setattr(ctypes, "WinDLL", lambda *_, **__: Kernel)
    with pytest.raises(OSError, match="GetProcessMemoryInfo failed"):
        memory.memory_bytes()
