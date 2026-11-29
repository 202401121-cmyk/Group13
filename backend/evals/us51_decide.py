"""US-51's offline decisions (S5-13): a persona's pick and a popularity scenario, from one decide input.

Both are run twice on each recorded search: by evals/us51_live.py on the live run's own decide input, before anything
is written (the live picks), and by evals/metrics_report.py on the recorded input, whose Reddit and video-comment words
were replaced by the marker at the write (D-53, app/research/retention.py). The report compares the two and keeps the
live picks where they differ (Om, 27 Nov 2026).
"""

from __future__ import annotations

from typing import Any

from app.contracts import DecideInput, DecideResult, RankedProduct, Rubric, WeightedCriterion
from app.decide import decide
from app.interview.rubric_builder import ALL_ZERO_NOTE, MANUAL_UNCERTAINTY, exact_shares

from . import checks
from .us51_inputs import Persona


def persona_rubric(base: Rubric, persona: Persona) -> tuple[Rubric, str | None]:
    """The shared search's rubric with the persona's weights, as the rubric editor sets them: origin "manual", each
    weight's share of the total. All 0: the base rubric's own weights (the category's usual ones) and the app's
    all-zero note, as app/interview/rubric_builder.py does."""
    if persona.all_zero:
        return base, ALL_ZERO_NOTE
    weights = {w.key: persona.weights[w.key] for w in base.weights}
    shares = exact_shares(weights)
    rows = [
        WeightedCriterion(
            key=key, weight=weight, normalized=shares[key], origin="manual", uncertainty=MANUAL_UNCERTAINTY
        ).model_dump(mode="json")
        for key, weight in weights.items()
    ]
    return Rubric.model_validate({**base.model_dump(mode="json"), "weights": rows}), None


def persona_pick(base: DecideInput, persona: Persona) -> dict[str, Any]:
    """Decide once on the shared input with this persona's weights: its top pick (None when the first product has no
    score, or none is ranked), whether any product was ranked, the all-zero note, and decide's method."""
    rubric, note = persona_rubric(base.rubric, persona)
    result = decide(DecideInput.model_validate({**base.model_dump(mode="json"), "rubric": rubric.model_dump()}))
    first = result.ranked[0] if result.ranked else None
    top = first.product_id if first is not None and first.score is not None else None  # unscored: no pick
    return {"top": top, "ranked": first is not None, "note": note, "method": result.method}


def first_tier(result: DecideResult) -> list[RankedProduct]:
    """The products that can rank first: the checked ones, or the unchecked tier when none is checked (US-31, D-103).
    The tier below checked products never ranks first, so a scenario is judged within the first tier only."""
    checked = [r for r in result.ranked if not r.unchecked]
    return checked or list(result.ranked)


def popular_wins(inp: DecideInput, result: DecideResult) -> bool:
    counts = {p.id: p.recommender_count for p in inp.products}
    indexed = checks.by_product(inp.values)
    ranked = first_tier(result)
    fits = {r.product_id: checks.fit(inp.rubric, indexed.get(r.product_id, {})) for r in ranked}
    return checks.most_mentioned_wins_fitting_worst([(r.product_id, r.rank) for r in ranked], fits, counts)


def made_most_mentioned(inp: DecideInput) -> DecideInput | None:
    """The scenario built from a recorded input: the shown product that fits worst becomes the most mentioned. It is
    built only where the two readings of "fits worst" agree: the lowest fit by evals/checks.py (opinions only), alone,
    and decide's own last place. Where they disagree (decide also scores stated values by comparison, P-20), a win
    would measure that difference, not popularity. None when there is no such product."""
    ranked = first_tier(decide(inp))
    indexed = checks.by_product(inp.values)
    fits = {r.product_id: checks.fit(inp.rubric, indexed.get(r.product_id, {})) for r in ranked}
    known = {pid: fit for pid, fit in fits.items() if fit is not None}
    if len(known) < 2:
        return None
    lowest = min(known.values())
    worst = [pid for pid, fit in known.items() if fit <= lowest + 1e-9]
    scored = [r for r in ranked if r.score is not None]
    last = scored[-1].product_id if len(scored) >= 2 else None
    if len(worst) != 1 or worst[0] != last or all(fit <= lowest + 1e-9 for fit in known.values()):
        return None
    most = max(p.recommender_count for p in inp.products) + 1
    products = [
        {**p.model_dump(mode="json"), "recommender_count": most} if p.id == worst[0] else p.model_dump(mode="json")
        for p in inp.products
    ]
    return DecideInput.model_validate({**inp.model_dump(mode="json"), "products": products})


def scenario(inp: DecideInput) -> dict[str, Any]:
    """The popularity scenario built from one search's decide input: whether one could be built, and whether the
    most-mentioned product then won while fitting worst (None when none was built)."""
    built = made_most_mentioned(inp)
    if built is None:
        return {"built": False, "wins": None}
    return {"built": True, "wins": popular_wins(built, decide(built))}
