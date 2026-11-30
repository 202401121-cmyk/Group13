"""US-49's label check (evals/labels.py): the scoring code ranking nothing, and main's report of a disagreement."""

from __future__ import annotations

import io
import json
import runpy
import shutil
import sys
from pathlib import Path

import pytest

from evals import labels


def test_a_brief_the_scoring_code_ranks_nothing_in_is_a_disagreement(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(labels, "rank", lambda products, rubric, values, directions: [])
    path = labels.BRIEFS / "laptop_coding_70k.json"
    assert labels.disagreement(path) == "laptop_coding_70k: the scoring code ranks none of the shown products"


def test_main_prints_each_disagreement_and_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "decide"
    shutil.copytree(labels.BRIEFS, root)
    path = root / "laptop_coding_70k.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["expect"]["shown"][0] = "prd_made_up_missing"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(labels, "BRIEFS", root)
    monkeypatch.setattr(labels.disagreements, "__defaults__", (root,))
    monkeypatch.setattr(labels.briefs, "__defaults__", (root,))
    assert labels.main() == 1
    out = capsys.readouterr().out
    assert "FAIL laptop_coding_70k: the label names products the brief doesn't have: ['prd_made_up_missing']" in out
    assert f"{len(labels.briefs(root))} briefs checked, 1 disagreements" in out


def test_running_the_module_checks_the_committed_briefs(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.delitem(sys.modules, "evals.labels", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("evals.labels", run_name="__main__")
    assert stop.value.code == 0
    assert "briefs checked, 0 disagreements" in stream.getvalue()
