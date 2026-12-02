"""Numbers, units and words for the decide stage (US-17). Plain code: nothing here asks a model anything.

A resolved value or a rule's value may be a bare number (16), or text with a unit ("16 GB", "0.28 kg", "₹84,990",
"68.6 cm"). `quantity` reads either. Units convert within their dimension, by decimal factors: 1 TB is 1,000 GB, as
makers label storage. A unit we don't know compares only with itself, never with anything else.
"""

from __future__ import annotations

import logging
import math
import re
import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path
from typing import Literal

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .directions import _sets, _synonyms, fixed_keys, stand_in

log = logging.getLogger(__name__)

# Each unit we convert: (its dimension, how many of the dimension's base unit one of it is).
_UNITS: dict[str, tuple[str, float]] = {
    "kb": ("data", 1e-6),
    "mb": ("data", 1e-3),
    "gb": ("data", 1.0),
    "tb": ("data", 1e3),
    "g": ("mass", 1.0),
    "kg": ("mass", 1e3),
    "lb": ("mass", 453.59237),
    "oz": ("mass", 28.349523125),
    "mm": ("length", 0.1),
    "cm": ("length", 1.0),
    "m": ("length", 100.0),
    "inch": ("length", 2.54),
    "ms": ("time", 1 / 3_600_000),
    "s": ("time", 1 / 3600),
    "min": ("time", 1 / 60),
    "h": ("time", 1.0),
    "day": ("time", 24.0),  # exact, so "14 days" compares with "36 hours" anywhere (US-18)
    "week": ("time", 168.0),
    "hz": ("frequency", 1.0),
    "khz": ("frequency", 1e3),
    "mhz": ("frequency", 1e6),
    "ghz": ("frequency", 1e9),
    "w": ("power", 1.0),
    "kw": ("power", 1e3),
    "wh": ("energy", 1.0),
    "kwh": ("energy", 1e3),
    "mah": ("charge", 1.0),
    "ah": ("charge", 1e3),
    "ml": ("volume", 1e-3),  # so "5.5 litres" and "5500 ml" compare (US-14 stand-ins: an air fryer's capacity)
    "l": ("volume", 1.0),
    "celsius": ("temperature", 1.0),  # "200 °C": how hot an air fryer gets
    "inr": ("money_inr", 1.0),
    "usd": ("money_usd", 1.0),
}

_ALIASES: dict[str, str] = {
    "kilobyte": "kb",
    "kilobytes": "kb",
    "megabyte": "mb",
    "megabytes": "mb",
    "gigabyte": "gb",
    "gigabytes": "gb",
    "terabyte": "tb",
    "terabytes": "tb",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "kgs": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "lbs": "lb",
    "pound": "lb",
    "pounds": "lb",
    "ounce": "oz",
    "ounces": "oz",
    "millimetre": "mm",
    "millimetres": "mm",
    "millimeter": "mm",
    "millimeters": "mm",
    "centimetre": "cm",
    "centimetres": "cm",
    "centimeter": "cm",
    "centimeters": "cm",
    "metre": "m",
    "metres": "m",
    "meter": "m",
    "meters": "m",
    "in": "inch",
    "inches": "inch",
    '"': "inch",
    "″": "inch",
    "”": "inch",
    "sec": "s",
    "secs": "s",
    "second": "s",
    "seconds": "s",
    "mins": "min",
    "minute": "min",
    "minutes": "min",
    "hr": "h",
    "hrs": "h",
    "hour": "h",
    "hours": "h",
    "days": "day",
    "weeks": "week",
    "wk": "week",
    "wks": "week",
    "hertz": "hz",
    "watt": "w",
    "watts": "w",
    "kilowatt": "kw",
    "kilowatts": "kw",
    "₹": "inr",
    "rs": "inr",
    "rupee": "inr",
    "rupees": "inr",
    "litre": "l",
    "litres": "l",
    "liter": "l",
    "liters": "l",
    "ltr": "l",
    "ltrs": "l",
    "millilitre": "ml",
    "millilitres": "ml",
    "milliliter": "ml",
    "milliliters": "ml",
    "°c": "celsius",
    "℃": "celsius",
    "$": "usd",
    "dollar": "usd",
    "dollars": "usd",
}

_LABELS: dict[str, str] = {
    "kb": "KB",
    "mb": "MB",
    "gb": "GB",
    "tb": "TB",
    "hz": "Hz",
    "khz": "kHz",
    "mhz": "MHz",
    "ghz": "GHz",
    "w": "W",
    "kw": "kW",
    "wh": "Wh",
    "kwh": "kWh",
    "mah": "mAh",
    "l": "L",
    "celsius": "°C",
    "ah": "Ah",
    "inr": "INR",
    "usd": "USD",
    "day": "days",
    "week": "weeks",
}

# Shown in capitals when an attribute's words are written out ("ram_gb" -> "RAM").
_ACRONYMS = frozenset(
    {"ai", "anc", "bt", "cpu", "gps", "gpu", "hdd", "hdmi", "hdr", "ips", "lcd", "led", "nfc", "oled", "ois", "os"}
    | {"ram", "sd", "ssd", "uhd", "usb", "va", "tn"}
)

_CURRENCY = r"(?P<currency>(?<![A-Za-z])(?:₹|rs\.?|inr|mrp|\$|usd))"
# A whole number only: never the 7 of "i7", the 5 of "DDR5", or the 990 left after a comma or a point.
_NUMBER = r"(?<![A-Za-z\d,.])(?:\d[\d,]*(?:\.\d+)?|\.\d+)"
_ONE_NUMBER = re.compile(rf"^(?P<before>.*?){_CURRENCY}?\s*(?P<number>{_NUMBER})\s*(?P<after>.*)$", re.IGNORECASE)
_ANY_NUMBER = re.compile(_NUMBER)
# A currency or price word written against its number ("Rs84,990", "MRP84,990") gets a space, so the number is whole.
_GLUED_PRICE = re.compile(r"(?<![A-Za-z])(₹|rs\.?|inr|mrp|\$|usd)(?=\d)", re.IGNORECASE)
_UNIT_WORD = re.compile(r'^(?:[A-Za-z]+|°[A-Za-z]|℃|"|″|”)')  # "°C" and "℃" are units too
_PAIRS = re.compile(r"(\d)(?=(\d{2})+$)")  # where Indian grouping puts its commas, two digits at a time

# Money (US-17, DR-01): a price is never read smaller than its text means. Text is money when a mark stands next to
# its number: ₹, Rs, Rs., INR, MRP, rupee(s), $ or USD, just before it, or just after it or its scale word. A mark
# anywhere else ("RS-232 port") leaves the text as it was read before.
_MONEY_MARK = re.compile(r"(?<![A-Za-z])(?:₹|rs\.?|inr|mrp|rupees?|\$|usd)(?![A-Za-z])", re.IGNORECASE)
_DOTTED_MRP = re.compile(r"(?<![A-Za-z])m\.\s?r\.\s?p\.?", re.IGNORECASE)  # "M.R.P." is written MRP
_LEADING_MARK = re.compile(r"^(?:₹|\$|[A-Za-z]+\.?)")  # the mark or word right after a number
# How many rupees one of each scale word is (DECIDED 1, and the words intake reads in a budget). Read only in money,
# or under the price's own key. Whole numbers, so 1.15 lakh is exactly ₹1,15,000.
_SCALES: dict[str, int] = {
    "k": 1_000,
    "thousand": 1_000,
    "thousands": 1_000,
    "hazaar": 1_000,
    "hazar": 1_000,
    "hajar": 1_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "l": 100_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "cr": 10_000_000,
    "crs": 10_000_000,
}
# Size words the list above doesn't name: never guessed, so the amount is Unknown rather than read too small.
_UNSURE_SCALES = frozenset(
    {"m", "mn", "mil", "million", "millions", "b", "bn", "bil", "billion", "billions", "tn", "trillion"}
    | {"hundred", "hundreds", "grand"}
)
# Text that is not a selling price (DECIDED 2, 3), so it is no price at all:
# - a discount, saving or offer: off, discount, cashback, coupon, exchange bonus, an "effective" price, money taken off;
# - an EMI or an amount per period: per month, /mo, p.m., a month, yearly, p.a., per day;
# - an estimate or a bound, which is a range with one end: around, approx., under, up to, from, onwards, "25k+".
# A range with both ends has two numbers, so the reader already gives nothing for it.
_NOT_A_PRICE = re.compile(
    r"\b(?:off|discount|save|saving|savings|cashback|coupons?|rebate|bonus|exchange|effective|less"
    r"|emis?|monthly|yearly|annually|weekly|daily|approx|approximately|around|about|roughly|nearly|expected"
    r"|estimated|est|under|below|upto|within|max|maximum|min|minimum|onwards?|from|starting|starts)\b"
    r"|\b(?:up\s+to|and\s+above|or\s+(?:more|less)|at\s+least|price\s+drop|bank\s+offers?|cash\s+back)\b"
    r"|\ba\s+(?:month|year|week|day)\b|\bper[\s-]*(?:month|mo|mth|year|yr|annum|week|wk|day)\b"
    r"|/\s*(?:month|mo|mth|m|year|yr|annum|week|wk|day)\b|\bp\.\s?[ma]\.|\bp[ma]\b|[~≈+]"
    # money taken off: a minus at the start, glued to its amount, or after the mark ("-₹2,000", "₹-2,000"). A dash
    # with spaces round it after a word ("Price - ₹24,999") only separates the two.
    r"|^\s*[-−–—]|\(\s*[-−–—]|\s[-−–—](?:₹|rs\.?|inr)?\d|(?:₹|rs\.?|inr)\s*[-−–—]\s*\d",
    re.IGNORECASE,
)
# Another currency anywhere in a price: never read as rupees (DECIDED 3).
_OTHER_CURRENCY = re.compile(
    r"(?<![A-Za-z])(?:usd|us\$|eur|euros?|gbp|pounds?|aed|dirhams?|sgd|aud|cad|jpy|yen|cny|yuan|sar|riyals?"
    r"|dollars?|bucks)(?![A-Za-z])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Quantity:
    """A number and its unit: one of ours ("gb"), the text of one we don't know, or None when none was given.

    `plain` is True when the value is only that: a number, or text such as "16 GB" or "₹84,990". Text with other words
    around its number ("Wi-Fi 6", "up to 10 hours") is not plain, so it is never taken as equal to a bare number.
    """

    number: float
    unit: str | None
    plain: bool = True


def unit_key(text: str | None) -> str | None:
    """Our name for a unit ("GB", "Gigabytes" -> "gb"), or its trimmed lower-case text if we don't know it."""
    if text is None:
        return None
    key = text.strip().casefold().rstrip(".")
    if not key:
        return None
    return _ALIASES.get(key, key)


def unit_label(unit: str | None) -> str:
    """How a unit is written for the shopper: "GB", "kg", "Hz", "inch", "days"."""
    if unit is None:
        return ""
    return _LABELS.get(unit, unit)


def amount_text(number: float, unit: str | None) -> str:
    """A number and its unit for the shopper: "8 GB", "14 days", "1 day"."""
    label = unit_label(unit)
    if label in ("days", "weeks") and number == 1:
        label = label[:-1]
    return f"{number_text(number)} {label}".strip()


def attribute_unit(attribute: str) -> str | None:
    """The unit an attribute's name ends with ("ram_gb" -> "gb", "weight_g" -> "g"), or None."""
    parts = attribute.split("_")
    if len(parts) < 2:
        return None
    unit = unit_key(parts[-1])
    return unit if unit in _UNITS else None


def attribute_words(attribute: str) -> str:
    """An attribute or criterion key in plain words: "ram_gb" -> "RAM", "has_ois" -> "OIS", "refresh_rate_hz" ->
    "refresh rate", "cpu_performance" -> "CPU performance"."""
    parts = [p for p in attribute.split("_") if p]
    if len(parts) > 1 and parts[0] in ("has", "is"):
        parts = parts[1:]
    if len(parts) > 1 and unit_key(parts[-1]) in _UNITS:
        parts = parts[:-1]
    return " ".join(p.upper() if p in _ACRONYMS else p for p in parts) or attribute


def quantity(value: object) -> Quantity | None:
    """The number in `value` and its unit, or None when it holds no single number (text such as "16 GB + 8 GB")."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        number = float(value)
        return Quantity(number, None) if math.isfinite(number) else None
    if not isinstance(value, str):
        return None
    text = _GLUED_PRICE.sub(r"\1 ", _DOTTED_MRP.sub("MRP", value.strip()))
    if len(_ANY_NUMBER.findall(text)) != 1:
        return None
    match = _ONE_NUMBER.match(text)
    if match is None:
        return None
    try:
        number = float(match["number"].replace(",", ""))
    except ValueError:  # pragma: no cover - unreachable: the pattern allows only what float() reads
        return None
    if not math.isfinite(number):
        return None
    before, after = match["before"].strip(), match["after"].strip()
    if match["currency"] or _mark_after(after) is not None:
        glued = text[match.end("number") : match.end("number") + 1].isalpha()
        return _money(text, number, _mark_unit(match["currency"]), before, after, glued)
    word = _UNIT_WORD.match(after)
    unit = word.group(0) if word else ""
    return Quantity(number, unit_key(unit), plain=not before and after == unit)


def _is_mark(word: str) -> bool:
    return bool(word) and (
        _MONEY_MARK.fullmatch(word) is not None or _MONEY_MARK.fullmatch(word.rstrip(".")) is not None
    )


def _mark_unit(mark: str | None) -> str | None:
    """Our unit for a money mark: MRP is rupees too ("inr"), "$" is "usd"."""
    if not mark:
        return None
    return "inr" if mark.casefold().rstrip(".") == "mrp" else unit_key(mark)


def _first(after: str) -> str:
    """The mark or word right after a number: "₹", "$", "k", "Rs.", "lakh"; or "" for anything else."""
    found = _LEADING_MARK.match(after)
    return found.group(0) if found else ""


def _mark_after(after: str) -> str | None:
    """A money mark right after a number, or right after its scale word ("24,999 INR", "25k INR", "24,999₹")."""
    word = _first(after)
    if _is_mark(word):
        return word
    if word.casefold().rstrip(".") in _SCALES:
        rest = _first(after[len(word) :].strip())
        return rest if _is_mark(rest) else None
    return None


def _scaled(number: float, scale: int) -> float:
    """number x scale, exactly as written: 1.15 lakh is 115000, never 114999.99999999999."""
    return float(Decimal(repr(number)) * scale)


def _money(text: str, number: float, unit: str | None, before: str, after: str, glued: bool) -> Quantity | None:
    """An amount of money, or None when the text isn't surely a selling price (DECIDED 1 to 3). `unit` is the mark
    before the number; a mark after it ("24,999 INR") counts the same. "₹25k" is ₹25,000. A size word the list
    doesn't name, or a letter glued to the number that is no scale word ("₹2m"), makes it Unknown, never smaller."""
    if _NOT_A_PRICE.search(text):
        return None
    word = _first(after)
    scale = _SCALES.get(word.casefold().rstrip(".")) if word else None
    if scale is not None:
        number = _scaled(number, scale)
        after = after[len(word) :].strip()
        word = _first(after)
    if _is_mark(word):
        unit = unit or _mark_unit(word)
        after = after[len(word) :].strip()
    elif word.casefold().rstrip(".") in _UNSURE_SCALES or (glued and word and scale is None):
        return None
    if (scale is not None and unit not in (None, "inr")) or not math.isfinite(number):
        return None  # only rupees are scaled: another currency's "k" is never guessed
    return Quantity(number, unit, plain=not before and not after.strip("/-"))


def _other_currency(text: str) -> bool:
    """Does a price name a currency other than rupees, by its code, name or symbol ($, €, £...)?"""
    return _OTHER_CURRENCY.search(text) is not None or any(
        unicodedata.category(ch) == "Sc" and ch != "₹" for ch in text
    )


def rupee_price(value: object) -> float | None:
    """A price_inr value as a selling price in rupees, or None (Unknown) when it isn't surely one (US-17, DR-01).

    A bare number is rupees, as it always was; zero or less is no price. Text is read by quantity(): rupees, or no unit
    at all. Under the price's own key a bare scale word is money too, so "25k" is ₹25,000 and "1.2 lakh" ₹1,20,000; any
    other unit ("120k mAh") or currency ("$299", "€999") is Unknown. A discount, an EMI, a range, a bound or an
    estimate is never a price.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        number = float(value)
        return number if math.isfinite(number) and number > 0 else None
    if not isinstance(value, str) or _NOT_A_PRICE.search(value) or _other_currency(value):
        return None
    amount = quantity(value)
    if amount is None or not math.isfinite(amount.number) or amount.number <= 0:
        return None
    if amount.unit in (None, "inr"):
        return amount.number
    scale = _SCALES.get(amount.unit) if amount.plain else None
    return _scaled(amount.number, scale) if scale is not None else None


def known_unit(unit: str | None) -> bool:
    """Is this one of the units we convert ("gb", "kg", "inch"...)?"""
    return unit in _UNITS


def in_base(amount: Quantity, unit: str | None) -> tuple[str, float]:
    """The amount in its dimension's base unit, with the dimension's name. `unit` is the one to assume when the
    amount has none. An unknown unit is its own dimension; no unit at all is the dimension ""."""
    use = amount.unit or unit
    if use is None:
        return "", amount.number
    if use in _UNITS:
        dimension, factor = _UNITS[use]
        return dimension, amount.number * factor
    return f"unit:{use}", amount.number


# Months and years have no exact length, so they are not in _UNITS: a hard rule, a budget and verify compare them
# only with themselves, as before US-18, and "1 month" against "at least 30 days" stays Unknown ("can't tell"). Only
# the comparison that scores stated values (scoring.py) reads them, by their average length, where an hour either way
# can't pass or fail anything.
_APPROXIMATE: dict[str, tuple[str, float]] = {
    "month": ("time", 730.5),  # 365.25 days / 12, in hours
    "months": ("time", 730.5),
    "year": ("time", 8766.0),  # 365.25 days, in hours
    "years": ("time", 8766.0),
    "yr": ("time", 8766.0),
    "yrs": ("time", 8766.0),
}


def known_unit_roughly(unit: str | None) -> bool:
    """A unit we convert, exactly or (months, years) by its average length."""
    return known_unit(unit) or unit in _APPROXIMATE


def in_base_roughly(amount: Quantity, unit: str | None) -> tuple[str, float]:
    """in_base(), with months and years at their average length. For comparing stated values to score them (US-18)
    only: never for a hard rule or a budget."""
    use = amount.unit or unit
    if use is not None and use not in _UNITS and use in _APPROXIMATE:
        dimension, factor = _APPROXIMATE[use]
        return dimension, amount.number * factor
    return in_base(amount, unit)


def number_text(number: float) -> str:
    """16.0 -> "16", 23.8 -> "23.8", 0.16500 -> "0.165". Never raises, even on infinity or NaN."""
    if not math.isfinite(number):
        return str(number)
    if number == int(number):
        return str(int(number))
    return f"{number:.4f}".rstrip("0").rstrip(".")


def rupees(amount: float) -> str:
    """₹ with Indian digit grouping: 94990 -> "₹94,990", 124990 -> "₹1,24,990". Paise only when they are not zero.

    Never raises: an amount too large to group, or not a number at all, is written as it is."""
    if not math.isfinite(amount) or abs(amount) >= 1e15:
        return f"₹{number_text(amount)}"
    exact = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    whole, paise = divmod(exact, 1)
    digits = str(int(whole))
    head, tail = digits[:-3], digits[-3:]
    grouped = _PAIRS.sub(r"\1,", head) + "," + tail if head else tail
    return f"₹{grouped}" + (f".{int(paise * 100):02d}" if paise else "")


def money(amount: float, currency: str) -> str:
    return rupees(amount) if currency == "INR" else f"{currency} {number_text(amount)}"


# --- the units a criterion accepts (US-14, US-17; S6-16) ------------------------------------------------------------
#
# config/criterion_units.yaml says, for each measured criterion, the units a value for it may have, the believable range
# and what it means. Extract checks each claimed value against it before keeping it for a criterion (misfit), so "2
# years" can never become a battery life. A value converts only within one kind (_UNITS). The units below are named for
# this check only and convert to nothing: a month or a year has no exact length, and decibels, atmospheres and an air
# conditioner's tons measure nothing else here. So a value in years is never hours, whatever the criterion. They are
# kept out of unit_key, so rules, verify and the browser's re-filter read units exactly as before.

CRITERION_UNITS_PATH = Path(__file__).resolve().parents[2] / "config" / "criterion_units.yaml"
MAX_MEANS_CHARS = 120
_NAMED_ONLY: dict[str, str] = {
    "year": "year",
    "years": "year",
    "yr": "year",
    "yrs": "year",
    "month": "month",
    "months": "month",
    "mth": "month",
    "mths": "month",
    "db": "db",
    "decibel": "db",
    "decibels": "db",
    "dba": "db",
    "atm": "atm",
    "ton": "ton",
    "tons": "ton",
}
_NAMED_LABELS = {"year": "years", "month": "months", "db": "dB", "atm": "ATM", "ton": "tons"}
_CHECK_ALIASES = {"kilo": "kg", "kilos": "kg"}  # read for the check only, as unit_key doesn't
_GLUED_UNIT = re.compile(r"\d\s*-\s*([^\W\d_]+)", re.UNICODE)  # "2-year", "18-hour": a unit joined by a hyphen
Misfit = Literal["unit", "range"]


@dataclass(frozen=True)
class Accepts:
    """What a criterion's value may be measured in: our names for its units (the first is the one its range is in),
    the believable range in that unit or None, and what it means, in plain public words."""

    units: tuple[str, ...]
    plausible: tuple[float, float] | None = None
    means: str = ""

    def units_text(self) -> str:
        """The units for a reader: "h, min or days"."""
        labels = [_NAMED_LABELS.get(unit, unit_label(unit)) for unit in self.units]
        return labels[0] if len(labels) == 1 else f"{', '.join(labels[:-1])} or {labels[-1]}"


def _check_unit(text: str) -> str | None:
    """Our name for a unit in the check: one we convert, or one named only for it ("years" -> "year"); else None."""
    key = unit_key(text)
    if key is None:
        return None
    key = _CHECK_ALIASES.get(key, key)
    return key if key in _UNITS else _NAMED_ONLY.get(key)


def _our_units(units: list[str] | None) -> list[str] | None:
    if units is None:
        return None
    ours = [_check_unit(unit) for unit in units]
    unknown = [unit for unit, key in zip(units, ours, strict=True) if key is None]
    if unknown:
        raise ValueError(f"not a unit app/decide/units.py knows: {unknown}")
    if len(set(ours)) != len(ours):
        raise ValueError(f"a unit is listed twice: {units}")
    return [key for key in ours if key is not None]


def _believable(value: tuple[float, float] | None) -> tuple[float, float] | None:
    if value is not None:
        low, high = value
        if not (math.isfinite(low) and math.isfinite(high) and 0 <= low < high):
            raise ValueError(f"plausible must be a low from 0 and a higher high: {list(value)}")
    return value


class _SetEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    units: list[str] | None = Field(default=None, min_length=1)
    plausible: tuple[float, float] | None = None
    means: str | None = Field(default=None, min_length=1, max_length=MAX_MEANS_CHARS)

    _units = field_validator("units")(_our_units)
    _range = field_validator("plausible")(_believable)


class UnitEntry(BaseModel):
    """One criterion's row: its units, range and meaning, and the sets that measure it differently."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    units: list[str] = Field(min_length=1)
    plausible: tuple[float, float] | None = None
    means: str = Field(default="", max_length=MAX_MEANS_CHARS)
    sets: dict[str, _SetEntry] = Field(default_factory=dict)

    _units = field_validator("units")(_our_units)
    _range = field_validator("plausible")(_believable)

    def for_sets(self, names: list[str]) -> Accepts:
        """The row as the first named set that has its own sees it, else as written."""
        own = next((self.sets[name] for name in names if name in self.sets), None)
        units = own.units if own is not None and own.units is not None else self.units
        plausible = own.plausible if own is not None and own.plausible is not None else self.plausible
        means = own.means if own is not None and own.means is not None else self.means
        return Accepts(tuple(units), plausible, means)


class _UnitFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    criteria: dict[str, UnitEntry]


def load_criterion_units(path: Path = CRITERION_UNITS_PATH) -> dict[str, UnitEntry]:
    """Every row of config/criterion_units.yaml. Raises (ValueError, OSError) if the file is broken or missing."""
    return _UnitFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).criteria


@cache
def _table(path: Path) -> dict[str, UnitEntry] | None:
    """The rows, read once for the process. An unreadable file means no check, said once, never a failed search
    (build rule 9)."""
    try:
        return load_criterion_units(path)
    except Exception as exc:  # the type only
        log.warning("criterion units not read: %s", type(exc).__name__)
        return None


def criterion_units(key: str, category: str, path: Path = CRITERION_UNITS_PATH) -> Accepts | None:
    """The units a criterion's value may have in this category, or None when any value will do.

    A fixed criterion has its row, as its category or set sees it. A generated one takes the row of the fixed criterion
    it stands for, found as directions.py finds its direction; a fixed key of another set, carried to Reddit as written,
    takes its own. A key that ends in a unit ("ram_gb", "battery_mah": a hard rule's or a spec key) takes that row only
    if the row accepts its unit, else the unit's kind: a battery's capacity is never hours of use. Money never: a price
    is read by rupee_price, which takes "25k" and "1.2 lakh" too."""
    unit = attribute_unit(key)
    if unit is not None and _UNITS[unit][0].startswith("money"):
        return None
    row = _row(key, category, path)
    if unit is None or (row is not None and unit in row.units):
        return row
    kind = _UNITS[unit][0]
    return Accepts(tuple(u for u, (dimension, _) in _UNITS.items() if dimension == kind))


def _row(key: str, category: str, path: Path) -> Accepts | None:
    table = _table(path)
    if table is None:
        return None
    fixed = fixed_keys(category)
    found = key if key in fixed else stand_in(key, fixed, _synonyms())
    name = found if found is not None else key
    if name not in table:
        return None
    _, _, family_of = _sets()
    return table[name].for_sets([category, family_of.get(category, "")])  # a category's own row, else its family's


def _named_unit(text: str | None) -> str | None:
    """The unit a claim gives, in the check's names: its first word ("hours of video" -> "h"), or None when that is
    not a unit we know ("full", "OS", "₹/year")."""
    if text is None:
        return None
    word = _UNIT_WORD.match(text.strip())
    return _check_unit(word.group(0)) if word else _check_unit(text)


def unit_we_know(text: str | None) -> str | None:
    """Our name for a unit, from text such as "hours" or "dB", when it is one we convert or one a criterion may name
    (S6-16); None for anything else."""
    return _named_unit(text)


def misfit(value: object, unit: str | None, accepts: Accepts) -> Misfit | None:
    """Why this value can't be used for a criterion that accepts these units, or None when it can.

    "unit": the claim's unit, or one its value states ("2 years", "2-year"), is a unit we know and not among them.
    "range": in its unit, converted to the first accepted one, it falls outside the believable range. A value with no
    unit we know, or no single number, passes: nothing says it is the wrong kind. Units are never converted between
    kinds."""
    amount = quantity(value)
    glued = _GLUED_UNIT.search(value) if isinstance(value, str) else None
    stated = [_named_unit(unit), _named_unit(amount.unit) if amount is not None else None]
    stated.append(_named_unit(glued.group(1)) if glued else None)
    named = [u for u in stated if u is not None]
    if any(u not in accepts.units for u in named):
        return "unit"
    if accepts.plausible is None or amount is None or not named:
        return None
    first, own = accepts.units[0], named[0]
    if own not in _UNITS or first not in _UNITS or _UNITS[own][0] != _UNITS[first][0]:
        return None  # a unit named only, or (for a mixed row) of another kind than the range's: no range to hold
    amount_in_first = amount.number * _UNITS[own][1] / _UNITS[first][1]
    low, high = accepts.plausible
    return None if low <= amount_in_first <= high else "range"
