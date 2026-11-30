"""US-19's stability record (evals/stability.py): main takes no arguments."""

from __future__ import annotations

import io
import runpy
import sys

import pytest

from evals import stability


def test_main_refuses_any_argument(capsys: pytest.CaptureFixture[str]) -> None:
    before = stability.STABILITY_OUT.read_bytes()
    assert stability.main(["--write"]) == 2
    assert capsys.readouterr().err == "usage: python -m evals.stability\n"
    assert stability.STABILITY_OUT.read_bytes() == before  # nothing measured, nothing written


def test_running_the_module_passes_its_arguments_on(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(sys, "argv", ["evals.stability", "--extra"])
    monkeypatch.delitem(sys.modules, "evals.stability", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("evals.stability", run_name="__main__")
    assert stop.value.code == 2
    assert stream.getvalue() == "usage: python -m evals.stability\n"
