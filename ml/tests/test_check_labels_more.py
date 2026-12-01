"""The labelling-file checker (ML-0): a file that cannot be read is reported, never crashes the check, the output is
UTF-8 on any console, and the script runs as a file. Every row here is synthetic."""

from __future__ import annotations

import io
import runpy
import sys
from collections.abc import Callable
from pathlib import Path

import check_labels
import pytest
from check_labels import check_file, use_utf8_stdout

WriteLabels = Callable[..., Path]  # the write_labels fixture in conftest.py
SCRIPT = Path(check_labels.__file__)


def test_a_folder_given_as_the_file_is_reported_on_row_1(tmp_path: Path) -> None:
    result = check_file(tmp_path)
    assert not result.ok
    assert result.rows_checked == 0
    [error] = result.errors
    assert error.startswith(f"{tmp_path}:1: cannot read the file (")


def test_a_legacy_code_page_console_is_switched_to_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", newline="\n")
    monkeypatch.setattr(sys, "stdout", console)
    use_utf8_stdout()
    assert console.encoding == "utf-8"
    print("\u20b9 54,990")  # would raise in cp1252
    console.flush()
    assert raw.getvalue() == "\u20b9 54,990\n".encode()


def test_an_output_that_is_not_a_console_stream_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    use_utf8_stdout()
    assert sys.stdout is stream
    print("\u20b9 54,990")
    assert stream.getvalue() == "\u20b9 54,990\n"


def test_run_as_a_script_it_exits_with_the_check(
    write_labels: WriteLabels, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_labels("labels.csv", [{"pair_id": "p0001"}, {"pair_id": "p0002", "label": "maybe"}])
    monkeypatch.setattr("sys.argv", ["check_labels.py", str(path)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 1
    out = capsys.readouterr().out
    assert f"{path}:3: label 'maybe' must be one of" in out
    assert "FAILED: 1 error in 1 file, 2 rows checked." in out
