"""D-104 (S6-3) in the pipeline: it hands enrich the category-wide searches' queries and candidates, built from the
category's own label and the budget's number only, and hands commerce the listings they matched. The made-up
live-shaped run (tests/fakes/live_run.py) with fake shopping clients: no real API is called."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import Any

import pytest

import app.contracts as C
from app.commerce import ShoppingCommerceStage
from app.contracts import examples as ex
from app.decide.rules import PRICE_KEY
from app.enrich import PriceLookupStage
from app.enrich.batch import Matched, PriceBatch
from app.pipeline import InMemoryResultStore, PipelineRunner
from app.research.settings import ProviderCap
from app.research.shopping import Listing, ShoppingResult
from app.research.usage import SearchUsage, UsageBook
from tests.fakes.live_run import CANT_TELL
from tests.unit.test_pipeline_live_decide import live_stages

FETCHED = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)
REQUEST = "a made-up request for a light laptop my daughter can take to college"


class FakeShopping:
    def __init__(self, answers: dict[str, ShoppingResult] | None = None) -> None:
        self.answers = answers or {}
        self.asked: list[str] = []
        self._lock = threading.Lock()

    def search(self, query: str, usage: SearchUsage) -> ShoppingResult:
        with self._lock:
            self.asked.append(query)
        usage.take("serper")
        return self.answers.get(query, ShoppingResult(fetched_at=FETCHED))


class Recording(PriceLookupStage):
    """The real stage, recording the batch the pipeline hands it; `listings` stands in for what it found."""

    def __init__(self, shopping: FakeShopping, listings: dict[str, tuple[Matched, ...]] | None = None) -> None:
        super().__init__(shopping, usage=_usage())
        self.batches: list[PriceBatch | None] = []
        self.given = listings

    def use_price_batch(self, search_id: str, batch: PriceBatch | None) -> None:
        self.batches.append(batch)
        super().use_price_batch(search_id, batch)

    def listings_for(self, search_id: str) -> dict[str, tuple[Matched, ...]]:
        found = super().listings_for(search_id)
        return self.given if self.given is not None else found


def _usage() -> UsageBook:
    return UsageBook({"serper": ProviderCap(per_search=6, per_day=60)}, path=None)


def _run(enrich: Any, commerce: Any = None, category: str = "laptop") -> C.SearchResult:
    stages = live_stages()
    stages.enrich = enrich
    if commerce is not None:
        stages.commerce = commerce
    rubric = C.Rubric.model_validate({**ex.rubric().model_dump(), "category": category})
    request = C.SearchRequest(session_id=ex.SESSION_ID, raw_query=REQUEST, rubric=rubric)
    return PipelineRunner(stages, InMemoryResultStore()).run(request)


def test_enrich_gets_the_categorys_label_and_the_budget_and_every_unpriced_product() -> None:
    enrich = Recording(FakeShopping())
    result = _run(enrich)
    (batch,) = enrich.batches
    assert batch is not None
    assert batch.queries == ("laptop under 70000", "best laptop under 70000")
    names = {p.product.id: p.product.name for p in result.products}
    assert [names[t.product_id] for t in batch.candidates] == [CANT_TELL]  # only Reddit gave its price
    assert all(t.criterion_key == PRICE_KEY for t in batch.candidates)
    # Only the label and the budget's number: none of the shopper's own words (D-53)
    sent = " ".join(batch.queries)
    assert not {"daughter", "college", "light", "made-up"} & set(sent.split())


def test_an_unlisted_category_gets_no_batch() -> None:
    enrich = Recording(FakeShopping())
    _run(enrich, category="hovercraft_kit")
    assert enrich.batches == [None]


def test_a_batch_that_cant_be_built_leaves_the_look_ups_as_before(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(slug: str) -> str:
        raise RuntimeError("made up")

    monkeypatch.setattr("app.pipeline.category_label", broken)
    enrich = Recording(FakeShopping())
    with caplog.at_level(logging.WARNING):
        _run(enrich)
    assert enrich.batches == [None]
    assert "RuntimeError" in caplog.text and "made up" not in caplog.text
    assert enrich._shopping is not None and enrich._shopping.asked == [CANT_TELL]  # type: ignore[attr-defined]


def test_commerce_gets_the_listings_the_batch_matched() -> None:
    nova = Listing(title="Nova Book 14 Laptop", link="https://shopone.example/nova", store="Shop One", price="₹61,990")
    result_ids = {p.product.id: p.product.name for p in _run(Recording(FakeShopping())).products}
    nova_id = next(pid for pid, name in result_ids.items() if name == "Nova Book 14")
    shopping = FakeShopping()
    commerce = ShoppingCommerceStage(shopping, usage=_usage())  # type: ignore[arg-type]
    result = _run(Recording(FakeShopping(), {nova_id: (Matched(nova, FETCHED, 61990.0),)}), commerce)
    assert "Nova Book 14" not in shopping.asked  # its offers came from the batch's listing
    assert result.commerce is not None
    offer = next(o for o in result.commerce.offers if o.product_id == nova_id)
    assert offer.price is not None and offer.price.amount == 61990.0 and offer.as_of == FETCHED


def test_with_no_listings_commerce_looks_every_top_product_up() -> None:
    shopping = FakeShopping()
    commerce = ShoppingCommerceStage(shopping, usage=_usage())  # type: ignore[arg-type]
    _run(Recording(FakeShopping(), {}), commerce)
    assert "Nova Book 14" in shopping.asked
