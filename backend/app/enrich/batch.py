"""Category-wide shopping searches (US-24, US-41, D-104): one search prices many candidate products at once.

Before enrich's per-product price look-ups, at most MAX_BATCH_SEARCHES Serper shopping searches a search, built from
the category's own label in config/categories.yaml and the budget as a number: "laptop under 70000". A category the
lexicon doesn't list gets none, as its label would be the shopper's own words (D-53): only the label, the budget's
number and, later, product names ever go to Serper.

The second search is sent only while candidates are still unpriced: "best laptop under 70000", as Serper's docs give no
page or count option for /shopping (serper.dev, read 30 Nov 2026: docs.serper.dev did not resolve, and the main site
does not describe the endpoint). One answer holds about 40 listings (app/research/shopping.py).

Each listing is matched to every kept product with commerce's own exact-model check (app/commerce/matching.py), which
needs the product's whole name in the title, any RAM or storage it states included: so a listing for another version
("8GB RAM 256GB" for an "8GB 128GB" product) is refused, and a listing that names two products is used for neither.
A candidate's price is its lowest matching listing's, with that listing's store and the time Serper answered (a cached
answer keeps its first time, DR-04). The listings matched to each product are kept for commerce's offers (D-104 item
4). Plain code: nothing here calls anything.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from app.commerce.matching import accepts
from app.commerce.stage import _store_link
from app.contracts import EnrichTarget, Product, Rubric
from app.decide.units import rupee_price
from app.entities.normalise import parse_name
from app.intake.lexicon import LexiconError, load_lexicon
from app.research.shopping import Listing, ShoppingResult

log = logging.getLogger(__name__)

VERSION_KEYS = ("ram", "storage")  # what makes another version (app/decide/variants.py); a colour doesn't
MAX_BATCH_SEARCHES = 2  # D-104 item 1: at most 2 a search, inside enrich's MAX_ENRICH_SEARCHES


@dataclass(frozen=True)
class PriceBatch:
    """What the pipeline hands enrich for the category-wide searches: the queries, and every kept product with no
    readable price, in D-95 (c)'s order (price_targets with no limit)."""

    queries: tuple[str, ...]
    candidates: tuple[EnrichTarget, ...]


@dataclass(frozen=True)
class Matched:
    """One listing matched to exactly one product, with the time its answer was fetched."""

    listing: Listing
    fetched_at: datetime
    amount: float  # its price, as US-17's reader reads it


@dataclass(frozen=True)
class BatchPrice:
    """A candidate's price from the batch: its lowest matching listing's."""

    target: EnrichTarget
    listing: Listing
    amount: float
    fetched_at: datetime


@dataclass(frozen=True)
class BatchFound:
    prices: dict[str, BatchPrice] = field(default_factory=dict)  # by product id: candidates only
    listings: dict[str, tuple[Matched, ...]] = field(default_factory=dict)  # by product id: every kept product


def category_label(slug: str) -> str | None:
    """The category's own label, lower case, for a category the lexicon lists; None for any other, so a shopper's
    words for an unlisted category never become a query."""
    try:
        lexicon = load_lexicon()
    except LexiconError as exc:
        log.warning("enrich: the category lexicon could not be read (%s); no category-wide search", type(exc).__name__)
        return None
    entry = lexicon.categories.get(slug)
    return " ".join(entry.label.casefold().split()) if entry is not None else None


def batch_queries(rubric: Rubric, label: str | None) -> tuple[str, ...]:
    """The category-wide queries: "laptop under 70000", then "best laptop under 70000". None for an unlisted
    category. The budget's top, else its bottom ("over 30000"), as a whole number of rupees; with no budget, the
    label alone."""
    if label is None:
        return ()
    budget = rubric.budget
    top = budget.max.amount if budget is not None and budget.max is not None else None
    bottom = budget.min.amount if budget is not None and budget.min is not None else None
    if top is not None:
        first = f"{label} under {round(top)}"
    elif bottom is not None:
        first = f"{label} over {round(bottom)}"
    else:
        first = label
    return (first, f"best {first}")[:MAX_BATCH_SEARCHES]


def another_variant(product: Product, title: str) -> bool:
    """A title that states a RAM or storage, for a product match knows the versions of, none of which it fits: the
    listing is for a version the product doesn't come in ("12GB 256GB" for a product sold as 8GB/128GB only). A
    product with no known versions, or a title that states none, is the model's own listing."""
    stated = {name: value for name, value in parse_name(title).attributes if name in VERSION_KEYS}
    known = [v.attributes for v in product.variants if any(name in v.attributes for name in stated)]
    if not known:
        return False  # no version stated, or none known to compare it with: the model's own listing
    return not any(all(own.get(name, value) == value for name, value in stated.items()) for own in known)


def match_listings(
    answers: Sequence[ShoppingResult],
    products: Mapping[str, Product],
    candidates: Sequence[EnrichTarget],
) -> BatchFound:
    """Every listing against every kept product. A listing is kept for a product only when it names that one product
    alone, has a link we can send someone to and a price US-17's reader can read. Each
    candidate's price is its cheapest kept listing's (then the earlier position)."""
    matched: dict[str, list[Matched]] = {}
    for answer in answers:
        if answer.failure is not None or answer.fetched_at is None:
            continue
        for listing in answer.listings:
            amount = rupee_price(listing.price)
            if _store_link(listing) is None or amount is None:
                continue
            names = [p for p in products.values() if accepts(p, listing.title)]
            if len(names) != 1 or another_variant(names[0], listing.title):
                continue  # none, two products, or a version the product doesn't come in: used for neither
            matched.setdefault(names[0].id, []).append(Matched(listing, answer.fetched_at, amount))
    prices: dict[str, BatchPrice] = {}
    for target in candidates:
        found = matched.get(target.product_id)
        if not found:
            continue
        best = min(found, key=lambda m: (m.amount, m.listing.position))
        prices[target.product_id] = BatchPrice(target, best.listing, best.amount, best.fetched_at)
    return BatchFound(prices=prices, listings={pid: tuple(found) for pid, found in matched.items()})
