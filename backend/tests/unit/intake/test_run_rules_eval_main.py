"""The rules-only intake eval's printout (evals/intake/run_rules_eval.py), with the eval faked where it helps."""

from __future__ import annotations

import io
import runpy
import sys

import pytest

from app.contracts import Budget, Money
from evals.intake import run_rules_eval as rre


def _report(misses: list[str]) -> rre.Report:
    return rre.Report(total=4, category=3, budget=2, clarification=4, misses=misses)


def test_budget_of_reads_either_side_and_none() -> None:
    assert rre.budget_of(None) == (None, None, None)
    assert rre.budget_of(Budget(min=Money(amount=500))) == (500.0, None, "INR")
    assert rre.budget_of(Budget(max=Money(amount=900, currency="USD"))) == (None, 900.0, "USD")


def test_a_miss_is_recorded_with_what_was_expected_and_got() -> None:
    case = rre.Case(query="a made-up widget under 500", category="no_such_category", budget_max=500)
    report = rre.evaluate([case])
    assert report.total == 1 and report.category == 0
    assert any(m.startswith("'a made-up widget under 500': category expected no_such_category") for m in report.misses)


def test_an_empty_report_has_zero_accuracy() -> None:
    assert rre.Report().accuracy(0) == 0.0


def test_main_prints_each_metric_and_every_miss(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(rre, "evaluate", lambda: _report(["'made up': budget expected 1, got 2"]))
    assert rre.main() == 0
    out = capsys.readouterr().out
    assert "Intake eval, rules only (no LLM): 4 labelled queries" in out
    assert "category              3      4     75.0%" in out
    assert "budget                2      4     50.0%" in out
    assert "\nMisses:\n  - 'made up': budget expected 1, got 2" in out


def test_main_says_none_missed_and_leaves_a_plain_stream_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()  # not a TextIOWrapper: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(rre, "evaluate", lambda: _report([]))
    assert rre.main() == 0
    assert "Misses: none" in stream.getvalue()


def test_running_the_module_prints_the_real_rules_eval(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.delitem(sys.modules, "evals.intake.run_rules_eval", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("evals.intake.run_rules_eval", run_name="__main__")
    assert stop.value.code == 0
    total = len(rre.load_cases())
    assert f"Intake eval, rules only (no LLM): {total} labelled queries" in stream.getvalue()
