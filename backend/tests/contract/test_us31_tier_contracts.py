"""US-31 (S6-1, D-103): schema 1.12.0. A product held only by a rule decide couldn't check (a price or a spec it found
no value for) is ranked in a tier below every checked product, saying what it couldn't check (D-23: additive, so a
result saved before 1.12.0 still reads).

- `RankedProduct.unchecked`: the hard-rule attributes decide couldn't check ("price_inr", "ram_gb"), empty for a checked
  product; `unchecked_reasons`: the plain words "can't tell" uses for them.
- A product in the tier is never labelled best match or runner-up, its confidence is at most low, and it always has a
  score: one with no score at all stays in the filtered list's "can't tell" group.
- Every checked product comes before the tier, each tier is in score order with the weighted ranking, and a tie never
  joins products of the two tiers.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import app.contracts as C
from app.contracts import examples as ex
from tests.contract.schema_check import schema_errors

SHARED = Path(__file__).resolve().parents[3] / "shared" / "contracts"
A, B, X, Y = "prd_alpha_one", "prd_bravo_two", "prd_xray_tier", "prd_yankee_tier"
PRICE = "We couldn't find its price"


def ranked(pid: str, rank: int, score: float | None, **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "product_id": pid,
        "rank": rank,
        "score": score,
        "contributions": [
            {
                "criterion_key": "battery_life",
                "score": None if score is None else score / 10,
                "normalized_weight": 0.0 if score is None else 1.0,
                "contribution": 0.0 if score is None else score / 10,
                "state": "unknown" if score is None else "known",
            }
        ],
        "coverage": 0.0 if score is None else 1.0,
        "confidence": "low",
        "gap_to_leader": 0.0,
    }
    return {**entry, **extra}


def tier(pid: str, rank: int, score: float | None, **extra: Any) -> dict[str, Any]:
    return ranked(pid, rank, score, unchecked=["price_inr"], unchecked_reasons=[PRICE], **extra)


def result(items: list[dict[str, Any]], method: str = "weighted", **extra: Any) -> C.DecideResult:
    return C.DecideResult.model_validate({"ranked": items, "method": method, **extra})


def test_the_schema_is_at_least_1_12_0_everywhere() -> None:
    """US-42 moved it to 1.13.0 and US-37 to 1.14.0; the tier's fields stay from 1.12.0."""
    assert tuple(int(part) for part in C.SCHEMA_VERSION.split(".")) >= (1, 12, 0)
    assert ex.search_result().schema_version == C.SCHEMA_VERSION
    assert (SHARED / "VERSION").read_text(encoding="utf-8").strip() == C.SCHEMA_VERSION


def test_a_checked_product_has_no_unchecked_and_older_results_still_read() -> None:
    old = ranked(A, 1, 80.0, label="best_match")  # as saved before 1.12.0: neither field
    product = C.RankedProduct.model_validate(old)
    assert product.unchecked == [] and product.unchecked_reasons == []
    saved = ex.decision().model_dump(mode="json")
    for item in saved["ranked"]:
        item.pop("unchecked")
        item.pop("unchecked_reasons")
    assert C.DecideResult.model_validate(saved) == ex.decision()


def test_a_tier_product_says_what_it_could_not_check_in_cant_tells_words() -> None:
    product = C.RankedProduct.model_validate(
        ranked(X, 2, 60.0, unchecked=["price_inr", "ram_gb"], unchecked_reasons=[PRICE, "We couldn't find its ram"])
    )
    assert product.unchecked == ["price_inr", "ram_gb"]
    assert product.unchecked_reasons == [PRICE, "We couldn't find its ram"]


@pytest.mark.parametrize(
    ("extra", "why"),
    [
        ({"unchecked": ["price_inr"]}, "says why"),
        ({"unchecked_reasons": [PRICE]}, "says why"),
        ({"unchecked": ["price_inr", "price_inr"], "unchecked_reasons": [PRICE]}, "once"),
        ({"unchecked": ["Price INR"], "unchecked_reasons": [PRICE]}, "pattern"),
        ({"unchecked": ["price_inr"], "unchecked_reasons": [""]}, "at least 1"),
        ({"unchecked": ["price_inr"], "unchecked_reasons": [PRICE], "label": "best_match"}, "never labelled"),
        ({"unchecked": ["price_inr"], "unchecked_reasons": [PRICE], "label": "runner_up"}, "never labelled"),
        ({"unchecked": ["price_inr"], "unchecked_reasons": [PRICE], "confidence": "medium"}, "at most low"),
        ({"unchecked": ["price_inr"], "unchecked_reasons": [PRICE], "confidence": "high"}, "at most low"),
    ],
)
def test_the_tier_rules_on_one_product(extra: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        C.RankedProduct.model_validate(ranked(X, 2, 60.0, **extra))


def test_a_tier_product_always_has_a_score() -> None:
    with pytest.raises(ValidationError, match="has a score"):
        C.RankedProduct.model_validate(tier(X, 1, None))


def test_every_checked_product_comes_before_the_tier() -> None:
    ok = result([ranked(A, 1, 50.0, label="best_match"), tier(X, 2, 90.0)])
    assert [r.product_id for r in ok.ranked] == [A, X]
    with pytest.raises(ValidationError, match="before the unchecked tier"):
        result([tier(X, 1, 90.0), ranked(A, 2, 50.0)])


def test_the_weighted_order_holds_within_each_tier_not_across_it() -> None:
    # The tier is scored on its own (each tier in decide's score order), so a tier product may score above a checked one
    result([ranked(A, 1, 50.0), ranked(B, 2, 40.0), tier(X, 3, 95.0), tier(Y, 4, 70.0)])
    with pytest.raises(ValidationError, match="ranks follow the score"):
        result([ranked(A, 1, 50.0), tier(X, 2, 70.0), tier(Y, 3, 95.0)])


def test_with_simulations_a_tier_product_never_outranks_a_checked_ones_chance() -> None:
    result(
        [
            ranked(A, 1, 50.0, chance_first=0.7),
            ranked(B, 2, 45.0, chance_first=0.3),
            tier(X, 3, 95.0, chance_first=0.0),
        ],
        method="monte_carlo",
    )
    with pytest.raises(ValidationError, match="chance of being first"):
        result([ranked(A, 1, 50.0, chance_first=0.4), tier(X, 2, 95.0, chance_first=0.6)], method="monte_carlo")


def test_a_tie_never_joins_the_two_tiers() -> None:
    result([ranked(A, 1, 50.0), tier(X, 2, 60.0, tied_with=[Y]), tier(Y, 3, 59.9, tied_with=[X])])
    with pytest.raises(ValidationError, match="tie"):
        result([ranked(A, 1, 50.0, tied_with=[X]), tier(X, 2, 50.0, tied_with=[A])])


def test_checked_products_with_no_score_may_sit_above_a_scored_tier() -> None:
    # Nothing to rank the checked products on, but the tier's own evidence ranks it: each tier is scored on its own
    mixed = result([ranked(A, 1, None), ranked(B, 2, None), tier(X, 3, 70.0)])
    assert [r.score for r in mixed.ranked] == [None, None, 70.0]
    with pytest.raises(ValidationError, match="no score, or none does"):
        result([ranked(A, 1, None), ranked(B, 2, 40.0), tier(X, 3, 70.0)])
    with pytest.raises(ValidationError, match="no product is labelled"):
        result([ranked(A, 1, None, label="best_match"), tier(X, 2, 70.0)])


def test_nothing_checked_ranks_the_tier_alone_with_no_label() -> None:
    alone = result([tier(X, 1, 90.0), tier(Y, 2, 70.0)])
    assert all(r.label is None and r.unchecked for r in alone.ranked)


def test_the_export_and_its_schema_carry_the_new_fields() -> None:
    schema = json.loads((SHARED / "schema" / "DecideResult.json").read_text(encoding="utf-8"))
    ranked = json.dumps(schema)
    assert '"unchecked"' in ranked and '"unchecked_reasons"' in ranked
    example = ex.decision_with_unchecked_tier()
    written = json.loads((SHARED / "examples" / "decision_with_unchecked_tier.json").read_text(encoding="utf-8"))
    assert written == example.model_dump(mode="json")
    assert schema_errors(written, schema) == []
    assert [bool(r.unchecked) for r in example.ranked] == [False, False, False, True]
    tiered = example.ranked[3]
    assert tiered.label is None and tiered.confidence == "low" and tiered.chance_first == 0.0
    assert tiered.unchecked == ["ram_gb"]
    assert tiered.unchecked_reasons == ["We couldn't confirm it has at least 16 GB RAM"]
    assert tiered.product_id not in {f.product_id for f in example.filtered}
