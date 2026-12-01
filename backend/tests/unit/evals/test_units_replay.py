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


# --- S6-18 (D-108): the recordings replayed again with battery_capacity in the phone and laptop sets ---------------

S6_16_RECORD = Path(units_replay.__file__).parent / "results" / "s6-16-units-replay.json"


def _committed(recording: str) -> dict[str, object]:
    rows = json.loads(S6_16_RECORD.read_text(encoding="utf-8"))["recordings"]
    found: dict[str, object] = next(row for row in rows if row["recording"] == recording)
    return found


def test_the_smartphone_recording_uses_its_capacities_again_under_battery_capacity() -> None:
    (row,) = units_replay.run([RECORDED / "gate_smartphone"], capacity=True)
    assert row["top_before"] == _committed("gate_smartphone")["top_after"]  # before: main, as S6-16 left it
    moved = [(c[0], c[1], c[2]) for c in row["claims_moved_in"]]
    for product, value in (("Motorola Edge 70 Fusion", "7000"), ("Samsung Galaxy F70 Pro 5G", "6000")):
        assert (product, "battery_capacity", f"{value} mAh") in moved
    assert ("vivo T5x", "battery_capacity", "7200 mAh") in moved
    assert row["claims_gone"] == []  # nothing read before is lost
    changed = {(v["product"], v["criterion"]): (v["before"], v["after"]) for v in row["values_changed"]}
    assert changed[("vivo T5x", "battery_capacity")] == (None, "7200 mAh")
    assert not any(key == "battery_life" for _, key in changed)  # battery_life keeps its hours
    # What orders them: the top three after are tied, unscored products (coverage 0), ordered by chance of being first;
    # none of the three that gained a capacity is among them, so the new values don't cause the top-3 change.
    first = row["ranks_after"][:3]
    assert len({r["score"] for r in first}) == 1 and all(r["coverage"] == 0 for r in first)
    gained = {r["product"]: r for r in row["ranks_after"] if r["product"] in {p for p, _ in changed}}
    assert set(gained) == {"Motorola Edge 70 Fusion", "Samsung Galaxy F70 Pro 5G", "vivo T5x"}
    assert all(r["rank"] > 3 and r["coverage"] == 1.0 for r in gained.values())
    assert gained["vivo T5x"]["score"] == max(r["score"] for r in row["ranks_after"])


def test_a_set_without_capacity_replays_as_before() -> None:
    (row,) = units_replay.run([RECORDED / "gate_air_fryer"], capacity=True)
    assert (row["claims_gone"], row["claims_moved_in"], row["values_changed"]) == ([], [], [])
    assert row["top_before"] == row["top_after"] == _committed("gate_air_fryer")["top_after"]


def test_the_capacity_report_writes_its_own_record(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    out, kept = tmp_path / "capacity.json", tmp_path / "units.json"
    monkeypatch.setattr(units_replay, "OUT_CAPACITY", out)
    monkeypatch.setattr(units_replay, "OUT", kept)
    monkeypatch.setattr(units_replay, "recordings", lambda root: [root / "gate_earbuds"])
    assert units_replay.main(["--capacity", "--write"]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["recordings"][0]["recording"] == "gate_earbuds"
    assert not kept.exists()  # S6-16's record is left as it is


def test_a_rubric_gains_only_the_fixed_criteria_it_lacks_at_their_default_weights() -> None:
    from app.contracts import Rubric

    run = json.loads((RECORDED / "gate_laptop" / "pipeline.json").read_text(encoding="utf-8"))[0]
    rubric = Rubric.model_validate(run["rubric"])
    grown = units_replay.with_the_sets_new_criteria(rubric)
    assert [w.key for w in grown.weights] == [w.key for w in rubric.weights] + ["battery_capacity"]
    added = grown.weights[-1]
    assert (added.weight, added.origin) == (3.0, "default")
    total = sum(w.weight for w in grown.weights)
    assert all(abs(w.normalized - w.weight / total) < 1e-9 for w in grown.weights)
    assert units_replay.with_the_sets_new_criteria(grown) == grown  # nothing more to add


def test_a_generated_rubric_gains_nothing() -> None:
    from app.contracts import Rubric

    run = json.loads((RECORDED / "gate_earbuds" / "pipeline.json").read_text(encoding="utf-8"))[0]
    rubric = Rubric.model_validate(run["rubric"])
    assert units_replay.with_the_sets_new_criteria(rubric) == rubric
