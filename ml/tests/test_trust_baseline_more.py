"""The trust baseline's script entry point, on the synthetic conflicts only: it never writes a results file."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest

ML = Path(__file__).resolve().parents[1]
SCRIPT = ML / "scripts" / "trust_baseline.py"
EXAMPLES = ML / "examples" / "conflicts_synthetic.csv"


def test_the_script_exits_with_main_s_code(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["trust_baseline.py", str(EXAMPLES)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    assert "Synthetic run: no results file was written." in capsys.readouterr().out
