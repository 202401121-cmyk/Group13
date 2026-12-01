"""Enrich's rarer paths (US-24): the cheaper listing wins whatever its order, a listing with no link to send anyone
to or one the contract refuses gives no claim, the stage's memory of searches stays bounded, and one usage book
serves the whole process. Every store, product and price here is made up.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.contracts import EnrichInput, EnrichTarget, Product, StageContext
from app.decide.rules import PRICE_KEY
from app.enrich import PriceLookupStage
from app.enrich import stage as enrich_stage
from app.enrich.stage import MAX_KEPT, listing_claim
from app.research.settings import ProviderCap, load_research_settings
from app.research.shopping import Listing, ShoppingResult
from app.research.usage import DEFAULT_USAGE_PATH, SearchUsage, UsageBook

FETCHED = datetime(2026, 11, 18, 9, 30, tzinfo=UTC)
NOW = datetime(2026, 11, 18, 9, 31, tzinfo=UTC)
VELA = Product(id="prd_vela_pro_14", name="Vela Pro 14", brand="Vela")
TITLE = "Vela Pro 14 Laptop (16GB RAM, 512GB SSD)"
_REAL_SHARED_BOOK = enrich_stage._shared_book  # taken at import, before conftest swaps it per test
TARGET = EnrichTarget(product_id=VELA.id, product_name=VELA.name, criterion_key=PRICE_KEY)


def _listing(price: str, store: str, position: int, link: str | None = None) -> Listing:
    url = link or f"https://{store.lower().replace(' ', '')}.example/vela-pro-14"
    return Listing(title=TITLE, link=url, store=store, price=price, position=position)


class _Shopping:
    def __init__(self, *listings: Listing) -> None:
        self.listings = listings

    def search(self, query: str, usage: SearchUsage) -> ShoppingResult:
        usage.take("serper")
        return ShoppingResult(listings=self.listings, fetched_at=FETCHED)


def _priced(*listings: Listing) -> list[object]:
    usage = UsageBook({"serper": ProviderCap(per_search=6, per_day=60)}, path=None)
    stage = PriceLookupStage(_Shopping(*listings), usage=usage, now=lambda: NOW)
    stage.use_products("srch_enrichedge1", [VELA])
    out = stage.run(EnrichInput(targets=[TARGET]), StageContext(search_id="srch_enrichedge1"))
    return [(c.value, c.quote) for c in out.new_claims]


def test_the_cheapest_listing_wins_even_when_it_comes_first() -> None:
    found = _priced(
        _listing("₹61,990", "Shop One", position=1),
        _listing("₹64,990", "Shop Two", position=2),  # dearer: never replaces the first
        _listing("₹61,990", "Shop Three", position=3),  # as cheap, but lower in the list
    )
    assert found == [(61990.0, f"{TITLE}, ₹61,990, at Shop One")]


def test_a_listing_with_no_link_to_send_anyone_to_gives_no_claim() -> None:
    listing = _listing("₹61,990", "Shop One", position=1, link="ftp://shopone.example/vela")
    assert listing_claim(TARGET, VELA, listing, 61990.0, FETCHED, NOW) is None


def test_a_listing_the_contract_refuses_gives_no_claim() -> None:
    listing = _listing("₹61,990", "Shop One", position=1, link="https://shopone.example:99999/vela")  # no such port
    assert listing_claim(TARGET, VELA, listing, 61990.0, FETCHED, NOW) is None
    good = listing_claim(TARGET, VELA, _listing("₹61,990", "Shop One", position=1), 61990.0, FETCHED, NOW)
    assert good is not None and good.claim.value == 61990.0  # the same listing at a real address is a claim


def test_the_stage_remembers_a_bounded_number_of_searches() -> None:
    kept = enrich_stage._Kept()
    ids = [f"srch_kept{i:06d}" for i in range(MAX_KEPT + 1)]
    for at, search_id in enumerate(ids):
        kept.put(search_id, at)
    assert kept.pop(ids[0]) is None  # the oldest search is forgotten first
    assert kept.pop(ids[1]) == 1 and kept.pop(ids[-1]) == MAX_KEPT
    assert kept.pop(ids[-1]) is None  # read once


def test_one_usage_book_serves_the_whole_process(monkeypatch: pytest.MonkeyPatch) -> None:
    # tests/conftest.py swaps the shared book for a file-less one in every test; this one checks the real function.
    # It only builds the book: nothing is counted, so usage.json is never touched. Settings come with no .env.
    monkeypatch.setattr(enrich_stage, "load_research_settings", lambda: load_research_settings(env={}))
    before = DEFAULT_USAGE_PATH.stat().st_mtime_ns if DEFAULT_USAGE_PATH.exists() else None
    _REAL_SHARED_BOOK.cache_clear()
    try:
        book = _REAL_SHARED_BOOK()
        assert book is _REAL_SHARED_BOOK()
        assert book.caps == dict(load_research_settings(env={}).caps)
        assert book.path == DEFAULT_USAGE_PATH  # counts merge with research's and commerce's through usage.json
    finally:
        _REAL_SHARED_BOOK.cache_clear()
    after = DEFAULT_USAGE_PATH.stat().st_mtime_ns if DEFAULT_USAGE_PATH.exists() else None
    assert after == before  # usage.json was neither written nor made
