"""Explain's words for a product in the unchecked tier (US-31, D-103): ranked like any other, with one code sentence
saying what decide couldn't check, in "can't tell"'s own words. Never "best match", never a budget or rule called met,
and the reasons, which name the shopper's own budget and rules, stay in code's sentences: never in a call to a
provider (D-91). Every product and request here is made up."""

from __future__ import annotations

from typing import Any

from app.contracts import Explanation
from app.contracts import examples as ex
from app.explain.evidence import evidence_request
from app.explain.facts import facts_for
from app.explain.paragraph import MAX_SENTENCES
from app.explain.readability import GRADE_LIMIT, grade
from app.explain.templates import UNCHECKED_LEAD, template

RAM = "We couldn't confirm it has at least 16 GB RAM"


def tiered(**extra: Any) -> Any:
    decision = ex.decision_with_unchecked_tier()
    item = decision.ranked[-1]
    return type(item).model_validate({**item.model_dump(), **extra}) if extra else item


def texts(explanation: Explanation) -> list[str]:
    return [s.text for s in explanation.sentences]


def test_a_tier_product_says_what_could_not_be_checked() -> None:
    said = texts(template(facts_for(tiered(), ex.claims())))
    assert said[0] == "It ranks #4 with a score of 85 out of 100."
    assert f"{UNCHECKED_LEAD} we couldn't confirm it has at least 16 GB RAM." in said
    assert not any("best match" in t.casefold() or "within your" in t.casefold() for t in said)


def test_several_reasons_go_in_one_sentence_in_order() -> None:
    reasons = ["We couldn't find its price", RAM]
    said = texts(template(facts_for(tiered(unchecked=["price_inr", "ram_gb"], unchecked_reasons=reasons), [])))
    line = next(t for t in said if t.startswith(UNCHECKED_LEAD))
    assert line == f"{UNCHECKED_LEAD} we couldn't find its price; we couldn't confirm it has at least 16 GB RAM."
    assert grade(line) <= GRADE_LIMIT


def test_a_very_long_list_of_reasons_keeps_the_sentence_within_its_limit() -> None:
    reasons = [
        f"We couldn't find its spec number {n} anywhere we looked, in any source we read today" for n in range(8)
    ]
    keys = [f"spec_{n}" for n in range(8)]
    said = texts(template(facts_for(tiered(unchecked=keys, unchecked_reasons=reasons), [])))
    line = next(t for t in said if t.startswith(UNCHECKED_LEAD))
    assert len(line) <= 400 and line.endswith("and more.")


def test_a_checked_product_has_no_such_sentence() -> None:
    checked = ex.decision_with_unchecked_tier().ranked[0]
    assert not any(t.startswith(UNCHECKED_LEAD) for t in texts(template(facts_for(checked, ex.claims()))))


def test_the_sentence_never_pushes_a_paragraph_past_its_limit() -> None:
    # Ten criteria, all unverified, a tie and the community line: the most a template has. The community line gives way.
    keys = [f"criterion_{n}" for n in range(10)]
    contributions = [
        {
            "criterion_key": k,
            "score": 9.0 - n * 0.5,
            "normalized_weight": 0.1,
            "contribution": round((9.0 - n * 0.5) * 0.1, 4),
            "state": "estimated",
            "basis": "estimated",
        }
        for n, k in enumerate(keys)
    ]
    item = tiered(contributions=contributions, tied_with=["prd_orion_play_15"])
    facts = facts_for(item, [])
    said = texts(template(facts, community_only=True))
    assert len(said) <= MAX_SENTENCES
    assert any(t.startswith(UNCHECKED_LEAD) for t in said)


def test_the_reasons_never_reach_the_evidence_call() -> None:
    reasons = ["We couldn't find its price", RAM]
    first = ex.decision().ranked[0]  # a product with public quotes, put in the tier
    data = {**first.model_dump(), "label": None, "confidence": "low", "unchecked": ["price_inr", "ram_gb"]}
    item = type(first).model_validate({**data, "unchecked_reasons": reasons})
    facts = facts_for(item, ex.claims())
    request = evidence_request(facts, ex.claims())
    assert request is not None  # it is asked for evidence sentences, as any ranked product is
    assert not any(reason in repr(request) for reason in reasons)
    assert any(t.startswith(UNCHECKED_LEAD) for t in texts(template(facts)))
