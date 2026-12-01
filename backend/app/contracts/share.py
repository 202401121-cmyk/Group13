"""A read-only share link for a saved search (US-37, D-110): what the owner gets, and what anyone with the link sees.

A link holds a random 128-bit token. The database keeps only its sha256 hash, on the search's own row, with when it was
made and when it stops working (30 days later). Whoever opens the link sees the products, the evidence and the sources,
and nothing about the shopper: never what they typed, their answers, what is remembered about them, their user id or
their session (D-36). Reddit's words, and a video's viewers' words, stay the marker they became at the save (D-53,
D-70).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, HttpUrl, model_validator

from .common import (
    SCHEMA_VERSION,
    AwareDatetime,
    Contract,
    Fraction,
    Money,
    ProductId,
    Slug,
    SourceId,
    SourceTier,
    SourceType,
    UtcDatetime,
)
from .decide import Contribution
from .entities import Product
from .evidence import Citation
from .verify import ResolvedValue

SHARE_DAYS = 30  # a link stops working this many days after it was made (D-110)
SHARE_TOKEN_PATTERN = r"^[A-Za-z0-9_-]{22}$"  # secrets.token_urlsafe(16): 128 random bits, 22 characters
SHARE_PATH_PATTERN = r"^/shared/[A-Za-z0-9_-]{22}$"
MAX_SHARED_PRODUCTS = 50  # DecideResult.ranked
MAX_CRITERIA = 30


class ShareLink(Contract):
    """What making a link answers: the page's address on the ShopSense site, and how long it works."""

    path: str = Field(
        pattern=SHARE_PATH_PATTERN,
        description="The shared page's address on the ShopSense site, such as '/shared/<token>'. Shown once: only a "
        "hash of the token is kept, so it can't be read back. Making a new link turns the old one off",
    )
    created_at: AwareDatetime
    expires_at: AwareDatetime = Field(description="When the link stops working: 30 days after it was made")

    @model_validator(mode="after")
    def _check(self) -> ShareLink:
        if self.expires_at <= self.created_at:
            raise ValueError("a link stops working after it was made")
        return self


class SharedSource(Contract):
    """Where evidence came from, as a shared page shows it: its address, kind, name and dates. Never its text."""

    id: SourceId
    url: HttpUrl
    type: SourceType
    tier: SourceTier
    title: str = Field(max_length=300, description="The page's title. A Reddit thread's is the marker (D-53)")
    site: str | None = Field(default=None, min_length=1, max_length=120)
    community: str | None = Field(default=None, min_length=1, max_length=80)
    fetched_at: UtcDatetime
    published_at: AwareDatetime | None = None


class SharedOffer(Contract):
    """A store's price for a shown product, when it was checked. Nothing about the shopper's budget."""

    product_id: ProductId
    store: str = Field(min_length=1, max_length=80)
    url: HttpUrl
    price: Money | None = None
    availability: Literal["in_stock", "out_of_stock", "unknown"] = "unknown"
    as_of: AwareDatetime


class SharedProductSummary(Contract):
    """A shown product and its values. No community notes: a shared result has no field that could hold a community's
    words (D-53)."""

    product: Product
    values: list[ResolvedValue]


class SharedRankedProduct(Contract):
    """One shown product's place, score and confidence. Never a note that quotes the shopper's own must-haves."""

    product_id: ProductId
    rank: int = Field(ge=1)
    score: float | None = Field(ge=0, le=100, description="0 to 100. None when nothing could be scored")
    contributions: list[Contribution] = Field(min_length=1)
    coverage: Fraction = Field(description="Share of the score backed by real evidence, not estimates")
    chance_first: Fraction | None = None
    confidence: Literal["high", "medium", "low"]
    label: Literal["best_match", "runner_up"] | None = None
    gap_to_leader: float = Field(ge=0)
    tied_with: list[ProductId] = Field(default_factory=list)
    separating_criterion: Slug | None = None
    unchecked: list[Slug] = Field(
        default_factory=list, max_length=10, description="What couldn't be checked for it (US-31): its tier"
    )
    unchecked_reasons: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="The same, in plain words that name no must-have, such as 'We couldn't find its price'",
    )

    @model_validator(mode="after")
    def _check(self) -> SharedRankedProduct:
        if len(self.unchecked) != len(self.unchecked_reasons):
            raise ValueError("each unchecked attribute has one plain reason")
        if self.unchecked and self.label is not None:
            raise ValueError("a product in the unchecked tier is never labelled best match or runner-up")
        return self


class SharedResult(Contract):
    """A saved search as its share link shows it, read-only and without signing in (US-37, D-110): the shown products
    with their values, scores and confidence, the claims behind those values and their sources, the store prices, and
    the coverage note. Nothing the shopper typed or answered, nothing remembered, no user id and no session."""

    schema_version: str = SCHEMA_VERSION
    category: Slug | None = Field(default=None, description="The kind of product, such as 'laptop'")
    criteria: list[Slug] = Field(
        default_factory=list, max_length=MAX_CRITERIA, description="The criteria compared, in the search's order"
    )
    finished_at: AwareDatetime = Field(description="When the search finished")
    expires_at: AwareDatetime = Field(description="When this link stops working")
    partial: bool = False
    coverage_note: str | None = Field(default=None, max_length=400)
    products: list[SharedProductSummary] = Field(
        default_factory=list,
        max_length=MAX_SHARED_PRODUCTS,
        description="The shown products, each with its values on the criteria and its price. No community notes",
    )
    ranked: list[SharedRankedProduct] = Field(default_factory=list, max_length=MAX_SHARED_PRODUCTS)
    offers: list[SharedOffer] = Field(default_factory=list)
    no_offer: dict[ProductId, HttpUrl] = Field(
        default_factory=dict, description="A shown product with no matching listing -> a store search link"
    )
    sources: list[SharedSource] = Field(default_factory=list, description="Every source a citation names, no other")
    citations: list[Citation] = Field(
        default_factory=list, description="Each claim a shown value cites, with its source and quote (D-53 applies)"
    )

    @model_validator(mode="after")
    def _check(self) -> SharedResult:
        if [r.rank for r in self.ranked] != list(range(1, len(self.ranked) + 1)):
            raise ValueError("ranks must run 1, 2, 3 ... in order")
        shown = [r.product_id for r in self.ranked]
        if sorted(shown) != sorted(p.product.id for p in self.products) or len(set(shown)) != len(shown):
            raise ValueError("products are exactly the ranked products, each once")
        if any(o.product_id not in shown for o in self.offers) or set(self.no_offer) - set(shown):
            raise ValueError("prices are for shown products only")
        cited = {
            i for p in self.products for v in p.values for i in (*v.supporting_claim_ids, *v.conflicting_claim_ids)
        }
        ids = [c.claim_id for c in self.citations]
        if len(ids) != len(set(ids)) or set(ids) - cited:
            raise ValueError("each citation is a claim a shown value cites, once")
        source_ids = [s.id for s in self.sources]
        if len(source_ids) != len(set(source_ids)) or set(source_ids) != {c.source_id for c in self.citations}:
            raise ValueError("sources are exactly the ones the citations name, each once")
        return self
