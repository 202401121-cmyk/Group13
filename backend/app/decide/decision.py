"""One decision (US-17 to US-19): filter in code, then rank what is shown. The LLM never filters or ranks (DR-01).

The ranking comes from 1,000 seeded simulations (US-19, simulation.py, method "monte_carlo"). The plain weighted
ranking (scoring.py) is its starting point and its fallback: it stands when nothing has a score to rank on (S3-10b's
"not ranked"), and, with one log line, when the simulations fail for any reason, running past TIME_LIMIT_S from the
start of the decision included.

The unchecked tier (US-31, US-26, D-103). A product that failed no rule but had one decide couldn't check (no price, or
no RAM value) is still "can't tell" to the filter, but it is ranked, not left out: below every checked product, in a
tier of its own. Each tier is decided exactly as decide always decides, on its own: the same score, simulations, ties
and fallbacks, so the checked products come out as they did before the tier existed. In the tier:
- `unchecked` names what it couldn't check, `unchecked_reasons` says it in "can't tell"'s own words;
- no label: best match and runner-up go only to checked products; confidence low;
- with a checked product above it, its chance of being first is 0 (a checked product always comes first); alone, it
  keeps its own simulated chance;
- a tie is only ever between two products of the same tier.
A product the tier can't hold stays "can't tell", as before: when the tier has nothing to rank on (no score at all), and
when the ranking's 50 places are full. With nothing checked, the tier stands alone and the note says why (notes.py).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from typing import Literal

from app.contracts import DecideInput, DecideResult, FilteredProduct, Product, RankedProduct, Rubric

from .directions import Better, directions_for
from .rules import FilterOutcome, Values, filter_products, index_values
from .scoring import MAX_RANKED, Confidence, rank_with_notes
from .simulation import TIME_LIMIT_S, simulate

log = logging.getLogger(__name__)

Method = Literal["monte_carlo", "weighted"]


def decide_with_notes(
    inp: DecideInput, *, weighted_only: bool = False, tier: bool = True
) -> tuple[DecideResult, list[str]]:
    """decide(), and the criteria scored by comparing the shown products' stated values (US-18), for the decide note.
    DecideResult has no notes field, so the stage passes them on through its coverage note. `weighted_only` gives the
    plain weighted ranking, with no simulations: for a measure of the weights themselves (evals/interview_sim.py).
    `tier=False` leaves every "can't tell" product out, as decide did before the unchecked tier: for the measure of the
    tier itself (evals/unchecked_tier.py). A product only one community talked about is a step less sure (US-42)."""
    result, notes = _decided(inp, weighted_only=weighted_only, tier=tier)
    return one_step_lower(result, {c.product_id for c in inp.community if c.label == "single_source"}), notes


LOWER: dict[Confidence, Confidence] = {"high": "medium", "medium": "low", "low": "low"}


def one_step_lower(result: DecideResult, single_source: set[str]) -> DecideResult:
    """Each ranked product only one community talked about, one confidence step lower (US-42): high to medium, medium
    to low; low stays low. Its rank, score and label stay: this is how sure we are, not how good it is."""
    if not any(r.product_id in single_source and r.confidence != "low" for r in result.ranked):
        return result
    ranked = [
        {**r.model_dump(), "confidence": LOWER[r.confidence]} if r.product_id in single_source else r.model_dump()
        for r in result.ranked
    ]
    return DecideResult.model_validate({**result.model_dump(), "ranked": ranked})


def _decided(inp: DecideInput, *, weighted_only: bool, tier: bool) -> tuple[DecideResult, list[str]]:
    deadline = time.monotonic() + TIME_LIMIT_S
    values = index_values(inp.values, {p.id for p in inp.products})
    rubric = inp.rubric
    outcome = filter_products(inp.products, rubric.budget, rubric.hard_rules, rubric.exclusions, values)
    directions = directions_for([w.key for w in rubric.weights], rubric.category)
    ranked, compared = rank_with_notes(outcome.shown, rubric, values, directions)
    candidates = _candidates(inp.products, outcome) if tier else []
    tier_ranked, tier_compared = rank_with_notes(candidates, rubric, values, directions) if candidates else ([], [])
    if any(r.score is None for r in tier_ranked):
        tier_ranked = []  # nothing to rank the tier on: it can't hold them, so they stay "can't tell" (D-103 item 5)
    tier_ranked = tier_ranked[: MAX_RANKED - len(ranked)]
    notes = [key for key in (w.key for w in rubric.weights) if key in compared or key in tier_compared]
    weighted = _result(ranked, tier_ranked, outcome, "weighted", chance_zero=False)
    checked_scored = any(r.score is not None for r in ranked)
    if weighted_only or not (checked_scored or (tier_ranked and not ranked)):
        # asked for, nothing to rank on, or checked products with no score above a scored tier: one weighted ranking
        return weighted, notes
    try:
        simulated = simulate(outcome.shown, rubric, values, directions, inp.seed, deadline=deadline) if ranked else []
    except Exception as exc:  # the plain weighted result stands (build rule 9). The type only, never its text
        log.warning("decide: the simulations failed (%s); the plain weighted ranking stands", type(exc).__name__)
        return weighted, notes
    tier_simulated = _tier_simulated(
        tier_ranked, candidates, rubric, values, directions, inp.seed, deadline, alone=not ranked
    )
    if tier_simulated is None and not ranked:
        return weighted, notes  # the tier stands alone and its simulations failed: its plain weighted ranking
    return _result(simulated, tier_simulated or tier_ranked, outcome, "monte_carlo", chance_zero=bool(ranked)), notes


def _candidates(products: Sequence[Product], outcome: FilterOutcome) -> list[Product]:
    """The "can't tell" products, in the order given: each failed no rule and couldn't be checked on at least one."""
    return [p for p in products if p.id in outcome.unknowns]


def _tier_simulated(
    tier: list[RankedProduct],
    candidates: Sequence[Product],
    rubric: Rubric,
    values: Values,
    directions: Mapping[str, Better],
    seed: int,
    deadline: float,
    *,
    alone: bool,
) -> list[RankedProduct] | None:
    """The tier's own simulations, or None when it has none: its weighted order then stands, with no ties. Alone, a
    failure is decide's own (the whole result is weighted); below checked products it only loses the tier its ties."""
    if not tier:
        return []
    kept = {r.product_id for r in tier}
    products = [p for p in candidates if p.id in kept]  # the tier as ranked: within the ranking's 50 places
    try:
        drawn = simulate(products, rubric, values, directions, seed, deadline=deadline)
    except Exception as exc:  # the tier's weighted order stands (build rule 9). The type only, never its text
        if not alone:
            log.warning("decide: the tier's simulations failed (%s); its weighted order stands", type(exc).__name__)
        else:
            log.warning("decide: the simulations failed (%s); the plain weighted ranking stands", type(exc).__name__)
        return None
    return [r for r in drawn if r.product_id in kept]


MAX_UNCHECKED = 10  # RankedProduct's limit on what a tier product couldn't have checked, and on its reasons
MAX_UNCHECKED_REASON = 400  # and on each reason's length


def _clipped(text: str) -> str:
    """A reason cut to the contract's length: a long "Sources disagree" one can pass it."""
    return text if len(text) <= MAX_UNCHECKED_REASON else text[: MAX_UNCHECKED_REASON - 3].rstrip() + "..."


def _result(
    checked: list[RankedProduct],
    tier: list[RankedProduct],
    outcome: FilterOutcome,
    method: Method,
    *,
    chance_zero: bool,
) -> DecideResult:
    """The checked products, then the tier: ranks run on, the tier unlabelled at low confidence, its gap from the first
    product's score, and with checked products above it no chance of being first. Each keeps its rule notes."""
    leader = next((r.score for r in [*checked, *tier] if r.score is not None), None)
    tiered: list[RankedProduct] = []
    held = {f.product_id: f for f in outcome.filtered}
    for n, item in enumerate(tier):
        reason = held[item.product_id]
        data = {
            **item.model_dump(),
            "rank": len(checked) + n + 1,
            "label": None,
            "confidence": "low",
            "gap_to_leader": round(max(0.0, (leader or 0.0) - (item.score or 0.0)), 2),
            "unchecked": outcome.unknowns[item.product_id][:MAX_UNCHECKED],
            "unchecked_reasons": [_clipped(text) for text in reason.reasons][:MAX_UNCHECKED],
        }
        if chance_zero:
            data["chance_first"] = 0.0
        if method == "weighted":
            data["chance_first"] = None
        tiered.append(RankedProduct.model_validate(data))
    ranked_ids = {r.product_id for r in tiered}
    filtered: list[FilteredProduct] = [f for f in outcome.filtered if f.product_id not in ranked_ids]
    return DecideResult(
        ranked=_noted([*checked, *tiered], outcome),
        filtered=filtered,
        relaxation_hint=outcome.relaxation_hint,
        method=method,
        checked_values=outcome.checked,
    )


def _noted(ranked: list[RankedProduct], outcome: FilterOutcome) -> list[RankedProduct]:
    """Each ranked product with how a RAM or storage rule passed through one of its versions, if one did (S4-24)."""
    return [
        RankedProduct.model_validate({**r.model_dump(), "rule_notes": outcome.rule_notes[r.product_id]})
        if outcome.rule_notes.get(r.product_id)
        else r
        for r in ranked
    ]


def decide(inp: DecideInput, *, weighted_only: bool = False, tier: bool = True) -> DecideResult:
    """The same input and seed always give the same result (DecideInput.seed draws the simulations)."""
    return decide_with_notes(inp, weighted_only=weighted_only, tier=tier)[0]
