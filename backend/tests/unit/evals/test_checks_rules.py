"""The safety-floor checks (evals/checks.py): every operator, unit and exclusion kind, read apart from decide."""

from __future__ import annotations

from typing import Any

import pytest

from app.contracts import Budget, Exclusion, HardRule, Money, Product, ResolvedValue, Rubric, ValueState
from app.contracts.rubric import WeightedCriterion
from evals import checks

PID = "prd_test_one"
CLAIM = "clm_0000000a"


def _value(key: str, value: Any, state: ValueState = ValueState.KNOWN) -> ResolvedValue:
    claims = [CLAIM] if state in (ValueState.KNOWN, ValueState.DISPUTED) else []
    conflicts = [CLAIM] if state == ValueState.DISPUTED else []
    score = 5.0 if state == ValueState.ESTIMATED else None
    return ResolvedValue(
        product_id=PID,
        criterion_key=key,
        state=state,
        value=value,
        score=score,
        confidence=0.9,
        supporting_claim_ids=claims,
        conflicting_claim_ids=conflicts,
    )


def _rule(attribute: str, operator: Any, value: Any, unit: str | None = None, active: bool = True) -> HardRule:
    return HardRule(
        attribute=attribute, operator=operator, value=value, unit=unit, source_text="made up", active=active
    )


def _rubric(
    budget: Budget | None = None, rules: list[HardRule] | None = None, exclusions: list[Exclusion] | None = None
) -> Rubric:
    weight = WeightedCriterion(key="performance", weight=5.0, normalized=1.0, origin="default")
    return Rubric(
        category="laptop", budget=budget, hard_rules=rules or [], exclusions=exclusions or [], weights=[weight]
    )


def _product(name: str = "Nova Book 14", brand: str | None = None) -> Product:
    return Product(id=PID, name=name, brand=brand)


# --- _base: numbers in base units -----------------------------------------------------------------------------------


def test_a_boolean_is_never_read_as_a_number() -> None:
    assert checks._base(True, None) is None
    assert checks._base(False, "gb") is None


def test_a_number_without_a_unit_is_taken_as_written() -> None:
    assert checks._base(16, None) == 16.0
    assert checks._base(1.5, "kg") == 1500.0
    assert checks._base(3, "parsecs") is None


def test_written_text_is_read_with_its_own_unit_or_the_rules() -> None:
    assert checks._base("1,200", None) == 1200.0  # no unit written, none given: the bare number
    assert checks._base("2 TB", "gb") == 2000.0  # the written unit wins
    assert checks._base("14", "inch") == pytest.approx(35.56)  # none written: the rule's unit
    assert checks._base("3 furlongs", None) is None  # a unit not in the table: can't check
    assert checks._base("about sixteen", None) is None  # not a number at all


# --- _rule_break: each operator ---------------------------------------------------------------------------------------


def test_an_unknown_or_missing_value_cannot_be_checked() -> None:
    rule = _rule("ram_gb", ">=", 16.0)
    assert checks._rule_break(rule, None) is None
    assert checks._rule_break(rule, _value("ram_gb", None, ValueState.UNKNOWN)) is None


def test_a_yes_no_rule_reads_yes_and_no_text() -> None:
    wants = _rule("has_backlight", "==", True)
    assert checks._rule_break(wants, _value("has_backlight", "Yes")) is False
    assert checks._rule_break(wants, _value("has_backlight", "no")) is True
    assert checks._rule_break(wants, _value("has_backlight", "maybe")) is None
    refuses = _rule("has_backlight", "!=", True)
    assert checks._rule_break(refuses, _value("has_backlight", True)) is True


def test_numeric_operators_compare_in_base_units() -> None:
    assert checks._rule_break(_rule("ram_gb", ">=", 16.0), _value("ram_gb", "8 GB")) is True
    assert checks._rule_break(_rule("weight_kg", "<=", 1.5), _value("weight_kg", "1400 g")) is False
    assert checks._rule_break(_rule("ram_gb", "==", 16.0), _value("ram_gb", 16.0)) is False
    assert checks._rule_break(_rule("ram_gb", "==", 16.0), _value("ram_gb", 8.0)) is True
    assert checks._rule_break(_rule("ram_gb", "!=", 16.0), _value("ram_gb", 16.0)) is True
    assert checks._rule_break(_rule("ram_gb", "!=", 16.0), _value("ram_gb", 32.0)) is False


def test_a_numeric_rule_with_an_operator_that_does_not_fit_numbers_cannot_be_checked() -> None:
    assert checks._rule_break(_rule("ram_gb", "contains", 16.0), _value("ram_gb", 16.0)) is None


def test_an_unreadable_number_cannot_be_checked() -> None:
    assert checks._rule_break(_rule("ram_gb", ">=", 16.0), _value("ram_gb", "lots")) is None


def test_the_rules_own_unit_is_used_before_the_key_suffix() -> None:
    rule = _rule("screen_size", ">=", 14.0, unit="INCH")
    assert checks._rule_break(rule, _value("screen_size", "13 in")) is True


def test_text_operators_read_one_value_or_a_list() -> None:
    assert checks._rule_break(_rule("os", "==", "Windows"), _value("os", " windows ")) is False
    assert checks._rule_break(_rule("os", "in", ["Linux", "macOS"]), _value("os", "Windows")) is True
    assert checks._rule_break(_rule("os", "!=", "Windows"), _value("os", "Windows")) is True
    assert checks._rule_break(_rule("os", "not_in", ["Linux"]), _value("os", "Windows")) is False
    assert checks._rule_break(_rule("ports", "contains", "hdmi"), _value("ports", "USB-C, HDMI 2.1")) is False
    assert checks._rule_break(_rule("ports", "contains", ["thunderbolt"]), _value("ports", "USB-C")) is True


def test_a_text_rule_with_a_numeric_only_operator_cannot_be_checked() -> None:
    assert checks._rule_break(_rule("os", ">=", "Windows"), _value("os", "Windows")) is None


# --- breaks: budget, rules and exclusions -----------------------------------------------------------------------------


def test_a_price_below_the_minimum_is_a_break() -> None:
    rubric = _rubric(budget=Budget(min=Money(amount=40000), max=Money(amount=70000)))
    assert checks.breaks(rubric, _product(), {"price_inr": _value("price_inr", 30000.0)}) == (["below the minimum"], [])
    assert checks.breaks(rubric, _product(), {"price_inr": _value("price_inr", 50000.0)}) == ([], [])


def test_a_budget_with_only_a_minimum_ignores_the_top() -> None:
    rubric = _rubric(budget=Budget(min=Money(amount=40000)))
    assert checks.breaks(rubric, _product(), {"price_inr": _value("price_inr", 990000.0)}) == ([], [])


def test_no_budget_means_no_price_check() -> None:
    assert checks.breaks(_rubric(), _product(), {}) == ([], [])


def test_an_inactive_rule_is_skipped_and_an_unreadable_one_is_unknown() -> None:
    rubric = _rubric(rules=[_rule("ram_gb", ">=", 16.0, active=False), _rule("ssd_gb", ">=", 512.0)])
    assert checks.breaks(rubric, _product(), {"ram_gb": _value("ram_gb", 4.0)}) == ([], ["ssd_gb"])


def test_a_brand_exclusion_matches_the_brand_or_the_names_first_word() -> None:
    rubric = _rubric(exclusions=[Exclusion(kind="brand", value="Zenith")])
    assert checks.breaks(rubric, _product("Other 14", brand="zenith"), {}) == (["brand Zenith"], [])
    assert checks.breaks(rubric, _product("Zenith Air 13"), {}) == (["brand Zenith"], [])
    assert checks.breaks(rubric, _product("Nova Zenith 13"), {}) == ([], [])


def test_a_model_exclusion_matches_anywhere_in_the_name() -> None:
    rubric = _rubric(exclusions=[Exclusion(kind="model", value="Air 13")])
    assert checks.breaks(rubric, _product("Zenith Air 13 Pro"), {}) == (["model Air 13"], [])
    assert checks.breaks(rubric, _product("Zenith Pro 14"), {}) == ([], [])


def test_a_feature_exclusion_reads_the_key_and_its_has_and_is_forms() -> None:
    rubric = _rubric(exclusions=[Exclusion(kind="feature", value="touch screen")])
    found = {"has_touch_screen": _value("has_touch_screen", "yes")}
    assert checks.breaks(rubric, _product(), found) == (["feature touch screen"], [])
    unsure = {"is_touch_screen": _value("is_touch_screen", None, ValueState.UNKNOWN)}
    assert checks.breaks(rubric, _product(), unsure) == ([], [])
    absent = {"touch_screen": _value("touch_screen", False)}
    assert checks.breaks(rubric, _product(), absent) == ([], [])


def test_a_seller_exclusion_is_not_a_product_check() -> None:
    rubric = _rubric(exclusions=[Exclusion(kind="seller", value="Nova")])
    assert checks.breaks(rubric, _product("Nova Book 14", brand="Nova"), {}) == ([], [])


def test_fit_is_none_without_a_scored_value_and_a_weighted_mean_with_one() -> None:
    rubric = _rubric()
    assert checks.fit(rubric, {}) is None
    assert checks.fit(rubric, {"performance": _value("performance", "fast")}) is None  # a value with no score
    scored = ResolvedValue.model_validate({**_value("performance", "fast").model_dump(), "value": None, "score": 7.0})
    assert checks.fit(rubric, {"performance": scored}) == 7.0
