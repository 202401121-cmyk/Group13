"""Stage 7, verify (US-16, US-40, US-42, DR-03, DR-09): claims in, one resolved value per product and criterion out."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from .claims import Claim
from .common import ClaimId, Contract, Fraction, ProductId, Score10, Slug
from .entities import MatchResult
from .research import Source


class ValueState(StrEnum):
    KNOWN = "known"  # trustworthy evidence agrees
    DISPUTED = "disputed"  # independent sources disagree strongly; show both
    UNKNOWN = "unknown"  # no trustworthy claim; never scored as zero (DR-09)
    ESTIMATED = "estimated"  # filled with the peer average after enrichment failed (US-18)


class VerifyInput(Contract):
    match: MatchResult
    claims: list[Claim] = Field(max_length=5000)
    sources: list[Source] = Field(max_length=60)
    criterion_keys: list[Slug] = Field(
        min_length=1, max_length=30, description="Criteria plus any hard-rule attributes to resolve"
    )
    category: Slug | None = Field(
        default=None, description="The rubric's product category, which moves a site's trust (trust.yaml). 1.8.0"
    )


class AlternativeValue(Contract):
    """The other side of a disputed value (DR-03): what the outvoted sources say, and the claims that say it. 1.8.0"""

    value: float | bool | str | None = None
    unit: str | None = Field(default=None, max_length=16)
    score: Score10 | None = None
    claim_ids: list[ClaimId] = Field(min_length=1, description="Among the value's conflicting claims")

    @model_validator(mode="after")
    def _check(self) -> AlternativeValue:
        if self.value is None and self.score is None:
            raise ValueError("an alternative needs a value or a score")
        return self


class ResolvedValue(Contract):
    product_id: ProductId
    criterion_key: Slug = Field(description="A criterion key, or a hard-rule attribute such as 'ram_gb'")
    state: ValueState
    score: Score10 | None = None
    value: float | bool | str | None = None
    confidence: Fraction
    supporting_claim_ids: list[ClaimId] = Field(default_factory=list)
    conflicting_claim_ids: list[ClaimId] = Field(default_factory=list)
    alternatives: list[AlternativeValue] = Field(
        default_factory=list, max_length=20, description="A disputed value's other side, each with its claims. 1.8.0"
    )

    @model_validator(mode="after")
    def _check(self) -> ResolvedValue:
        s = self.state
        if s in (ValueState.KNOWN, ValueState.DISPUTED) and not self.supporting_claim_ids:
            raise ValueError(f"a {s} value must cite the claims behind it")
        if s == ValueState.DISPUTED and not self.conflicting_claim_ids:
            raise ValueError("a disputed value must cite the conflicting claims")
        if s == ValueState.UNKNOWN and self.score is not None:
            raise ValueError("an unknown value has no score; it must never become zero")
        if s == ValueState.ESTIMATED and (self.score is None or self.supporting_claim_ids):
            raise ValueError("an estimated value has a peer-average score and no claims of its own")
        if s in (ValueState.KNOWN, ValueState.DISPUTED) and self.score is None and self.value is None:
            raise ValueError(f"a {s} value needs a score or a value")
        if self.alternatives and s != ValueState.DISPUTED:
            raise ValueError("only a disputed value has alternatives")
        conflicting = set(self.conflicting_claim_ids)
        if any(set(a.claim_ids) - conflicting for a in self.alternatives):
            raise ValueError("an alternative's claims must be among the conflicting claims")
        return self


CommunityLabel = Literal["consistent", "split", "single_source"]
MIN_COMPARED_COMMUNITIES = 2  # US-42: the comparison only runs with at least 2 communities
MIN_COMPARED_MENTIONS = 3  # and at least 3 mentions


class CommunityView(Contract):
    """What one community says about a product on one criterion (US-42). 1.13.0

    Its name and the claims behind it, never anyone's words: the quotes stay with the claims (build rule 4)."""

    community: str = Field(min_length=1, max_length=120, description="'r/...' for Reddit, else the forum's site")
    stance: Literal["positive", "negative", "mixed"] = Field(
        description="The weighted lean of its claims: sarcasm and vague complaints count for less"
    )
    mentions: int = Field(ge=1, description="Its claims on this product and criterion, however much each weighs")
    claim_ids: list[ClaimId] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _check(self) -> CommunityView:
        if len(set(self.claim_ids)) != len(self.claim_ids):
            raise ValueError("each claim is cited once")
        if self.mentions < len(self.claim_ids):
            raise ValueError("a view cites no more claims than it has mentions")
        return self


class CommunityComparison(Contract):
    """US-42: the communities compared on one criterion of one product (None: their general opinion). 1.13.0

    - single_source: one community alone spoke, at least 3 times;
    - consistent or split: at least 2 communities and 3 mentions; split when one leans positive and another negative.
    """

    criterion_key: Slug | None = None
    label: CommunityLabel
    views: list[CommunityView] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _check(self) -> CommunityComparison:
        names = [v.community for v in self.views]
        if len(set(names)) != len(names):
            raise ValueError("each community has one view")
        if (self.label == "single_source") != (len(self.views) == 1):
            raise ValueError("single_source is exactly one community's view")
        if sum(v.mentions for v in self.views) < MIN_COMPARED_MENTIONS:
            raise ValueError("a label needs at least 3 mentions")  # and, not single_source, 2 views or more (above)
        stances = {v.stance for v in self.views}
        if (self.label == "split") != ({"positive", "negative"} <= stances):
            raise ValueError("split exactly when one community leans positive and another negative")
        return self


class CommunitySignal(Contract):
    """US-42: whether communities agree about a product."""

    product_id: ProductId
    label: CommunityLabel
    communities: list[str] = Field(default_factory=list, max_length=20)
    note: str | None = Field(default=None, max_length=300)
    criteria: list[CommunityComparison] = Field(
        default_factory=list,
        max_length=31,
        description=(
            "Per criterion, and None for general opinion: each community's view, so a split shows both sides with "
            "the community each came from. Empty on a result from before 1.13.0"
        ),
    )

    @model_validator(mode="after")
    def _check(self) -> CommunitySignal:
        keys = [c.criterion_key for c in self.criteria]
        if len(set(keys)) != len(keys):
            raise ValueError("one comparison per criterion")
        if self.criteria and (self.label == "split") != any(c.label == "split" for c in self.criteria):
            raise ValueError("a product is split exactly when a criterion is")
        return self


class VerifyResult(Contract):
    values: list[ResolvedValue]
    community: list[CommunitySignal] = Field(default_factory=list)
    dropped_unsourced: list[ProductId] = Field(
        default_factory=list, description="FR-25: products with no source, removed before scoring"
    )
    trust_method: Literal["learned", "tier_order"]

    @model_validator(mode="after")
    def _check(self) -> VerifyResult:
        pairs = [(v.product_id, v.criterion_key) for v in self.values]
        if len(pairs) != len(set(pairs)):
            raise ValueError("one resolved value per product and criterion")
        dropped = set(self.dropped_unsourced)
        if any(v.product_id in dropped for v in self.values):
            raise ValueError("a dropped product cannot still have resolved values")
        return self
