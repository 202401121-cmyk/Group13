"""The filter (US-17, DR-01, DR-08): the budget, the active hard rules and the exclusions, checked in plain code.

Each product gets one check per rule: pass, fail or unknown, with a plain reason. Any fail puts it in "filtered out";
otherwise any unknown puts it in "can't tell"; otherwise it is shown. A rule switched to a preference (active false)
never filters. Missing evidence is never a fail: it is "can't tell", so the shopper can look it up.

A disputed value is checked on every side verify kept (S3-10b): the value and each alternative. Every side passes: pass.
Every side fails: fail, naming the values. Otherwise: unknown, "Sources disagree: ₹68,990 or ₹74,990". A disputed value
with no other side kept is unknown, naming the one value we have. A dispute in scores only (every alternative a score)
leaves the value agreed, so it is checked like a known one.

A rule that compares a RAM or storage size, for a product whose names state that size in words ("8GB RAM"), is checked
against every known version (US-09, S4-24; DR-02): each value its claims give, and each value its names state. It passes
when any version meets it, naming that version, and fails only when every known version fails. A value stated only in a
name is said to come from that name, never from a spec page. A product whose names state none is checked as above.

Ruling out a brand rules out the sub-brands config/brand_families.yaml sells under it, and the reason says so ("POCO is
a Xiaomi brand. You ruled out Xiaomi"); ruling out a sub-brand never rules out its parent (US-10, S4-25, P-26).

What the filter read goes back with the outcome (1.10.0): for every product, its price and each hard rule's attribute
(every rule, on or off), as CheckedValues the browser can filter with again (US-23, P-42). And for a shown product, how
a RAM or storage rule passed through one of its versions ("It meets ... in its 8 GB version"), as its rule notes.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.contracts import (
    Budget,
    CheckedValue,
    Exclusion,
    FilteredProduct,
    HardRule,
    Product,
    ResolvedValue,
    ValueState,
)

from .features import feature_key
from .units import (
    Quantity,
    amount_text,
    attribute_unit,
    attribute_words,
    in_base,
    known_unit,
    money,
    number_text,
    quantity,
    rupee_price,
    rupees,
    unit_key,
)
from .variants import stated_values

log = logging.getLogger(__name__)

PRICE_KEY = "price_inr"
PRICE_UNIT = "INR"
BUDGET = "budget"
MAX_REASONS = 10
MAX_RULE_NOTES = 5  # RankedProduct.rule_notes limit
MAX_NOTE = 400
MAX_READ = 40  # CheckedValue.values limit
MAX_HINT = 300
NO_SINGLE_CHANGE = "No single change to your rules would let a product through. Try relaxing more than one."
FROM_A_NAME = ", going by the name a source gave it, not a spec page"  # a version only a product's name states

Values = Mapping[tuple[str, str], ResolvedValue]
Verdict = Literal["pass", "fail", "unknown"]

_EVIDENCE = (ValueState.KNOWN, ValueState.DISPUTED)
_TRUE = frozenset({"yes", "true", "y"})
_FALSE = frozenset({"no", "false", "n"})
_WORD = re.compile(r"[a-z0-9]+")
_DIGIT = re.compile(r"\d")


@dataclass(frozen=True)
class Check:
    rule: str  # "budget", a hard rule's id, or "exclusion:<n>"
    verdict: Verdict
    reason: str = ""
    attribute: str | None = None


@dataclass(frozen=True)
class FilterOutcome:
    shown: list[Product]
    filtered: list[FilteredProduct]
    relaxation_hint: str | None
    checked: list[CheckedValue] = field(default_factory=list)  # what the filter read, for every product
    rule_notes: dict[str, list[str]] = field(default_factory=dict)  # a shown or can't tell product's id -> how a rule
    # passed. A "can't tell" product may be ranked in the unchecked tier (decision.py, D-103), so it keeps its notes too
    unknowns: dict[str, list[str]] = field(default_factory=dict)  # a can't tell product's id -> what it couldn't check


# --- reading values --------------------------------------------------------------------------------------------------


def index_values(values: Sequence[ResolvedValue], product_ids: set[str]) -> dict[tuple[str, str], ResolvedValue]:
    """One value per product and key, for the products being decided. If a key repeats, the first one counts."""
    out: dict[tuple[str, str], ResolvedValue] = {}
    for value in values:
        if value.product_id in product_ids:
            out.setdefault((value.product_id, value.criterion_key), value)
    return out


def _words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


def _truth(raw: object) -> bool | None:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        text = raw.strip().casefold()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
    return None


def _value_text(raw: object, attribute: str) -> str:
    """A value as the shopper reads it: 8 for "ram_gb" -> "8 GB"; text as it was given."""
    if isinstance(raw, bool):
        return "yes" if raw else "no"
    if isinstance(raw, int | float):
        unit = attribute_unit(attribute)
        if unit == "inr":
            return rupees(raw)
        return amount_text(raw, unit)
    return str(raw).strip()[:80]


def value_disputed(value: ResolvedValue) -> bool:
    """Is the value itself in dispute? Not when verify kept only scores on the other side: the sources agree on the
    value and split on how good it is, so the value is checked as a known one."""
    if value.state is not ValueState.DISPUTED:
        return False
    return not value.alternatives or any(a.value is not None for a in value.alternatives)


def sides(value: ResolvedValue) -> list[object]:
    """A disputed value's every side: its value, then each alternative's value as its claims gave it ("8 GB")."""
    out: list[object] = [value.value]
    for alternative in value.alternatives:
        other = alternative.value
        if other is None:
            continue  # a score: the rules check values only
        if alternative.unit and isinstance(other, int | float) and not isinstance(other, bool):
            out.append(f"{number_text(float(other))} {alternative.unit}")
        else:
            out.append(other)
    return out


def either(texts: Sequence[str]) -> str:
    """ "a", "a or b", "a, b or c": each once, in the order given."""
    unique = list(dict.fromkeys(texts))
    return unique[0] if len(unique) == 1 else f"{', '.join(unique[:-1])} or {unique[-1]}"


def _all_of(count: int) -> str:
    return "both are" if count == 2 else "all are"


# --- the budget ------------------------------------------------------------------------------------------------------


def _against(budget: Budget, price: float) -> Literal["pass", "above", "below"]:
    if budget.max is not None and price > budget.max.amount:
        return "above"
    if budget.min is not None and price < budget.min.amount:
        return "below"
    return "pass"


def _budget_sides(budget: Budget, raws: Sequence[object]) -> Check:
    """Every side of a disputed price against the budget."""
    found: list[Literal["pass", "above", "below"] | None] = []
    shown: list[str] = []
    for raw in raws:
        price = rupee_price(raw)
        if price is None:
            found.append(None)
            shown.append(_value_text(raw, PRICE_KEY))
        else:
            found.append(_against(budget, price))
            shown.append(rupees(price))
    named = either(shown)
    if all(f == "pass" for f in found):
        return Check(BUDGET, "pass", attribute=PRICE_KEY)
    if None in found or "pass" in found:
        return Check(BUDGET, "unknown", f"Sources disagree: {named}", PRICE_KEY)
    count = len(set(shown))
    if all(f == "above" for f in found) and budget.max is not None:
        why = f"{_all_of(count)} above your {rupees(budget.max.amount)} budget"
    elif all(f == "below" for f in found) and budget.min is not None:
        why = f"{_all_of(count)} below your {rupees(budget.min.amount)} minimum"
    else:
        why = f"none fits {_budget_words(budget)}"
    return Check(BUDGET, "fail", f"Sources give {named}, and {why}", PRICE_KEY)


def check_budget(budget: Budget, value: ResolvedValue | None) -> Check:
    def unknown(reason: str) -> Check:
        return Check(BUDGET, "unknown", reason, PRICE_KEY)

    currencies = {m.currency for m in (budget.min, budget.max) if m is not None}
    if currencies != {"INR"}:
        return unknown(f"We can't compare its price with a budget in {', '.join(sorted(currencies))}")
    if value is None or value.state not in _EVIDENCE:
        return unknown("We couldn't find its price")
    price = rupee_price(value.value)  # never smaller than its text: "₹25k" is ₹25,000, a discount is no price
    if price is None:
        return unknown("We couldn't find its price")
    if value_disputed(value):
        raws = sides(value)
        if len(raws) > 1:
            return _budget_sides(budget, raws)
        return unknown(f"Sources disagree on its price: one says {rupees(price)}")
    if budget.max is not None and price > budget.max.amount:
        return Check(BUDGET, "fail", f"{rupees(price)} is above your {rupees(budget.max.amount)} budget", PRICE_KEY)
    if budget.min is not None and price < budget.min.amount:
        return Check(BUDGET, "fail", f"{rupees(price)} is below your {rupees(budget.min.amount)} minimum", PRICE_KEY)
    return Check(BUDGET, "pass", attribute=PRICE_KEY)


# --- hard rules ------------------------------------------------------------------------------------------------------


def _numbers(rule: HardRule, raw: object, target: object) -> tuple[float, float] | None:
    """The value and `target` (the rule's value, or one of its options) in the same base unit, or None when they
    can't be compared as numbers.

    The rule's unit is its own, else the one its attribute's name ends with ("ram_gb"). A bare value takes the
    attribute's unit, else the rule's, but only a unit we know: "6E" lends nothing to "6". When the rule has no unit and
    the value has one, the shopper's meaning is unknown, so the two are not compared.
    """
    have = quantity(raw)
    want = quantity(target)
    if have is None or want is None:
        return None
    from_name = attribute_unit(rule.attribute)
    want_unit = want.unit or unit_key(rule.unit) or from_name
    have_unit = have.unit or from_name or (want_unit if known_unit(want_unit) else None)
    if (want_unit is None) != (have_unit is None):
        return None
    have_dim, have_base = in_base(Quantity(have.number, have_unit), None)
    want_dim, want_base = in_base(Quantity(want.number, want_unit), None)
    return (have_base, want_base) if have_dim == want_dim else None


def _plain(value: object) -> bool:
    """Only a number and its unit ("16 GB", 16), not text with other words ("Wi-Fi 6")."""
    amount = quantity(value)
    return amount is not None and amount.plain


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def _text(raw: object) -> str | None:
    return " ".join(_words(raw)) if isinstance(raw, str) and _words(raw) else None


def _member(rule: HardRule, raw: object, options: list[str]) -> bool | None:
    """Is the value one of the options? As numbers when the value and every option are plain numbers, else as text."""
    if isinstance(raw, bool):
        return None
    if _plain(raw) and all(_plain(o) for o in options):
        pairs = [_numbers(rule, raw, option) for option in options]
        if any(pair is None for pair in pairs):
            return None
        return any(_close(*pair) for pair in pairs if pair is not None)
    return _text_match(raw, options)


def _flip(result: bool | None, negate: bool) -> bool | None:
    """`result`, turned round for "!=" and "not_in". None stays None: what can't be compared stays unknown."""
    if result is None:
        return None
    return not result if negate else result


def _contains(raw: object, target: str | list[str]) -> bool | None:
    """Does the text hold every item, as whole words ("USB-C" is in "2x USB-C, 1x HDMI")?"""
    text = _text(raw)
    items = target if isinstance(target, list) else [target]
    if text is None or not all(_words(i) for i in items):
        return None
    return all(f" {' '.join(_words(i))} " in f" {text} " for i in items)


def _equal(rule: HardRule, raw: object, target: float | str) -> bool | None:
    """Equal as numbers (after units) when both sides are plain numbers, else as text: "Wi-Fi 6" is not "Wi-Fi 6E"."""
    if _plain(raw) and _plain(target):
        pair = _numbers(rule, raw, target)
        return None if pair is None else _close(*pair)
    return _text_match(raw, [target]) if isinstance(target, str) else None


def _text_match(raw: object, options: list[str]) -> bool | None:
    """Is the text one of the options, word for word? A mismatch where numbers are involved ("16 GB DDR5" against
    "16 GB") may still be the same thing said another way, so it is unknown rather than a fail."""
    text = _text(raw)
    if text is None:
        return None
    if text in {" ".join(_words(o)) for o in options}:
        return True
    return None if any(_DIGIT.search(t) for t in [text, *options]) else False


def _at_least(rule: HardRule, raw: object, target: float | str, op: str) -> bool | None:
    pair = _numbers(rule, raw, target)
    if pair is None:
        return None
    have, want = pair
    if _close(have, want):
        return True
    return have > want if op == ">=" else have < want


def compare(rule: HardRule, raw: object) -> bool | None:
    """Does `raw` keep the rule? None when the two can't be compared (different units, text against a number...)."""
    op, target = rule.operator, rule.value
    if isinstance(target, bool):
        have = _truth(raw)
        return _flip(have == target, op == "!=") if have is not None and op in ("==", "!=") else None
    if op in ("in", "not_in"):
        return _flip(_member(rule, raw, target if isinstance(target, list) else [str(target)]), op == "not_in")
    if op == "contains":
        return _contains(raw, target if isinstance(target, list) else str(target))
    if isinstance(target, list):
        return None
    if op in ("==", "!="):
        return _flip(_equal(rule, raw, target), op == "!=")
    return _at_least(rule, raw, target, op)


def check_rule(rule: HardRule, value: ResolvedValue | None, stated: Sequence[str] = ()) -> Check:
    """One rule against a product's value. `stated`: the versions its names state for a RAM or storage rule
    (variants.stated_values), each checked too when the rule compares a size. With none, only the value is checked."""
    if stated and _by_version(rule):
        return _check_versions(rule, value, stated)
    words, said = attribute_words(rule.attribute), rule.source_text
    if value is None or value.state not in _EVIDENCE or value.value is None:
        return Check(rule.id, "unknown", f"We couldn't find its {words}, so we can't check \"{said}\"", rule.attribute)
    shown = _value_text(value.value, rule.attribute)
    if value_disputed(value):
        raws = sides(value)
        if len(raws) > 1:
            return _rule_sides(rule, raws)
        return Check(rule.id, "unknown", f"Sources disagree on its {words}: one says {shown}", rule.attribute)
    kept = compare(rule, value.value)
    if kept is None:
        reason = f'We couldn\'t compare its {words} ("{shown}") with "{said}"'
        return Check(rule.id, "unknown", reason, rule.attribute)
    if kept:
        return Check(rule.id, "pass", attribute=rule.attribute)
    if isinstance(value.value, bool) or (_truth(value.value) is not None and isinstance(rule.value, bool)):
        has = "it does" if _truth(value.value) else "it doesn't"
    else:
        has = f"it has {shown}"
    return Check(rule.id, "fail", f'It fails "{said}": {has}', rule.attribute)


def _rule_sides(rule: HardRule, raws: Sequence[object]) -> Check:
    """Every side of a disputed value against one rule."""
    kept = [compare(rule, raw) for raw in raws]
    named = either([_value_text(raw, rule.attribute) for raw in raws])
    if all(k is True for k in kept):
        return Check(rule.id, "pass", attribute=rule.attribute)
    if all(k is False for k in kept):
        return Check(rule.id, "fail", f'It fails "{rule.source_text}": sources give {named}', rule.attribute)
    return Check(rule.id, "unknown", f"Sources disagree: {named}", rule.attribute)


# --- versions (US-09, S4-24) -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Version:
    """One known version of a product for one rule: a value its claims give, or one its names state."""

    text: str  # as the shopper reads it: "8 GB"
    named: bool  # stated only by a product's name, never by a claim
    size: float | None  # in the rule's base unit, to order versions; None when it holds no single number
    kept: bool | None  # does it keep the rule? None when the two can't be compared


def _rule_unit(rule: HardRule) -> str | None:
    """The unit the rule's sizes are in: its own, else the one its attribute's name ends with ("ram_gb")."""
    return unit_key(rule.unit) or attribute_unit(rule.attribute)


def _by_version(rule: HardRule) -> bool:
    """Does the rule compare a size, in a unit we know ("at least 8 GB RAM")? Only such a rule is checked by version.
    A "contains" rule, a yes or no rule, or one with no unit is checked as before."""
    if rule.operator == "contains" or isinstance(rule.value, bool) or not known_unit(_rule_unit(rule)):
        return False
    options = rule.value if isinstance(rule.value, list) else [rule.value]
    return all(_plain(option) for option in options)


def _unit_of(rule: HardRule, amount: Quantity) -> str | None:
    """A value's unit: its own, else the rule's ("8" for "ram" with unit GB is 8 GB)."""
    return amount.unit or _rule_unit(rule)


def _version_text(rule: HardRule, raw: object) -> str:
    """ "8GB" from a name reads "8 GB", as a claim's 8 does."""
    amount = quantity(raw)
    if amount is not None and amount.plain and not isinstance(raw, bool) and known_unit(_unit_of(rule, amount)):
        return amount_text(amount.number, _unit_of(rule, amount))
    return _value_text(raw, rule.attribute)


def _size(rule: HardRule, raw: object) -> tuple[str, float] | None:
    """The value's dimension and amount in its base unit: 1TB and 1000 GB are one version."""
    amount = quantity(raw)
    if amount is None:
        return None
    return in_base(Quantity(amount.number, _unit_of(rule, amount)), None)


def _versions(rule: HardRule, claimed: Sequence[object], stated: Sequence[str]) -> list[_Version]:
    """Every known version once: the claims' values first, so a value both claimed and named counts as claimed."""
    found: dict[object, _Version] = {}
    for raw, named in [*((c, False) for c in claimed), *((s, True) for s in stated)]:
        size = _size(rule, raw)
        text = _version_text(rule, raw)
        key = size if size is not None else text.casefold()
        if key not in found:
            found[key] = _Version(text, named, None if size is None else size[1], compare(rule, raw))
    return list(found.values())


def _widest(rule: HardRule, meets: Sequence[_Version]) -> _Version:
    """The version that meets the rule by the widest margin: the largest for "at least", the smallest for "at most"."""
    sized = [v for v in meets if v.size is not None]
    if rule.operator == ">=" and sized:
        return max(sized, key=lambda v: v.size or 0.0)
    if rule.operator == "<=" and sized:
        return min(sized, key=lambda v: v.size or 0.0)
    return meets[0]


def _and(texts: Sequence[str]) -> str:
    return texts[0] if len(texts) == 1 else f"{', '.join(texts[:-1])} and {texts[-1]}"


def _claimed(value: ResolvedValue | None) -> list[object]:
    """The values a product's claims give: its value, or every side of a disputed one. None without evidence."""
    if value is None or value.state not in _EVIDENCE or value.value is None:
        return []
    return sides(value) if value_disputed(value) else [value.value]


def _check_versions(rule: HardRule, value: ResolvedValue | None, stated: Sequence[str]) -> Check:
    """Every known version against the rule: any that meets it passes; it fails only if every one fails."""
    words, said = attribute_words(rule.attribute), rule.source_text
    claimed = _claimed(value)
    versions = _versions(rule, claimed, stated)
    meets = [v for v in versions if v.kept is True]
    if meets:
        best = _widest(rule, meets)
        note = FROM_A_NAME if best.named else ""
        return Check(rule.id, "pass", f'It meets "{said}" in its {best.text} version{note}', rule.attribute)
    unsure = next((v for v in versions if v.kept is None), None)
    if unsure is not None:
        reason = f'We couldn\'t compare its {words} ("{unsure.text}") with "{said}"'
        return Check(rule.id, "unknown", reason, rule.attribute)
    if value is not None and len(claimed) == 1 and value_disputed(value):
        # verify kept no other side: a version we can't see may meet the rule, so it is no fail (missing is never one)
        reason = f"Sources disagree on its {words}: one says {_value_text(claimed[0], rule.attribute)}"
        return Check(rule.id, "unknown", reason, rule.attribute)
    if len(versions) == 1:
        note = FROM_A_NAME if versions[0].named else ""
        return Check(rule.id, "fail", f'It fails "{said}": it has {versions[0].text}{note}', rule.attribute)
    ordered = sorted(versions, key=lambda v: math.inf if v.size is None else v.size)
    reason = f'It fails "{said}" in every version we found: {_and([v.text for v in ordered])}'
    return Check(rule.id, "fail", reason, rule.attribute)


# --- exclusions ------------------------------------------------------------------------------------------------------


def _runs_in(words: list[str], within: list[str]) -> bool:
    """Do `words` appear together, in order, in `within`?"""
    n = len(words)
    return n > 0 and any(within[i : i + n] == words for i in range(len(within) - n + 1))


def _feature_keys(feature: list[str]) -> set[str]:
    """The keys a feature's value may come under: its own words ("touch_screen", "has_touch_screen", ...), and the key
    the search asked extract and verify for, made from the feature's own name in config/exclusions.yaml (S3-9):
    "has_touchscreen" for "touch screen", "has_rgb_lighting" for "rgb"."""
    key = "_".join(feature)
    keys = {key, f"has_{key}", f"is_{key}"}
    asked = feature_key(" ".join(feature))
    return keys | {asked} if asked is not None else keys


def _variant_has(attributes: Mapping[str, str], feature: list[str]) -> bool:
    keys = _feature_keys(feature)
    for name, text in attributes.items():
        if _words(text) == feature:
            return True
        if "_".join(_words(name)) in keys and _truth(text) is True:
            return True
    return False


BRAND_FAMILIES_PATH = Path(__file__).resolve().parents[2] / "config" / "brand_families.yaml"


@dataclass(frozen=True)
class BrandFamily:
    """A parent brand and the sub-brands sold under it, each written as the brand writes itself (P-26)."""

    parent: str
    sub_brands: tuple[str, ...]


class _FamilyFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    families: dict[str, list[str]] = Field(min_length=1)

    @model_validator(mode="after")
    def _one_parent_each(self) -> _FamilyFile:
        parents = {tuple(_words(parent)) for parent in self.families}
        if len(parents) != len(self.families):
            raise ValueError("each parent brand is listed once")
        seen: set[tuple[str, ...]] = set()
        for parent, subs in self.families.items():
            if not subs or not all(_words(name) for name in (parent, *subs)):
                raise ValueError("each family needs a parent and at least one sub-brand, every one named")
            for sub in subs:
                key = tuple(_words(sub))
                if key in parents or key in seen:
                    raise ValueError("a sub-brand belongs to one parent and is never a parent itself")
                seen.add(key)
        return self


def _no_key_twice(node: Any) -> None:
    """Refuse a key written twice anywhere in the file: PyYAML would keep the last one, and drop the first quietly."""
    if isinstance(node, yaml.MappingNode):
        keys = [key.value for key, _ in node.value]
        if len(keys) != len(set(keys)):
            raise ValueError("a key is written twice")
        for _, value in node.value:
            _no_key_twice(value)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            _no_key_twice(item)


@cache
def brand_families(path: Path = BRAND_FAMILIES_PATH) -> tuple[BrandFamily, ...]:
    """config/brand_families.yaml's families, in its order. Raises if the file is unusable: a broken table never
    passes quietly. Decide and intake read it through known_brand_families()."""
    text = path.read_text(encoding="utf-8")
    _no_key_twice(yaml.compose(text))
    data = _FamilyFile.model_validate(yaml.safe_load(text))
    return tuple(BrandFamily(parent, tuple(subs)) for parent, subs in data.families.items())


def known_brand_families() -> tuple[BrandFamily, ...]:
    """brand_families(), or none when the file can't be read: no sub-brand is then ruled out through its parent, and
    the search goes on (build rule 9). Intake reads it too, for the brands a shopper can rule out in words."""
    try:
        return brand_families()
    except Exception as exc:  # a broken config file must not stop a search (build rule 9). The type only
        log.warning("brand families not read: %s", type(exc).__name__)
        return ()


def _starts(name: list[str], words: list[str]) -> bool:
    return bool(words) and name[: len(words)] == words


def _parent_of(brand: list[str]) -> list[str] | None:
    """The parent's words, for a sub-brand's; None for any other brand."""
    for family in known_brand_families():
        if any(_words(sub) == brand for sub in family.sub_brands):
            return _words(family.parent)
    return None


def _own_brand(brand: list[str], product: Product) -> bool:
    """Is the product the brand's own? Its brand is that brand, or its name starts with it: "Xiaomi 15" is Xiaomi's. A
    sub-brand's name may follow its parent's: "Xiaomi POCO F6" is a POCO."""
    name = _words(product.name)
    if _words(product.brand or "") == brand or _starts(name, brand):
        return True
    parent = _parent_of(brand)
    return parent is not None and _starts(name, parent + brand)


def _sub_brand_of(brand: list[str], product: Product) -> tuple[str, str] | None:
    """For a parent brand: (parent, sub-brand) as the file writes them, when the product is one of its sub-brands'."""
    for family in known_brand_families():
        if _words(family.parent) == brand:
            for sub in family.sub_brands:
                if _own_brand(_words(sub), product):
                    return family.parent, sub
    return None


def _ruled_out_because(exclusion: Exclusion, product: Product) -> str:
    """Why an excluded product is out. Through a sub-brand, the family says so; otherwise the shopper's own words."""
    if exclusion.kind == "brand":
        brand = _words(exclusion.value)
        family = None if _own_brand(brand, product) else _sub_brand_of(brand, product)
        if family is not None:
            parent, sub = family
            article = "an" if parent[:1].casefold() in "aeiou" else "a"
            return f"{sub} is {article} {parent} brand. You ruled out {parent}"
    return f"You ruled out {exclusion.value}"


def excluded(exclusion: Exclusion, product: Product, values: Values) -> bool:
    target = _words(exclusion.value)
    if not target:
        return False
    if exclusion.kind == "brand":
        return _own_brand(target, product) or _sub_brand_of(target, product) is not None
    if exclusion.kind == "model":
        return any(_runs_in(target, _words(text)) for text in [product.name, *product.aliases])
    if exclusion.kind == "feature":
        for key in _feature_keys(target):
            value = values.get((product.id, key))
            if value is not None and value.state is ValueState.KNOWN and _truth(value.value) is True:
                return True
        variants = product.variants
        return bool(variants) and all(_variant_has(v.attributes, target) for v in variants)
    return False  # a seller is ruled out among the offers (US-24): decide has no seller data


def _unique_exclusions(exclusions: Sequence[Exclusion]) -> list[tuple[str, Exclusion]]:
    seen: set[tuple[str, tuple[str, ...]]] = set()
    out: list[tuple[str, Exclusion]] = []
    for n, exclusion in enumerate(exclusions):
        key = (exclusion.kind, tuple(_words(exclusion.value)))
        if key not in seen:
            seen.add(key)
            out.append((f"exclusion:{n}", exclusion))
    return out


def _active_rules(rules: Sequence[HardRule]) -> list[HardRule]:
    """Active rules, once each: two rules with the same id are the same rule (US-09)."""
    seen: set[str] = set()
    out: list[HardRule] = []
    for rule in rules:
        if rule.active and rule.id not in seen:
            seen.add(rule.id)
            out.append(rule)
    return out


# --- groups and the hint ---------------------------------------------------------------------------------------------


def checks_for(
    product: Product,
    budget: Budget | None,
    rules: Sequence[HardRule],
    exclusions: Sequence[tuple[str, Exclusion]],
    values: Values,
) -> list[Check]:
    checks: list[Check] = []
    if budget is not None:
        checks.append(check_budget(budget, values.get((product.id, PRICE_KEY))))
    checks += [
        check_rule(rule, values.get((product.id, rule.attribute)), stated_values(product, rule.attribute))
        for rule in rules
    ]
    for key, exclusion in exclusions:
        if excluded(exclusion, product, values):
            checks.append(Check(key, "fail", _ruled_out_because(exclusion, product), exclusion.kind))
    return checks


def _held(product: Product, group: Literal["filtered_out", "cant_tell"], hits: list[Check]) -> FilteredProduct:
    reasons = list(dict.fromkeys(c.reason for c in hits))[:MAX_REASONS]
    return FilteredProduct(product_id=product.id, group=group, reasons=reasons, rule_attribute=hits[0].attribute)


def _grouped(product: Product, checks: list[Check]) -> FilteredProduct | None:
    """Any fail: filtered out, with every fail's reason. Else any unknown: can't tell. Else None: it is shown."""
    fails = [c for c in checks if c.verdict == "fail"]
    if fails:
        return _held(product, "filtered_out", fails)
    unknowns = [c for c in checks if c.verdict == "unknown"]
    return _held(product, "cant_tell", unknowns) if unknowns else None


def _budget_words(budget: Budget) -> str:
    if budget.min is not None and budget.max is not None:
        low, high = money(budget.min.amount, budget.min.currency), money(budget.max.amount, budget.max.currency)
        return f"your {low} to {high} budget"
    if budget.max is not None:
        return f"your {money(budget.max.amount, budget.max.currency)} budget"
    assert budget.min is not None  # a Budget has a min, a max or both
    return f"your {money(budget.min.amount, budget.min.currency)} minimum"


def relaxation_hint(
    blocked: Sequence[set[str]],
    budget: Budget | None,
    rules: Sequence[HardRule],
    exclusions: Sequence[tuple[str, Exclusion]],
) -> str:
    """The one rule whose removal lets the most products through (US-17), from each product's blocking rules.

    A product gets through when the removed rule was its only block. A tie goes to the budget, then the hard rules,
    then the exclusions, each in the rubric's order.
    """
    candidates: list[tuple[str, str]] = []
    if budget is not None:
        candidates.append((BUDGET, f"Removing {_budget_words(budget)}"))
    candidates += [(rule.id, f'Dropping your rule "{rule.source_text}"') for rule in rules]
    candidates += [(key, f"Allowing {exclusion.value} again") for key, exclusion in exclusions]
    best_count, best_words = 0, ""
    for key, words in candidates:
        count = sum(1 for blocks in blocked if blocks == {key})
        if count > best_count:
            best_count, best_words = count, words
    if best_count == 0:
        return NO_SINGLE_CHANGE
    hint = f"{best_words} would let {best_count} product{'' if best_count == 1 else 's'} through."
    return hint if len(hint) <= MAX_HINT else hint[: MAX_HINT - 3].rstrip() + "..."


def filter_products(
    products: Sequence[Product],
    budget: Budget | None,
    rules: Sequence[HardRule],
    exclusions: Sequence[Exclusion],
    values: Values,
) -> FilterOutcome:
    active = _active_rules(rules)
    unique = _unique_exclusions(exclusions)
    shown: list[Product] = []
    held: list[FilteredProduct] = []
    blocked: list[set[str]] = []
    checked: list[CheckedValue] = []
    notes: dict[str, list[str]] = {}
    unknowns: dict[str, list[str]] = {}
    for product in products:
        checks = checks_for(product, budget, active, unique, values)
        group = _grouped(product, checks)
        checked += checked_values(product, rules, values)
        if group is None or group.group == "cant_tell":
            passed = rule_notes(checks)
            if passed:
                notes[product.id] = passed
        if group is None:
            shown.append(product)
            continue
        held.append(group)
        blocked.append({c.rule for c in checks if c.verdict != "pass"})
        if group.group == "cant_tell":
            unknowns[product.id] = list(dict.fromkeys(c.attribute or c.rule for c in checks if c.verdict == "unknown"))
    hint = relaxation_hint(blocked, budget, active, unique) if products and not shown else None
    # By product id, so the products' order in the input changes nothing (US-19); each keeps its price first, then its
    # rules in the rubric's order.
    checked.sort(key=lambda v: v.product_id)
    return FilterOutcome(
        shown=shown, filtered=held, relaxation_hint=hint, checked=checked, rule_notes=notes, unknowns=unknowns
    )


# --- what the filter read (1.10.0) -----------------------------------------------------------------------------------


def rule_notes(checks: Sequence[Check]) -> list[str]:
    """How a rule passed, when the filter can say: a RAM or storage rule kept by one of the product's versions. Only
    such a pass carries a reason; every other pass is silent. Each once, at most five."""
    passed = [c.reason[:MAX_NOTE] for c in checks if c.verdict == "pass" and c.reason]
    return list(dict.fromkeys(passed))[:MAX_RULE_NOTES]


def checked_values(product: Product, rules: Sequence[HardRule], values: Values) -> list[CheckedValue]:
    """The product's price, then each rule's attribute once, on or off: a rule switched on again or changed in the
    browser can be checked with what the filter read (US-23, P-42). Rules on the price itself read as the price."""
    out = [_checked_price(product.id, values.get((product.id, PRICE_KEY)))]
    groups: dict[str, list[HardRule]] = {}
    for rule in rules:
        if rule.attribute != PRICE_KEY:
            groups.setdefault(rule.attribute, []).append(rule)
    for attribute, group in groups.items():
        out.append(_checked_rule(group, product, values.get((product.id, attribute))))
    return out


def _read_state(value: ResolvedValue | None) -> ValueState:
    """The value's state as the filter reads it: one disputed in scores only is checked as an agreed one (known)."""
    if value is None:
        return ValueState.UNKNOWN
    if value.state is ValueState.DISPUTED and not value_disputed(value):
        return ValueState.KNOWN
    return value.state


def _checked_price(product_id: str, value: ResolvedValue | None) -> CheckedValue:
    """The price in rupees, as check_budget reads it: every side of a disputed one, a side it can't read as its text."""
    state = _read_state(value)
    if value is None or value.state not in _EVIDENCE or rupee_price(value.value) is None:
        return CheckedValue(product_id=product_id, attribute=PRICE_KEY, state=state)
    raws = sides(value) if value_disputed(value) else [value.value]
    read: list[float | bool | str] = []
    for raw in raws[:MAX_READ]:
        price = rupee_price(raw)
        read.append(price if price is not None else _value_text(raw, PRICE_KEY))
    return CheckedValue(product_id=product_id, attribute=PRICE_KEY, state=state, values=read, unit=PRICE_UNIT)


_AS_EQUALS = frozenset({"==", "!=", "in", "not_in"})  # compared as numbers only when plain (_equal, _member)
_AS_SIZES = frozenset({"<=", ">="})  # compared as numbers whatever words surround them (_at_least)


def _target_unit(rule: HardRule) -> str | None:
    """The unit _numbers compares in: the rule's value's own, else the rule's, else the one its attribute ends with."""
    options = rule.value if isinstance(rule.value, list) else [rule.value]
    want = quantity(options[0]) if options and not isinstance(options[0], bool) else None
    return (want.unit if want is not None else None) or unit_key(rule.unit) or attribute_unit(rule.attribute)


def _number(rule: HardRule, raw: object, *, plain_only: bool) -> float | None:
    """`raw` as a number in the rule's target unit, read as _numbers reads it: its own unit, else the attribute's, else
    the target's when we know it. None when _numbers couldn't compare it."""
    have = None if isinstance(raw, bool) else quantity(raw)
    if have is None or (plain_only and not have.plain):
        return None
    want_unit = _target_unit(rule)
    have_unit = have.unit or attribute_unit(rule.attribute) or (want_unit if known_unit(want_unit) else None)
    if (want_unit is None) != (have_unit is None):
        return None
    have_dimension, have_base = in_base(Quantity(have.number, have_unit), None)
    want_dimension, one = in_base(Quantity(1.0, want_unit), None)
    return round(have_base / one, 6) if have_dimension == want_dimension and one else None


def _as_given(raw: object) -> float | bool | str:
    if isinstance(raw, bool | str):
        return raw
    if isinstance(raw, int | float):
        return float(raw)
    return str(raw)  # pragma: no cover - unreachable: every raw value is a float, bool or str


def _checked_rule(group: Sequence[HardRule], product: Product, value: ResolvedValue | None) -> CheckedValue:
    """An attribute as check_rule reads it, for every rule on it: every version for a RAM or storage size whose names
    state some, else the value, or every side of a disputed one. A number is read as the rules compare it: in the first
    rule's unit, and with words around it only when some rule compares sizes ("at least", "at most")."""
    rule = group[0]
    stated = stated_values(product, rule.attribute)
    by_rule = next((r for r in group if _by_version(r)), None)
    if stated and by_rule is not None:
        versions = _versions(by_rule, _claimed(value), stated)[:MAX_READ]
        raws: list[object] = [v.text for v in versions]
        from_names = sum(1 for v in versions if v.named)
    else:
        raws, from_names = _claimed(value)[:MAX_READ], 0
    operators = {r.operator for r in group}
    as_numbers = not any(isinstance(r.value, bool) for r in group) and bool(operators & (_AS_EQUALS | _AS_SIZES))
    plain_only = not operators & _AS_SIZES
    numbers = [_number(rule, raw, plain_only=plain_only) if as_numbers else None for raw in raws]
    return CheckedValue(
        product_id=product.id,
        attribute=rule.attribute,
        state=_read_state(value),
        values=[n if n is not None else _as_given(raw) for n, raw in zip(numbers, raws, strict=True)],
        unit=_target_unit(rule) if any(n is not None for n in numbers) and _target_unit(rule) else None,
        any_version=bool(stated) and by_rule is not None,
        from_names=from_names,
    )
