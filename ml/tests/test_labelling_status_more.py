"""The labelling status report's last edges: a batch file with no batch number, a solo batch nobody has started, and
the script entry point. Every label here is scripted for the test; none is a person's real label."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from labelling_status import status_report
from test_labelling_status import WriteLabels, _all, _batch, _labels

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "labelling_status.py"


def test_a_batch_without_a_batch_number_is_still_listed(tmp_path: Path) -> None:
    _batch(tmp_path, "agree-1", 3)
    _batch(tmp_path, "spare", 2, first=4)
    lines, code = status_report(tmp_path)
    report = "\n".join(lines)
    assert code == 0
    assert "  spare  2 pairs  nobody has started" in report
    assert report.index("agree-1  3 pairs") < report.index("spare  2 pairs")


def test_a_solo_batch_nobody_has_started_is_the_next_step(tmp_path: Path, write_labels: WriteLabels) -> None:
    ids = _batch(tmp_path, "agree-1", 50)
    labels = "ssvddu" * 8 + "ss"
    _labels(write_labels, "agree-1.alex.csv", "Alex", _all(ids, labels))
    _labels(write_labels, "agree-1.sam.csv", "Sam", _all(ids, labels))
    _batch(tmp_path, "solo-1", 5, first=51)
    lines, _ = status_report(tmp_path)
    assert lines[-1] == "Next step: label solo-1 (nobody has started it)"


def test_the_script_exits_with_main_s_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["labelling_status.py", str(tmp_path)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    assert "No batches yet." in capsys.readouterr().out
