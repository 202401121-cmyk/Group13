"""D-104 (S6-3, US-24, US-41): one category-wide shopping search prices many candidate products at once.

Fake shopping clients and a fake Serper transport only: no real API is called. Every product, store and price here is
made up.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app import contracts as C
from app.commerce import ShoppingCommerceStage
from app.contracts import (
    Budget,
    CommerceInput,
    EnrichInput,
    EnrichTarget,
    Money,
    Product,
    StageContext,
    Variant,
)
from app.contracts import examples as ex
from app.decide.rules import PRICE_KEY
from app.enrich import PriceLookupStage
from app.enrich.batch import (
    BatchFound,
    Matched,
    PriceBatch,
    another_variant,
    batch_queries,
    category_label,
    match_listings,
)
from app.enrich.stage import still_unpriced
from app.intake.lexicon import LexiconError
from app.research.cache import ResearchCache
from app.research.reddit.base import IntervalLimiter
from app.research.settings import ProviderCap
from app.research.shopping import Listing, SerperShopping, ShoppingResult
from app.research.usage import SearchUsage, UsageBook

FETCHED = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)
NOW = datetime(2026, 11, 30, 6, 1, tzinfo=UTC)
SEARCH_ID = "srch_batch0001"
BATCH = "laptop under 70000"
BEST = "best laptop under 70000"

X1504VA = Product(id="prd_vivobook_x1504va", name="ASUS Vivobook 15 X1504VA", brand="ASUS")
X1504VAP = Product(id="prd_vivobook_x1504vap", name="ASUS Vivobook 15 X1504VAP", brand="ASUS")
PLAIN = Product(id="prd_vivobook_15", name="ASUS Vivobook 15", brand="ASUS")
NOTE13 = Product(id="prd_redmi_note_13", name="Redmi Note 13 8GB 128GB", brand="Xiaomi")
VELA = Product(id="prd_vela_pro_14", name="Vela Pro 14", brand="Vela")
NOVA = Product(id="prd_nova_book_14", name="Nova Book 14", brand="Nova")
ORION = Product(id="prd_orion_play_15", name="Orion Play 15", brand="Orion")


def ctx() -> StageContext:
    return StageContext(search_id=SEARCH_ID)


def _rubric(budget: Budget | None = None, category: str = "laptop") -> C.Rubric:
    return C.Rubric.model_validate(
        {
            **ex.rubric().model_dump(),
            "category": category,
            "budget": (budget or Budget(max=Money(amount=70000))).model_dump(),
        }
    )


def _listing(title: str, price: str, store: str = "Made-up Store", position: int = 1) -> Listing:
    slug = "-".join(title.lower().split())[:40]
    link = f"https://{store.lower().replace(' ', '')}.example/{slug}"
    return Listing(title=title, link=link, store=store, price=price, position=position)


def _answer(*listings: Listing, at: datetime = FETCHED) -> ShoppingResult:
    return ShoppingResult(listings=listings, fetched_at=at)


def _target(product: Product) -> EnrichTarget:
    return EnrichTarget(product_id=product.id, product_name=product.name, criterion_key=PRICE_KEY)


def _usage(per_search: int = 6, per_day: int = 60) -> UsageBook:
    return UsageBook({"serper": ProviderCap(per_search=per_search, per_day=per_day)}, path=None)


class FakeShopping:
    """Answers by query, taking a Serper unit for each as the real client does, and records what it was asked."""

    def __init__(self, answers: dict[str, ShoppingResult]) -> None:
        self.answers = answers
        self.asked: list[str] = []
        self.units: list[int] = []
        self._lock = threading.Lock()

    def search(self, query: str, usage: SearchUsage) -> ShoppingResult:
        with self._lock:
            self.asked.append(query)
        if not usage.take("serper"):
            return ShoppingResult(failure="quota_exhausted", detail="shopping: a Serper cap is reached")
        return self.answers.get(query, _answer())


def _stage(shopping: object, usage: UsageBook | None = None) -> PriceLookupStage:
    return PriceLookupStage(shopping, usage=usage or _usage(), now=lambda: NOW)  # type: ignore[arg-type]


def _run(
    stage: PriceLookupStage,
    products: list[Product],
    targets: list[EnrichTarget],
    batch: PriceBatch | None,
) -> C.EnrichResult:
    stage.use_products(SEARCH_ID, products)
    stage.use_price_batch(SEARCH_ID, batch)
    return stage.run(EnrichInput(targets=targets), ctx())


def _priced(out: C.EnrichResult) -> dict[str, float]:
    names = {c.product_mention: c.value for c in out.new_claims if c.criterion_key == PRICE_KEY}
    return {str(k): float(v) for k, v in names.items() if isinstance(v, int | float)}


# --- the queries: the category's own label and the budget's number only (D-53) ---------------------------------------


def test_the_queries_are_the_categorys_label_and_the_budgets_number() -> None:
    assert category_label("laptop") == "laptop"
    assert batch_queries(_rubric(), "laptop") == (BATCH, BEST)
    floor = Budget(min=Money(amount=30000))
    assert batch_queries(_rubric(floor), "laptop") == ("laptop over 30000", "best laptop over 30000")
    none = C.Rubric.model_validate({**_rubric().model_dump(), "budget": None})
    assert batch_queries(none, "laptop") == ("laptop", "best laptop")
    assert batch_queries(_rubric(Budget(max=Money(amount=69999.6))), "laptop")[0] == BATCH  # a whole number of rupees


def test_an_unlisted_category_gets_no_category_wide_search() -> None:
    assert category_label("hovercraft_kit") is None  # the shopper's own words: never a query
    assert batch_queries(_rubric(category="hovercraft_kit"), None) == ()


def test_an_unreadable_lexicon_gives_no_category_wide_search(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> object:
        raise LexiconError("made up")

    monkeypatch.setattr("app.enrich.batch.load_lexicon", broken)
    with caplog.at_level(logging.WARNING):
        assert category_label("laptop") is None
    assert "LexiconError" in caplog.text


# --- matching every listing to every product ----------------------------------------------------------------------


def test_a_listing_for_x1504vap_never_prices_x1504va() -> None:
    listing = _listing("ASUS Vivobook 15 X1504VAP Intel Core i5 16GB RAM 512GB SSD Laptop", "₹58,990")
    found = match_listings([_answer(listing)], {X1504VA.id: X1504VA}, [_target(X1504VA)])
    assert found.prices == {} and found.listings == {}
    both = match_listings([_answer(listing)], {p.id: p for p in (X1504VA, X1504VAP)}, [_target(X1504VA)])
    assert both.prices == {} and set(both.listings) == {X1504VAP.id}  # it is X1504VAP's, for commerce


def test_one_listing_matching_two_products_prices_neither() -> None:
    listing = _listing("ASUS Vivobook 15 X1504VA Intel Core i3 8GB RAM 512GB SSD", "₹41,990")
    products = {p.id: p for p in (X1504VA, PLAIN)}
    found = match_listings([_answer(listing)], products, [_target(X1504VA), _target(PLAIN)])
    assert found == BatchFound()  # names both the plain Vivobook 15 and the X1504VA: used for neither


def test_a_listing_for_another_storage_is_refused() -> None:
    other = _listing("Redmi Note 13 8GB RAM 256GB Storage", "₹18,999")
    own = _listing("Redmi Note 13 8GB 128GB (Mint Green)", "₹16,999", store="Shop Two")
    found = match_listings([_answer(other, own)], {NOTE13.id: NOTE13}, [_target(NOTE13)])
    assert found.prices[NOTE13.id].amount == 16999.0  # the 256GB listing is another version: never its price
    assert [m.listing for m in found.listings[NOTE13.id]] == [own]


def test_the_lowest_price_is_chosen_with_its_store_and_time() -> None:
    dear = _listing("Vela Pro 14 Laptop", "₹64,990", store="Shop One", position=1)
    cheap = _listing("Vela Pro 14 Laptop 16GB", "₹61,490", store="Shop Two", position=4)
    same = _listing("Vela Pro 14 (Silver)", "₹61,490", store="Shop Three", position=7)
    later = FETCHED + timedelta(minutes=3)
    found = match_listings([_answer(dear, same), _answer(cheap, at=later)], {VELA.id: VELA}, [_target(VELA)])
    price = found.prices[VELA.id]
    assert (price.amount, price.listing.store, price.fetched_at) == (61490.0, "Shop Two", later)  # then the position
    assert len(found.listings[VELA.id]) == 3


def test_no_price_no_link_or_a_failed_answer_is_never_used() -> None:
    emi = _listing("Vela Pro 14 Laptop", "₹2,999/month EMI")
    google = Listing(title="Vela Pro 14 Laptop", link="https://www.google.com/somewhere", store="", price="₹60,000")
    failed = ShoppingResult(failure="error", detail="shopping: request failed")
    found = match_listings([_answer(emi, google), failed], {VELA.id: VELA}, [_target(VELA)])
    assert found == BatchFound()


# --- the stage: before the per-product look-ups, inside enrich's 6 --------------------------------------------------


def _batch(*products: Product) -> PriceBatch:
    return PriceBatch(queries=(BATCH, BEST), candidates=tuple(_target(p) for p in products))


def test_one_search_prices_many_and_the_per_product_look_ups_go_only_to_the_rest() -> None:
    shopping = FakeShopping(
        {
            BATCH: _answer(
                _listing("Vela Pro 14 Laptop", "₹62,490"),
                _listing("Nova Book 14 Laptop", "₹58,990", store="Shop Two"),
            ),
            "Orion Play 15": _answer(_listing("Orion Play 15 Gaming Laptop", "₹66,990")),
        }
    )
    products = [VELA, NOVA, ORION, X1504VA]
    out = _run(_stage(shopping), products, [_target(p) for p in products[:3]], _batch(*products))
    # 4 unpriced and 3 searches for prices: one batch search prices 2, so the 2 left are looked up one by one
    assert shopping.asked[0] == BATCH
    assert sorted(shopping.asked[1:]) == ["ASUS Vivobook 15 X1504VA", "Orion Play 15"]
    assert _priced(out) == {"Vela Pro 14": 62490.0, "Nova Book 14": 58990.0, "Orion Play 15": 66990.0}
    assert out.searches_used == 3
    assert {t.product_id for t in out.attempted} == {VELA.id, NOVA.id, ORION.id, X1504VA.id}
    claim = next(c for c in out.new_claims if c.product_mention == "Vela Pro 14")
    assert claim.retrieved_at == FETCHED and claim.quote == "Vela Pro 14 Laptop, ₹62,490, at Made-up Store"


def test_the_second_search_goes_only_while_more_are_unpriced_than_the_look_ups_left() -> None:
    six = [Product(id=f"prd_made_up_{n}", name=f"Made Up {n}", brand="Made") for n in range(8)]
    first = _answer(*(_listing(f"Made Up {n} Laptop", f"₹5{n},000") for n in range(2)))
    second = _answer(*(_listing(f"Made Up {n} Laptop", f"₹6{n},000") for n in range(2, 5)))
    shopping = FakeShopping({BATCH: first, BEST: second})
    targets = [_target(p) for p in six[:6]]
    out = _run(_stage(shopping), six, targets, _batch(*six))
    # 8 unpriced and 6 searches: the first prices 2 (6 left, 5 room), the second 3 (3 left, 4 room): none more
    assert shopping.asked[:2] == [BATCH, BEST]
    assert sorted(shopping.asked[2:]) == ["Made Up 5", "Made Up 6", "Made Up 7"]
    assert out.searches_used == 5 and len(_priced(out)) == 5  # the 3 per-product look-ups found no listing


def test_few_unpriced_products_are_looked_up_one_by_one() -> None:
    shopping = FakeShopping({"Vela Pro 14": _answer(_listing("Vela Pro 14 Laptop", "₹62,490"))})
    out = _run(_stage(shopping), [VELA], [_target(VELA)], _batch(VELA))
    assert shopping.asked == ["Vela Pro 14"]  # one product, one look-up: surer than a category-wide search
    assert _priced(out) == {"Vela Pro 14": 62490.0}


def test_no_batch_means_the_look_ups_go_as_before() -> None:
    shopping = FakeShopping({})
    _run(_stage(shopping), [VELA, NOVA], [_target(VELA), _target(NOVA)], None)
    assert sorted(shopping.asked) == ["Nova Book 14", "Vela Pro 14"]
    empty = PriceBatch(queries=(), candidates=(_target(VELA), _target(NOVA)))  # an unlisted category
    shopping = FakeShopping({})
    _run(_stage(shopping), [VELA, NOVA], [_target(VELA), _target(NOVA)], empty)
    assert sorted(shopping.asked) == ["Nova Book 14", "Vela Pro 14"]


def test_a_batch_search_that_never_left_leaves_the_per_product_look_ups_as_now() -> None:
    class Unkeyed(FakeShopping):
        def search(self, query: str, usage: SearchUsage) -> ShoppingResult:
            if query in (BATCH, BEST):
                with self._lock:
                    self.asked.append(query)
                return ShoppingResult(failure="blocked", detail="shopping: SERPER_API_KEY is not set")
            return super().search(query, usage)

    shopping = Unkeyed({})
    out = _run(_stage(shopping), [VELA, NOVA, ORION], [_target(p) for p in (VELA, NOVA)], _batch(VELA, NOVA, ORION))
    assert shopping.asked[0] == BATCH  # it never left: no second, and no unit taken
    assert sorted(shopping.asked[1:]) == ["Nova Book 14", "Vela Pro 14"]  # the pipeline's own targets, as before
    assert out.searches_used == 2 and out.new_claims == []


def test_a_batch_search_that_went_and_failed_takes_one_look_ups_place() -> None:
    class Failing(FakeShopping):
        def search(self, query: str, usage: SearchUsage) -> ShoppingResult:
            if query in (BATCH, BEST):
                with self._lock:
                    self.asked.append(query)
                usage.take("serper")  # it went, and Serper answered 500
                return ShoppingResult(failure="error", detail="shopping: HTTP 500")
            return super().search(query, usage)

    shopping = Failing({})
    targets = [_target(p) for p in (VELA, NOVA)]
    out = _run(_stage(shopping), [VELA, NOVA, ORION], targets, _batch(VELA, NOVA, ORION))
    # Its unit is spent, so the prices keep to their share: the first of the pipeline's targets alone, never a race
    assert shopping.asked == [BATCH, "Vela Pro 14"]
    assert out.searches_used == 2


def test_a_late_batch_search_is_no_answer_and_the_look_ups_keep_their_time() -> None:
    released = threading.Event()

    class Slow(FakeShopping):
        def search(self, query: str, usage: SearchUsage) -> ShoppingResult:
            if query == BATCH:
                with self._lock:
                    self.asked.append(query)
                usage.take("serper")
                released.wait(30)  # Serper takes its time
                return _answer(_listing("Orion Play 15 Laptop", "₹66,990"))
            return super().search(query, usage)

    shopping = Slow({"Vela Pro 14": _answer(_listing("Vela Pro 14 Laptop", "₹62,490"))})
    stage = _stage(shopping)
    stage.use_products(SEARCH_ID, [VELA, NOVA, ORION])
    stage.use_price_batch(SEARCH_ID, _batch(VELA, NOVA, ORION))
    # 9.5 s left: the look-ups get 3.5 s, and the category-wide search half of that
    short = StageContext(search_id=SEARCH_ID, time_limit_s=9.5)
    try:
        out = stage.run(EnrichInput(targets=[_target(VELA), _target(NOVA)]), short)
    finally:
        released.set()
    assert shopping.asked[0] == BATCH and "Vela Pro 14" in shopping.asked[1:]
    assert _priced(out) == {"Vela Pro 14": 62490.0}  # the late answer is never used
    assert out.searches_used == 2  # the late search went, so it counts


def test_a_listing_for_a_version_the_product_does_not_come_in_is_refused() -> None:
    note = Product(
        id="prd_redmi_note_13",
        name="Redmi Note 13",
        brand="Xiaomi",
        variants=[
            Variant(id="var_note13_8_128", label="8GB RAM / 128GB", attributes={"ram": "8GB", "storage": "128GB"})
        ],
    )
    other = _listing("Redmi Note 13 12GB RAM 256GB Storage", "₹21,999")
    own = _listing("Redmi Note 13 8GB RAM 128GB Storage", "₹16,999", store="Shop Two")
    plain = _listing("Redmi Note 13 (Ice Blue)", "₹17,499", store="Shop Three")
    assert another_variant(note, other.title) and not another_variant(note, own.title)
    assert not another_variant(note, plain.title)  # it states no version: the model's own listing
    assert not another_variant(VELA, other.title)  # no known versions: as commerce reads it
    found = match_listings([_answer(other, own, plain)], {note.id: note}, [_target(note)])
    assert found.prices[note.id].amount == 16999.0
    assert [m.listing for m in found.listings[note.id]] == [own, plain]


def test_a_batch_search_that_raises_is_no_batch(caplog: pytest.LogCaptureFixture) -> None:
    class Raising(FakeShopping):
        def search(self, query: str, usage: SearchUsage) -> ShoppingResult:
            if query == BATCH:
                raise RuntimeError("made up")
            return super().search(query, usage)

    shopping = Raising({})
    with caplog.at_level(logging.WARNING):
        _run(_stage(shopping), [VELA, NOVA, ORION], [_target(VELA), _target(NOVA)], _batch(VELA, NOVA, ORION))
    assert sorted(shopping.asked) == ["Nova Book 14", "Vela Pro 14"]
    assert "RuntimeError" in caplog.text and "made up" not in caplog.text


def test_a_cached_batch_answer_keeps_its_true_age_and_costs_nothing() -> None:
    asked: list[httpx.Request] = []
    items = [
        {
            "title": "Vela Pro 14 Laptop",
            "source": "Shop One",
            "link": "https://shopone.example/vela",
            "price": "₹62,490",
        },
        {
            "title": "Nova Book 14 Laptop",
            "source": "Shop One",
            "link": "https://shopone.example/nova",
            "price": "₹58,990",
        },
    ]

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json={"shopping": items})

    cache = ResearchCache(folder=None)
    clock = [FETCHED]
    shopping = SerperShopping(
        httpx.Client(transport=httpx.MockTransport(handle)),
        "made-up-test-key",
        cache=cache,
        limiter=IntervalLimiter(0),
        now=lambda: clock[0],
    )
    products = [VELA, NOVA, ORION]
    first = _run(_stage(shopping), products, [_target(VELA), _target(NOVA)], _batch(*products))
    assert BATCH in asked[0].read().decode()  # the category's label and the budget's number, nothing else
    assert first.searches_used == len(asked) and len(_priced(first)) == 2
    clock[0] = FETCHED + timedelta(hours=5)
    sent = len(asked)
    again = _run(_stage(shopping), products, [_target(VELA), _target(NOVA)], _batch(*products))
    assert len(asked) == sent and again.searches_used == 0  # the cached answers: no request, no unit
    assert {c.retrieved_at for c in again.new_claims} == {FETCHED}  # its first time, not now


def test_the_six_search_cap_holds_with_the_batch_searches_counted() -> None:
    many = [Product(id=f"prd_made_up_{n}", name=f"Made Up {n}", brand="Made") for n in range(10)]
    shopping = FakeShopping({})
    book = _usage(per_search=6)
    out = _run(_stage(shopping, book), many, [_target(p) for p in many[:6]], _batch(*many))
    assert len(shopping.asked) == 6 and out.searches_used == 6  # 2 category-wide and 4 per-product
    assert shopping.asked[:2] == [BATCH, BEST]
    tight = FakeShopping({})
    out = _run(_stage(tight, _usage(per_day=3)), many, [_target(p) for p in many[:6]], _batch(*many))
    assert out.searches_used == 3  # the day's cap holds too: a capped request sends nothing and counts nothing


def test_the_listings_go_to_commerce_once() -> None:
    shopping = FakeShopping({BATCH: _answer(_listing("Vela Pro 14 Laptop", "₹62,490"))})
    stage = _stage(shopping)
    products = [VELA, NOVA, ORION]
    _run(stage, products, [_target(p) for p in products[:2]], _batch(*products))
    found = stage.listings_for(SEARCH_ID)
    assert set(found) == {VELA.id} and found[VELA.id][0].fetched_at == FETCHED
    assert stage.listings_for(SEARCH_ID) == {}  # read once


def test_still_unpriced_keeps_the_pipelines_order_then_the_rest() -> None:
    batched = match_listings([_answer(_listing("Nova Book 14 Laptop", "₹58,990"))], {NOVA.id: NOVA}, [_target(NOVA)])
    products = {p.id: p for p in (VELA, NOVA, ORION)}
    pairs = [(_target(ORION), ORION), (_target(NOVA), NOVA)]
    left = still_unpriced(pairs, _batch(VELA, NOVA, ORION, X1504VA), batched, products, 5)
    assert [t.product_id for t, _ in left] == [ORION.id, VELA.id]  # X1504VA isn't a kept product here
    assert still_unpriced(pairs, _batch(VELA), batched, products, 0) == []


# --- commerce: the listings it already has stand for its own search (D-104 item 4) ----------------------------------


class Commerce(FakeShopping):
    pass


def test_commerce_uses_the_batch_listings_and_searches_only_the_others() -> None:
    shopping = Commerce({"Nova Book 14": _answer(_listing("Nova Book 14 Laptop", "₹58,990", store="Shop Two"))})
    stage = ShoppingCommerceStage(shopping, usage=_usage())  # type: ignore[arg-type]
    vela = _listing("Vela Pro 14 Laptop", "₹62,490", store="Shop One")
    older = FETCHED - timedelta(hours=2)
    stage.use_listings(SEARCH_ID, {VELA.id: (Matched(vela, older, 62490.0),)})
    out = stage.run(CommerceInput(products=[VELA, NOVA], budget=Budget(max=Money(amount=70000))), ctx())
    assert shopping.asked == ["Nova Book 14"]  # Vela's own search is never sent
    offers = {o.product_id: o for o in out.offers}
    assert offers[VELA.id].price is not None and offers[VELA.id].price.amount == 62490.0
    assert offers[VELA.id].as_of == older  # the listing's own time
    assert offers[NOVA.id].store == "Shop Two"
    assert out.no_offer == {}


def test_commerce_with_every_top_product_given_sends_nothing_and_never_fails() -> None:
    shopping = Commerce({})
    stage = ShoppingCommerceStage(shopping, usage=_usage())  # type: ignore[arg-type]
    vela = _listing("Vela Pro 14 Laptop", "₹62,490")
    stage.use_listings(SEARCH_ID, {VELA.id: (Matched(vela, FETCHED, 62490.0),)})
    out = stage.run(CommerceInput(products=[VELA], budget=None), ctx())
    assert shopping.asked == [] and [o.product_id for o in out.offers] == [VELA.id]


def test_commerce_listings_are_read_once_and_kept_for_a_few_searches() -> None:
    stage = ShoppingCommerceStage(Commerce({}), usage=_usage())  # type: ignore[arg-type]
    for n in range(70):
        stage.use_listings(f"srch_batchkeep{n:02d}", {})
    assert len(stage._given) == 64  # the oldest go first


def test_commerce_counts_every_top_product_in_its_note_when_some_came_from_the_batch() -> None:
    class Down(Commerce):
        def search(self, query: str, usage: SearchUsage) -> ShoppingResult:
            with self._lock:
                self.asked.append(query)
            return ShoppingResult(failure="error", detail="shopping: HTTP 500")

    stage = ShoppingCommerceStage(Down({}), usage=_usage())  # type: ignore[arg-type]
    vela = _listing("Vela Pro 14 Laptop", "₹62,490")
    stage.use_listings(SEARCH_ID, {VELA.id: (Matched(vela, FETCHED, 62490.0),)})
    out = stage.run(CommerceInput(products=[VELA, NOVA, ORION], budget=None), ctx())
    assert [o.product_id for o in out.offers] == [VELA.id]  # the batch's offer stands; no PricesUnavailable
    assert stage.coverage_note(SEARCH_ID) == (
        "We couldn't check prices for 2 of the top 3 products, because the price search failed."
    )


def test_commerce_looks_a_product_up_when_none_of_its_batch_listings_makes_an_offer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    shopping = Commerce({"Vela Pro 14": _answer(_listing("Vela Pro 14 Laptop", "₹62,490"))})
    stage = ShoppingCommerceStage(shopping, usage=_usage())  # type: ignore[arg-type]
    nowhere = Listing(title="Vela Pro 14 Laptop", link="https://www.google.com/somewhere", store="", price="₹1")
    stage.use_listings(SEARCH_ID, {VELA.id: (Matched(nowhere, FETCHED, 1.0),), NOVA.id: ("not a listing",)})
    with caplog.at_level(logging.WARNING):
        out = stage.run(CommerceInput(products=[VELA, NOVA], budget=None), ctx())
    assert sorted(shopping.asked) == ["Nova Book 14", "Vela Pro 14"]  # both looked up as before
    assert [o.price.amount for o in out.offers if o.price is not None] == [62490.0]
    assert "AttributeError" in caplog.text


def test_a_batch_offers_google_link_becomes_the_stores_own_page() -> None:
    from tests.fakes.research import web_source
    from tests.fakes.store_web import StoreWeb, book
    from tests.unit.commerce.test_shopping_stage import SHOPPING_OFFER, VICTUS
    from tests.unit.commerce.test_store_links import VICTUS_PAGE, FakeWeb

    web = FakeWeb(web_source(VICTUS_PAGE, title="HP Victus 15 Gaming Laptop (16GB RAM, 512GB SSD)"))
    _, pages = StoreWeb().wiring()
    stage = ShoppingCommerceStage(Commerce({}), web=web, pages=pages, usage=book())  # type: ignore[arg-type]
    listing = Listing(title="HP Victus 15 Laptop", link=SHOPPING_OFFER, store="Flipkart", price="₹60,000")
    stage.use_listings(SEARCH_ID, {VICTUS.id: (Matched(listing, FETCHED, 60000.0),)})
    out = stage.run(CommerceInput(products=[VICTUS], budget=None), ctx())
    (offer,) = out.offers
    assert str(offer.url) == VICTUS_PAGE and offer.store == "Flipkart"  # D-99's checks, as for any offer
    assert offer.price is not None and offer.price.amount == 60000.0 and offer.as_of == FETCHED  # the listing's own
