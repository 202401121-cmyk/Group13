"""US-42 (S6-20): schema 1.13.0. A product's community signal carries, per criterion, each community's view, so a
split shows both sides with the community each came from (D-23: additive, so a result saved before 1.13.0 still reads).

- `CommunityView`: a community's name, its stance (positive, negative or mixed), its mentions and the claims behind it.
- `CommunityComparison`: one criterion (None for general opinion): single_source is exactly one view with 3 mentions or
  more; consistent and split need at least 2 communities and 3 mentions; split exactly when one view leans positive
  and another negative.
- `CommunitySignal.criteria`: one comparison per criterion; the product is split exactly when a criterion is.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import app.contracts as C
from app.contracts import examples as ex
from tests.contract.schema_check import schema_errors

SHARED = Path(__file__).resolve().parents[3] / "shared" / "contracts"
P = "prd_nova_buds"


def view(community: str, stance: str = "positive", mentions: int = 2, ids: tuple[str, ...] = ()) -> dict[str, Any]:
    claim_ids = list(ids) or [
        "clm_" + hashlib.sha256(f"{community}|{n}".encode()).hexdigest()[:12] for n in range(mentions)
    ]
    return {"community": community, "stance": stance, "mentions": mentions, "claim_ids": claim_ids}


def comparison(label: str, *views: dict[str, Any], key: str | None = "battery_life") -> dict[str, Any]:
    return {"criterion_key": key, "label": label, "views": list(views)}


SPLIT = comparison("split", view("r/runners", "positive"), view("r/gym", "negative"))
CONSISTENT = comparison("consistent", view("r/runners"), view("r/gym", mentions=1), key="comfort")


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def test_the_schema_is_1_13_0_or_later_everywhere() -> None:
    """US-37 moved it on to 1.14.0 (tests/contract/test_share_contracts.py); the community fields stay from 1.13.0."""
    assert _version(C.SCHEMA_VERSION) >= (1, 13, 0)
    assert ex.search_result().schema_version == C.SCHEMA_VERSION
    assert _version((SHARED / "VERSION").read_text(encoding="utf-8").strip()) >= (1, 13, 0)


def test_a_signal_saved_before_1_13_0_still_reads_with_no_criteria() -> None:
    old = C.CommunitySignal.model_validate({"product_id": P, "label": "consistent", "communities": ["r/runners"]})
    assert old.criteria == []
    summary = ex.search_result().products[0]
    assert C.ProductSummary.model_validate(summary.model_dump(mode="json")) == summary


def test_a_split_shows_both_views_with_their_communities() -> None:
    signal = C.CommunitySignal.model_validate(
        {"product_id": P, "label": "split", "communities": ["r/gym", "r/runners"], "criteria": [SPLIT, CONSISTENT]}
    )
    split = signal.criteria[0]
    assert {(v.community, v.stance) for v in split.views} == {("r/runners", "positive"), ("r/gym", "negative")}
    assert C.CommunityComparison.model_validate(comparison("single_source", view("r/gym", "mixed", 3))).views


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (view("r/gym", ids=("clm_aaaaaaaaaaaa", "clm_aaaaaaaaaaaa")), "each claim is cited once"),
        (view("r/gym", mentions=1, ids=("clm_aaaaaaaaaaaa", "clm_bbbbbbbbbbbb")), "no more claims than"),
    ],
)
def test_a_view_cites_each_claim_once_and_no_more_than_its_mentions(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        C.CommunityView.model_validate(data)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (comparison("consistent", view("r/gym"), view("r/gym")), "one view"),
        (comparison("single_source", view("r/gym"), view("r/runners")), "exactly one community"),
        (comparison("consistent", view("r/gym")), "exactly one community"),
        (comparison("consistent", view("r/gym", mentions=1), view("r/runners", mentions=1)), "3 mentions"),
        (comparison("single_source", view("r/gym", mentions=2)), "3 mentions"),
        (comparison("split", view("r/gym"), view("r/runners", "mixed")), "split exactly when"),
        (comparison("consistent", view("r/gym"), view("r/runners", "negative")), "split exactly when"),
    ],
)
def test_a_comparison_follows_the_story_s_rules(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        C.CommunityComparison.model_validate(data)


@pytest.mark.parametrize(
    ("label", "criteria", "message"),
    [
        ("split", [SPLIT, SPLIT], "one comparison per criterion"),
        ("consistent", [SPLIT], "split exactly when a criterion is"),
        ("split", [CONSISTENT], "split exactly when a criterion is"),
    ],
)
def test_a_product_is_split_exactly_when_a_criterion_is(
    label: str, criteria: list[dict[str, Any]], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        C.CommunitySignal.model_validate({"product_id": P, "label": label, "criteria": criteria})


def test_the_new_fields_round_trip_through_the_exported_schema() -> None:
    schema = json.loads((SHARED / "schema" / "CommunitySignal.json").read_text(encoding="utf-8"))
    signal = C.CommunitySignal.model_validate(
        {"product_id": P, "label": "split", "communities": ["r/gym", "r/runners"], "criteria": [SPLIT, CONSISTENT]}
    )
    dumped = signal.model_dump(mode="json")
    assert schema_errors(dumped, schema) == []
    assert C.CommunitySignal.model_validate(dumped) == signal
    broken = {**dumped, "criteria": [{**dumped["criteria"][0], "views": []}]}
    assert schema_errors(broken, schema)
