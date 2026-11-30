"""Source trust on the seeded conflicts (scripts/eval_trust.py): a conflict with no tolerance and a text answer, a file
that can't be read, a result that can't be written, and a run with no --out. Every conflict here is made up."""

from __future__ import annotations

import io
import runpy
import sys
from pathlib import Path

import pytest

from app.verify.trust import load_trust_table
from scripts import eval_trust

HEADER = (
    "conflict_id,category,product,criterion,unit,known_answer,tolerance,how_established,added_by,claim_url,claim_site,"
    "claim_tier,claim_value,claim_retrieved_at,claim_quote\n"
)


def _text_conflict(tmp_path: Path) -> Path:
    """A colour conflict: no unit, no tolerance, and words for values. The maker is right."""
    head = "syn101,laptop,Made-up Book 14,colour,,midnight blue,,made up for a test,Tester"
    rows = [
        f"{head},https://maker.example/b14,maker.example,manufacturer,midnight blue,2026-11-01,\n",
        f"{head},https://shop-a.example/b14,shop-a.example,retailer,black,2026-11-01,\n",
    ]
    path = tmp_path / "conflicts.csv"
    path.write_text(HEADER + "".join(rows), encoding="utf-8", newline="\n")
    return path


def test_a_text_answer_with_no_tolerance_is_compared_as_words(tmp_path: Path) -> None:
    (conflict,) = eval_trust.load_conflicts(_text_conflict(tmp_path))
    assert eval_trust._tolerance(conflict) == eval_trust.Tolerance()
    assert eval_trust._same("midnight blue", conflict) is True
    assert eval_trust._same("black", conflict) is False
    assert eval_trust._same(None, conflict) is None
    report = eval_trust.evaluate([conflict], load_trust_table())
    assert report.per_conflict[0].answers["learned"] == "midnight blue"
    assert report.totals["learned"].correct == 1


def test_without_out_the_table_is_printed_and_nothing_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()  # a plain stream: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    assert eval_trust.main(["--file", str(_text_conflict(tmp_path))]) == 0
    assert "learned" in stream.getvalue() and "Wrote" not in stream.getvalue()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["conflicts.csv"]


def test_a_file_missing_its_columns_cannot_be_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "conflicts.csv"
    path.write_text("conflict_id,category\nsyn1,laptop\n", encoding="utf-8")
    assert eval_trust.main(["--file", str(path)]) == 1
    assert capsys.readouterr().err == "conflicts.csv can't be read: KeyError\n"


def test_a_result_that_cannot_be_written_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(eval_trust, "current_commit", lambda: "abc1234")
    out = tmp_path / "a_folder"
    out.mkdir()  # a folder, not a file: the write fails
    assert eval_trust.main(["--file", str(_text_conflict(tmp_path)), "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert err.startswith(f"{out} can't be written: ") and ("PermissionError" in err or "IsADirectoryError" in err)


def test_running_the_module_parses_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.eval_trust", "--help"])
    monkeypatch.delitem(sys.modules, "scripts.eval_trust", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.eval_trust", run_name="__main__")
    assert stop.value.code == 0
    assert "Score source trust on the seeded conflicts (US-16)." in stream.getvalue()
