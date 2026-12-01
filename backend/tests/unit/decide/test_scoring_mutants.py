"""US-18, US-19, US-31 and S4-24: the edges of scoring, the decision and the variant words that the main decide tests
leave open (S6-6, mutation testing). Plain code, never a model. Every product and request here is made up.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

import pytest

from app.contracts import (
    DecideResult,
    Product,
    RankedProduct,
    ResolvedValue,
    ValueState,
)
from app.decide import decide, decision
from app.decide.decision import MAX_UNCHECKED_REASON, decide_with_notes
from app.decide.directions import Better, directions_for
from app.decide.scoring import Values, evidence, rank, rank_with_notes, reading
from app.decide.simulation import simulate
from app.decide.variants import variant_word
from tests.unit.decide.build import decide_input, known, product, rubric

A, B, C, D = "prd_alpha_one", "prd_bravo_two", "prd_charlie_three", "prd_delta_four"
X, Y = "prd_xray_tier", "prd_yankee_tier"
BATTERY = "battery_life"
BUDGET = 70000.0
HIGHER: dict[str, Better] = {BATTERY: "higher"}


@pytest.fixture(autouse=True, scope="module")
def _directions_read() -> None:
    """The directions' config is read once per process, inside decide's time limit: read it before any test runs, so
    a slow first read never decides whether a test's simulations finish in time."""
    directions_for([BATTERY], "laptop")


def _values(values: Sequence[ResolvedValue]) -> Values:
    return {(v.product_id, v.criterion_key): v for v in values}


def _compared(pids: Sequence[str], values: Sequence[ResolvedValue]) -> dict[str, float]:
    """Each product's battery score from evidence(), by product id (only those that have one)."""
    scores = evidence([product(p) for p in pids], [BATTERY], _values(values), HIGHER)
    return {pid: found[BATTERY].score for pid, found in scores.items() if BATTERY in found}


def _hours(pid: str, hours: float) -> ResolvedValue:
    return known(pid, BATTERY, value=f"{hours:g} hours")


def _battery(pid: str, score: float) -> ResolvedValue:
    return known(pid, BATTERY, score=score)


def _priced(pid: str) -> ResolvedValue:
    return known(pid, "price_inr", value=60000.0)


def _by_id(ranked: Sequence[RankedProduct], pid: str) -> RankedProduct:
    return next(r for r in ranked if r.product_id == pid)


def _tiered(products: list[Product], values: list[ResolvedValue], **kwargs: Any) -> DecideResult:
    """A decision with a budget: a product with no price is held by it and goes to the unchecked tier."""
    return decide(decide_input(rubric(budget_max=BUDGET), products, values), **kwargs)


def _decision_logs(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "app.decide.decision"]


# --- reading a stated value ---------------------------------------------------------------------------------------


def test_a_yes_or_no_value_reads_as_1_or_0() -> None:
    assert reading(True, "has_backlight") == ("yes_no", 1.0)
    assert reading(False, "has_backlight") == ("yes_no", 0.0)
    assert reading(" Yes ", "has_backlight") == ("yes_no", 1.0)
    assert reading("false", "has_backlight") == ("yes_no", 0.0)


def test_a_number_with_a_known_unit_word_is_read_in_its_dimension() -> None:
    assert reading("10 hours", BATTERY) == ("time", 10.0)
    assert reading("up to 10 hours of video playback", BATTERY) == ("time", 10.0)  # words around a known unit
    assert reading("up to 10 widgets", BATTERY) is None  # words around a unit we don't know


def test_a_bare_number_takes_the_unit_its_attribute_names() -> None:
    assert reading(8, "ram_gb") == ("data", 8.0)


def test_an_amount_too_large_to_convert_is_not_read() -> None:
    assert reading(1e308, "storage_tb") is None  # 1e308 TB in the base unit is past any float


# --- comparing stated values -----------------------------------------------------------------------------------------


def test_a_product_with_no_value_does_not_stop_the_others_being_compared() -> None:
    assert _compared((A, B, C), [_hours(B, 10), _hours(C, 20)]) == {B: 1.0, C: 9.0}


def test_an_estimated_value_is_never_compared_as_a_stated_one() -> None:
    guess = ResolvedValue(
        product_id=C, criterion_key=BATTERY, state=ValueState.ESTIMATED, score=5.0, value="40 hours", confidence=0.3
    )
    assert _compared((A, B, C), [_hours(A, 10), _hours(B, 20), guess]) == {A: 1.0, B: 9.0, C: 5.0}


def test_values_exactly_1_percent_apart_are_the_same() -> None:
    assert _compared((A, B), [_hours(A, 99), _hours(B, 100)]) == {A: 5.0, B: 5.0}


def test_a_compared_score_is_kept_to_2_decimals() -> None:
    assert _compared((A, B, C), [_hours(A, 10), _hours(B, 13), _hours(C, 19)]) == {A: 1.0, B: 3.67, C: 9.0}


# --- scoring and ranking ---------------------------------------------------------------------------------------------


def test_a_missing_criterion_takes_its_peers_average_to_2_decimals() -> None:
    values = [_battery(A, 7.0), _battery(B, 8.0), _battery(C, 8.0)]
    ranked = rank([product(p) for p in (A, B, C, D)], rubric(), _values(values))
    guessed = _by_id(ranked, D).contributions[0]
    assert guessed.score == 7.67
    assert isinstance(guessed.score, float)
    assert guessed.state is ValueState.ESTIMATED and guessed.basis == "estimated"
    assert guessed.contribution == 7.67


def test_contributions_keep_4_decimals_and_the_score_2() -> None:
    weights = (("battery_life", 1.0), ("display", 2.0))
    values = [_battery(A, 7.0), known(A, "display", score=8.0)]
    (only,) = rank([product(A)], rubric(weights=weights), _values(values))
    assert [c.contribution for c in only.contributions] == [2.3333, 5.3333]
    assert only.score == 76.67


def test_with_nothing_to_rank_on_no_criterion_contributes_anything() -> None:
    ranked = rank([product(A), product(B)], rubric(weights=(("battery_life", 1.0), ("display", 1.0))), {})
    assert [r.score for r in ranked] == [None, None]
    assert {c.contribution for r in ranked for c in r.contributions} == {0.0}


def test_the_first_two_are_labelled_and_each_gap_is_from_the_leader() -> None:
    values = [_battery(A, 9.0), _battery(B, 5.07), _battery(C, 2.0)]
    ranked = rank([product(p) for p in (A, B, C)], rubric(), _values(values))
    assert [r.product_id for r in ranked] == [A, B, C]
    assert [r.label for r in ranked] == ["best_match", "runner_up", None]
    assert [r.gap_to_leader for r in ranked] == [0.0, 39.3, 70.0]


def test_confidence_reads_the_lead_over_the_next_product_not_the_last() -> None:
    values = [_battery(A, 9.0), _battery(B, 8.8), _battery(C, 5.0)]
    ranked = rank([product(p) for p in (A, B, C)], rubric(), _values(values))
    assert [r.confidence for r in ranked] == ["medium", "high", "medium"]  # A is only 2 points ahead of B


def test_rank_with_notes_names_the_compared_criteria() -> None:
    ranked, compared = rank_with_notes(
        [product(A), product(B)], rubric(), _values([_hours(A, 5), _hours(B, 9)]), HIGHER
    )
    assert [r.product_id for r in ranked] == [B, A]
    assert compared == [BATTERY]


# --- the decision ----------------------------------------------------------------------------------------------------


def test_decide_with_notes_simulates_unless_asked_not_to() -> None:
    inp = decide_input(rubric(), [product(A), product(B)], [_battery(A, 9.0), _battery(B, 5.0)])
    assert decide_with_notes(inp)[0].method == "monte_carlo"
    assert decide_with_notes(inp, weighted_only=True)[0].method == "weighted"


def test_the_tier_compares_its_stated_values_too() -> None:
    products = [product(A), product(B), product(X), product(Y)]
    values = [_priced(A), _priced(B), _hours(A, 10), _hours(B, 12), _hours(X, 8), _hours(Y, 20)]
    result = _tiered(products, values)
    assert [r.product_id for r in result.ranked if r.unchecked] == [Y, X]
    assert {f.product_id for f in result.filtered}.isdisjoint({X, Y})


def test_decide_without_the_tier_leaves_cant_tell_products_out() -> None:
    values = [_priced(A), _battery(A, 5.0), _battery(X, 9.0)]
    result = _tiered([product(A), product(X)], values, tier=False)
    assert [r.product_id for r in result.ranked] == [A]
    assert [(f.product_id, f.group) for f in result.filtered] == [(X, "cant_tell")]


def test_a_tier_standing_alone_past_its_time_limit_falls_back_to_the_weighted_ranking(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(decision, "TIME_LIMIT_S", -1.0)  # the deadline has passed before the simulations start
    caplog.set_level(logging.WARNING, logger="app.decide.decision")
    result = _tiered([product(X), product(Y)], [_battery(X, 9.0), _battery(Y, 5.0)])
    assert result.method == "weighted"
    assert [r.product_id for r in result.ranked] == [X, Y]
    assert all(r.chance_first is None for r in result.ranked)
    assert _decision_logs(caplog) == [
        "decide: the simulations failed (SimulationTimeout); the plain weighted ranking stands"
    ]


def test_when_only_the_tiers_simulations_fail_its_weighted_order_stands_below_the_checked_ones(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real = simulate

    def tier_fails(products: Sequence[Product], *args: Any, **kwargs: Any) -> list[RankedProduct]:
        if any(p.id in (X, Y) for p in products):
            raise RuntimeError("made-up failure")
        return real(products, *args, **kwargs)

    monkeypatch.setattr(decision, "simulate", tier_fails)
    caplog.set_level(logging.WARNING, logger="app.decide.decision")
    values = [_priced(A), _priced(B), _battery(A, 9.0), _battery(B, 5.0), _battery(X, 3.0), _battery(Y, 8.0)]
    result = _tiered([product(p) for p in (A, B, X, Y)], values)
    assert result.method == "monte_carlo"
    assert [r.product_id for r in result.ranked] == [A, B, Y, X]
    assert [r.chance_first for r in result.ranked[2:]] == [0.0, 0.0]
    assert _decision_logs(caplog) == ["decide: the tier's simulations failed (RuntimeError); its weighted order stands"]


def test_a_tier_products_gap_is_from_the_first_checked_products_score() -> None:
    values = [_priced(A), _battery(A, 9.0), _battery(X, 5.07)]
    for weighted_only in (False, True):
        result = _tiered([product(A), product(X)], values, weighted_only=weighted_only)
        tiered = _by_id(result.ranked, X)
        assert tiered.unchecked == ["price_inr"]
        assert tiered.gap_to_leader == 39.3


def test_a_leader_scoring_0_leaves_no_gap_to_a_tier_product_scoring_0() -> None:
    result = _tiered([product(A), product(X)], [_priced(A), _battery(A, 0.0), _battery(X, 0.0)], weighted_only=True)
    assert [(r.product_id, r.score, r.gap_to_leader) for r in result.ranked] == [(A, 0.0, 0.0), (X, 0.0, 0.0)]


def test_a_reason_at_the_length_limit_is_kept_whole() -> None:
    exact = "a" * MAX_UNCHECKED_REASON
    assert decision._clipped(exact) == exact


def test_a_reason_over_the_limit_loses_its_trailing_space_not_its_leading_one() -> None:
    long = " " + "a" * 395 + "  " + "b" * 100
    clipped = decision._clipped(long)
    assert clipped == " " + "a" * 395 + "..."
    assert len(clipped) <= MAX_UNCHECKED_REASON


# --- variant words ---------------------------------------------------------------------------------------------------


def test_only_a_ram_or_storage_word_with_at_most_its_unit_is_a_variant_word() -> None:
    assert variant_word("ram_gb") == "ram"
    assert variant_word("storage") == "storage"
    assert variant_word("ram_size") is None  # a second word that is no unit
    assert variant_word("ssd_size_gb") is None  # two words before the unit


# --- the decision: a tier product scoring 0, and when only the weighted ranking stands --------------------------------


def test_a_tier_product_scoring_0_is_the_leaders_whole_score_behind() -> None:
    result = _tiered([product(A), product(X)], [_priced(A), _battery(A, 9.0), _battery(X, 0.0)], weighted_only=True)
    assert [(r.product_id, r.score, r.gap_to_leader) for r in result.ranked] == [(A, 90.0, 0.0), (X, 0.0, 90.0)]


def test_checked_products_with_no_score_above_a_scored_tier_get_one_weighted_ranking(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A is checked (priced) but has nothing to rank on; X, unpriced, has a battery score: no simulations run."""
    caplog.set_level(logging.WARNING, logger="app.decide.decision")
    result = _tiered([product(A), product(X)], [_priced(A), _battery(X, 9.0)])
    assert result.method == "weighted"
    assert [(r.product_id, r.score) for r in result.ranked] == [(A, None), (X, 90.0)]
    assert all(r.chance_first is None for r in result.ranked)
    assert _decision_logs(caplog) == []


def test_a_decision_with_no_products_is_a_weighted_one() -> None:
    result = _tiered([], [])
    assert (result.method, result.ranked, result.filtered) == ("weighted", [], [])
