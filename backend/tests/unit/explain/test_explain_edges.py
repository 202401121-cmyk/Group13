"""Explain's rarer paths (US-20): a product with nothing scored, a template that already fills the paragraph, and a
word with no letters. Made-up products only.
"""

from __future__ import annotations

from dataclasses import replace

from app.contracts import ValueState
from app.explain.facts import OUT_OF, allowed_numbers, facts_for
from app.explain.paragraph import MAX_SENTENCES, paragraph
from app.explain.parsing import Draft
from app.explain.readability import syllables
from app.explain.templates import NAMES_PER_SENTENCE, template

from .build import contribution, every_claim, nova, ranked


def test_a_ranked_product_with_no_scored_criterion_has_no_trade_off() -> None:
    product = ranked(
        "Blank Book 3",
        1,
        contribution("battery_life", None, 0.6, ValueState.UNKNOWN),
        contribution("weight", None, 0.4, ValueState.UNKNOWN),
    )
    facts = facts_for(product, [])
    assert facts.score == 0  # ranked, but nothing behind the score
    assert (facts.top, facts.trade_off) == ((), None)
    assert facts.unverified == ("battery_life", "weight")


def test_an_unranked_product_may_name_only_its_rank_and_the_scales() -> None:
    product = ranked("Blank Book 4", 5, contribution("battery_life", None, 1.0, ValueState.UNKNOWN), scored=False)
    facts = facts_for(product, [])
    assert facts.score is None
    assert allowed_numbers(facts) == [*OUT_OF, 5.0]  # no score of its own to name


def test_evidence_gets_no_room_when_code_already_fills_the_paragraph() -> None:
    base = facts_for(nova(), every_claim())
    extra = {f"made_up_gap_{i}": f"made up gap {i}" for i in range(3 * NAMES_PER_SENTENCE)}
    full = replace(base, tied=True, unverified=tuple(extra), labels={**base.labels, **extra})
    code = template(full, [])
    assert len(code.sentences) == MAX_SENTENCES  # rank, the tie, 3 strengths, 3 sentences of unchecked criteria
    kept = [Draft("battery_life", "Reviewers say its battery lasts a full working day.", ("clm_made_up_1",), ("q",))]
    assert paragraph(full, [], kept, "llm_checked") == code  # code's sentences, word for word: none dropped


def test_a_word_with_no_letters_has_no_syllables() -> None:
    assert syllables("2024") == 0
    assert syllables("—") == 0
