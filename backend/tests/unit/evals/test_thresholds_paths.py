"""The floors file (evals/thresholds.py): a ceiling below what was measured, a target the plan never set, a missing
record, a floors file that won't load, and main on a plain stream."""

from __future__ import annotations

import io
import json
import re
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from evals import thresholds


def _floor(**changes: Any) -> dict[str, Any]:
    base = {
        "kind": "quality",
        "direction": "at_least",
        "floor": 0.5,
        "measured": 0.6,
        "unit": "rate",
        "margin": "made up",
        "measured_on": "offline",
        "source": "made up",
        "date": "2026-12-01",
        "commit": "abc1234",
        "rule": "a made-up rule for this test",
    }
    return {**base, **changes}


def test_a_quality_ceiling_below_what_was_measured_is_refused() -> None:
    with pytest.raises(ValidationError, match=r"a quality ceiling \(0.5\) can't be below what was measured \(0.6\)"):
        thresholds.Floor.model_validate(_floor(direction="at_most"))
    assert thresholds.Floor.model_validate(_floor(direction="at_most", floor=0.7)).floor == 0.7


def test_only_the_plan_sets_a_target() -> None:
    with pytest.raises(ValidationError, match=re.escape("made_up.measure: only the plan sets a target")):
        thresholds.Thresholds.model_validate(
            {"version": 1, "measures": {"made_up.measure": _floor(target={"value": 0.9, "source": "made up"})}}
        )


def test_a_record_not_written_yet_adds_no_measures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    there = tmp_path / "there.json"
    there.write_text(json.dumps({"measures": [{"id": "made_up", "value": 1}]}), encoding="utf-8")
    monkeypatch.setattr(thresholds, "RECORDS", (tmp_path / "not-yet.json", there))
    assert thresholds.all_measures() == [{"id": "made_up", "value": 1}]


def test_check_reports_a_floors_file_that_does_not_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(thresholds, "THRESHOLDS", tmp_path / "missing.yaml")
    assert thresholds.main(["--check"]) == 1
    assert capsys.readouterr().out.startswith("thresholds.yaml is not valid:")
    broken = tmp_path / "broken.yaml"
    broken.write_text("version: 2\nmeasures: {}\n", encoding="utf-8")
    monkeypatch.setattr(thresholds, "THRESHOLDS", broken)
    assert thresholds.main(["--check"]) == 1
    assert "thresholds.yaml is not valid:" in capsys.readouterr().out


def test_check_on_a_plain_stream_counts_the_floors(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()  # not a TextIOWrapper: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(thresholds, "check", lambda loaded, measures: [])
    assert thresholds.main(["--check"]) == 0
    floors = len(thresholds.load(thresholds.THRESHOLDS).measures)
    assert stream.getvalue().strip() == f"{floors} floors, 0 problems"


def test_running_the_module_needs_check_or_write(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(sys, "argv", ["evals.thresholds"])
    monkeypatch.delitem(sys.modules, "evals.thresholds", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("evals.thresholds", run_name="__main__")
    assert stop.value.code == 2
    assert "one of the arguments --check --write is required" in stream.getvalue()
