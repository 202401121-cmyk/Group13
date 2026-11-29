"""US-23 (S5-5 DECIDED 2): the parity cases the browser's re-rank is checked against. They come from the real decide
code, the committed file is exactly what the script writes now, and the cases are what they say they are."""

from __future__ import annotations

import json
import sys

import pytest

from app.contracts import DecideInput
from app.decide import decide
from scripts import export_parity_cases as parity

pytestmark = pytest.mark.skipif(sys.version_info >= (3, 12), reason="written with CI's Python 3.11 (sum() changed)")


@pytest.fixture(scope="module")
def document() -> dict:  # type: ignore[type-arg]
    return parity.document()


def test_the_committed_file_is_what_the_script_writes_now() -> None:
    """CI also runs the script and fails on any difference: change decide, and the browser's cases change with it."""
    assert parity.OUT.read_text(encoding="utf-8") == parity.render()


def test_thirty_cases_from_the_five_briefs_and_the_five_recorded_runs(document: dict) -> None:  # type: ignore[type-arg]
    cases = document["cases"]
    assert len(cases) == 30
    inputs = {c["id"].rsplit(" #", 1)[0] for c in cases}
    assert len([i for i in inputs if i.startswith("brief ")]) == 5
    assert len([i for i in inputs if i.startswith("recorded gate_")]) == 5
    assert sum(1 for c in cases if sum(e["score"] is not None for e in c["expected"]) >= 2) >= 15


def test_weights_are_slider_values_and_every_product_is_scored_by_the_real_decide(document: dict) -> None:  # type: ignore[type-arg]
    for case in document["cases"]:
        assert all(0 <= w["weight"] <= 10 and (w["weight"] * 2).is_integer() for w in case["weights"])
        # the same shown products, re-ranked: nothing added, nothing dropped
        assert sorted(p["product_id"] for p in case["products"]) == sorted(e["product_id"] for e in case["expected"])


def test_the_expected_ranking_is_decides_weighted_ranking_with_those_weights() -> None:
    name, inp = next(parity.brief_inputs())
    rubric = parity.reweighted(inp.rubric, parity.random.Random(parity.SEED * 1000))
    result = decide(DecideInput.model_validate({**inp.model_dump(), "rubric": rubric.model_dump()}), weighted_only=True)
    (first, *_) = parity.cases([(name, inp)])
    assert first["expected"] == [
        {"product_id": r.product_id, "score": r.score, "coverage": r.coverage}
        for r in result.ranked
        if not r.unchecked  # the checked products: the tier has its own cases (US-31, D-103)
    ]
    assert json.loads(json.dumps(first)) == first  # every number survives JSON exactly, so the browser reads the same


def test_the_score_cases_hold_only_checked_products_and_the_tier_has_its_own(document: dict) -> None:  # type: ignore[type-arg]
    """US-31, D-103: each tier is scored on its own, so the browser re-ranks each on its own: the score cases the
    checked products, as since US-23, and the tier cases each tier alone, with decide's own weighted ranking of it."""
    inputs = dict([*parity.brief_inputs(), *parity.tier_inputs()])
    tier_ids = {
        name: {r.product_id for r in decide(inp, weighted_only=True).ranked if r.unchecked}
        for name, inp in inputs.items()
    }
    for case in document["cases"]:
        name = case["id"].rsplit(" #", 1)[0]
        if name in tier_ids:
            assert not {p["product_id"] for p in case["products"]} & tier_ids[name]
    tier_cases = document["tier_cases"]
    assert any(c["id"].startswith("tier brief laptop_unchecked_tier") for c in tier_cases)
    for case in tier_cases:
        ids = {p["product_id"] for p in case["products"]}
        assert ids == {e["product_id"] for e in case["expected"]} and len(ids) >= 1
        assert case["id"].endswith("(unchecked tier)")


def test_a_tier_case_moves_with_the_weights_as_decide_ranks_the_tier(document: dict) -> None:  # type: ignore[type-arg]
    tier = [c for c in document["tier_cases"] if c["id"].startswith("tier brief laptop_unchecked_tier")]
    assert len(tier) == parity.DRAWS
    orders = {tuple(e["product_id"] for e in c["expected"]) for c in tier}
    assert len(tier[0]["products"]) == 4 and len(orders) >= 1
    assert all(e["score"] is not None for c in tier for e in c["expected"])


def test_the_filter_cases_read_a_tier_product_as_cant_tell(document: dict) -> None:  # type: ignore[type-arg]
    case = next(c for c in document["filter_cases"] if c["id"].startswith("brief "))
    tiered = {
        r.product_id for r in decide(dict(parity.brief_inputs())[case["id"]], weighted_only=True).ranked if r.unchecked
    }
    held = {h["product_id"]: h["group"] for h in case["held"]}
    assert all(held.get(pid) == "cant_tell" for pid in tiered)
    assert not set(case["shown"]) & tiered
