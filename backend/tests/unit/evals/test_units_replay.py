"""S6-16's replay report (evals/units_replay.py): the five recordings replayed with and without the unit check."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evals import units_replay
from evals.gate import RECORDED


def test_the_smartphone_recording_loses_its_battery_capacities_read_as_battery_life() -> None:
    (row,) = units_replay.run([RECORDED / "gate_smartphone"])
    assert [(c[1], c[2]) for c in row["claims_gone"]] == [("battery_life", f"{n} mAh") for n in (7000, 6000, 7200)]
    assert row["claims_moved_in"] == []
    assert {v["product"]: (v["before"], v["after"]) for v in row["values_changed"]}["vivo T5x"] == ("7200 mAh", None)
    assert row["top_before"][0] == "vivo T5x" and row["top_after"][0] != "vivo T5x"


def test_a_recording_with_nothing_to_change_reports_nothing() -> None:
    (row,) = units_replay.run([RECORDED / "gate_air_fryer"])
    assert (row["claims_gone"], row["claims_moved_in"], row["values_changed"]) == ([], [], [])
    assert row["top_before"] == row["top_after"] and len(row["top_after"]) == units_replay.TOP


def test_the_report_runs_and_writes_its_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.json"
    monkeypatch.setattr(units_replay, "OUT", out)
    monkeypatch.setattr(units_replay, "recordings", lambda root: [root / "gate_earbuds"])
    assert units_replay.main(["--write"]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["recordings"][0]["recording"] == "gate_earbuds"
    assert "gate_earbuds: claims" in capsys.readouterr().out
    assert units_replay.main([]) == 0  # without --write, nothing more is written


def test_the_report_runs_as_a_script(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import runpy
    import sys

    monkeypatch.setattr(sys, "argv", ["units_replay"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_module("evals.units_replay", run_name="__main__")
    assert ended.value.code == 0
    assert capsys.readouterr().out.count(": claims ") == 5
