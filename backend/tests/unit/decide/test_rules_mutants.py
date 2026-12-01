"""The filter's finer behaviour (US-17, US-09, US-10, US-23): the exact checks, reasons and read values the rules give.

Each test pins down one behaviour of app/decide/rules.py that a looser test would let change unnoticed: a check's rule,
verdict and attribute, a reason's words, a boundary of the budget, how versions are counted and ordered, and the numbers
the filter hands back for the browser. Every product and request here is made up.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from app.contracts import (
    AlternativeValue,
    Budget,
    CheckedValue,
    Exclusion,
    HardRule,
    Money,
    ResolvedValue,
    ValueState,
    Variant,
)
from app.decide import rules as rules_module
from app.decide.rules import (
    FROM_A_NAME,
    Check,
    _active_rules,
    brand_families,
    check_budget,
    check_rule,
    checked_values,
    compare,
    either,
    excluded,
    filter_products,
    known_brand_families,
    relaxation_hint,
    sides,
)
from app.decide.units import number_text
from tests.unit.decide.build import claim_id, disputed, known, product

P = "prd_test_one"
RAM16 = HardRule(attribute="ram_gb", operator=">=", value=16, unit="GB", source_text="at least 16 GB RAM")


def _max(amount: float, currency: str = "INR") -> Budget:
    return Budget(max=Money(amount=amount, currency=currency))


def _price(value: object, *others: object) -> ResolvedValue:
    """A price: known when no other side is given, else disputed with each other side as given (no unit)."""
    if not others:
        return known(P, "price_inr", value=value)
    return disputed(P, "price_inr", value=value, others=[(o, None) for o in others])


def _read(rule: HardRule, value: ResolvedValue, name: str = "Plain Box") -> CheckedValue:
    """What the filter read for the rule's attribute (the price comes first)."""
    out = checked_values(product(P, name=name), [rule], {(P, rule.attribute): value})
    assert [c.attribute for c in out] == ["price_inr", rule.attribute]
    return out[1]


# --- how a value reads ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("raw", "text"), [(True, "yes"), (False, "no")])
def test_a_yes_or_no_value_reads_yes_or_no_when_it_cannot_be_compared(raw: bool, text: str) -> None:
    rule = HardRule(attribute="has_ois", operator="==", value="6", source_text="OIS 6")
    assert check_rule(rule, known(P, "has_ois", value=raw)) == Check(
        rule.id, "unknown", f'We couldn\'t compare its OIS ("{text}") with "OIS 6"', "has_ois"
    )


def test_a_price_rule_names_the_price_in_rupees() -> None:
    rule = HardRule(attribute="price_inr", operator="<=", value=50000, source_text="under 50k")
    assert check_rule(rule, known(P, "price_inr", value=60000)) == Check(
        rule.id, "fail", 'It fails "under 50k": it has ₹60,000', "price_inr"
    )


def test_a_long_text_value_is_cut_to_80_characters_in_a_reason() -> None:
    rule = HardRule(attribute="colour", operator="==", value="red", source_text="red only")
    result = check_rule(rule, known(P, "colour", value="b" * 100))
    assert result == Check(rule.id, "fail", f'It fails "red only": it has {"b" * 80}', "colour")


def test_a_disputed_values_sides_skip_scores_and_keep_every_later_value_with_its_unit() -> None:
    first, second = claim_id(P, "ram", "x"), claim_id(P, "ram", "y")
    value = ResolvedValue(
        product_id=P,
        criterion_key="ram_gb",
        state=ValueState.DISPUTED,
        value=16,
        confidence=0.5,
        supporting_claim_ids=[claim_id(P, "ram", "a")],
        conflicting_claim_ids=[first, second],
        alternatives=[
            AlternativeValue(score=4.0, claim_ids=[first]),
            AlternativeValue(value=8, unit="GB", claim_ids=[second]),
        ],
    )
    assert sides(value) == [16, "8 GB"]


def test_either_names_one_value_alone_and_several_once_each() -> None:
    assert either(["₹1"]) == "₹1"
    assert either(["a", "b", "a", "c"]) == "a, b or c"


# --- the budget -------------------------------------------------------------------------------------------------------


def test_a_disputed_price_exactly_at_the_budget_max_passes() -> None:
    assert check_budget(_max(50000), _price(50000, 45000)) == Check("budget", "pass", "", "price_inr")


def test_a_disputed_price_exactly_at_the_budget_min_passes() -> None:
    budget = Budget(min=Money(amount=30000))
    assert check_budget(budget, _price(30000, 35000)) == Check("budget", "pass", "", "price_inr")


def test_a_disputed_price_with_an_unreadable_side_is_unknown_naming_both() -> None:
    assert check_budget(_max(50000), _price(40000, 0)) == Check(
        "budget", "unknown", "Sources disagree: ₹40,000 or ₹0", "price_inr"
    )


def test_a_disputed_price_whose_every_side_is_above_the_budget_fails() -> None:
    assert check_budget(_max(50000), _price(60000, 70000)) == Check(
        "budget", "fail", "Sources give ₹60,000 or ₹70,000, and both are above your ₹50,000 budget", "price_inr"
    )


def test_a_known_price_within_the_budget_passes_as_the_budget_check() -> None:
    assert check_budget(_max(50000), _price(40000)) == Check("budget", "pass", "", "price_inr")


# --- comparing a value with a rule ------------------------------------------------------------------------------------


def test_a_bare_number_never_takes_a_unit_we_do_not_know() -> None:
    rule = HardRule(attribute="wifi", operator=">=", value="6 foo", source_text="Wi-Fi 6 foo")
    assert compare(rule, 7) is None
    assert check_rule(rule, known(P, "wifi", value=7)) == Check(
        rule.id, "unknown", 'We couldn\'t compare its wifi ("7") with "Wi-Fi 6 foo"', "wifi"
    )


def test_numbers_are_equal_only_within_a_billionth() -> None:
    two = HardRule(attribute="rating", operator="==", value=2, source_text="rated 2")
    zero = HardRule(attribute="rating", operator="==", value=0, source_text="rated 0")
    assert compare(two, 2.5) is False
    assert compare(zero, 1e-10) is True


def test_contains_cannot_check_text_with_no_words() -> None:
    rule = HardRule(attribute="ports", operator="contains", value="USB C", source_text="has USB C")
    assert compare(rule, "!!!") is None


def test_contains_cannot_check_a_target_with_no_words() -> None:
    rule = HardRule(attribute="ports", operator="contains", value="+++", source_text="has +++")
    assert compare(rule, "USB-C port") is None


def test_contains_a_number_reads_the_number_as_words() -> None:
    rule = HardRule(attribute="rating", operator="contains", value=5, source_text="five stars")
    assert compare(rule, "rated 5.0 stars") is True


def test_sizes_in_different_dimensions_cannot_be_equal() -> None:
    rule = HardRule(attribute="ram_gb", operator="==", value="8 GB", source_text="8 GB RAM")
    assert compare(rule, "8 kg") is None


def test_a_number_in_words_cannot_equal_a_bare_number() -> None:
    rule = HardRule(attribute="rating", operator="==", value=6, source_text="rated 6")
    assert compare(rule, "Wi-Fi 6") is None


def test_in_with_a_single_text_value_matches_that_whole_text() -> None:
    rule = HardRule(attribute="cpu", operator="in", value="Intel", source_text="an Intel chip")
    assert compare(rule, "intel") is True


# --- one rule's check -------------------------------------------------------------------------------------------------


def test_a_missing_value_is_unknown_under_the_rules_id() -> None:
    assert check_rule(RAM16, None) == Check(
        RAM16.id, "unknown", "We couldn't find its RAM, so we can't check \"at least 16 GB RAM\"", "ram_gb"
    )


def test_a_disputed_value_with_no_other_side_is_unknown_under_the_rules_id() -> None:
    assert check_rule(RAM16, disputed(P, "ram_gb", value=8)) == Check(
        RAM16.id, "unknown", "Sources disagree on its RAM: one says 8 GB", "ram_gb"
    )


def test_a_value_that_cannot_be_compared_is_unknown_under_the_rules_id() -> None:
    assert check_rule(RAM16, known(P, "ram_gb", value="lots")) == Check(
        RAM16.id, "unknown", 'We couldn\'t compare its RAM ("lots") with "at least 16 GB RAM"', "ram_gb"
    )


def test_a_kept_rule_passes_naming_its_attribute() -> None:
    assert check_rule(RAM16, known(P, "ram_gb", value=16)) == Check(RAM16.id, "pass", "", "ram_gb")


def test_a_yes_or_no_rule_failed_by_a_no_in_words_says_it_doesnt() -> None:
    rule = HardRule(attribute="has_ois", operator="==", value=True, source_text="must have OIS")
    assert check_rule(rule, known(P, "has_ois", value="no")) == Check(
        rule.id, "fail", 'It fails "must have OIS": it doesn\'t', "has_ois"
    )


def test_a_yes_or_no_rule_failed_by_a_true_value_says_it_does() -> None:
    rule = HardRule(attribute="has_ois", operator="==", value=False, source_text="no OIS")
    assert check_rule(rule, known(P, "has_ois", value=True)) == Check(
        rule.id, "fail", 'It fails "no OIS": it does', "has_ois"
    )


def test_a_text_rule_failed_by_a_yes_in_words_names_the_value() -> None:
    rule = HardRule(attribute="colour", operator="==", value="red", source_text="red only")
    assert check_rule(rule, known(P, "colour", value="yes")) == Check(
        rule.id, "fail", 'It fails "red only": it has yes', "colour"
    )


def test_a_disputed_value_whose_every_side_keeps_the_rule_passes() -> None:
    value = disputed(P, "ram_gb", value=16, others=[(32, "GB")])
    assert check_rule(RAM16, value) == Check(RAM16.id, "pass", "", "ram_gb")


def test_a_disputed_value_whose_every_side_fails_the_rule_fails_naming_them() -> None:
    value = disputed(P, "ram_gb", value=8, others=[(4, "GB")])
    assert check_rule(RAM16, value) == Check(
        RAM16.id, "fail", 'It fails "at least 16 GB RAM": sources give 8 GB or 4 GB', "ram_gb"
    )


def test_a_disputed_value_split_on_the_rule_is_unknown_naming_both() -> None:
    value = disputed(P, "ram_gb", value=8, others=[(32, "GB")])
    assert check_rule(RAM16, value) == Check(RAM16.id, "unknown", "Sources disagree: 8 GB or 32 GB", "ram_gb")


# --- versions (US-09) -------------------------------------------------------------------------------------------------


def test_a_contains_rule_is_never_checked_by_version() -> None:
    rule = HardRule(attribute="ram_gb", operator="contains", value="8 GB", source_text="8 GB RAM")
    assert check_rule(rule, None, ["8GB"]) == Check(
        rule.id, "unknown", "We couldn't find its RAM, so we can't check \"8 GB RAM\"", "ram_gb"
    )


def test_an_in_rule_on_sizes_is_checked_by_version() -> None:
    rule = HardRule(attribute="ram_gb", operator="in", value=["8", "16"], source_text="8 or 16 GB RAM")
    assert check_rule(rule, None, ["8GB"]) == Check(
        rule.id, "pass", f'It meets "8 or 16 GB RAM" in its 8 GB version{FROM_A_NAME}', "ram_gb"
    )


def test_an_in_rule_met_by_several_versions_names_the_claimed_one_first() -> None:
    rule = HardRule(attribute="ram_gb", operator="in", value=["8", "16"], source_text="8 or 16 GB RAM")
    assert check_rule(rule, known(P, "ram_gb", value=16), ["8GB"]) == Check(
        rule.id, "pass", 'It meets "8 or 16 GB RAM" in its 16 GB version', "ram_gb"
    )


def test_a_value_that_holds_no_size_still_reads_in_the_rules_unit() -> None:
    assert check_rule(RAM16, known(P, "ram_gb", value=float("inf")), ["16GB"]) == Check(
        RAM16.id, "pass", f'It meets "at least 16 GB RAM" in its 16 GB version{FROM_A_NAME}', "ram_gb"
    )


def test_one_terabyte_named_and_1000_gb_claimed_are_one_version() -> None:
    rule = HardRule(attribute="storage_gb", operator=">=", value=2000, source_text="at least 2 TB storage")
    assert check_rule(rule, known(P, "storage_gb", value=1000), ["1TB"]) == Check(
        rule.id, "fail", 'It fails "at least 2 TB storage": it has 1000 GB', "storage_gb"
    )


def test_every_version_with_no_size_is_kept_and_read_once_each() -> None:
    value = disputed(P, "ram_gb", value="lots", others=[("many", None)])
    read = _read(RAM16, value, name="Phone 8GB RAM")
    assert read.values == ["lots", "many", 8.0]
    assert read.from_names == 1


def test_at_least_names_the_largest_version_even_beside_a_zero() -> None:
    rule = HardRule(attribute="ram_gb", operator=">=", value=0, source_text="any RAM")
    assert check_rule(rule, known(P, "ram_gb", value=0), ["0.5GB"]) == Check(
        rule.id, "pass", f'It meets "any RAM" in its 0.5 GB version{FROM_A_NAME}', "ram_gb"
    )


def test_at_most_names_the_smallest_version_even_when_it_is_zero() -> None:
    rule = HardRule(attribute="ram_gb", operator="<=", value=4, source_text="at most 4 GB RAM")
    assert check_rule(rule, known(P, "ram_gb", value=0), ["0.5GB"]) == Check(
        rule.id, "pass", 'It meets "at most 4 GB RAM" in its 0 GB version', "ram_gb"
    )


def test_three_failing_versions_are_named_smallest_first() -> None:
    assert check_rule(RAM16, known(P, "ram_gb", value=4), ["8GB", "12GB"]) == Check(
        RAM16.id,
        "fail",
        'It fails "at least 16 GB RAM" in every version we found: 4 GB, 8 GB and 12 GB',
        "ram_gb",
    )


def test_a_score_with_no_value_gives_no_version() -> None:
    assert check_rule(RAM16, known(P, "ram_gb", score=7.0), ["8GB"]) == Check(
        RAM16.id, "fail", f'It fails "at least 16 GB RAM": it has 8 GB{FROM_A_NAME}', "ram_gb"
    )


def test_a_version_that_cannot_be_compared_makes_it_unknown() -> None:
    assert check_rule(RAM16, known(P, "ram_gb", value="lots"), ["8GB"]) == Check(
        RAM16.id, "unknown", 'We couldn\'t compare its RAM ("lots") with "at least 16 GB RAM"', "ram_gb"
    )


def test_a_disputed_value_with_no_other_side_never_fails_by_version() -> None:
    assert check_rule(RAM16, disputed(P, "ram_gb", value=4), ["6GB"]) == Check(
        RAM16.id, "unknown", "Sources disagree on its RAM: one says 4 GB", "ram_gb"
    )


# --- exclusions (US-10) -----------------------------------------------------------------------------------------------


def test_a_one_word_model_is_ruled_out() -> None:
    assert excluded(Exclusion(kind="model", value="Pixel"), product(P, name="Google Pixel 8"), {}) is True


def test_an_exclusion_with_no_words_rules_nothing_out() -> None:
    assert excluded(Exclusion(kind="model", value="!!!"), product(P, name="Google Pixel 8"), {}) is False


def test_a_feature_every_variant_has_under_a_two_word_name_rules_it_out() -> None:
    variant = Variant(id="var_one", label="touch", attributes={"Touch Screen": "yes"})
    item = product(P, name="Plain Laptop", variants=[variant])
    assert excluded(Exclusion(kind="feature", value="touch screen"), item, {}) is True


def test_a_sub_brand_of_a_later_family_is_matched_after_its_own_parent() -> None:
    assert excluded(Exclusion(kind="brand", value="iQOO"), product(P, name="vivo iQOO Z9"), {}) is True


def test_a_product_with_no_brand_is_no_brands_own() -> None:
    assert excluded(Exclusion(kind="brand", value="XXXX"), product(P, name="Plain Phone"), {}) is False


def test_a_sub_brand_ruled_out_through_its_parent_says_a_xiaomi_brand() -> None:
    outcome = filter_products(
        [product(P, name="POCO F6", brand="POCO")], None, [], [Exclusion(kind="brand", value="Xiaomi")], {}
    )
    assert outcome.filtered[0].reasons == ["POCO is a Xiaomi brand. You ruled out Xiaomi"]


def test_the_same_exclusion_twice_counts_once_for_the_hint() -> None:
    exclusions = [Exclusion(kind="brand", value="Acme"), Exclusion(kind="brand", value="acme")]
    outcome = filter_products([product(P, name="Acme One", brand="Acme")], None, [], exclusions, {})
    assert outcome.relaxation_hint == "Allowing Acme again would let 1 product through."


def test_the_same_rule_twice_is_one_active_rule() -> None:
    assert _active_rules([RAM16, RAM16]) == [RAM16]


def test_brand_families_refuses_a_key_written_twice(tmp_path: Path) -> None:
    path = tmp_path / "families.yaml"
    path.write_text("families:\n  Acme: [Zed]\n  Acme: [Zip]\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"^a key is written twice$"):
        brand_families(path)


def test_brand_families_refuses_a_key_written_twice_inside_a_list(tmp_path: Path) -> None:
    path = tmp_path / "families.yaml"
    path.write_text("families:\n  Acme:\n    - {Zed: 1, Zed: 2}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"^a key is written twice$"):
        brand_families(path)


# --- the hint ---------------------------------------------------------------------------------------------------------


def _budget_hint(digits: int) -> tuple[str, str]:
    """(the hint, the untruncated sentence) for a budget in dollars whose amount has `digits` digits."""
    amount = float(10 ** (digits - 1))
    written = number_text(amount)
    assert len(written) == digits
    full = f"Removing your USD {written} budget would let 1 product through."
    return relaxation_hint([{"budget"}], _max(amount, "USD"), [], []), full


def test_a_hint_of_exactly_300_characters_is_kept_whole() -> None:
    hint, full = _budget_hint(246)
    assert len(full) == 300
    assert hint == full


def test_a_longer_hint_is_cut_to_300_characters_with_an_ellipsis() -> None:
    hint, full = _budget_hint(291)
    assert hint == full[:297] + "..."
    assert len(hint) == 300


def test_a_cut_hint_drops_the_space_before_its_ellipsis() -> None:
    hint, full = _budget_hint(278)
    assert full[296] == " "
    assert hint == full[:296] + "..."


# --- what the filter read (1.10.0) ------------------------------------------------------------------------------------


def test_a_price_side_that_is_no_price_is_read_as_its_text() -> None:
    out = checked_values(product(P), [], {(P, "price_inr"): _price(50000, "call for price", 0)})
    assert out == [
        CheckedValue(
            product_id=P,
            attribute="price_inr",
            state=ValueState.DISPUTED,
            values=[50000.0, "call for price", "₹0"],
            unit="INR",
        )
    ]


def test_a_size_is_read_in_the_rule_values_own_unit() -> None:
    rule = HardRule(attribute="storage", operator=">=", value="1 TB", source_text="at least 1 TB")
    read = _read(rule, known(P, "storage", value="512 GB"))
    assert (read.values, read.unit) == ([0.512], "tb")


def test_a_size_is_read_in_the_unit_of_the_first_option() -> None:
    rule = HardRule(attribute="storage", operator="in", value=["1 TB", "2 TB"], source_text="1 or 2 TB")
    read = _read(rule, known(P, "storage", value="1 TB"))
    assert (read.values, read.unit) == ([1.0], "tb")


def test_an_in_rule_with_no_options_reads_a_number_with_no_unit() -> None:
    rule = HardRule(attribute="storage", operator="in", value=[], source_text="any of none")
    read = _read(rule, known(P, "storage", value=8))
    assert (read.values, read.unit) == ([8.0], None)


def test_a_text_rule_reads_a_number_with_no_unit() -> None:
    rule = HardRule(attribute="cpu", operator="==", value="Intel", source_text="an Intel chip")
    read = _read(rule, known(P, "cpu", value=8))
    assert (read.values, read.unit) == ([8.0], None)


def test_a_bare_number_takes_the_rules_known_unit() -> None:
    rule = HardRule(attribute="storage", operator=">=", value="1 TB", source_text="at least 1 TB")
    read = _read(rule, known(P, "storage", value=512))
    assert (read.values, read.unit) == ([512.0], "tb")


def test_a_bare_number_never_takes_an_unknown_unit_when_read() -> None:
    rule = HardRule(attribute="wifi", operator=">=", value="6 foo", source_text="Wi-Fi 6 foo")
    read = _read(rule, known(P, "wifi", value=7))
    assert (read.values, read.unit) == ([7.0], None)


def test_a_size_in_another_dimension_is_read_as_given() -> None:
    read = _read(RAM16, known(P, "ram_gb", value="8 kg"))
    assert (read.values, read.unit) == (["8 kg"], None)


def test_a_read_size_is_rounded_to_six_places() -> None:
    read = _read(RAM16, known(P, "ram_gb", value="1.5 KB"))
    assert (read.values, read.unit) == ([2e-06], "gb")


def test_a_contains_rule_reads_the_value_as_given() -> None:
    rule = HardRule(attribute="ram_gb", operator="contains", value="8 GB", source_text="8 GB RAM")
    read = _read(rule, known(P, "ram_gb", value="16 GB"))
    assert (read.values, read.unit) == (["16 GB"], None)


# --- the brand families' file ----------------------------------------------------------------------------------------


def test_an_unreadable_brand_families_file_gives_no_families_and_logs_its_error_type(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> tuple[object, ...]:
        raise OSError("made-up failure")

    monkeypatch.setattr(rules_module, "brand_families", broken)
    with caplog.at_level(logging.WARNING, logger="app.decide.rules"):
        assert known_brand_families() == ()
    assert [r.getMessage() for r in caplog.records if r.name == "app.decide.rules"] == [
        "brand families not read: OSError"
    ]
