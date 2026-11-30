"""S6-10 (US-49, #171): `thresholds --write` never drops a floor silently. A floor whose measure is no longer measured
is listed and nothing is written, unless `--drop <id>` names it; `--check` still reports the missing measure."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs

from evals import thresholds

KEPT = "gate.claims_kept"
GONE = "gate.expected_survival"  # a floor with a plan target: both would go


def _record(*measures: tuple[str, float, str]) -> dict[str, object]:
    return {
        "runner": "offline",
        "generated": "2026-11-30",
        "commit": "f7c0432",
        "measures": [
            {"id": i, "status": "measured", "value": v, "unit": u, "source": "made up", "detail": "made up"}
            for i, v, u in measures
        ],
    }


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A thresholds file with both floors, written as --write writes it, and a results record that measures both."""
    record = tmp_path / "evals" / "results" / "made-up.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps(_record((KEPT, 136, "claims"), (GONE, 0.99, "rate"))), encoding="utf-8")
    floors = tmp_path / "evals" / "thresholds.yaml"
    monkeypatch.setattr(thresholds, "BACKEND", tmp_path)
    monkeypatch.setattr(thresholds, "THRESHOLDS", floors)
    monkeypatch.setattr(thresholds, "RECORDS", (record,))
    assert thresholds.main(["--write"]) == 0
    assert set(thresholds.floors_in(floors)) == {KEPT, GONE}
    return floors, record


def _stop_measuring(record: Path) -> None:
    record.write_text(json.dumps(_record((KEPT, 140, "claims"))), encoding="utf-8")


def test_a_write_that_would_drop_a_floor_lists_it_and_writes_nothing(
    files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    floors, record = files
    before = floors.read_bytes()
    capsys.readouterr()
    _stop_measuring(record)
    assert thresholds.main(["--write"]) == 1
    out = capsys.readouterr().out
    assert f"{GONE}: its floor 0.94, and its target 0.9 would be dropped, as it is no longer measured" in out
    assert "Nothing written" in out
    assert floors.read_bytes() == before  # the floor and its target are still there


def test_drop_names_the_floor_that_may_go_and_the_write_says_so(
    files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    floors, record = files
    _stop_measuring(record)
    capsys.readouterr()
    assert thresholds.main(["--write", "--drop", GONE]) == 0
    out = capsys.readouterr().out
    assert "Dropped, as asked: its floor 0.94, and its target 0.9 would be dropped" in out
    assert set(thresholds.floors_in(floors)) == {KEPT}
    assert thresholds.floors_in(floors)[KEPT]["measured"] == 140  # the rest is rewritten as before


def test_a_drop_for_a_floor_that_would_not_go_is_refused(
    files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    floors, _ = files
    before = floors.read_bytes()
    capsys.readouterr()
    assert thresholds.main(["--write", "--drop", KEPT]) == 1  # still measured: nothing to let go
    assert f"--drop {KEPT}: not a floor this write would drop" in capsys.readouterr().out
    assert floors.read_bytes() == before


def test_check_still_reports_a_measure_that_is_no_longer_measured(
    files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    _, record = files
    _stop_measuring(record)
    capsys.readouterr()
    assert thresholds.main(["--check"]) == 1
    assert f"{GONE} is missing from the results" in capsys.readouterr().out


def test_drop_goes_only_with_write(files: tuple[Path, Path]) -> None:
    with pytest.raises(SystemExit) as ended:
        thresholds.main(["--check", "--drop", GONE])
    assert ended.value.code == 2


def test_a_first_write_has_no_floor_to_drop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record = tmp_path / "evals" / "results" / "made-up.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps(_record((KEPT, 136, "claims"))), encoding="utf-8")
    monkeypatch.setattr(thresholds, "BACKEND", tmp_path)
    monkeypatch.setattr(thresholds, "THRESHOLDS", tmp_path / "evals" / "thresholds.yaml")
    monkeypatch.setattr(thresholds, "RECORDS", (record, tmp_path / "not-there.json"))
    assert thresholds.main(["--write"]) == 0
    assert set(thresholds.floors_in(thresholds.THRESHOLDS)) == {KEPT}


@pytest.mark.parametrize("text", ["measures: [a, list]\n", "- not a mapping\n", "measures: {bad: yaml\n"])
def test_a_file_that_cant_be_read_as_floors_is_never_overwritten(
    files: tuple[Path, Path], text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    floors, _ = files
    floors.write_text(text, encoding="utf-8")
    capsys.readouterr()
    assert thresholds.main(["--write"]) == 1
    assert "can't be read, so the floors it holds can't be kept" in capsys.readouterr().out
    assert floors.read_text(encoding="utf-8") == text


def test_a_floor_written_without_its_details_is_still_listed(
    files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    floors, record = files
    data = yaml.safe_load(floors.read_text(encoding="utf-8"))
    data["measures"][GONE] = None  # hand-edited down to its name
    floors.write_text(yaml.safe_dump(data), encoding="utf-8")
    _stop_measuring(record)
    capsys.readouterr()
    assert thresholds.main(["--write"]) == 1
    assert f"{GONE}: its floor None would be dropped" in capsys.readouterr().out


def test_two_floors_going_need_a_drop_each(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    floors, record = files
    other = record.with_name("other.json")
    other.write_text(json.dumps(_record(("gate.shown_without_source", 0, "products"))), encoding="utf-8")
    monkeypatch.setattr(thresholds, "RECORDS", (record, other))
    assert thresholds.main(["--write"]) == 0  # three floors now
    before = floors.read_bytes()
    other.unlink()  # a record gone: its floor goes too, with the one no longer measured
    _stop_measuring(record)
    capsys.readouterr()
    assert thresholds.main(["--write", "--drop", GONE]) == 1
    out = capsys.readouterr().out
    assert "gate.shown_without_source: its floor 0.0 would be dropped" in out and f"{GONE}:" not in out
    assert floors.read_bytes() == before
    assert thresholds.main(["--write", "--drop", GONE, "--drop", "gate.shown_without_source"]) == 0
    assert set(thresholds.floors_in(floors)) == {KEPT}


def test_the_machine_record_reads_numpys_processor_features_offline() -> None:
    """memory_model_check reads numpy's table through importlib (S6-10): it must still be where numpy keeps it."""
    from evals.memory_model_check import machine

    found = machine()
    assert all(isinstance(found[flag], bool) for flag in ("avx2", "avx512f", "avx512_vnni"))
    assert found["numpy"] and found["onnxruntime"]
