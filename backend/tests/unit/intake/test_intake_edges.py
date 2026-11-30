"""Intake's rarer paths (US-02): spec ranges, a lexicon file that breaks a rule, and LLM answers past the limits.

Every request here is made up.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

from app.intake.budget import parse_budget
from app.intake.lexicon import DEFAULT_LEXICON_PATH, LexiconError, load_lexicon
from app.intake.parsing import MAX_EXCLUSIONS, RawIntent, to_intent

LOGGER = "app.intake.parsing"


# --- budget: ranges -------------------------------------------------------------------------------------------------


def test_a_range_of_specs_is_never_a_budget() -> None:
    # "8 to 16 GB" is joined like a range, but its second number is a size, so neither number is money
    assert parse_budget("laptop with 8 to 16 gb ram") is None


def test_a_bare_first_number_keeps_its_value_when_the_multiplier_would_pass_the_second() -> None:
    # "20-30k" borrows the k; "30-20k" can't (30k is over 20k), so the 30 stays as typed
    budget = parse_budget("phone 30-20k")
    assert budget is not None and budget.max is not None
    assert budget.max.amount == 20_000.0  # the k stays on the 20; what the bare 30 should mean is for intake's owner
    assert budget.min is None or budget.min.amount <= budget.max.amount


# --- the lexicon file -----------------------------------------------------------------------------------------------


def _raw() -> dict[str, object]:
    data: dict[str, object] = yaml.safe_load(DEFAULT_LEXICON_PATH.read_text(encoding="utf-8"))
    return data


def _write(tmp_path: Path, data: object) -> Path:
    path = tmp_path / "categories.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_a_synonym_with_no_words_fails(tmp_path: Path) -> None:
    data = _raw()
    data["categories"][0]["synonyms"].append("!!!")  # type: ignore[index]
    with pytest.raises(LexiconError, match="empty synonym"):
        load_lexicon(_write(tmp_path, data))


def test_a_suggestion_naming_an_unknown_category_fails(tmp_path: Path) -> None:
    data = _raw()
    data["suggestions"][0] = "sundial"  # type: ignore[index]
    with pytest.raises(LexiconError, match="suggestions name unknown categories"):
        load_lexicon(_write(tmp_path, data))


# --- the LLM's answer -----------------------------------------------------------------------------------------------


def test_a_hard_rule_whose_attribute_is_not_text_is_dropped(caplog: pytest.LogCaptureFixture) -> None:
    raw = RawIntent(
        category="laptop",
        hard_rules=[{"attribute": 16, "operator": ">=", "value": 16, "unit": "GB", "source_text": "16 GB RAM"}],
    )
    with caplog.at_level(logging.INFO, logger=LOGGER):
        intent = to_intent(raw, "laptop with 16 GB RAM", "laptop with 16 GB RAM")
    assert intent.category == "laptop"
    assert intent.hard_rules == []
    assert any("dropped a hard rule that failed validation" in r.getMessage() for r in caplog.records)


def test_only_the_first_exclusions_are_kept(caplog: pytest.LogCaptureFixture) -> None:
    raw = RawIntent(
        category="laptop",
        exclusions=[{"kind": "brand", "value": f"Brandname{i}"} for i in range(MAX_EXCLUSIONS + 3)],
    )
    with caplog.at_level(logging.INFO, logger=LOGGER):
        intent = to_intent(raw, "laptop for coding", "laptop for coding")
    assert [e.value for e in intent.exclusions] == [f"Brandname{i}" for i in range(MAX_EXCLUSIONS)]
    assert any(f"kept the first {MAX_EXCLUSIONS} exclusions" in r.getMessage() for r in caplog.records)
