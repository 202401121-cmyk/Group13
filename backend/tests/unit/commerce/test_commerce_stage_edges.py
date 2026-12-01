"""The commerce stage at its edges (US-24, D-104, build rule 9; US-32 R3): enrich's listings held for too many searches
or handed over in another shape, listings whose link can't be an offer, a store-page search that breaks before it is
sent, the real wiring's client closed whatever happens, and a product named by a code alone. Every store, product and
link here is made up; no request leaves the test and nothing is written outside the test's own folder.
"""

from __future__ import annotations

import functools
import importlib.util
import logging
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest

import app.commerce.stage as stage_module
from app.commerce import ShoppingCommerceStage
from app.commerce.links import VIA_GOOGLE, load_stores, store_for
from app.commerce.matching import accepts, query_for
from app.commerce.stage import MAX_NOTES_KEPT, PricesUnavailable
from app.contracts import CommerceInput, Product, StageContext
from app.research.cache import ResearchCache
from app.research.settings import ResearchSettings, load_research_settings
from tests.fakes.store_web import StoreWeb, book
from tests.unit.commerce.test_shopping_stage import (
    BUDGET,
    FETCHED,
    SHOPPING_OFFER,
    VICTUS,
    VIVOBOOK,
    VIVOBOOK_TITLE,
    FakeShopping,
    _answer,
    _failed,
    _listing,
)


def _ctx(search_id: str) -> StageContext:
    return StageContext(search_id=search_id)


def _matched(price: str = "₹54,990") -> SimpleNamespace:
    """What enrich hands over for one product (app/enrich/batch.py's Matched): a listing and its fetch time."""
    return SimpleNamespace(listing=_listing(VIVOBOOK_TITLE, price, store="Made-up Store"), fetched_at=FETCHED)


def _input() -> CommerceInput:
    return CommerceInput(products=[VIVOBOOK], budget=BUDGET)


def test_enrichs_listings_are_kept_for_the_latest_searches_only() -> None:
    shopping = FakeShopping({query_for(VIVOBOOK): _answer(_listing(VIVOBOOK_TITLE, "₹56,000"))})
    stage = ShoppingCommerceStage(shopping, usage=book())
    ids = [f"srch_edges{n:03d}" for n in range(MAX_NOTES_KEPT + 1)]
    for search_id in ids:
        stage.use_listings(search_id, {VIVOBOOK.id: (_matched(),)})
    oldest = stage.run(_input(), _ctx(ids[0]))  # its listings went to make room: it is looked up as before
    assert shopping.asked == [query_for(VIVOBOOK)]
    assert [o.price.amount for o in oldest.offers if o.price] == [56000.0]
    newest = stage.run(_input(), _ctx(ids[-1]))  # its listings stand: nothing is asked
    assert shopping.asked == [query_for(VIVOBOOK)]
    assert [o.price.amount for o in newest.offers if o.price] == [54990.0]


def test_listings_handed_over_in_another_shape_cost_only_that_products_look_up(
    caplog: pytest.LogCaptureFixture,
) -> None:
    shopping = FakeShopping({query_for(VIVOBOOK): _answer(_listing(VIVOBOOK_TITLE, "₹56,000"))})
    stage = ShoppingCommerceStage(shopping, usage=book())
    stage.use_listings("srch_edges_shape", {VIVOBOOK.id: ("not a matched listing",)})
    with caplog.at_level(logging.WARNING, logger="app.commerce.stage"):
        found = stage.run(_input(), _ctx("srch_edges_shape"))
    assert "commerce: enrich's listings could not be read (AttributeError); looked up as before" in caplog.text
    assert shopping.asked == [query_for(VIVOBOOK)]
    assert [o.price.amount for o in found.offers if o.price] == [56000.0]


def test_a_listing_with_no_address_or_one_the_contract_refuses_is_no_offer() -> None:
    no_host = _listing(VIVOBOOK_TITLE, "₹50,000", link="not a link at all")
    too_long = _listing(VIVOBOOK_TITLE, "₹51,000", store="Long Link Store", link="https://store.example/" + "a" * 3000)
    stage = ShoppingCommerceStage(FakeShopping({query_for(VIVOBOOK): _answer(no_host, too_long)}), usage=book())
    found = stage.run(_input(), _ctx("srch_edges_links"))
    assert found.offers == []
    assert VIVOBOOK.id in found.no_offer  # a store search instead


class _BrokenWebSearch:
    """A store-page search client that fails as soon as it is used, before any search is sent."""

    @property
    def search(self) -> Any:
        raise RuntimeError("made-up: the client is broken")


def test_a_store_page_search_that_breaks_keeps_the_google_links(caplog: pytest.LogCaptureFixture) -> None:
    _, pages = StoreWeb().wiring()
    answer = _answer(_listing(VIVOBOOK_TITLE, "₹55,000", store="Made-up Store", link=SHOPPING_OFFER))
    stage = ShoppingCommerceStage(
        FakeShopping({query_for(VIVOBOOK): answer}),
        web=_BrokenWebSearch(),  # type: ignore[arg-type]
        pages=pages,
        usage=book(),
    )
    with caplog.at_level(logging.WARNING, logger="app.commerce.stage"):
        (offer,) = stage.run(_input(), _ctx("srch_edges_broken")).offers
    assert "commerce: the store page search failed (RuntimeError); Google links stay" in caplog.text
    assert str(offer.url) == SHOPPING_OFFER and offer.store == f"Made-up Store{VIA_GOOGLE}"


def test_the_real_wiring_closes_its_client_even_when_every_look_up_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sent: list[httpx.Request] = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(500)))
    monkeypatch.setattr(stage_module, "build_research_client", lambda: client)
    # The wiring's cache would be backend/.cache/research: this test's own folder instead.
    monkeypatch.setattr(stage_module, "ResearchCache", functools.partial(ResearchCache, tmp_path / "research"))
    for key in ("SERPER_API_KEY", "FIRECRAWL_API_KEY", "JINA_API_KEY", "SAFE_BROWSING_API_KEY"):
        monkeypatch.setenv(key, "")
    stage = ShoppingCommerceStage(settings=ResearchSettings(), usage=book())
    with pytest.raises(PricesUnavailable) as raised:
        stage.run(_input(), _ctx("srch_edges_wired"))
    assert raised.value.__cause__ is not None and "401" in str(raised.value.__cause__)  # no key: refused, not sent
    assert sent == [] and client.is_closed


def _fresh_copy(path: Path, name: str) -> ModuleType:
    """The module as the app loads it, without the test suite's stand-in for its shared usage book."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[name]
    return module


@pytest.mark.parametrize(
    ("path", "name", "args"),
    [
        (Path(stage_module.__file__), "app.commerce._stage_copy", ()),
        (Path(stage_module.__file__).parents[1] / "research" / "stage.py", "app.research._stage_copy", (None,)),
    ],
)
def test_each_stage_shares_one_usage_book_per_process_with_research_yamls_caps(
    path: Path, name: str, args: tuple[Any, ...]
) -> None:
    """Built only, never used: building a book reads and writes no counts file."""
    module = _fresh_copy(path, name)
    settings = load_research_settings(env={})
    given = tuple(settings if a is None else a for a in args)
    first = module._shared_book(*given)
    assert first is module._shared_book(*given)
    assert first.caps == settings.caps


def test_a_product_named_by_a_code_alone_with_no_brand_is_never_matched() -> None:
    """No brand to confirm and no model words to find: even a title holding the code can't be shown as this product."""
    bare = Product(id="prd_code_only", name="X1504VA", brand=None)
    assert not accepts(bare, "ASUS Vivobook 15 X1504VA Laptop")
    assert accepts(Product(id="prd_code_brand", name="ASUS X1504VA", brand="ASUS"), "ASUS Vivobook 15 X1504VA Laptop")


def test_the_price_notes_are_kept_for_the_latest_searches_only() -> None:
    answers = {query_for(VIVOBOOK): _answer(_listing(VIVOBOOK_TITLE, "₹56,000")), query_for(VICTUS): _failed()}
    stage = ShoppingCommerceStage(FakeShopping(answers), usage=book())
    ids = [f"srch_notes{n:03d}" for n in range(MAX_NOTES_KEPT + 1)]
    for search_id in ids:  # one look-up fails and one answers: each search keeps a note
        stage.run(CommerceInput(products=[VIVOBOOK, VICTUS], budget=BUDGET), _ctx(search_id))
    assert stage.coverage_note(ids[0]) is None  # the oldest went to make room
    newest = stage.coverage_note(ids[-1])
    assert newest == "We couldn't check prices for 1 of the top 2 products, because the price search failed."


def test_a_store_name_with_no_letters_or_digits_is_no_known_store() -> None:
    assert store_for(" - ", load_stores()) is None
    assert store_for("", load_stores()) is None
