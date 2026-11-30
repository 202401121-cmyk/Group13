"""The coverage gates' script (scripts/check_coverage.py): files outside app/ are skipped, unreadable data is a clear
failure, and running the module exits with main's code."""

from __future__ import annotations

import io
import runpy
import sys
from pathlib import Path

import coverage
import pytest
from coverage.exceptions import NoDataError

from scripts import check_coverage


def test_a_file_outside_app_is_not_counted(tmp_path: Path) -> None:
    inside = tmp_path / "app" / "llm" / "client.py"
    outside = tmp_path / "scripts" / "tool.py"
    for source in (inside, outside):
        source.parent.mkdir(parents=True)
        source.write_text("a = 1\nb = 2\n", encoding="utf-8")
    data_file = tmp_path / ".coverage"
    data = coverage.CoverageData(basename=str(data_file))
    data.add_lines({str(inside): [1, 2], str(outside): [1]})
    data.write()
    assert check_coverage.read_totals(data_file) == {"app/llm": (2, 2)}


def test_data_that_cannot_be_read_fails_with_its_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_file = tmp_path / ".coverage"
    data_file.write_bytes(b"")

    def refuse(path: Path) -> dict[str, tuple[int, int]]:
        raise NoDataError("made-up: no data collected")

    monkeypatch.setattr(check_coverage, "read_totals", refuse)
    assert check_coverage.main(["--data-file", str(data_file)]) == 1
    assert capsys.readouterr().err == "Could not read the coverage data: made-up: no data collected\n"


def test_running_the_module_exits_with_mains_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.check_coverage", "--data-file", str(tmp_path / "none")])
    monkeypatch.delitem(sys.modules, "scripts.check_coverage", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.check_coverage", run_name="__main__")
    assert stop.value.code == 1
    assert "Run pytest with --cov first." in stream.getvalue()
