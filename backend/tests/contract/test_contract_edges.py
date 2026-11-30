"""Contract rules that had no test of their own: each is broken once, through model_validate, and the error it raises is
checked. The examples supply everything else, so only the one rule under test is broken."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

import app.contracts as C
from app.contracts import examples as ex
from app.contracts.intake import _id_from, hard_rule_id


def dumped(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


def refused(model: type[BaseModel], data: dict[str, Any], message: str) -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        model.model_validate(data)
    assert message in str(caught.value)
    return caught.value


def test_an_offer_matched_to_a_variant_names_the_variant() -> None:
    offer = dumped(ex.commerce().offers[0])
    assert offer["variant_matched"] is True
    refused(C.Offer, {**offer, "variant_id": None}, "variant_matched needs a variant_id")
    assert C.Offer.model_validate({**offer, "variant_id": None, "variant_matched": False}).variant_id is None


def test_criterion_keys_are_unique() -> None:
    data = dumped(ex.criteria())
    data["criteria"][1]["key"] = data["criteria"][0]["key"]
    refused(C.CriteriaSet, data, "criterion keys must be unique")


def test_with_simulations_every_ranked_product_has_its_chance_of_being_first() -> None:
    data = dumped(ex.decision())
    assert data["method"] == "monte_carlo"
    data["ranked"][-1]["chance_first"] = None
    refused(C.DecideResult, data, "with simulations, every ranked product needs chance_first")


def test_a_products_variant_ids_are_unique() -> None:
    data = dumped(ex.match().products[0])
    data["variants"] = [data["variants"][0], data["variants"][0]]
    refused(C.Product, data, "variant ids must be unique")


def test_a_match_result_has_each_product_id_once() -> None:
    data = dumped(ex.match())
    data["products"] = [data["products"][0], data["products"][0]]
    refused(C.MatchResult, data, "product ids must be unique")


def test_the_examples_basis_is_none_with_no_score_estimated_or_opinion_otherwise() -> None:
    value = ex.verify().values[0]
    assert ex._basis(value) == "opinion"
    unknown = C.ResolvedValue.model_validate(
        {**dumped(value), "state": "unknown", "score": None, "supporting_claim_ids": []}
    )
    assert ex._basis(unknown) is None
    estimated = C.ResolvedValue.model_validate({**dumped(value), "state": "estimated", "supporting_claim_ids": []})
    assert ex._basis(estimated) == "estimated"


@pytest.mark.parametrize("value", [None, {"size": "16"}])
def test_a_hard_rule_id_for_a_value_of_another_type_reads_like_the_rule_and_is_stable(value: object) -> None:
    made = hard_rule_id("ram_gb", "==", value)
    assert made.startswith("ram_gb_is_") and len(made) == len("ram_gb_is_") + 10
    assert made == hard_rule_id("ram_gb", "==", value)
    assert made != hard_rule_id("ram_gb", "==", "none")  # not the same as the text "none"


@pytest.mark.parametrize(
    ("change", "field"),
    [({"attribute": "Not A Slug"}, "attribute"), ({"operator": "about"}, "operator")],
)
def test_a_hard_rule_with_a_bad_field_is_refused_for_that_field_never_for_its_id(
    change: dict[str, Any], field: str
) -> None:
    """The id is made only from fields that passed: with one that failed, pydantic never makes it, and says so."""
    data = {"attribute": "ram_gb", "operator": ">=", "value": 16, "source_text": "at least 16 GB", **change}
    error = refused(C.HardRule, data, field)
    assert [(e["loc"], e["type"]) for e in error.errors()][1:] == [(("id",), "default_factory_not_called")]
    assert error.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize(
    "data",
    [
        {"operator": ">=", "value": 16},
        {"attribute": "ram_gb", "operator": "about", "value": 16},
        {"attribute": "ram_gb"},
    ],
)
def test_the_id_maker_given_fields_that_failed_answers_invalid(data: dict[str, Any]) -> None:
    """Its guard for fields that failed. Through HardRule it is never reached on pydantic 2.10 and later (above)."""
    assert _id_from(data) == "invalid"
    assert _id_from({"attribute": "ram_gb", "operator": ">=", "value": 16}) == hard_rule_id("ram_gb", ">=", 16)


def test_a_budget_keeps_to_one_currency() -> None:
    refused(
        C.Budget,
        {"min": {"amount": 100, "currency": "USD"}, "max": {"amount": 70000, "currency": "INR"}},
        "budget min and max must use the same currency",
    )


def test_a_question_step_carries_a_question() -> None:
    state = C.InterviewState(session_id=ex.SESSION_ID, intent=ex.intent(), criteria=ex.criteria())
    refused(
        C.InterviewStep,
        {"kind": "question", "message": "One more question.", "state": dumped(state), "questions_asked": 1},
        "a 'question' step carries a question and no rubric",
    )


def test_research_names_the_source_types_it_reached() -> None:
    research = ex.research()
    assert research.source_types_reached == {s.type for s in research.sources}
    assert C.SourceType.REDDIT in research.source_types_reached
    empty = C.ResearchResult(queries=["quiet fan for a bedroom"])
    assert empty.source_types_reached == set()


def test_a_rubric_names_each_criterion_once() -> None:
    data = dumped(ex.rubric())
    data["weights"][1]["key"] = data["weights"][0]["key"]
    refused(C.Rubric, data, "each criterion may appear only once in the rubric")


@pytest.mark.parametrize(("weights", "message"), [({}, "no weights to normalize"), ({"a": -1.0}, "cannot be negative")])
def test_normalize_refuses_no_weights_and_negative_ones(weights: dict[str, float], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        C.normalize(weights)


def test_a_known_value_cites_its_claims_and_has_a_score_or_a_value() -> None:
    value = dumped(ex.verify().values[0])
    assert value["state"] == "known"
    refused(C.ResolvedValue, {**value, "supporting_claim_ids": []}, "a known value must cite the claims behind it")
    refused(C.ResolvedValue, {**value, "score": None, "value": None}, "a known value needs a score or a value")
