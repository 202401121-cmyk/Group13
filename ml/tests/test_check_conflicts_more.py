"""The conflicts file checker's last edges: a path it cannot read, a damaged header line and the script entry point.
All synthetic."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from check_conflicts import check_file

ML = Path(__file__).resolve().parents[1]
SCRIPT = ML / "scripts" / "check_conflicts.py"
EXAMPLES = ML / "examples" / "conflicts_synthetic.csv"


def test_a_path_that_cannot_be_read_is_an_error_not_a_missing_file(tmp_path: Path) -> None:
    folder = tmp_path / "not_a_file"
    folder.mkdir()
    result = check_file(folder)
    assert not result.ok
    assert result.missing is False
    assert len(result.errors) == 1
    assert result.errors[0].startswith(f"{folder}:1: cannot read the file (")


def test_a_header_line_that_cannot_be_read_stops_the_check_there(tmp_path: Path) -> None:
    path = tmp_path / "conflicts.csv"
    path.write_bytes(b"conflict_id\x00,claim\nc001,anything\n")
    result = check_file(path)
    assert not result.ok
    assert result.errors == [f"{path}:1: the line holds a NUL character, so the file is damaged here; retype the line"]


def test_the_script_exits_with_main_s_code(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["check_conflicts.py", str(EXAMPLES)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    assert "26 rows checked, 9 conflicts, 0 errors" in capsys.readouterr().out
