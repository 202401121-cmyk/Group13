"""Promotional comment risk (US-36, S6-17; D-109 as changed by D-110): flagged comments count for less, never deleted.

Every community comment a claim quotes (a Reddit thread's post or comment, or a YouTube video's viewer comment) gets a
risk p from 0 to 1, and its near-copies among all the search's community comments are counted (n, itself included).
A claim quoted from it keeps its weight times

    max(min_weight, (1 - 0.5 p') / sqrt(n))

and no comment ever drops to nothing. Nothing is deleted, and Claim.weight carries the weight to
verify. Verify counts one site once: it takes a site's values by their (unweighted) median and multiplies the site's
weight by the mean of its claims' weights. So within one subreddit, pasted copies don't add votes; their lower weights
only lower that site's factor (ml/MODELS.md card 7 has a note for verify's owner).

p comes from the model in config/promo_risk_model.json when the ship gate let it ship. p' is p moved from the
calibration's prevalence (about half the YouTube comments it was fitted on were promotional) to weight_prior
(config/promo.yaml, 5%), and 0 for a comment longer than the model's training range (S6-17 review H1). The label keeps
p and the threshold: a comment at the threshold or above is labelled "may be promotional", with its reason, on its
Verdict. Since 1.15.0 (S6-25) a claim quoted from it carries the label and its first reason as a key (Claim.promotional
and promotional_reason: "links", "repeated_text" or "promotional_wording"), so the result and the evidence show it.

When the file is missing or broken, the model needs the sentence embeddings and the memory embedder isn't loaded,
scoring fails, or the time share runs out, the US-13 rules give p instead: 1 for a comment with a link, a near-copy or
a promotional phrase, else 0 (build rule 9). Before scoring, in memory only: YouTube's "a link" (research replaces each
link so) reads as a link again, and a rating such as "9.0/10" reads as "9.0 out of 10", not a link. Comment text is
scored in memory only and never stored or logged (D-53, D-70): the log gets counts.
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, Protocol

from rapidfuzz import fuzz

from app.contracts import Claim, DataClass, PromotionalReason, Source, SourceType
from app.research.dedupe import split_merged
from app.research.youtube import COMMENT_SEPARATOR, COMMENTS_HEADING

from .features import link_count, normalise, phrase_count, rules_flag
from .model import ModelUnavailable, PromoModel, logit, read_model, sigmoid
from .settings import CONFIG_DIR, PromoSettings, load_promo_settings

log = logging.getLogger(__name__)

LABEL = "may be promotional"
Method = Literal["model", "rules"]
LINK_PLACEHOLDER = re.compile(r"\ba link\b")  # what app/research/youtube.py writes for each link in a comment
LINK_STANDIN = "https://link.invalid/x"  # reads as one link to US-13's pattern, and to the model as its link token
RATING = re.compile(r"(?<![\w./])(\d+(?:\.\d+)?)/(\d+)(?![\w/]|\.\w)")  # "9.0/10.": a rating, not a link
# Between two looks at the clock, rows of the similarity matrix are done until about this many characters of all the
# comments are compared: all 200 rows of 200 short comments at once, but 5 rows at a time of 1,000 long ones.
NEAR_CHUNK_CHARS = 10_000_000
FEW_PAIRS = 5_000  # below this many pairs in a chunk, one thread is faster than starting more (L5)


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class Verdict:
    """One comment's risk. Never its text."""

    p: float  # the label's p: the model's calibrated probability, or the rules' 0 or 1
    copies: int  # n: near-copies in this search, itself included
    weight: float
    flagged: bool
    reasons: tuple[str, ...]
    method: Method
    weight_p: float  # p', the p the weight used (H1)

    @property
    def label(self) -> str | None:
        return LABEL if self.flagged else None


def weight_for(p: float, copies: int, min_weight: float) -> float:
    """max(min_weight, (1 - 0.5 p) / sqrt(n)) (S6-17 DECIDED 8)."""
    return max(min_weight, (1.0 - 0.5 * p) / math.sqrt(max(copies, 1)))


def prior_shift(p: float, from_prevalence: float, to_prevalence: float) -> float:
    """p moved from one prevalence to another: sigmoid(logit p + logit(to) - logit(from)). 0 and 1 stay as they are."""
    if p <= 0.0 or p >= 1.0:
        return p
    return sigmoid(logit(p) + logit(to_prevalence) - logit(from_prevalence))


def weight_p(p: float, text: str, model: PromoModel, settings: PromoSettings) -> float:
    """The model's p as the weight reads it (H1): 0 past the training range, else moved to weight_prior."""
    longest = model.length_p99
    if settings.length_guard and longest is not None and len(text.strip()) > longest:
        return 0.0
    prevalence = model.calibration_prevalence
    if settings.weight_prior is None or prevalence is None:
        return p
    return prior_shift(p, prevalence, settings.weight_prior)


def as_read(text: str, youtube: bool) -> str:
    """The comment as scoring reads it, in memory only: YouTube's "a link" is a link again; a rating isn't one."""
    if youtube:
        text = LINK_PLACEHOLDER.sub(LINK_STANDIN, text)
    return RATING.sub(r"\1 out of \2", text)


LINK_REASON = "it has a link"
COPIES_REASON = "the same words appear {} times in this search"


def _reasons(text: str, copies: int, phrases: Sequence[str], method: Method) -> tuple[str, ...]:
    """Plain words for why a comment is flagged. The model's own reason comes last, when nothing simpler explains it."""
    found = []
    if link_count(text):
        found.append(LINK_REASON)
    if copies > 1:
        found.append(COPIES_REASON.format(copies))
    if phrase_count(text, phrases):
        found.append("it uses sales words")
    if not found and method == "model":
        found.append("its wording reads like an ad")
    return tuple(found)


def promotional_reason(verdict: Verdict) -> PromotionalReason | None:
    """The contract's key for a flagged comment's first reason, in _reasons' order: a link, then near-copies, then
    sales words or the model's ad wording. None when it isn't flagged."""
    if not verdict.flagged:
        return None
    first = verdict.reasons[0] if verdict.reasons else ""
    if first == LINK_REASON:
        return "links"
    if first.startswith(COPIES_REASON.partition("{")[0]):
        return "repeated_text"
    return "promotional_wording"


def _long_enough(normalised: str, settings: PromoSettings) -> bool:
    """M3: only a text this long can be a near-copy: "sony wh-1000xm5" and "sony wh-1000xm4" are two answers."""
    return len(normalised) >= settings.near_copy_min_chars or len(normalised.split()) >= settings.near_copy_min_words


def near_copies(
    quoted: Sequence[str],
    among: Sequence[str],
    itself: Sequence[int | None],
    settings: PromoSettings,
    deadline: float,
    clock: Callable[[], float],
) -> tuple[list[float], list[float], list[int]]:
    """For each quoted (normalised) text: its highest similarity to another text among all (the model's feature), the
    same over texts long enough to be copies (the rules' duplicate), and n, its copies among all, itself included.
    `itself[i]` is quoted text i's own place in `among`. Done in chunks; past the deadline, a text not reached yet is
    taken as alone (0, 0, 1), never as a copy."""
    import numpy as np
    from rapidfuzz import process

    best = [0.0] * len(quoted)
    best_long = [0.0] * len(quoted)
    copies = [1] * len(quoted)
    if not quoted or len(among) < 2:
        return best, best_long, copies
    eligible = np.array([bool(t) and _long_enough(t, settings) for t in among])
    blank = np.array([not t for t in among])
    chunk = max(1, NEAR_CHUNK_CHARS // max(1, sum(len(t) for t in among)))
    for start in range(0, len(quoted), chunk):
        if clock() > deadline:
            log.info("promo: near-copies found for %d of %d quoted comments in time", start, len(quoted))
            break
        rows = list(quoted[start : start + chunk])
        workers = 1 if len(rows) * len(among) < FEW_PAIRS else -1
        matrix = process.cdist(rows, among, scorer=fuzz.ratio, dtype=np.float64, workers=workers) / 100.0
        matrix[:, blank] = 0.0  # a blank is never a copy (an empty row scores 0 against every text already)
        own = [(offset, itself[start + offset]) for offset in range(len(rows))]
        for offset, place in own:
            if place is not None:
                matrix[offset, place] = 0.0
        long_rows = np.array([_long_enough(row, settings) for row in rows])
        masked = matrix * eligible[None, :] * long_rows[:, None]
        best[start : start + len(rows)] = matrix.max(axis=1).tolist()
        best_long[start : start + len(rows)] = masked.max(axis=1).tolist()
        copies[start : start + len(rows)] = (1 + (masked >= settings.near_duplicate_at).sum(axis=1)).tolist()
    return best, best_long, copies


def score_comments(
    texts: Sequence[str],
    settings: PromoSettings,
    model: PromoModel | None,
    embedder: Embedder | None = None,
    clock: Callable[[], float] = time.monotonic,
    among: Sequence[str] | None = None,
    itself: Sequence[int | None] | None = None,
    budget_s: float | None = None,
) -> list[Verdict]:
    """Each text's verdict, in order. Near-copies are counted among `among` (every community comment in the search;
    by default the texts themselves). Everything, near-copies included, stays within the time share (or `budget_s`,
    when smaller); the model scores what it can in time, and the rules the rest."""
    share = settings.time_share_s if budget_s is None else min(settings.time_share_s, budget_s)
    deadline = clock() + share
    normalised = [normalise(t) for t in texts]
    if among is None:
        others, places = normalised, list(range(len(texts))) if itself is None else itself
    else:
        others, places = [normalise(t) for t in among], itself if itself is not None else [None] * len(texts)
    near, near_long, copies = near_copies(normalised, others, places, settings, deadline, clock)
    usable = model if model is not None and (embedder is not None or not model.uses_embedding) else None
    if model is not None and usable is None:
        log.info("promo: the embedder isn't loaded, so the US-13 rules score these comments")
    probabilities: list[float | None] = [None] * len(texts)
    if usable is not None:
        try:
            vectors: Sequence[Sequence[float] | None] = (
                embedder.embed(list(texts)) if usable.uses_embedding and embedder is not None else [None] * len(texts)
            )
            for i, (text, vector) in enumerate(zip(texts, vectors, strict=True)):
                if i >= settings.max_comments or clock() > deadline:
                    log.info(
                        "promo: %d of %d comments scored by the model in time; the rules scored the rest", i, len(texts)
                    )
                    break
                probabilities[i] = usable.probability(text, near[i], vector, normalised[i])
        except Exception as exc:  # a broken file or embedder must not stop the search (build rule 9)
            log.warning("promo: the model failed (%s); the US-13 rules score these comments", type(exc).__name__)
            probabilities = [None] * len(texts)
    rule_phrases = tuple(settings.promo_phrases)
    out = []
    for text, score, near_score, n in zip(texts, probabilities, near_long, copies, strict=True):
        method: Method
        if score is not None and usable is not None:
            p, flagged, method, phrases = score, score >= usable.threshold, "model", usable.phrases
            moved = weight_p(score, text, usable, settings)
        else:
            hit = rules_flag(text, near_score, rule_phrases, settings.near_duplicate_at)
            p, flagged, method, phrases = (1.0 if hit else 0.0), hit, "rules", rule_phrases
            moved = p
        reasons = _reasons(text, n, phrases, method) if flagged else ()
        out.append(Verdict(p, n, weight_for(moved, n, settings.min_weight), flagged, reasons, method, moved))
    return out


# --- comments in sources ---------------------------------------------------------------------------------------------


def community_parts(source: Source) -> list[str]:
    """The community comments a source holds: a Reddit thread's post and comments; a YouTube video's viewer comments
    (its title and description are the channel's, not a viewer's). None for any other source."""
    if source.type is SourceType.REDDIT:
        body, _ = split_merged(source.text)  # "Same topic" lines are ours, not the poster's links
        return [body, *(comment.text for comment in source.comments)]
    if source.type is SourceType.YOUTUBE and source.data_class == DataClass.REDDIT:
        _, heading, rest = source.text.partition(f"\n\n{COMMENTS_HEADING}\n\n")
        return rest.split(f"\n\n{COMMENT_SEPARATOR}\n\n") if heading else []
    return []


def part_of(quote: str, parts: Sequence[str]) -> int | None:
    """Which part holds the quote, matched as extract matched it: any case, any white space. The first one."""
    words = quote.split()
    if not words:
        return None
    wanted = " ".join(words).casefold()
    for index, part in enumerate(parts):
        if wanted in " ".join(part.split()).casefold():
            return index
    return None


# --- the model file and the embedder ---------------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _cached_model(path: str, mtime_ns: int, size: int, sha256: str | None) -> PromoModel | None:
    try:
        return read_model(Path(path), sha256)
    except ModelUnavailable as exc:
        log.info("promo: the model is not used (%s); the US-13 rules score comments", exc.reason)
        return None


def current_model(settings: PromoSettings, config_dir: Path = CONFIG_DIR) -> PromoModel | None:
    """The shipped model, read once per file version. None (the rules) when it is missing, not pinned one, or broken."""
    path = config_dir / settings.model_file
    try:
        stat = path.stat()
    except OSError:
        log.info("promo: there is no model file; the US-13 rules score comments")
        return None
    return _cached_model(str(path), stat.st_mtime_ns, stat.st_size, settings.model_sha256)


def loaded_embedder() -> Embedder | None:
    """The sentence embedder memory has already loaded (US-06), or None. Never starts a load of its own."""
    from app.memory.embedder import shared_embedder
    from app.memory.settings import load_memory_settings

    settings = load_memory_settings()
    return shared_embedder(settings).ready() if settings.enabled else None


# --- the one place claims are weighted -------------------------------------------------------------------------------


def weigh_claims(
    claims: Sequence[Claim],
    sources: Sequence[Source],
    settings: PromoSettings | None = None,
    model: PromoModel | Literal["current"] | None = "current",
    embedder: Embedder | Literal["loaded"] | None = "loaded",
    clock: Callable[[], float] = time.monotonic,
    budget_s: float | None = None,
) -> list[Claim]:
    """The claims, each quoted from a community comment with its weight times that comment's (S6-17 DECIDED 8), and
    labelled promotional with its reason when that comment is flagged (S6-25), whether or not its weight dropped.
    Every claim stays. Only the comments some claim quotes are scored, once each; their near-copies are counted among
    all the search's community comments. `budget_s` is the time the search can spare (H2): at 0 or less, nothing is
    scored and the claims come back as they were."""
    settings = settings if settings is not None else load_promo_settings()
    if budget_s is not None and budget_s <= 0:
        log.info("promo: no time left in the search, so no comment was scored")
        return list(claims)
    by_source = {s.id: community_parts(s) for s in sources}  # as written, which is what claims quote
    youtube = {s.id for s in sources if s.type is SourceType.YOUTUBE}
    among: list[str] = []  # as scoring reads them
    where: dict[tuple[str, int], int] = {}
    for source_id, parts in by_source.items():
        for index, text in enumerate(parts):
            where[(source_id, index)] = len(among)
            among.append(as_read(text, source_id in youtube))
    quoted_at: dict[str, int | None] = {}
    for claim in claims:
        found = part_of(claim.quote, by_source.get(claim.source_id, []))
        quoted_at[claim.id] = where[(claim.source_id, found)] if found is not None else None
    places = sorted({place for place in quoted_at.values() if place is not None})
    if not places:
        return list(claims)
    if isinstance(model, str):
        model = current_model(settings)
    if isinstance(embedder, str):
        embedder = loaded_embedder() if model is not None and model.uses_embedding else None
    verdicts = score_comments(
        [among[i] for i in places], settings, model, embedder, clock, among=among, itself=places, budget_s=budget_s
    )
    verdict_at = dict(zip(places, verdicts, strict=True))
    out = []
    lowered = labelled = 0
    for claim in claims:
        place = quoted_at[claim.id]
        verdict = verdict_at[place] if place is not None else None
        if verdict is None or verdict.weight >= 1.0:
            out.append(claim)
            continue
        lowered += 1
        changes: dict[str, object] = {"weight": claim.weight * verdict.weight}
        # Labelled where its weight is lowered and its comment is flagged (D-112): "down-weighted and labelled". A
        # flagged comment whose weight stays whole (one past the model's training range, H1) is not labelled.
        if verdict.flagged:
            labelled += 1
            changes.update(promotional=True, promotional_reason=promotional_reason(verdict))
        out.append(Claim.model_validate({**claim.model_dump(), **changes}))
    methods = Counter(v.method for v in verdicts)
    log.info(
        "promo: %d quoted community comments of %d (%s), %d labelled %r, %d claims down-weighted, %d of them labelled",
        len(verdicts),
        len(among),
        ", ".join(f"{m} {n}" for m, n in sorted(methods.items())),
        sum(1 for v in verdicts if v.flagged),
        LABEL,
        lowered,
        labelled,
    )
    return out
