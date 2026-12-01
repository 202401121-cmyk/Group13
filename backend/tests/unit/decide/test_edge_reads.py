"""Edge cases of decide's plain code (build rule 2): values it can't read, rules it can't compare, and config files it
can't use. Each stays unknown or empty, never a guess and never a crash. Every product and request here is made up."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.contracts import AlternativeValue, Exclusion, HardRule, ResolvedValue, ValueState
from app.decide.directions import Better, load_directions, load_synonyms, stand_in
from app.decide.rules import compare, excluded, filter_products, index_values, sides
from app.decide.scoring import evidence, reading
from app.decide.simulation import draw
from app.decide.units import quantity

from .build import claim_id, disputed, known, product, rubric


def _rule(attribute: str, operator: str, value: object) -> HardRule:
    return HardRule.model_validate(
        {"attribute": attribute, "operator": operator, "value": value, "source_text": "a made-up rule"}
    )


# --- directions.py: keys and files it can't use --------------------------------------------------------------------


@pytest.mark.parametrize("key", ["___", "litres", "gb_mah"])
def test_a_key_of_only_unit_words_stands_for_nothing(key: str) -> None:
    assert stand_in(key, {"capacity", "battery_life"}, {}, vocabulary={"capacity", "battery_life"}) is None


def test_criteria_entries_that_are_not_criteria_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "criteria.yaml"
    path.write_text(
        "families:\n"
        "  kitchen:\n"
        "    criteria:\n"
        "      - just a line of text\n"
        "      - {key: 5, direction: higher_is_better}\n"
        "      - {key: weight, direction: lower_is_better}\n"
        "categories:\n"
        "  kettle:\n"
        "    criteria:\n"
        "      - {key: capacity, direction: higher_is_better}\n",
        encoding="utf-8",
    )
    assert load_directions(path) == {"capacity": "higher", "weight": "lower"}


@pytest.mark.parametrize(
    "text",
    [
        "public_synonyms:\n  - capacity_litres\n",  # a list, not a table
        "public_synonyms: not a table\n",
        "- just\n- a list\n",  # the file itself is no table
    ],
)
def test_a_synonym_table_that_is_not_a_table_gives_none(tmp_path: Path, text: str) -> None:
    path = tmp_path / "extract.yaml"
    path.write_text(text, encoding="utf-8")
    assert load_synonyms(path) == {}


# --- rules.py: what can't be compared stays unknown ----------------------------------------------------------------


def test_a_score_only_side_is_not_a_value_side() -> None:
    value = ResolvedValue(
        product_id="prd_zephyr_book",
        criterion_key="ram_gb",
        state=ValueState.DISPUTED,
        value=16.0,
        confidence=0.5,
        supporting_claim_ids=[claim_id("a")],
        conflicting_claim_ids=[claim_id("b"), claim_id("c")],
        alternatives=[
            AlternativeValue(score=4.0, claim_ids=[claim_id("b")]),
            AlternativeValue(value=8.0, unit="GB", claim_ids=[claim_id("c")]),
        ],
    )
    assert sides(value) == [16.0, "8 GB"]


@pytest.mark.parametrize(
    ("rule", "raw"),
    [
        (_rule("ram_gb", "in", ["8 GB", "16 GB"]), True),  # yes or no against sizes
        (_rule("weight", "in", ["2 kg", "3 kg"]), "16 GB"),  # sizes in another dimension
        (_rule("weight", "not_in", ["2 kg", "3 kg"]), "16 GB"),  # not turned into a pass
        (_rule("ports", "contains", "USB-C"), 5),  # a number holds no words
        (_rule("ports", "contains", "--"), "2x USB-C, 1x HDMI"),  # a target with no words
        (_rule("colour", "==", "black"), 5),  # text against a number
        (_rule("colour", "!=", "black"), 5),
        (_rule("ram_gb", ">=", ["8 GB", "16 GB"]), "16 GB"),  # "at least" one of a list
        (_rule("ram_gb", "<=", ["8 GB"]), "4 GB"),
    ],
)
def test_a_rule_that_cant_be_compared_is_unknown(rule: HardRule, raw: object) -> None:
    assert compare(rule, raw) is None


def test_the_same_rules_still_compare_what_they_can() -> None:
    """The control for the unknowns above: the same rules give a pass or a fail when the value can be read."""
    assert compare(_rule("ram_gb", "in", ["8 GB", "16 GB"]), "16 GB") is True
    assert compare(_rule("ports", "contains", "USB-C"), "2x USB-C, 1x HDMI") is True
    assert compare(_rule("colour", "==", "black"), "Black") is True


@pytest.mark.parametrize("value", ["!!", "--", "·"])
def test_a_leave_out_with_no_words_rules_out_nothing(value: str) -> None:
    leave_out = Exclusion(kind="brand", value=value)
    assert excluded(leave_out, product("prd_zephyr_book", brand="Zephyr"), {}) is False


def test_a_leave_out_given_twice_is_checked_once() -> None:
    zephyr = product("prd_zephyr_book", name="Zephyr Book 14", brand="Zephyr")
    other = product("prd_nimbus_air", name="Nimbus Air 13", brand="Nimbus")
    twice = [Exclusion(kind="brand", value="Zephyr"), Exclusion(kind="brand", value="zephyr")]
    outcome = filter_products([zephyr, other], None, [], twice, {})
    assert [p.id for p in outcome.shown] == ["prd_nimbus_air"]
    [held] = outcome.filtered
    assert held.product_id == "prd_zephyr_book"
    assert held.reasons == ["You ruled out Zephyr"]


# --- scoring.py: stated values it can't read or compare -------------------------------------------------------------


def test_a_number_among_other_words_with_no_unit_we_know_is_not_read() -> None:
    assert reading("about 5 widgets", "battery_life") is None
    assert reading("5 widgets", "battery_life") == ("unit:widgets", 5.0)  # the plain form is read


def test_values_in_two_dimensions_with_one_each_are_not_compared() -> None:
    """Two stated values, one in hours and one in mAh: no unit has two values, so neither is scored by comparing."""
    items = [product("prd_zephyr_buds"), product("prd_nimbus_buds")]
    values = index_values(
        [
            known("prd_zephyr_buds", "battery_life", value="30 hours"),
            known("prd_nimbus_buds", "battery_life", value="500 mAh"),
        ],
        {p.id for p in items},
    )
    assert evidence(items, ["battery_life"], values, {"battery_life": "higher"}) == {
        "prd_zephyr_buds": {},
        "prd_nimbus_buds": {},
    }


# --- simulation.py ---------------------------------------------------------------------------------------------------


def test_draw_refuses_when_no_product_has_a_score() -> None:
    items = [product("prd_zephyr_buds"), product("prd_nimbus_buds")]
    with pytest.raises(ValueError, match="nothing to simulate"):
        draw(items, rubric(), {}, {"battery_life": "higher"}, seed=7, sims=20)


def test_a_disputed_side_that_cant_be_read_draws_as_an_agreed_value() -> None:
    """A disputed value whose other side is text with no number has no side to draw: it is drawn exactly as the same
    value agreed on."""
    items = [product("prd_zephyr_buds"), product("prd_nimbus_buds"), product("prd_orbit_buds")]
    ids = {p.id for p in items}
    others = [
        known("prd_nimbus_buds", "battery_life", value="20 hours"),
        known("prd_orbit_buds", "battery_life", value="25 hours"),
    ]
    unreadable = disputed("prd_zephyr_buds", "battery_life", value="30 hours", others=[("long enough", None)])
    agreed = ResolvedValue.model_validate(
        {
            **unreadable.model_dump(),
            "state": ValueState.KNOWN,
            "conflicting_claim_ids": [],
            "alternatives": [],
        }
    )
    directions: dict[str, Better] = {"battery_life": "higher"}
    with_dispute = draw(items, rubric(), index_values([unreadable, *others], ids), directions, seed=11, sims=50)
    without = draw(items, rubric(), index_values([agreed, *others], ids), directions, seed=11, sims=50)
    assert with_dispute.product_ids == without.product_ids
    assert np.array_equal(with_dispute.scores, without.scores)
    assert np.array_equal(with_dispute.totals, without.totals)


# --- units.py --------------------------------------------------------------------------------------------------------


def test_a_number_on_a_later_line_of_text_is_not_read() -> None:
    assert quantity("made\nup 16 GB") is None
    assert quantity("made up 16 GB") is not None  # the same words on one line hold a number
