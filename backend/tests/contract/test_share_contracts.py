"""US-37 (D-110): the share routes' contracts, ShareLink and SharedResult, with the parts a shared result is built of.

Additive (D-23): new types for new routes; nothing an existing route sends changes. The rules:
- ShareLink: the shared page's address, '/shared/' and 22 URL-safe characters (128 random bits), and a link that stops
  working after it was made.
- SharedResult: the ranked products and those alone, ranked 1, 2, 3 ...; prices for shown products only; each citation a
  claim a shown value cites, once; the sources exactly the ones the citations name. It has no field for the request,
  the rubric, answers, memory, a user id, a session or a search id.
- SharedRankedProduct: one plain reason per unchecked attribute, and no label in the unchecked tier.
- SharedProductSummary: a product and its values, with no field for a community's notes (D-53).
- The schema is 1.15.0 (US-36 moved it on from 1.14.0: tests/contract/test_us36_promo_label_contracts.py).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import app.contracts as C
from app.api.share import share_of
from app.contracts import examples as ex
from tests.contract.schema_check import schema_errors

SHARED = Path(__file__).resolve().parents[3] / "shared" / "contracts"
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
TOKEN = "Ab3_-9" + "x" * 16


def shared() -> C.SharedResult:
    return share_of(ex.search_result(), NOW + timedelta(days=C.SHARE_DAYS))


def changed(**fields: Any) -> dict[str, Any]:
    return {**shared().model_dump(), **fields}


# --- ShareLink ----------------------------------------------------------------------------------------------------


def test_a_link_is_the_shared_page_and_22_url_safe_characters() -> None:
    link = C.ShareLink(path=f"/shared/{TOKEN}", created_at=NOW, expires_at=NOW + timedelta(days=30))
    assert link.path.endswith(TOKEN)
    for bad in (f"/shared/{TOKEN}x", f"/shared/{TOKEN[:-1]}", f"/shared/{TOKEN[:-1]}!", f"/s/{TOKEN}", TOKEN):
        with pytest.raises(ValidationError):
            C.ShareLink(path=bad, created_at=NOW, expires_at=NOW + timedelta(days=30))


def test_a_link_stops_working_after_it_was_made() -> None:
    with pytest.raises(ValidationError, match="stops working after it was made"):
        C.ShareLink(path=f"/shared/{TOKEN}", created_at=NOW, expires_at=NOW)


# --- SharedResult -------------------------------------------------------------------------------------------------


def test_the_example_search_shares_as_a_valid_shared_result() -> None:
    made = shared()
    assert C.SharedResult.model_validate(made.model_dump()) == made
    assert made.schema_version == C.SCHEMA_VERSION


def test_a_shared_result_has_no_field_for_anything_private() -> None:
    fields = set(C.SharedResult.model_fields)
    for private in ("request", "rubric", "raw_query", "session_id", "user_id", "search_id", "explanations", "decision"):
        assert private not in fields
    assert set(C.SharedSource.model_fields).isdisjoint({"text", "comments", "author_hash", "text_hash"})
    assert set(C.SharedOffer.model_fields).isdisjoint({"listing_title", "over_budget", "variant_id"})
    assert set(C.SharedRankedProduct.model_fields).isdisjoint({"rule_notes"})
    assert set(C.SharedProductSummary.model_fields) == {"product", "values"}


def test_ranks_run_in_order() -> None:
    ranked = [r.model_dump() for r in shared().ranked]
    ranked[0]["rank"] = 2
    with pytest.raises(ValidationError, match="ranks must run"):
        C.SharedResult.model_validate(changed(ranked=ranked))


@pytest.mark.parametrize("how", ["extra", "missing", "twice"])
def test_products_are_exactly_the_ranked_ones(how: str) -> None:
    made = shared()
    products = [p.model_dump() for p in made.products]
    ranked = [r.model_dump() for r in made.ranked]
    if how == "extra":
        held = next(p for p in ex.search_result().products if p.product.id not in {r.product_id for r in made.ranked})
        products.append({"product": held.product.model_dump(), "values": [v.model_dump() for v in held.values]})
    elif how == "missing":
        products.pop()
    else:
        products.append(products[0])
        ranked.append({**ranked[0], "rank": len(ranked) + 1})
    with pytest.raises(ValidationError, match="exactly the ranked products"):
        C.SharedResult.model_validate(changed(products=products, ranked=ranked))


def test_prices_are_for_shown_products_only() -> None:
    made = shared()
    offer = {**made.offers[0].model_dump(), "product_id": "prd_not_shown"}
    with pytest.raises(ValidationError, match="shown products only"):
        C.SharedResult.model_validate(changed(offers=[offer]))
    with pytest.raises(ValidationError, match="shown products only"):
        C.SharedResult.model_validate(changed(no_offer={"prd_not_shown": "https://www.example.com/search?q=x"}))


def test_each_citation_is_a_claim_a_shown_value_cites_once() -> None:
    made = shared()
    citations = [c.model_dump() for c in made.citations]
    with pytest.raises(ValidationError, match="a shown value cites, once"):
        C.SharedResult.model_validate(changed(citations=[*citations, citations[0]]))
    stray = {**citations[0], "claim_id": "clm_" + "f" * 16}
    with pytest.raises(ValidationError, match="a shown value cites, once"):
        C.SharedResult.model_validate(changed(citations=[*citations, stray]))


def test_sources_are_exactly_the_ones_the_citations_name() -> None:
    made = shared()
    sources = [s.model_dump() for s in made.sources]
    with pytest.raises(ValidationError, match="exactly the ones the citations name"):
        C.SharedResult.model_validate(changed(sources=sources[1:]))
    with pytest.raises(ValidationError, match="exactly the ones the citations name"):
        C.SharedResult.model_validate(changed(sources=[*sources, sources[0]]))


def test_an_unchecked_attribute_has_one_plain_reason_and_no_label() -> None:
    entry = shared().ranked[0].model_dump()
    with pytest.raises(ValidationError, match="one plain reason"):
        C.SharedRankedProduct.model_validate({**entry, "label": None, "unchecked": ["price_inr"]})
    tier = {**entry, "unchecked": ["price_inr"], "unchecked_reasons": ["We couldn't find its price"]}
    with pytest.raises(ValidationError, match="never labelled"):
        C.SharedRankedProduct.model_validate({**tier, "label": "best_match"})
    assert C.SharedRankedProduct.model_validate({**tier, "label": None}).unchecked == ["price_inr"]


# --- the export ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["ShareLink", "SharedResult", "SharedSource", "SharedOffer", "SharedRankedProduct"])
def test_the_export_holds_each_share_type(name: str) -> None:
    written = json.loads((SHARED / "schema" / f"{name}.json").read_text(encoding="utf-8"))
    assert written == getattr(C, name).model_json_schema(mode="serialization")


def test_a_shared_result_as_json_meets_its_exported_schema() -> None:
    schema = json.loads((SHARED / "schema" / "SharedResult.json").read_text(encoding="utf-8"))
    assert schema_errors(shared().model_dump(mode="json"), schema) == []
    link = C.ShareLink(path=f"/shared/{TOKEN}", created_at=NOW, expires_at=NOW + timedelta(days=30))
    link_schema = json.loads((SHARED / "schema" / "ShareLink.json").read_text(encoding="utf-8"))
    assert schema_errors(link.model_dump(mode="json"), link_schema) == []


def test_the_schema_is_1_15_0_everywhere() -> None:
    assert C.SCHEMA_VERSION == "1.16.0"
    assert shared().schema_version == "1.16.0"
    assert ex.search_result().schema_version == "1.16.0"
    assert (SHARED / "VERSION").read_text(encoding="utf-8").strip() == "1.16.0"


def test_a_shared_product_has_no_room_for_community_notes() -> None:
    entry = shared().products[0].model_dump()
    note = {"product_id": entry["product"]["id"], "label": "split", "communities": ["r/x"], "note": "words"}
    with pytest.raises(ValidationError, match="community"):
        C.SharedProductSummary.model_validate({**entry, "community": note})
    with pytest.raises(ValidationError, match="community"):
        products = [{**p.model_dump(), "community": None} for p in shared().products]
        C.SharedResult.model_validate(changed(products=products))
