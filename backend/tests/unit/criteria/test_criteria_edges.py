"""Criteria's rarer paths (US-03, S4-22): odd LLM values, a set the contract still refuses, and a rewrite that no
longer fits the set. Made-up criteria only; the LLM is a scripted fake.
"""

from __future__ import annotations

import logging
from typing import TypeVar

import pytest
from pydantic import BaseModel, ValidationError

from app.contracts import CriteriaInput, Criterion, DataClass, Difficulty, LLMTask, StageContext
from app.criteria import CriteriaStage, InMemoryCriteriaStore
from app.criteria import parsing as parsing_module
from app.criteria import stage as stage_module
from app.criteria.fallback import FamilySet, family_set
from app.criteria.parsing import DEFAULT_WEIGHT, RawCriteria, RawCriterion, clean_criteria, to_criteria_set

T = TypeVar("T", bound=BaseModel)

INP = CriteriaInput(category="laptop", category_label="Laptop", use_case="gaming")
VFM = family_set("laptop").value_for_money
LOGGER = "app.criteria"


def crit(key: str | None, **extra: object) -> dict[str, object]:
    name = (key or "thing").replace("_", " ")
    row: dict[str, object] = {
        "key": key,
        "label": name.capitalize(),
        "definition": f"How well the laptop does on {name} during long gaming sessions at home.",
        "direction": "higher_is_better",
        "default_weight": 7,
    }
    return row | extra


GOOD = [crit(k) for k in ("gpu_power", "cpu_speed", "cooling", "refresh_rate", "battery_life", "keyboard_feel")]


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name.startswith(LOGGER)]


# --- the lenient model ----------------------------------------------------------------------------------------------


def test_an_answer_that_is_not_an_object_is_refused_by_the_strict_fields() -> None:
    with pytest.raises(ValidationError):
        RawCriterion.model_validate(["gpu_power"])


def test_a_true_or_false_weight_is_no_weight_so_the_default_is_used() -> None:
    kept = clean_criteria(RawCriteria.model_validate({"criteria": [crit("cooling", default_weight=True)]}), VFM)
    assert [(c.key, c.default_weight) for c in kept] == [("cooling", DEFAULT_WEIGHT), (VFM.key, VFM.default_weight)]


def test_a_criterion_with_no_key_and_no_label_is_dropped(caplog: pytest.LogCaptureFixture) -> None:
    rows = [crit(None, label=None), crit("cooling")]
    with caplog.at_level(logging.INFO, logger="app.criteria.parsing"):
        kept = clean_criteria(RawCriteria.model_validate({"criteria": rows}), VFM)
    assert [c.key for c in kept] == ["cooling", VFM.key]
    assert "criteria: dropped a criterion: no key or label" in _messages(caplog)


# --- a set the contract still refuses -------------------------------------------------------------------------------


def test_a_cleaned_set_the_contract_refuses_is_none_never_a_crash(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A family whose value-for-money criterion has its own key ("price_value"): the LLM's plain "price_value" is kept
    # as an ordinary criterion, then the family's is added, and the two keys clash in the contract.
    family = family_set("laptop")
    renamed = [
        Criterion.model_validate({**c.model_dump(), "key": "price_value"}) if c.is_value_for_money else c
        for c in family.criteria
    ]
    odd = FamilySet.model_validate({"criteria": [c.model_dump() for c in renamed]})
    monkeypatch.setattr(parsing_module, "fallback_criteria", lambda _category: odd)
    raw = RawCriteria.model_validate({"criteria": [*GOOD, crit("price_value")]})
    with caplog.at_level(logging.WARNING, logger="app.criteria.parsing"):
        assert to_criteria_set(raw, INP) is None
    assert any(m.startswith("criteria: cleaned set still invalid") for m in _messages(caplog))


def test_a_family_set_with_a_repeated_key_is_refused() -> None:
    criteria = [c.model_dump() for c in family_set("laptop").criteria]
    plain = next(c for c in criteria if not c["is_value_for_money"])
    with pytest.raises(ValidationError, match="criterion keys must be unique within a set"):
        FamilySet.model_validate({"criteria": [*criteria[:6], plain]})


# --- a rewrite that no longer fits the set --------------------------------------------------------------------------

RAM_JARGON = "Total volatile memory in gigabytes, so more apps stay open at once."
RAM_PLAIN = "How much RAM it has, so many apps and tabs stay open without slowing down."


def _plain_rest() -> list[dict[str, object]]:
    return [
        {
            "key": "battery_life",
            "label": "Battery life",
            "definition": "How many hours it runs on one charge, so you can code away from a plug.",
            "default_weight": 6,
        },
        {
            "key": "keyboard_comfort",
            "label": "Keyboard comfort",
            "definition": "How pleasant the keys feel when you type code for hours.",
            "default_weight": 6,
        },
        {
            "key": "weight",
            "label": "Weight",
            "definition": "How heavy it is to carry every day in a bag to college or work.",
            "default_weight": 6,
        },
        {
            "key": "screen_sharpness",
            "label": "Screen sharpness",
            "definition": "How clear small text looks, so long hours of reading code are easy.",
            "default_weight": 6,
        },
        {
            "key": "cpu_speed",
            "label": "CPU speed",
            "definition": "How fast it runs your code and opens big projects.",
            "default_weight": 6,
        },
        {
            "key": "value_for_money",
            "label": "Value for money",
            "definition": "How much laptop you get for the price you pay.",
            "default_weight": 6,
            "is_value_for_money": True,
        },
    ]


class _Scripted:
    def __init__(self, *answers: RawCriteria) -> None:
        self.answers = list(answers)
        self.tasks: list[LLMTask] = []

    def complete(
        self,
        task: LLMTask,
        system: str,
        user: str,
        schema: type[T],
        *,
        data_class: DataClass,
        difficulty: Difficulty,
        search_id: str | None = None,
        max_output_tokens: int = 1024,
    ) -> T:
        self.tasks.append(task)
        reply = self.answers[len(self.tasks) - 1]
        assert isinstance(reply, schema)
        return reply


def test_a_rewrite_the_set_refuses_keeps_the_generated_set(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    first = RawCriteria.model_validate(
        {"criteria": [{"key": "ram", "label": "RAM", "definition": RAM_JARGON, "default_weight": 6}, *_plain_rest()]}
    )
    again = RawCriteria.model_validate({"criteria": [{"key": "ram", "definition": RAM_PLAIN}]})

    def refuse(*_: object) -> object:
        Criterion.model_validate({})  # a real ValidationError, as a set that no longer fits would raise
        raise AssertionError("unreachable")

    monkeypatch.setattr(stage_module, "with_definitions", refuse)
    llm = _Scripted(first, again)
    with caplog.at_level(logging.WARNING, logger="app.criteria.stage"):
        result = CriteriaStage(llm, InMemoryCriteriaStore()).run(INP, StageContext(search_id="srch_edges00001"))
    assert llm.tasks == [LLMTask.GENERATE_CRITERIA, LLMTask.GENERATE_CRITERIA]  # the re-ask was made
    assert result.source == "generated"
    assert {c.key: c.definition for c in result.criteria}["ram"] == RAM_JARGON  # the set as it was generated
    assert any("the plain-words rewrite did not fit the set" in m for m in _messages(caplog))
