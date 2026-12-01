"""S6-16 (US-14, US-17): each measured criterion states the units it accepts, so a value is used for a criterion only
when its unit fits: "2 years" can never become a battery life (Sprint 5 review, observation 1)."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

from app.decide import units
from app.decide.directions import all_fixed_keys
from app.decide.units import CRITERION_UNITS_PATH, Accepts, criterion_units, load_criterion_units, misfit

BATTERY_LAPTOP = criterion_units("battery_life", "laptop")


def test_the_shipped_file_names_only_fixed_criteria_and_sets() -> None:
    table = load_criterion_units()
    assert set(table) <= all_fixed_keys()
    sets = yaml.safe_load((CRITERION_UNITS_PATH.parent / "criteria_fallback.yaml").read_text(encoding="utf-8"))
    lexicon = yaml.safe_load((CRITERION_UNITS_PATH.parent / "categories.yaml").read_text(encoding="utf-8"))
    named = set(sets["families"]) | set(sets["categories"]) | {row["slug"] for row in lexicon["categories"]}
    assert {name for entry in table.values() for name in entry.sets} <= named


def test_a_criterion_takes_its_sets_own_units_range_and_meaning() -> None:
    assert Accepts(("h", "min", "day"), (1.0, 60.0), "use per charge, not a warranty or lifespan") == BATTERY_LAPTOP
    watch = criterion_units("battery_life", "smartwatch")
    assert watch is not None and watch.units == ("day", "h", "week") and watch.plausible == (0.2, 60.0)
    band = criterion_units("battery_life", "fitness_band")  # the wearable family's
    assert band is not None and band.units == ("day", "h", "week")
    phone = criterion_units("battery_life", "smartphone")  # no row for its set: the criterion's own
    assert phone is not None and phone.plausible == (1.0, 200.0)
    assert BATTERY_LAPTOP is not None and BATTERY_LAPTOP.units_text() == "h, min or days"
    noise = criterion_units("noise_level", "air_fryer")
    assert noise is not None and noise.units_text() == "dB"


def test_a_generated_key_takes_its_stand_ins_units_and_a_unit_key_its_units_kind() -> None:
    assert criterion_units("battery_life_hours", "laptop") == BATTERY_LAPTOP  # stands in for battery_life
    ram = criterion_units("ram_gb", "laptop")
    assert ram is not None and set(ram.units) == {"kb", "mb", "gb", "tb"} and ram.plausible is None
    weight = criterion_units("weight_g", "smartphone")
    assert weight is not None and "kg" in weight.units
    assert criterion_units("comfort", "laptop") is None  # an opinion: any value, as before
    assert criterion_units("weight", "smartphone") is not None  # a fixed key of another set, carried to Reddit


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        pytest.param(2, "years", "unit", id="2-years-warranty"),
        pytest.param("2 years", None, "unit", id="2-years-in-the-value"),
        pytest.param("2-year", None, "unit", id="2-year-battery-lifespan"),
        pytest.param("2 yrs", None, "unit", id="2-yrs"),
        pytest.param(2, "days", None, id="lasts-2-days-is-48-hours"),
        pytest.param("lasts 2 days", None, None, id="lasts-2-days-in-the-value"),
        pytest.param(10, "hours", None, id="10-hours"),
        pytest.param("up to 18 hrs", None, None, id="up-to-18-hrs"),
        pytest.param(90, "min", None, id="90-minutes"),
        pytest.param(3, "days", "range", id="3-days-is-72-hours-too-long-for-a-laptop"),
        pytest.param(30, "min", "range", id="half-an-hour-too-short"),
        pytest.param(10, None, None, id="a-bare-number-says-nothing-of-its-kind"),
        pytest.param("all day", None, None, id="no-number"),
        pytest.param(None, None, None, id="no-value"),
        pytest.param(10, "hours of video", None, id="the-unit-word-first"),
        pytest.param("2 years", "h", "unit", id="the-unit-says-hours-the-value-years"),
    ],
)
def test_a_battery_life_takes_hours_and_never_years(value: object, unit: str | None, expected: str | None) -> None:
    assert BATTERY_LAPTOP is not None
    assert misfit(value, unit, BATTERY_LAPTOP) == expected


def test_other_categories_measure_a_battery_life_their_own_way() -> None:
    watch = criterion_units("battery_life", "analog_watch")  # a cell that lasts years, though its family's is in days
    brush = criterion_units("battery_life", "electric_toothbrush")
    smart = criterion_units("battery_life", "smartwatch")
    assert watch is not None and brush is not None and smart is not None
    assert misfit("3 years", None, watch) is None
    assert misfit(14, "days", brush) is None and misfit("up to 3 weeks", None, brush) is None
    assert misfit("up to 10 hours with GPS", None, smart) is None


def test_a_set_may_name_only_some_of_what_it_changes(tmp_path: Path) -> None:
    path = tmp_path / "units.yaml"
    entry = {"units": ["h"], "plausible": [1, 10], "sets": {"laptop": {"units": None, "plausible": None, "means": "x"}}}
    path.write_text(yaml.safe_dump({"criteria": {"battery_life": entry}}), encoding="utf-8")
    row = load_criterion_units(path)["battery_life"]
    assert row.for_sets(["laptop"]) == Accepts(("h",), (1.0, 10.0), "x")  # a null keeps the criterion's own
    assert units.unit_we_know("   ") is None and units.unit_we_know(None) is None


def test_a_word_that_is_not_a_unit_is_never_taken_for_one() -> None:
    assert BATTERY_LAPTOP is not None
    assert misfit("2 full days", None, BATTERY_LAPTOP) is None  # "full" says nothing of its kind
    cost = criterion_units("running_cost", "vacuum_cleaner")
    assert cost is not None and misfit(1200, "₹/year", cost) is None
    weight = criterion_units("weight", "laptop")
    assert weight is not None and misfit("1.2 kilos", None, weight) is None


def test_a_spec_key_takes_its_units_kind_and_money_is_never_judged() -> None:
    mah = criterion_units("battery_mah", "smartphone")
    assert mah is not None and misfit(7200, "mAh", mah) is None and misfit(10, "hours", mah) == "unit"
    hours = criterion_units("battery_life_h", "laptop")
    assert hours is not None and misfit(2, "days", hours) is None
    assert criterion_units("price_inr", "laptop") is None  # rupee_price reads "25k" and "1.2 lakh" its own way
    assert criterion_units("has_ois", "smartphone") is None


def test_weight_and_ram() -> None:
    weight = criterion_units("weight", "laptop")
    ram = criterion_units("ram_gb", "laptop")
    assert weight is not None and ram is not None
    assert misfit(1.8, "kg", weight) is None
    assert misfit("1800 g", None, weight) is None
    assert misfit(15.6, "inch", weight) == "unit"  # a screen size
    assert misfit(18, "kg", weight) == "range"
    assert misfit(16, "GB", ram) is None
    assert misfit("16GB", None, ram) is None
    assert misfit(3200, "MHz", ram) == "unit"  # a memory speed


def test_years_are_never_hours() -> None:
    for word in ("year", "years", "yr", "yrs", "Years", "month", "months"):
        named = units.unit_we_know(word)
        assert named in ("year", "month")
        assert not units.known_unit(named)  # named for the check only: it converts to no other unit, hours least of all
    assert units.unit_key("yrs") == "yrs"  # unit_key is unchanged: rules, verify and the browser read units as before


def test_a_broken_or_missing_file_means_no_check_and_one_log_line(caplog: pytest.LogCaptureFixture) -> None:
    missing = Path("no-such-file.yaml")
    units._table.cache_clear()  # read once for the process: a run that repeats the tests (mutmut's) reads it afresh
    with caplog.at_level(logging.WARNING, logger="app.decide.units"):
        assert criterion_units("battery_life", "laptop", missing) is None
        assert criterion_units("weight", "laptop", missing) is None
    assert [r.getMessage() for r in caplog.records] == ["criterion units not read: FileNotFoundError"]


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"units": ["parsecs"]}, "not a unit"),
        ({"units": ["h", "hours"]}, "listed twice"),
        ({"units": []}, "at least 1"),
        ({"units": ["h"], "plausible": [5, 1]}, "higher"),
        ({"units": ["h"], "plausible": [-1, 1]}, "from 0"),
        ({"units": ["h"], "surprise": 1}, "Extra"),
        ({"units": ["h"], "sets": {"laptop": {"units": ["parsecs"]}}}, "not a unit"),
        ({"units": ["h"], "means": "x" * 121}, "at most 120"),
    ],
)
def test_the_loader_refuses_a_bad_entry(tmp_path: Path, entry: dict[str, object], message: str) -> None:
    path = tmp_path / "units.yaml"
    path.write_text(yaml.safe_dump({"criteria": {"battery_life": entry}}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_criterion_units(path)
