"""S6-18 (US-14, D-108): phones and laptops get a battery_capacity criterion in mAh beside battery_life in hours, so
capacity evidence is used again after S6-16 stopped reading "7000 mAh" as a battery life. Every product here is made up.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.contracts import DataClass, Direction, ExtractInput
from app.criteria.fallback import fallback_criteria
from app.decide.directions import direction_of, stand_in
from app.decide.units import criterion_units, misfit
from app.extract.parsing import RawClaim, RawExtraction, to_extraction_result
from app.extract.prompts import allowed_criteria
from app.extract.settings import load_extract_settings
from tests.fakes.research import review_source

SETTINGS = load_extract_settings(env={})
PAGE = review_source("https://www.reviews.example/phone", title="A made-up phone review", text="A 5000 mAh battery.")
PHONE_AND_LAPTOP = ("smartphone", "laptop")


def _keys(category: str) -> list[str]:
    return [c.key for c in fallback_criteria(category).criteria]


@pytest.mark.parametrize("category", PHONE_AND_LAPTOP)
def test_phones_and_laptops_measure_capacity_in_mah_beside_battery_life_in_hours(category: str) -> None:
    keys = _keys(category)
    assert keys[keys.index("battery_life") + 1] == "battery_capacity"
    capacity = next(c for c in fallback_criteria(category).criteria if c.key == "battery_capacity")
    assert (capacity.label, capacity.unit, capacity.direction) == (
        "Battery capacity",
        "mAh",
        Direction.HIGHER_IS_BETTER,
    )
    assert "charge the battery can hold" in capacity.definition and not capacity.is_value_for_money
    life = next(c for c in fallback_criteria(category).criteria if c.key == "battery_life")
    assert life.unit == "h"
    assert direction_of("battery_capacity", category) == "higher"


def test_other_sets_are_unchanged() -> None:
    for category in ("earbuds", "smartwatch", "air_fryer", "headphones"):
        assert "battery_capacity" not in _keys(category), category


@pytest.mark.parametrize(("category", "low", "high"), [("smartphone", 1000.0, 25000.0), ("laptop", 1500.0, 20000.0)])
def test_capacity_takes_mah_in_a_believable_range(category: str, low: float, high: float) -> None:
    capacity = criterion_units("battery_capacity", category)
    assert capacity is not None and capacity.units == ("mah",) and capacity.plausible == (low, high)
    assert capacity.units_text() == "mAh"
    assert misfit("5000 mAh", None, capacity) is None
    assert misfit(5000, "mAh", capacity) is None
    assert misfit(10, "hours", capacity) == "unit"  # hours are a battery life, never a capacity
    assert misfit("54 Wh", None, capacity) == "unit"  # watt-hours are energy, not mAh: never converted
    assert misfit(100, "mAh", capacity) == "range"
    assert misfit(90000, "mAh", capacity) == "range"


@pytest.mark.parametrize("category", PHONE_AND_LAPTOP)
def test_battery_life_keeps_hours_only(category: str) -> None:
    life = criterion_units("battery_life", category)
    assert life is not None and "mah" not in life.units
    assert misfit("5000 mAh", None, life) == "unit"
    assert misfit(10, "hours", life) is None


@pytest.mark.parametrize("category", PHONE_AND_LAPTOP)
@pytest.mark.parametrize("key", ["battery_capacity", "battery_mah", "battery_size", "battery_capacity_mah"])
def test_generated_criteria_that_mean_capacity_map_to_it(category: str, key: str) -> None:
    fixed = set(_keys(category))
    assert stand_in(key, fixed, SETTINGS.public_synonyms) == "battery_capacity"
    assert direction_of(key, category) == "higher"
    accepts = criterion_units(key, category)
    assert accepts is not None and accepts.units == ("mah",)


@pytest.mark.parametrize("key", ["battery", "battery_backup", "battery_life_hours", "battery_performance"])
def test_generated_criteria_that_mean_hours_still_map_to_battery_life(key: str) -> None:
    assert stand_in(key, set(_keys("smartphone")), SETTINGS.public_synonyms) == "battery_life"


def test_a_set_without_capacity_never_stretches_battery_life_to_mean_it() -> None:
    fixed = set(_keys("earbuds"))
    for key in ("battery_capacity", "battery_mah", "battery_size"):
        assert stand_in(key, fixed, SETTINGS.public_synonyms) is None, key


def test_a_public_prompt_asks_for_capacity_by_its_fixed_key_and_our_own_definition() -> None:
    criteria = allowed_criteria(
        ExtractInput(source=PAGE, criterion_keys=["battery_mah"], category_label="smartphone"),
        DataClass.PUBLIC,
        None,
        SETTINGS,
    )
    assert criteria.keys == ("battery_capacity",)
    assert criteria.claim_key("battery_capacity") == "battery_mah"  # claims come back under the search's own key
    definition = next(c.definition for c in fallback_criteria("smartphone").criteria if c.key == "battery_capacity")
    (line,) = criteria.lines
    assert line.startswith(f"- battery_capacity: {definition}") and line.endswith("(mAh)")
    assert "battery_mah" not in line


# --- a capacity the model gave as a battery life moves to battery_capacity ---------------------------------------

NOW = datetime(2026, 12, 1, tzinfo=UTC)
SPEC_PAGE = review_source(
    "https://www.store.example/zephyr-note-9",
    title="A made-up phone listing",
    text="Zephyr Note 9 | 7000 mAh | 68W Turbo Charging. Zephyr Note 9 lasts 10 hours of video.",
)
BOTH = ["battery_life", "battery_capacity"]


def _claim(key: str, value: object, unit: str | None, quote: str) -> RawClaim:
    return RawClaim(
        product_mention="Zephyr Note 9", criterion_key=key, value=value, unit=unit, quote=quote, polarity="neutral"
    )


def _kept(claims: list[RawClaim], keys: list[str], category: str = "smartphone") -> list[tuple[str, object]]:
    result = to_extraction_result(RawExtraction(mentions=[], claims=claims), SPEC_PAGE, keys, NOW, category=category)
    return [(c.criterion_key or "", c.value) for c in result.claims]


def test_a_spec_lines_mah_given_as_battery_life_moves_to_capacity_though_the_quote_says_no_battery() -> None:
    """The recorded smartphone run's case: "7000 mAh | 68W Turbo Power Charging", claimed as battery_life."""
    assert _kept([_claim("battery_life", "7000 mAh", None, "7000 mAh | 68W Turbo Charging")], BOTH) == [
        ("battery_capacity", "7000 mAh")
    ]


def test_hours_given_as_capacity_move_to_battery_life() -> None:
    assert _kept([_claim("battery_capacity", 10, "hours", "lasts 10 hours of video")], BOTH) == [("battery_life", 10)]


def test_without_battery_capacity_in_the_search_a_capacity_is_still_dropped() -> None:
    assert _kept([_claim("battery_life", "7000 mAh", None, "7000 mAh | 68W Turbo Charging")], ["battery_life"]) == []


def test_a_criterion_sharing_no_word_with_the_claim_or_its_quote_is_never_its_home() -> None:
    claim = _claim("storage_space", "7000 mAh", None, "7000 mAh | 68W Turbo Charging")  # GB: a measured criterion
    assert _kept([claim], ["storage_space", "battery_capacity"]) == []
