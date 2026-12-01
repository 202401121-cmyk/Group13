"""US-42 (S6-20): a product only one community talked about gets one step lower confidence; its rank, score and label
stay. Every product here is made up."""

from __future__ import annotations

from app.contracts import CommunitySignal, DecideInput, DecideResult
from app.decide.decision import LOWER, decide, decide_with_notes, one_step_lower

from .build import decide_input, known, product, rubric

LEAD, NEXT, LAST = "prd_alpha_one", "prd_bravo_two", "prd_charlie_three"


def _inp(*signals: CommunitySignal) -> DecideInput:
    values = [known(LEAD, "battery_life", score=9.5), known(NEXT, "battery_life", score=6.0)]
    values.append(known(LAST, "battery_life", score=5.9))
    base = decide_input(rubric(), [product(LEAD), product(NEXT), product(LAST)], values)
    return DecideInput.model_validate({**base.model_dump(), "community": [s.model_dump() for s in signals]})


def _confidence(result: DecideResult) -> dict[str, str]:
    return {r.product_id: r.confidence for r in result.ranked}


def test_the_steps_go_down_one_at_a_time_and_stop_at_low() -> None:
    assert LOWER == {"high": "medium", "medium": "low", "low": "low"}


def test_a_single_source_product_is_one_step_less_sure_and_keeps_its_place() -> None:
    plain = decide(_inp())
    signal = CommunitySignal(product_id=LEAD, label="single_source", communities=["r/gym"])
    lowered = decide(_inp(signal))
    before, after = _confidence(plain), _confidence(lowered)
    assert after[LEAD] == LOWER[before[LEAD]] and before[LEAD] != "low"
    assert {k: v for k, v in after.items() if k != LEAD} == {k: v for k, v in before.items() if k != LEAD}
    assert [(r.product_id, r.rank, r.score, r.label) for r in lowered.ranked] == [
        (r.product_id, r.rank, r.score, r.label) for r in plain.ranked
    ]


def test_consistent_and_split_products_keep_their_confidence() -> None:
    plain = decide(_inp())
    others = decide(
        _inp(
            CommunitySignal(product_id=LEAD, label="consistent", communities=["r/gym", "r/running"]),
            CommunitySignal(product_id=NEXT, label="split", communities=["r/gym", "r/running"]),
        )
    )
    assert others == plain


def test_nothing_to_lower_gives_the_same_result_back() -> None:
    result, notes = decide_with_notes(_inp())
    lowest = DecideResult.model_validate(
        {**result.model_dump(), "ranked": [{**r.model_dump(), "confidence": "low"} for r in result.ranked]}
    )
    assert one_step_lower(lowest, {LEAD, NEXT}) is lowest
    assert one_step_lower(result, set()) is result
    assert one_step_lower(result, {"prd_not_ranked"}) is result
    assert notes == decide_with_notes(_inp(CommunitySignal(product_id=LEAD, label="single_source")))[1]
