"""US-03's live criteria report (evals/criteria/run_live.py), run with no provider: the checks on each set, the gaming
and travel laptops compared, and a clean skip with no key. The LLM client and the criteria stage are fakes."""

from __future__ import annotations

import io
import runpy
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from app.contracts import CriteriaInput, CriteriaSet, Criterion, StageContext
from app.criteria import InMemoryCriteriaStore, fallback_set
from evals.criteria import run_live


def _set(category: str = "laptop", source: str = "generated", **swap: Criterion) -> CriteriaSet:
    base = fallback_set(CriteriaInput(category=category, category_label=category.title()))
    criteria = [swap.get(c.key, c).model_dump() for c in base.criteria]
    return CriteriaSet.model_validate({**base.model_dump(), "criteria": criteria, "source": source})


def _criterion(key: str, definition: str = "How long it keeps going on one full charge.") -> Criterion:
    return Criterion(key=key, label=key.replace("_", " ").title(), definition=definition)


def test_a_generated_set_of_7_to_10_clear_criteria_passes() -> None:
    row = run_live.check("laptop gaming", _set())
    assert (row.brief, row.source, row.count, row.problems, row.passed) == (
        "laptop gaming",
        "generated",
        9,  # the laptop set, with battery_capacity since S6-18
        [],
        True,
    )


def test_each_problem_with_a_set_is_named() -> None:
    vague = _criterion("design_looks", "How it looks on a desk and in a bag.")
    thin = _criterion("weight", "Light enough.")
    result = _set(source="fallback", battery_life=vague, weight=thin)
    six = [c for c in result.model_dump()["criteria"][2:] if c["key"] != "battery_capacity"]
    small = CriteriaSet.model_validate({**result.model_dump(), "criteria": six})
    row = run_live.check("laptop travel", small)
    assert row.problems == [
        "fell back (fallback)",
        "6 criteria, want 7-10",
        "vague: design_looks",
        "thin definitions: weight",
    ]
    assert not row.passed


def test_a_set_without_exactly_one_value_for_money_criterion_is_named() -> None:
    """The contract itself refuses such a set; the report still says so if one ever reached it."""
    good = _set()
    no_value = [c.model_dump() | {"is_value_for_money": False} for c in good.criteria]
    unchecked = CriteriaSet.model_construct(**{**good.model_dump(), "criteria": [Criterion(**c) for c in no_value]})
    assert run_live.check("phone camera", unchecked).problems == ["0 value-for-money criteria"]


class _Stage:
    """The criteria stage: each brief's set from `sets`, by its category and use."""

    def __init__(self, sets: dict[tuple[str, str | None], CriteriaSet]) -> None:
        self.sets = sets
        self.asked: list[tuple[CriteriaInput, StageContext]] = []

    def __call__(self, llm: Any, store: Any) -> _Stage:
        self.llm, self.store = llm, store
        return self

    def run(self, inp: CriteriaInput, ctx: StageContext) -> CriteriaSet:
        self.asked.append((inp, ctx))
        return self.sets[(inp.category, inp.use_case)]


def _sets(travel: CriteriaSet) -> dict[tuple[str, str | None], CriteriaSet]:
    return {
        ("laptop", "gaming"): _set(),
        ("laptop", "travel"): travel,
        ("smartphone", "camera"): _set("smartphone"),
        ("earbuds", "gym"): _set("earbuds"),
        ("mixer_grinder", None): _set("mixer_grinder", source="fallback"),
        ("standing_desk", "work from home"): _set("standing_desk"),
    }


def test_the_report_prints_each_set_and_the_verdicts(monkeypatch: pytest.MonkeyPatch) -> None:
    travel = _set(battery_life=_criterion("travel_battery"), weight=_criterion("carry_weight"))
    stage = _Stage(_sets(travel))
    client = SimpleNamespace(adapters=["a provider"])
    monkeypatch.setattr(run_live, "build_llm_client", lambda: client)
    monkeypatch.setattr(run_live, "CriteriaStage", stage)
    out = io.StringIO()  # not a console stream: left as it is
    monkeypatch.setattr(sys, "stdout", out)

    assert run_live.main() == 0
    assert stage.llm is client and isinstance(stage.store, InMemoryCriteriaStore)  # nothing saved is read
    assert [inp.category for inp, _ in stage.asked] == [inp.category for _, inp in run_live.BRIEFS]
    assert {(ctx.search_id, ctx.time_limit_s) for _, ctx in stage.asked} == {("srch_evalcriteria1", 120)}
    text = out.getvalue()
    assert "\nlaptop gaming (generated):\n" in text
    assert "  - value_for_money (higher_is_better, weight 6) [value for money]: " in text
    assert "gaming vs travel   -              2  pass" in text
    assert "mixer grinder      fallback       8  FAIL: fell back (fallback)" in text
    assert text.endswith("\n6 of 7 checks passed.\n")


def test_two_laptop_uses_with_the_same_criteria_fail_the_comparison(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_live, "build_llm_client", lambda: SimpleNamespace(adapters=["a provider"]))
    monkeypatch.setattr(run_live, "CriteriaStage", _Stage(_sets(_set())))
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)

    assert run_live.main() == 0  # a report, not a gate
    assert console.encoding == "utf-8"  # a console stream is switched to UTF-8 first
    console.flush()
    text = console.buffer.getvalue().decode("utf-8")
    assert "gaming vs travel   -              0  FAIL: only 0 different criteria, want at least 2" in text
    assert "5 of 7 checks passed." in text


def test_with_no_llm_key_it_skips_cleanly(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    stage = _Stage({})
    monkeypatch.setattr(run_live, "build_llm_client", lambda: SimpleNamespace(adapters=[]))
    monkeypatch.setattr(run_live, "CriteriaStage", stage)
    assert run_live.main() == 0
    assert capsys.readouterr().out.startswith("Skipped: no LLM key is set")
    assert stage.asked == []


def test_run_as_a_script_it_skips_cleanly_with_no_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("app.llm.build_llm_client", lambda: SimpleNamespace(adapters=[]))
    monkeypatch.setattr(sys, "argv", ["evals.criteria.run_live"])
    monkeypatch.delitem(sys.modules, "evals.criteria.run_live", raising=False)
    with pytest.raises(SystemExit) as done:
        runpy.run_module("evals.criteria.run_live", run_name="__main__")
    assert done.value.code == 0
    assert "Skipped: no LLM key is set" in capsys.readouterr().out
