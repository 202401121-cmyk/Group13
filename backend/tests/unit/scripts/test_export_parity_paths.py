"""The browser re-rank's parity cases (scripts/export_parity_cases.py): a replay that never reached decide, an input
with no budget, and main writing to its file, which is pointed at a temporary folder here."""

from __future__ import annotations

import io
import runpy
import sys
from pathlib import Path

import pytest

import evals.gate
from app.contracts import DecideInput
from scripts import export_parity_cases as parity


def test_a_replay_that_never_reached_decide_gives_no_input(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evals.gate, "recordings", lambda: [tmp_path / "gate_made_up"])
    monkeypatch.setattr(evals.gate, "replay", lambda folder: None)  # decide never ran
    assert list(parity.recorded_inputs()) == []


def test_no_budget_stays_no_budget() -> None:
    assert parity._rescaled(None, 0.5) is None


def test_an_input_without_a_budget_varies_only_its_rules() -> None:
    name, inp = next(parity.brief_inputs())
    bare = DecideInput.model_validate({**inp.model_dump(), "rubric": {**inp.rubric.model_dump(), "budget": None}})
    (case,) = parity.filter_cases([(name, bare)])
    assert case["budget"] is None
    labels = [c["change"] for c in case["changes"]]
    assert labels[0] == "as decided" and not any(label.startswith("budget") for label in labels)
    assert len(labels) == 1 + len(inp.rubric.hard_rules)


def test_main_writes_the_rendered_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "frontend" / "fixtures" / "parity.json"
    monkeypatch.setattr(parity, "BACKEND", tmp_path / "backend")
    monkeypatch.setattr(parity, "OUT", out)
    monkeypatch.setattr(parity, "render", lambda: '{"made": "up"}\n')
    assert parity.main([]) == 0
    assert out.read_bytes() == b'{"made": "up"}\n'
    assert capsys.readouterr().out == "Written: frontend/fixtures/parity.json\n"


def test_running_the_module_parses_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.export_parity_cases", "--help"])
    monkeypatch.delitem(sys.modules, "scripts.export_parity_cases", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.export_parity_cases", run_name="__main__")
    assert stop.value.code == 0
    assert "frontend/src/test/fixtures/parity.json" in stream.getvalue()
