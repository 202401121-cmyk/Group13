"""Reading community text the way a person would (US-42, S6-20). Plain code: rules here, words in config.

The words are in config/community_reading.yaml; a bad or missing file logs a warning and leaves every list empty, so
nothing is changed and the search goes on (build rule 9).

- Idioms first: whole phrases such as "couldn't be better" (praise), "don't buy" (a warning) or "not only" (nothing)
  are read as one phrase that no negation turns.
- Negation: a negator ("not", "never", "far from", any word ending in "n't") turns the next sentiment word within three
  words; a weakener ("barely", "hardly") turns it at half strength. The negation ends there, at punctuation (a dash
  included) or at a phrase end ("but", "however", "and"), so "not great, but fine" turns "great" only.
- Sarcasm: a clearly sarcastic marker ("yeah right", "sure, if you say so") is found in the text.
- Concrete failure: the text names something that went wrong ("stopped working", "after 3 months").

`read()` gives one quote's reading. `with_reading()` applies it to one claim: praise whose quote holds one sentiment
phrase, which negation turns negative, becomes a complaint (and its score moves below the middle); a claim whose quote
reads the other way otherwise, sarcastic praise and a vague complaint count for less. The claim is never deleted, and
its weight is multiplied, never set.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Literal

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.contracts import Claim

log = logging.getLogger(__name__)

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "community_reading.yaml"

Polarity = Literal["positive", "negative", "neutral"]
# A phrase's kind. "fixed" sentiment is an idiom's: never turned by a negation.
Kind = Literal["positive", "negative", "fixed_positive", "fixed_negative", "neutral", "negator", "weakener", "contrast"]
Pattern = tuple[str, ...]

MAX_PHRASE_WORDS = 3
MAX_IDIOM_WORDS = 6
WILDCARD = "*"
WILDCARD_MAX = 3  # "*" in an idiom stands for one to this many words
NEGATION_WINDOW = 3  # a negation turns a sentiment word at most this many words after it
POLAR_AT = 0.5  # a reading this far from zero has a polarity; nearer, it is neutral
NEGATOR = -1.0
WEAKENER = -0.5
MIDDLE = 5.0  # the middle of the 0 to 10 score scale
WEIGHT_PLACES = 4

_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "`": "'"})
_INNER_HYPHEN = re.compile(r"(?<=\w)-(?=\w)")  # "well-made" is two words; a dash left after this stands alone
_PUNCTUATION = '.,;:!?()[]{}"…–—-'
_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)*|[" + re.escape(_PUNCTUATION) + "]")
_BREAK = frozenset(_PUNCTUATION)
_WORDS_ONLY = re.compile(r"^[a-z0-9' ]+$")
_IDIOM = re.compile(r"^[a-z0-9' *]+$")
_SENTIMENT = {"positive": 1.0, "negative": -1.0, "fixed_positive": 1.0, "fixed_negative": -1.0}
_AFTER_TIME = (
    r"\b(?:after|within|in)\s+(?:\d+|a|one|two|three|four|five|six|a few|few|a couple of)\s+"
    r"(?:day|days|week|weeks|month|months|year|years)\b"
)


def _normal(text: str) -> str:
    return _INNER_HYPHEN.sub(" ", text.translate(_APOSTROPHES).casefold())


def tokens(text: str) -> list[str]:
    """Words (with their apostrophes) and the punctuation that ends a phrase, lowercase."""
    return _TOKEN.findall(_normal(text))


def _plain_of(found: list[str]) -> str:
    """The words alone, one space apart and padded, so a phrase is found whole: " sure if you say so "."""
    return " " + " ".join(t for t in found if t not in _BREAK) + " "


def _bare(word: str) -> str:
    """A word as an idiom compares it: "couldn't" and "couldnt" are the same."""
    return word.replace("'", "")


def _alternation(phrases: Iterable[str]) -> re.Pattern[str] | None:
    """One pattern for every phrase, each found whole between the spaces of a padded plain text."""
    forms = sorted({_plain_of(tokens(p)).strip() for p in phrases}, key=len, reverse=True)
    return re.compile(r" (?:" + "|".join(re.escape(f) for f in forms) + r") ") if forms else None


def _by_first(items: Iterable[tuple[Pattern, Kind]]) -> dict[str, list[tuple[Pattern, Kind]]]:
    out: dict[str, list[tuple[Pattern, Kind]]] = {}
    for pattern, kind in items:
        out.setdefault(pattern[0], []).append((pattern, kind))
    for found in out.values():
        found.sort(key=lambda item: len(item[0]), reverse=True)
    return out


class ReadingWords(BaseModel):
    """config/community_reading.yaml. Empty lists change nothing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    negators: tuple[str, ...] = ()
    negator_suffix: str | None = None
    weakeners: tuple[str, ...] = ()
    contrast_words: tuple[str, ...] = ()
    positive_idioms: tuple[str, ...] = ()
    negative_idioms: tuple[str, ...] = ()
    neutral_idioms: tuple[str, ...] = ()
    positive_words: tuple[str, ...] = ()
    negative_words: tuple[str, ...] = ()
    sarcasm_markers: tuple[str, ...] = ()
    concrete_failures: tuple[str, ...] = ()
    failure_after_time: bool = False
    sarcasm_factor: float = Field(default=0.4, gt=0, le=1)
    vague_complaint_factor: float = Field(default=0.5, gt=0, le=1)
    negation_doubt_factor: float = Field(default=0.5, gt=0, le=1)
    min_weight: float = Field(default=0.1, gt=0, le=1)
    backed_min_sources: int = Field(default=2, ge=2)
    min_communities: int = Field(default=2, ge=2)
    min_mentions: int = Field(default=3, ge=3)
    lean: float = Field(default=0.25, gt=0, lt=1)

    @model_validator(mode="after")
    def _check(self) -> ReadingWords:
        phrases = [
            *self.negators,
            *self.weakeners,
            *self.contrast_words,
            *self.positive_words,
            *self.negative_words,
            *self.concrete_failures,
        ]
        for phrase in phrases:
            words = phrase.split()
            if not words or len(words) > MAX_PHRASE_WORDS or phrase != phrase.lower() or not _WORDS_ONLY.match(phrase):
                raise ValueError(f"{phrase!r}: one to {MAX_PHRASE_WORDS} lowercase words")
        for idiom in (*self.positive_idioms, *self.negative_idioms, *self.neutral_idioms):
            words = idiom.split()
            if not 2 <= len(words) <= MAX_IDIOM_WORDS or idiom != idiom.lower() or not _IDIOM.match(idiom):
                raise ValueError(f"{idiom!r}: an idiom is two to {MAX_IDIOM_WORDS} lowercase words or *")
            if WILDCARD in (words[0], words[-1]):
                raise ValueError(f"{idiom!r}: an idiom starts and ends with a word")
        sentiment = [*self.positive_words, *self.negative_words]
        if len(set(sentiment)) != len(sentiment):
            raise ValueError("a phrase is positive or negative, not both, and listed once")
        if any(not m or m != m.lower() for m in self.sarcasm_markers):
            raise ValueError("sarcasm markers are lowercase")
        return self

    @cached_property
    def table(self) -> dict[str, list[tuple[Pattern, Kind]]]:
        """Each phrase and its kind, by its first word, longest first. A later list wins: sentiment over modifiers."""
        kinds: list[tuple[Iterable[str], Kind]] = [
            (self.contrast_words, "contrast"),
            (self.negators, "negator"),
            (self.weakeners, "weakener"),
            (self.positive_words, "positive"),
            (self.negative_words, "negative"),
        ]
        flat = {tuple(p.split()): kind for phrases, kind in kinds for p in phrases}
        return _by_first(flat.items())

    @cached_property
    def idioms(self) -> dict[str, list[tuple[Pattern, Kind]]]:
        """Each idiom, its words compared without apostrophes, by its first word, longest first."""
        kinds: list[tuple[Iterable[str], Kind]] = [
            (self.neutral_idioms, "neutral"),
            (self.positive_idioms, "fixed_positive"),
            (self.negative_idioms, "fixed_negative"),
        ]
        flat = {tuple(_bare(w) for w in i.split()): kind for idioms, kind in kinds for i in idioms}
        return _by_first(flat.items())

    @cached_property
    def marker_pattern(self) -> re.Pattern[str] | None:
        """The sarcasm markers made of words, found whole in a padded plain text."""
        return _alternation(m for m in self.sarcasm_markers if _WORDS_ONLY.match(m))

    @cached_property
    def marker_signs(self) -> re.Pattern[str] | None:
        """The other markers ("/s", an emoji), by their own characters, never inside a word or a path."""
        signs = [re.escape(m) for m in self.sarcasm_markers if not _WORDS_ONLY.match(m)]
        return re.compile(r"(?<![\w/])(?:" + "|".join(signs) + r")(?!\w)") if signs else None

    @cached_property
    def failure_pattern(self) -> re.Pattern[str] | None:
        """The concrete failures, and a time span when the file asks for it, in one pattern."""
        listed = _alternation(self.concrete_failures)
        parts = [listed.pattern] if listed else []
        if self.failure_after_time:
            parts.append(_AFTER_TIME)
        return re.compile("|".join(parts)) if parts else None


@lru_cache(maxsize=4)
def load_words(path: Path = DEFAULT_PATH) -> ReadingWords:
    """The words, once per path. A bad or missing file: empty lists, which change nothing (build rule 9)."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return ReadingWords.model_validate(data)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        log.warning(
            "community reading: %s was not read (%s); claims are left as they are", path.name, type(exc).__name__
        )
        return ReadingWords()


@dataclass(frozen=True)
class Reading:
    """One quote, read by the rules.

    `total` sums its sentiment phrases (+1 or -1, times the negation over them); `turn` is the strongest negation that
    turned one (-1 a negator, -0.5 a weakener), None when none did; `phrases` counts the stretches between phrase ends
    that hold sentiment, so 1 means the quote says one thing."""

    total: float
    polarity: Polarity
    turn: float | None
    sarcastic: bool
    concrete_failure: bool
    phrases: int = 0


def _idiom_end(found: list[str], at: int, pattern: Pattern) -> int | None:
    """Where an idiom starting at `at` ends, or None when it is not there. "*" takes one to WILDCARD_MAX words."""
    if not pattern:
        return at
    head, rest = pattern[0], pattern[1:]
    if head == WILDCARD:
        for stop in range(at + 1, min(at + WILDCARD_MAX, len(found)) + 1):
            if found[stop - 1] in _BREAK:
                return None
            end = _idiom_end(found, stop, rest)
            if end is not None:
                return end
        return None
    if at < len(found) and _bare(found[at]) == head:
        return _idiom_end(found, at + 1, rest)
    return None


def _match_at(found: list[str], at: int, words: ReadingWords, idioms: bool) -> tuple[Kind, int] | None:
    """The kind and end of the phrase starting at `at`: an idiom first, then the longest listed phrase."""
    if idioms:
        for pattern, kind in words.idioms.get(_bare(found[at]), []):
            end = _idiom_end(found, at, pattern)
            if end is not None:
                return kind, end
    for pattern, kind in words.table.get(found[at], []):
        if tuple(found[at : at + len(pattern)]) == pattern:
            return kind, at + len(pattern)
    return None


def _items(found: list[str], words: ReadingWords, *, idioms: bool = True) -> list[Kind | None]:
    """Each phrase's kind in order; a break is "contrast", an unknown word None (a negator if it ends in n't)."""
    out: list[Kind | None] = []
    at = 0
    suffix = words.negator_suffix
    while at < len(found):
        word = found[at]
        if word in _BREAK:
            out.append("contrast")
            at += 1
            continue
        hit = _match_at(found, at, words, idioms)
        if hit is None:
            out.append("negator" if suffix and word.endswith(suffix) else None)
            at += 1
        else:
            out.append(hit[0])
            at = hit[1]
    return out


def has_negation(text: str, words: ReadingWords) -> bool:
    """Whether the text holds a negator or a weakener at all, idioms aside (for sampling the test sentences)."""
    return any(k in ("negator", "weakener") for k in _items(tokens(text), words, idioms=False))


def is_sarcastic(text: str, words: ReadingWords, plain: str | None = None) -> bool:
    plain = _plain_of(tokens(text)) if plain is None else plain
    if words.marker_pattern is not None and words.marker_pattern.search(plain):
        return True
    return words.marker_signs is not None and words.marker_signs.search(_normal(text)) is not None


def names_failure(text: str, words: ReadingWords, plain: str | None = None) -> bool:
    plain = _plain_of(tokens(text)) if plain is None else plain
    return words.failure_pattern is not None and words.failure_pattern.search(plain) is not None


def polarity_of(total: float) -> Polarity:
    if total >= POLAR_AT:
        return "positive"
    return "negative" if total <= -POLAR_AT else "neutral"


@dataclass
class _Scope:
    """The negation in force: its strength (1 is none) and how many more words it reaches."""

    strength: float = 1.0
    left: int = 0

    def end(self) -> None:
        self.strength, self.left = 1.0, 0

    def start(self, by: float) -> None:
        self.strength, self.left = self.strength * by, NEGATION_WINDOW

    def step(self) -> None:
        """One more word with no sentiment: past the window, the negation ends."""
        self.left -= 1
        if self.left == 0:
            self.end()


def read(text: str, words: ReadingWords, *, negation: bool = True, sarcasm: bool = True) -> Reading:
    """The rules' reading of one quote. `negation=False, sarcasm=False` is the plain word count, for comparison."""
    found = tokens(text)
    plain = _plain_of(found)
    total = 0.0
    turn: float | None = None
    scope = _Scope()
    phrases, counted = 0, False
    for kind in _items(found, words):
        if kind == "contrast":
            scope.end()
            counted = False
        elif kind in ("negator", "weakener") and negation:
            scope.start(NEGATOR if kind == "negator" else WEAKENER)
        elif kind in _SENTIMENT:
            strength = 1.0 if kind.startswith("fixed") else scope.strength
            total += _SENTIMENT[kind] * strength
            if strength < 0:
                turn = strength if turn is None else min(turn, strength)
            scope.end()  # a negation turns the first sentiment word it reaches, and no more
            phrases += not counted
            counted = True
        elif scope.left:
            scope.step()
    return Reading(
        total=total,
        polarity=polarity_of(total),
        turn=turn,
        sarcastic=sarcasm and is_sarcastic(text, words, plain),
        concrete_failure=names_failure(text, words, plain),
        phrases=phrases,
    )


def _turned_score(score: float, turn: float) -> float:
    """A praise score turned into a complaint's, across the middle: 8 under "not" is 2, under "barely" 3.5. One already
    at or below the middle stays."""
    if score <= MIDDLE:
        return score
    return round(MIDDLE + (score - MIDDLE) * turn, 2)


def lowered(weight: float, factor: float, floor: float) -> float:
    """A weight times a factor, never below the floor, and never raised when it was already under it. Rounded down to
    WEIGHT_PLACES places, so rounding never raises it; under the floor it is not rounded, so it never becomes 0."""
    new = max(min(floor, weight), weight * factor)
    if new < floor:
        return new
    scale = float(10**WEIGHT_PLACES)
    return max(floor, math.floor(new * scale) / scale)


@dataclass(frozen=True)
class Reread:
    """One claim after reading, and what moved it, for the eval and the log (counts only, never the words)."""

    claim: Claim
    turned: bool = False
    doubted: bool = False
    sarcastic: bool = False
    vague_complaint: bool = False


def turns_to_complaint(claim: Claim, reading: Reading) -> bool:
    """Praise whose quote says one thing, which negation turns negative: "not good for gym use" is never a
    recommendation. A quote with several phrases ("great battery, but not bright") never turns the claim."""
    return (
        reading.turn is not None
        and reading.phrases == 1
        and claim.polarity == "positive"
        and reading.polarity == "negative"
    )


def with_reading(claim: Claim, reading: Reading, *, backed: bool, words: ReadingWords) -> Reread:
    """The claim as a person would read it. `backed`: other sources make the same complaint (community.py counts).

    Negation acts one way round. Praise whose one phrase negation turns negative becomes a complaint. Any other claim
    whose quote negation reads the other way keeps its polarity and only counts for less (negation_doubt_factor): the
    rules miss much, and a lost complaint is the worse mistake. Sarcasm lowers praise only: a sarcastic complaint is
    still a complaint."""
    turned = turns_to_complaint(claim, reading)
    doubted = not turned and reading.turn is not None and {claim.polarity, reading.polarity} == {"positive", "negative"}
    sarcastic = reading.sarcastic and claim.polarity == "positive" and not turned
    vague = (turned or claim.polarity == "negative") and not (reading.concrete_failure or backed)
    factor = 1.0
    for applies, by in (
        (sarcastic, words.sarcasm_factor),
        (doubted, words.negation_doubt_factor),
        (vague, words.vague_complaint_factor),
    ):
        factor *= by if applies else 1.0
    if not (turned or factor < 1.0):
        return Reread(claim)
    data = claim.model_dump()
    if turned:
        data["polarity"] = "negative"
        if claim.score is not None:
            data["score"] = _turned_score(claim.score, reading.turn or NEGATOR)
    if factor < 1.0:
        data["weight"] = lowered(claim.weight, factor, words.min_weight)
    return Reread(Claim.model_validate(data), turned, doubted, sarcastic, vague)
