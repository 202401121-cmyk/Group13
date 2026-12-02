"""Community claims, read the way a person would and compared across communities (US-42, S6-20). Plain code.

`read_communities()` is the one place this plugs in: verify() calls it first, before anything is combined, and combines
the claims it gives back, so decide only ever sees those. It changes community claims only (Reddit and forums, as
verify's trust table says):

1. Reading (reading.py): praise whose one phrase negation turns negative becomes a complaint; doubt, sarcastic praise
   and a vague complaint lower a claim's weight. The claim is never deleted; its weight is multiplied, so another
   rule's lowering stays (S6-17's promotional weight is one).
2. Backing: a complaint is backed, and keeps its weight, when it names a concrete failure, or when at least
   backed_min_sources different sources (any kind) complain about the same product and criterion.
3. Comparing: per product and criterion asked for (None: general opinion), each community's view is the weighted mean
   of its claims' signs. With at least 2 communities and 3 mentions, split when one leans positive and another
   negative, else consistent. One community alone with 3 mentions or more is single_source. Anything less is not
   labelled. A product is split when a criterion is; consistent when one was compared; single_source when one
   community alone talked about it, 3 times or more.

No quote leaves this module: a view holds a community's name and claim ids, and the note is written from fixed words,
community names and criterion keys only (D-53).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.contracts import (
    Claim,
    CommunityComparison,
    CommunitySignal,
    CommunityView,
    SourceTier,
    VerifyInput,
)
from app.contracts.verify import CommunityLabel

from .reading import Reading, ReadingWords, load_words, read, turns_to_complaint, with_reading
from .trust import TrustTable, describe_sources

log = logging.getLogger(__name__)

MAX_VIEW_CLAIMS = 100  # CommunityView.claim_ids
MAX_COMMUNITIES = 20  # CommunitySignal.communities, and a comparison's views
MAX_CRITERIA = 31  # CommunitySignal.criteria
NOTE_CHARS = 300  # CommunitySignal.note
Stance = Literal["positive", "negative", "mixed"]
_SIGN = {"positive": 1.0, "negative": -1.0, "neutral": 0.0}

# Where each claim belongs: its product id (None when not matched) and its community (None when not a community's).
Place = tuple[str | None, str | None]


@dataclass(frozen=True)
class Counts:
    """What the reading moved in one search, for the log and the eval: numbers only."""

    community_claims: int = 0
    turned: int = 0
    doubted: int = 0
    sarcastic: int = 0
    vague_complaints: int = 0


def community_names(inp: VerifyInput, table: TrustTable) -> dict[str, str]:
    """Each community source's community: "r/..." for Reddit, else the forum's site."""
    tiers = describe_sources(inp.sources, table, inp.category)
    return {
        s.id: (s.community or s.site or "")
        for s in inp.sources
        if tiers[s.id][1] is SourceTier.COMMUNITY and (s.community or s.site)
    }


def product_finder(inp: VerifyInput) -> Callable[[str], str | None]:
    """A claim's product id from its mention, as verify reads it (exact, then any case); None when not matched."""
    names = dict(inp.match.alias_map)
    folded = {raw.casefold(): pid for raw, pid in sorted(names.items())}
    return lambda mention: names.get(mention) or folded.get(mention.casefold())


def places_of(claims: Sequence[Claim], names: dict[str, str], find: Callable[[str], str | None]) -> list[Place]:
    """Each claim's product id and community, worked out once per claim."""
    return [(find(c.product_mention), names.get(c.source_id)) for c in claims]


def _complains(claim: Claim, reading: Reading | None) -> bool:
    """A complaint once negation is read: a negative claim, or praise its quote's negation turns negative."""
    return claim.polarity == "negative" or (reading is not None and turns_to_complaint(claim, reading))


def reread(
    inp: VerifyInput,
    names: dict[str, str],
    words: ReadingWords,
    find: Callable[[str], str | None],
    places: Sequence[Place] | None = None,
) -> tuple[list[Claim], Counts]:
    """Every claim, with each community claim read the way a person would. Order and ids are kept."""
    places = places if places is not None else places_of(inp.claims, names, find)
    memo: dict[str, Reading] = {}  # a thread's claims often share their words: each text is read once
    readings: list[Reading | None] = []
    for c, (_, community) in zip(inp.claims, places, strict=True):
        if community is None:
            readings.append(None)
            continue
        if c.quote not in memo:
            memo[c.quote] = read(c.quote, words)
        readings.append(memo[c.quote])
    keys = [
        (product or c.product_mention.casefold(), c.criterion_key)
        for c, (product, _) in zip(inp.claims, places, strict=True)
    ]
    complainers: dict[tuple[str, str | None], set[str]] = defaultdict(set)
    for c, reading, key in zip(inp.claims, readings, keys, strict=True):
        if _complains(c, reading):
            complainers[key].add(c.source_id)
    out: list[Claim] = []
    moved = [0, 0, 0, 0]
    for c, reading, key in zip(inp.claims, readings, keys, strict=True):
        if reading is None:
            out.append(c)
            continue
        done = with_reading(c, reading, backed=len(complainers[key]) >= words.backed_min_sources, words=words)
        out.append(done.claim)
        for at, flag in enumerate((done.turned, done.doubted, done.sarcastic, done.vague_complaint)):
            moved[at] += flag
    return out, Counts(sum(r is not None for r in readings), *moved)


@dataclass(frozen=True)
class _View:
    """A community's view before any contract is built: only a labelled comparison's views become models."""

    community: str
    stance: Stance
    claims: tuple[Claim, ...]

    def model(self) -> CommunityView:
        ids = list(dict.fromkeys(c.id for c in self.claims))
        return CommunityView(
            community=self.community, stance=self.stance, mentions=len(self.claims), claim_ids=ids[:MAX_VIEW_CLAIMS]
        )


def _view(community: str, claims: Sequence[Claim], lean: float) -> _View:
    total = sum(c.weight for c in claims)
    mean = sum(c.weight * _SIGN[c.polarity] for c in claims) / total if total > 0 else 0.0
    stance: Stance = "mixed"
    if mean >= lean:
        stance = "positive"
    elif mean <= -lean:
        stance = "negative"
    return _View(community, stance, tuple(claims))


def _views(by_community: dict[str, list[Claim]], words: ReadingWords) -> list[_View]:
    return [_view(name, said, words.lean) for name, said in sorted(by_community.items())][:MAX_COMMUNITIES]


def _label_of(views: Sequence[_View], words: ReadingWords) -> CommunityLabel | None:
    """single_source, consistent or split for one product and criterion; None when there is too little."""
    mentions = sum(len(v.claims) for v in views)
    if mentions < words.min_mentions:
        return None
    if len(views) == 1:
        return "single_source"
    if len(views) < words.min_communities:
        return None
    return "split" if {"positive", "negative"} <= {v.stance for v in views} else "consistent"


def compare_one(
    criterion_key: str | None, by_community: dict[str, list[Claim]], words: ReadingWords
) -> CommunityComparison | None:
    """One product and criterion: single_source, consistent, split, or None when there is too little to compare."""
    views = _views(by_community, words)
    label = _label_of(views, words)
    if label is None:
        return None
    return CommunityComparison(criterion_key=criterion_key, label=label, views=[v.model() for v in views])


def _criterion(key: str | None) -> str:
    return "general opinion" if key is None else key.replace("_", " ")


def _note(label: CommunityLabel, communities: list[str], criteria: list[CommunityComparison]) -> str:
    if label == "single_source":
        text = f"Only one community ({communities[0]}) talked about it, so we are a step less sure."
    elif label == "split":
        split = next(c for c in criteria if c.label == "split")
        liked = ", ".join(v.community for v in split.views if v.stance == "positive")
        disliked = ", ".join(v.community for v in split.views if v.stance == "negative")
        text = (
            f"Communities disagree on {_criterion(split.criterion_key)}: people in {liked} like it, "
            f"but people in {disliked} do not."
        )
    else:
        text = f"{len(communities)} communities agree about it."
    return text if len(text) <= NOTE_CHARS else text[: NOTE_CHARS - 3].rstrip() + "..."


def _order(item: tuple[str | None, object]) -> tuple[int, str]:
    return (0, "") if item[0] is None else (1, item[0])


def _product_label(
    mentions: dict[str, int], labels: Sequence[CommunityLabel], words: ReadingWords
) -> CommunityLabel | None:
    if len(mentions) == 1:
        return "single_source" if sum(mentions.values()) >= words.min_mentions else None
    if "split" in labels:
        return "split"
    return "consistent" if "consistent" in labels else None


def compare(
    inp: VerifyInput,
    claims: Sequence[Claim],
    names: dict[str, str],
    words: ReadingWords,
    find: Callable[[str], str | None],
    places: Sequence[Place] | None = None,
) -> list[CommunitySignal]:
    """Each matched product's signal, in the match's order; none for a product no community compared or spoke about.
    Only the criteria verify was asked for count, and general opinion (None)."""
    places = places if places is not None else places_of(claims, names, find)
    asked: set[str | None] = {*inp.criterion_keys, None}
    grouped: dict[str, dict[str | None, dict[str, list[Claim]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list))
    )
    for c, (found_id, community) in zip(claims, places, strict=True):
        if found_id is not None and community is not None and c.criterion_key in asked:
            grouped[found_id][c.criterion_key][community].append(c)
    signals: list[CommunitySignal] = []
    for product in inp.match.products:
        by_key = grouped.get(product.id)
        if not by_key:
            continue
        mentions: dict[str, int] = defaultdict(int)
        for by_name in by_key.values():
            for name, said in by_name.items():
                mentions[name] += len(said)
        labelled = []
        for key, by_name in sorted(by_key.items(), key=_order):
            views = _views(by_name, words)
            label = _label_of(views, words)
            if label is not None:
                labelled.append((key, label, views))
        labelled = labelled[:MAX_CRITERIA]
        product_label = _product_label(mentions, [label for _, label, _ in labelled], words)
        if product_label is None:
            continue  # nothing labelled: no model is built
        criteria = [
            CommunityComparison(criterion_key=key, label=label, views=[v.model() for v in views])
            for key, label, views in labelled
        ]
        communities = sorted(mentions)
        signals.append(
            CommunitySignal(
                product_id=product.id,
                label=product_label,
                communities=communities[:MAX_COMMUNITIES],
                note=_note(product_label, communities, criteria),
                criteria=criteria,
            )
        )
    return signals


def read_communities(
    inp: VerifyInput, table: TrustTable, words: ReadingWords | None = None
) -> tuple[list[Claim], list[CommunitySignal]]:
    """The input's claims, with its community claims read the way a person would (in order, each a validated Claim),
    and each product's community signal. No new VerifyInput is built: verify combines these claims.

    Never stops verify (build rule 9): if anything here fails, the claims come back as they were, with no signals."""
    try:
        words = words if words is not None else load_words()
        names = community_names(inp, table)
        if not names:
            return list(inp.claims), []
        find = product_finder(inp)
        places = places_of(inp.claims, names, find)
        claims, counts = reread(inp, names, words, find, places)
        signals = compare(inp, claims, names, words, find, places)
    except Exception as exc:  # the type only, never its text
        log.warning("verify: community reading failed (%s); claims are left as they are", type(exc).__name__)
        return list(inp.claims), []
    if counts.turned or counts.doubted or counts.sarcastic or counts.vague_complaints:
        log.info(
            "verify: community reading turned %d, doubted %d, found sarcasm in %d and %d vague complaints, of %d "
            "community claims",
            counts.turned,
            counts.doubted,
            counts.sarcastic,
            counts.vague_complaints,
            counts.community_claims,
        )
    return claims, signals


__all__ = ["Counts", "community_names", "compare", "compare_one", "places_of", "read_communities", "reread"]
