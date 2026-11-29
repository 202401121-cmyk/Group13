"""The unchecked tier (US-31, US-26, S6-1, D-103): a product held only by a rule decide couldn't check is ranked below
every checked product, saying what it couldn't check, instead of being left out as "can't tell".

- No failed rule and at least one unknown: ranked in the tier. A known failure still filters a product out.
- Each tier is decided as before, on its own: the same score, simulations and ties. The tier never gets best match or
  runner-up, its confidence is low, and with a checked product above it its chance of being first is 0.
- With nothing checked, the tier stands alone with no label, and the stage's note says why in one sentence.
- A product the tier can't hold, one with no score at all, stays "can't tell", as before (older saved results too).
Every product, price and request here is made up.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

from app.contracts import DecideResult, HardRule, Product, ResolvedValue, StageContext
from app.decide import WeightedDecideStage, decide, decision
from app.decide.decision import decide_with_notes
from app.decide.notes import NO_CHECKED_NOTE, NOT_RANKED_NOTE, decide_note
from app.decide.scoring import MAX_RANKED
from tests.unit.decide.build import (
    RULE_RAM,
    decide_input,
    disputed,
    filtered,
    known,
    product,
    ranked_ids,
    rubric,
)

A, B = "prd_alpha_one", "prd_bravo_two"
X, Y, Z = "prd_xray_tier", "prd_yankee_tier", "prd_zulu_tier"
BUDGET = 70000.0
PRICE = "We couldn't find its price"


def battery(pid: str, score: float) -> ResolvedValue:
    return known(pid, "battery_life", score=score)


def priced(pid: str, price: float) -> ResolvedValue:
    return known(pid, "price_inr", value=price)


def run(products: list[Product], values: list[ResolvedValue], **extra: Any) -> DecideResult:
    return decide(decide_input(rubric(budget_max=BUDGET, **extra), products, values))


def tier_of(result: DecideResult) -> list[str]:
    return [r.product_id for r in result.ranked if r.unchecked]


def by_id(result: DecideResult, pid: str) -> Any:
    return next(r for r in result.ranked if r.product_id == pid)


def test_a_product_held_only_by_an_unknown_price_ranks_below_every_checked_one() -> None:
    result = run([product(X), product(A)], [battery(A, 5.0), priced(A, 60000), battery(X, 9.0)])
    assert ranked_ids(result) == [A, X]  # X scores higher, but it is below every checked product
    assert tier_of(result) == [X]
    tiered = by_id(result, X)
    assert tiered.unchecked == ["price_inr"]
    assert tiered.unchecked_reasons == [PRICE]  # can't tell's own words: the price is never claimed as within budget
    assert tiered.label is None and tiered.confidence == "low"
    assert tiered.chance_first == 0.0  # a checked product always comes first
    assert by_id(result, A).label == "best_match"
    assert X not in {f.product_id for f in result.filtered}
    assert result.method == "monte_carlo"


def test_every_product_unchecked_ranks_the_tier_alone_with_no_label() -> None:
    result = run([product(X), product(Y)], [battery(X, 9.0), battery(Y, 5.0)])
    assert ranked_ids(result) == [X, Y]
    assert tier_of(result) == [X, Y]
    assert all(r.label is None and r.confidence == "low" for r in result.ranked)
    chances = [r.chance_first for r in result.ranked]
    assert chances[0] is not None and chances[0] > 0.5  # alone, the tier's own chances: one of them comes first
    assert result.filtered == []


def test_one_checked_product_above_many_unchecked() -> None:
    scores = {f"prd_tier_{n}": 3.0 + n for n in range(6)}
    products = [product(A), *[product(pid) for pid in scores]]
    values = [battery(A, 2.0), priced(A, 50000), *[battery(pid, s) for pid, s in scores.items()]]
    result = run(products, values)
    assert ranked_ids(result)[0] == A
    assert by_id(result, A).label == "best_match"
    assert tier_of(result) == sorted(scores, key=lambda pid: -scores[pid])  # the tier in decide's own order
    assert [r.label for r in result.ranked[1:]] == [None] * 6  # no runner-up from the tier
    assert all(r.chance_first == 0.0 for r in result.ranked[1:])
    assert [r.rank for r in result.ranked] == list(range(1, 8))


def test_a_product_unchecked_on_two_rules_names_both() -> None:
    result = run([product(A), product(X)], [battery(A, 5.0), priced(A, 60000), battery(X, 7.0)], rules=[RULE_RAM])
    # A has no RAM value either, so with a RAM rule nothing is checked: both are in the tier
    tiered = by_id(result, X)
    assert tiered.unchecked == ["price_inr", "ram_gb"]
    assert tiered.unchecked_reasons == [PRICE, "We couldn't find its RAM, so we can't check \"at least 16 GB RAM\""]
    assert by_id(result, A).unchecked == ["ram_gb"]


def test_a_product_unchecked_on_more_rules_than_the_contract_holds_keeps_the_first_ten() -> None:
    rules = [
        HardRule(attribute=f"spec_{n:02d}", operator=">=", value=1, source_text=f"at least 1 of spec {n}")
        for n in range(11)
    ]
    result = run([product(X)], [battery(X, 7.0)], rules=rules)  # its price and 11 rules unknown: 12 in all
    tiered = by_id(result, X)
    assert tiered.unchecked == ["price_inr", *(f"spec_{n:02d}" for n in range(9))]
    assert len(tiered.unchecked_reasons) == 10 and tiered.unchecked_reasons[0] == PRICE


def test_a_reason_longer_than_the_contract_holds_is_cut() -> None:
    wifi = HardRule(attribute="wifi", operator="==", value="Wi-Fi 7", source_text="Wi-Fi 7")
    sides = [(f"Wi-Fi 6E with a very long made-up name number {n} " + "x" * 70, None) for n in range(4)]
    values = [battery(X, 7.0), priced(X, 60000), disputed(X, "wifi", value="Wi-Fi 6E " + "y" * 80, others=sides)]
    reason = by_id(run([product(X)], values, rules=[wifi]), X).unchecked_reasons[0]
    assert len(reason) == 400 and reason.endswith("...") and reason.startswith("Sources disagree")


def test_a_known_failure_beside_an_unknown_still_filters_it_out() -> None:
    result = run([product(A), product(X)], [battery(A, 5.0), priced(A, 90000), battery(X, 7.0)], rules=[RULE_RAM])
    assert filtered(result, A) == ("filtered_out", ["₹90,000 is above your ₹70,000 budget"], "price_inr")
    assert ranked_ids(result) == [X]


def test_a_tie_never_joins_the_two_tiers() -> None:
    values = [battery(A, 7.0), priced(A, 60000), battery(B, 7.0), priced(B, 61000), battery(X, 7.0), battery(Y, 7.0)]
    result = run([product(A), product(B), product(X), product(Y)], values)
    checked, tier = {A, B}, {X, Y}
    for ranked in result.ranked:
        own = tier if ranked.unchecked else checked
        assert set(ranked.tied_with) <= own - {ranked.product_id}
    assert set(by_id(result, X).tied_with) == {Y}  # within the tier, still too close to call
    assert set(by_id(result, A).tied_with) == {B}


def test_simulations_never_put_an_unchecked_product_above_a_checked_one() -> None:
    values = [battery(A, 1.0), priced(A, 69000), battery(B, 2.0), priced(B, 1000), battery(X, 10.0), battery(Y, 9.5)]
    result = run([product(X), product(Y), product(A), product(B)], values)
    assert ranked_ids(result)[:2] == [B, A] and set(ranked_ids(result)[2:]) == {X, Y}
    checked = [r.chance_first or 0.0 for r in result.ranked if not r.unchecked]
    assert sum(checked) == pytest.approx(1.0)
    assert all((r.chance_first or 0.0) <= min(checked) for r in result.ranked if r.unchecked)


def test_a_product_with_no_score_at_all_stays_cant_tell() -> None:
    # No product has evidence on any criterion: nothing to rank on, so the tier can't hold one (D-103 item 5)
    result = run([product(A), product(X)], [priced(A, 60000)])
    assert ranked_ids(result) == [A] and by_id(result, A).score is None
    assert filtered(result, X) == ("cant_tell", [PRICE], "price_inr")


def test_checked_products_with_nothing_to_rank_on_sit_above_a_scored_tier() -> None:
    result = run([product(A), product(B), product(X)], [priced(A, 60000), priced(B, 50000), battery(X, 6.0)])
    assert ranked_ids(result) == [A, B, X]  # the checked two by name, with no score; then the tier, scored on its own
    assert [r.score for r in result.ranked[:2]] == [None, None]
    assert by_id(result, X).score is not None and tier_of(result) == [X]
    assert result.method == "weighted" and all(r.label is None for r in result.ranked)
    note = decide_note(result)  # the checked ones have no score, so the shopper is told why, as before the tier
    assert note is not None and note.startswith(NOT_RANKED_NOTE)


def test_without_the_tier_decide_holds_them_as_before() -> None:
    inp = decide_input(rubric(budget_max=BUDGET), [product(A), product(X)], [battery(A, 5.0), priced(A, 60000)])
    held = decide_input(inp.rubric, inp.products, [*inp.values, battery(X, 9.0)])
    before, _ = decide_with_notes(held, tier=False)
    assert ranked_ids(before) == [A] and filtered(before, X) == ("cant_tell", [PRICE], "price_inr")
    assert all(not r.unchecked for r in before.ranked)


def test_the_tier_fills_only_the_room_the_ranking_has_left() -> None:
    checked = [f"prd_checked_{n:02d}" for n in range(MAX_RANKED - 2)]
    tier = [f"prd_tier_{n}" for n in range(5)]
    values = [v for n, pid in enumerate(checked) for v in (battery(pid, 1 + n % 9), priced(pid, 50000))]
    values += [battery(pid, 9.0 - n) for n, pid in enumerate(tier)]
    result = decide(
        decide_input(rubric(budget_max=BUDGET), [product(p) for p in checked + tier], values), weighted_only=True
    )
    assert len(result.ranked) == MAX_RANKED
    assert tier_of(result) == tier[:2]  # the two best of the tier fill the last places
    for pid in tier[2:]:
        assert filtered(result, pid) == ("cant_tell", [PRICE], "price_inr")


def test_the_weighted_ranking_alone_keeps_the_tiers_and_no_chances() -> None:
    inp = decide_input(
        rubric(budget_max=BUDGET), [product(A), product(X)], [battery(A, 5.0), priced(A, 60000), battery(X, 9.0)]
    )
    result = decide(inp, weighted_only=True)
    assert result.method == "weighted" and ranked_ids(result) == [A, X]
    assert all(r.chance_first is None for r in result.ranked)
    assert by_id(result, X).gap_to_leader == 0.0  # 90 against the leader's 50: a gap is never below 0


def test_the_tier_falls_back_to_its_weighted_order_when_its_simulations_fail(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real = decision.simulate
    calls = {"n": 0}

    def second_fails(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("the tier's simulations broke")
        return real(*args, **kwargs)

    monkeypatch.setattr(decision, "simulate", second_fails)
    values = [battery(A, 5.0), priced(A, 60000), battery(X, 9.0), battery(Y, 9.0)]
    result = run([product(A), product(X), product(Y)], values)
    assert result.method == "monte_carlo" and ranked_ids(result) == [A, X, Y]  # the tier by score, then id
    assert [r.chance_first for r in result.ranked[1:]] == [0.0, 0.0]
    assert all(r.tied_with == [] for r in result.ranked[1:])
    assert "the tier's simulations failed (RuntimeError)" in caplog.text


def test_the_tier_alone_falls_back_to_the_weighted_ranking(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("broken")

    monkeypatch.setattr(decision, "simulate", broken)
    result = run([product(X), product(Y)], [battery(X, 4.0), battery(Y, 9.0)])
    assert result.method == "weighted" and ranked_ids(result) == [Y, X]
    assert all(r.chance_first is None and r.unchecked for r in result.ranked)


def test_the_order_of_the_products_given_changes_nothing() -> None:
    products = [product(A), product(B), product(X), product(Y), product(Z)]
    values = [battery(A, 6.0), priced(A, 60000), battery(B, 3.0), priced(B, 1000)]
    values += [battery(X, 9.0), battery(Y, 4.0), battery(Z, 8.0)]
    first = run(products, values)
    shuffled = products[:]
    random.Random(7).shuffle(shuffled)
    assert run(shuffled, values) == first


def test_a_tier_product_keeps_how_a_ram_rule_passed_through_its_version() -> None:
    ram = HardRule(attribute="ram_gb", operator=">=", value=8, unit="GB", source_text="at least 8 GB RAM")
    named = product(X, name="Vela Pro 14 (8GB RAM, 512GB SSD)")
    result = run([named], [battery(X, 6.0)], rules=[ram])
    tiered = by_id(result, X)
    assert tiered.unchecked == ["price_inr"]
    assert tiered.rule_notes and "8 GB" in tiered.rule_notes[0]


def test_the_note_says_why_nothing_is_called_the_best_match() -> None:
    alone = run([product(X), product(Y)], [battery(X, 9.0), battery(Y, 5.0)])
    note = decide_note(alone)
    assert note is not None and note.startswith(NO_CHECKED_NOTE)
    assert NO_CHECKED_NOTE.count(".") == 1  # one sentence
    with_checked = run([product(A), product(X)], [battery(A, 5.0), priced(A, 60000), battery(X, 9.0)])
    assert NO_CHECKED_NOTE not in (decide_note(with_checked) or "")


def test_the_stage_passes_the_note_on_for_its_search() -> None:
    stage = WeightedDecideStage()
    inp = decide_input(rubric(budget_max=BUDGET), [product(X)], [battery(X, 9.0)])
    stage.run(inp, StageContext(search_id="srch_tier00001"))
    assert (stage.coverage_note("srch_tier00001") or "").startswith(NO_CHECKED_NOTE)
