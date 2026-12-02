"""Made-up model files, sources and claims for the promo tests (US-36, S6-17). Never dataset text."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.contracts import Claim, ClaimType, Source, SourceComment, SourceTier, SourceType
from app.promo.features import DENSE_NAMES
from app.promo.model import FORMAT, PromoModel
from app.research.youtube import COMMENT_SEPARATOR, COMMENTS_HEADING

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def member(embedding: list[float] | None = None, platt: list[float] | None = None) -> dict[str, Any]:
    """A tiny linear member: "deal", "subscribe" and a link push the score up; a dense link count does too."""
    out: dict[str, Any] = {
        "model": "lr_embedding" if embedding is not None else "lr_tfidf",
        "C": 1.0,
        "intercept": -2.0,
        "word": None
        if embedding is not None
        else {"deal": [2.0, 1.5], "subscribe": [2.0, 3.0], "linktoken": [1.5, 2.0]},
        "char": None if embedding is not None else {"sub": [1.0, 0.5], "abc": [1.0, -0.5]},
        "embedding": embedding,
        "dense": {
            "names": list(DENSE_NAMES),
            "mean": [0.2, 0.3, 4.0, 0.1, 0.1],
            "scale": [0.5, 0.3, 1.0, 0.1, 0.4],
            "coef": [1.0, 0.8, 0.0, 0.5, 1.2],
        },
    }
    if platt is not None:
        out["platt"] = platt
    return out


def model_data(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "format": FORMAT,
        "story": "US-36",
        "kind": "lr_tfidf",
        "near_duplicate_at": 0.9,
        "phrases": ["subscribe", "promo code"],
        "members": [member()],
        "calibration": {"method": "platt", "a": 1.0, "b": 0.0},
        "threshold": 0.5,
    }
    data.update(changes)
    return data


def with_checks(
    data: dict[str, Any], texts: tuple[str, ...] = ("great laptop", "subscribe to my deal channel")
) -> dict[str, Any]:
    model = PromoModel(data)
    checks = [{"text": t, "near_duplicate": 0.0, "p": model.probability(t, 0.0)} for t in texts]
    return {**data, "checks": checks}


def write_model(folder: Path, data: dict[str, Any], name: str = "promo_risk_model.json") -> Path:
    path = folder / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def reddit(source_id: str, post: str, comments: list[str]) -> Source:
    url = f"https://www.reddit.com/r/SuggestALaptop/comments/{source_id[-6:]}/x/"
    return Source(
        id=source_id,
        url=url,
        type=SourceType.REDDIT,
        tier=SourceTier.COMMUNITY,
        title="Which laptop for coding?",
        text=post,
        text_hash=hashlib.sha256(post.encode()).hexdigest(),
        fetched_at=T0,
        community="r/SuggestALaptop",
        via="api",
        comments=tuple(
            SourceComment(id=f"c{i}", parent_id=None, depth=1, upvotes=1, text=text) for i, text in enumerate(comments)
        ),
    )


def youtube(source_id: str, description: str, comments: list[str]) -> Source:
    text = f"Nova Book 14 review\n\n{description}"
    if comments:
        text += f"\n\n{COMMENTS_HEADING}\n\n" + f"\n\n{COMMENT_SEPARATOR}\n\n".join(comments)
    return Source(
        id=source_id,
        url="https://www.youtube.com/watch?v=abc123def45",
        type=SourceType.YOUTUBE,
        tier=SourceTier.EDITORIAL,
        title="Nova Book 14 review",
        text=text,
        text_hash=hashlib.sha256(text.encode()).hexdigest(),
        fetched_at=T0,
        site="youtube.com",
        via="api",
        data_class="reddit" if comments else "public",
    )


def web(source_id: str, text: str) -> Source:
    return Source(
        id=source_id,
        url="https://www.example-reviews.com/nova-book-14",
        type=SourceType.REVIEW_SITE,
        tier=SourceTier.EDITORIAL,
        title="Nova Book 14 review",
        text=text,
        text_hash=hashlib.sha256(text.encode()).hexdigest(),
        fetched_at=T0,
        site="example-reviews.com",
        via="direct",
    )


def claim(source: Source, quote: str, weight: float = 1.0, n: int = 0) -> Claim:
    return Claim(
        id=f"clm_{hashlib.sha256(f'{source.id}{quote}{n}'.encode()).hexdigest()[:24]}",
        source_id=source.id,
        source_url=source.url,
        product_mention="Nova Book 14",
        criterion_key="battery_life",
        score=8.0,
        quote=quote,
        claim_type=ClaimType.EXPERIENCE,
        polarity="positive",
        weight=weight,
        retrieved_at=T0,
        extracted_at=T0,
    )
