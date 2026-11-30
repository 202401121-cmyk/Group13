"""Cohen's kappa on the command line (ML-0): the script runs as a file. Every label here is synthetic."""

from __future__ import annotations

import runpy
from collections.abc import Callable
from pathlib import Path

import kappa
import pytest

WriteLabels = Callable[..., Path]  # the write_labels fixture in conftest.py
SCRIPT = Path(kappa.__file__)


def _labels_file(write_labels: WriteLabels, name: str, labels: list[str]) -> Path:
    path: Path = write_labels(name, [{"pair_id": f"p{i + 1:04d}", "label": label} for i, label in enumerate(labels)])
    return path


def test_run_as_a_script_it_exits_with_the_gate(
    write_labels: WriteLabels, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    a = _labels_file(write_labels, "a.csv", ["same", "variant", "different"])
    b = _labels_file(write_labels, "b.csv", ["same", "variant", "different"])
    monkeypatch.setattr("sys.argv", ["kappa.py", str(a), str(b), "--min", "0.8"])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    assert "PASS: four-class kappa 1.000 is at least 0.800." in capsys.readouterr().out
