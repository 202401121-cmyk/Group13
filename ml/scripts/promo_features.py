"""The promotional-comment features (US-36, S6-17), in plain Python, so the app can compute exactly the same ones.

backend/app/promo/features.py is a copy of this file's logic (the backend never imports from ml/). The exported model
(backend/config/promo_risk_model.json) carries made-up check sentences with the values computed here, and the backend's
tests prove its copy gives the same values, so the two can never drift apart unnoticed.

- A link is US-13's own pattern (backend/app/research/reddit/quality.py, _LINK). In the text the model reads, each
  link becomes one token, so the model learns "has a link", never one site.
- Near-duplicates: rapidfuzz's ratio on the normalised text, within one set of comments (a video here, one search in
  the app). A comment's score is its highest similarity to any other; at NEAR_DUPLICATE_AT or more two comments are
  copies, and copies chain into one cluster.
- Promotional phrases come from backend/config/promo.yaml, fixed before any testing (S6-17 DECIDED 5).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache
from itertools import pairwise

from rapidfuzz import fuzz

LINK = re.compile(r"https?://\S+|\b[\w-]+(?:\.[\w-]+)+/\S*")  # US-13's link pattern, exactly
LINK_TOKEN = "linktoken"
NEAR_DUPLICATE_AT = 0.9
WORD_GRAMS = (1, 2)
CHAR_GRAMS = (3, 5)
DENSE_NAMES = ("link_count", "near_duplicate", "length", "capital_ratio", "promo_phrases")
_SPACE = re.compile(r"\s+")
_WORD = re.compile(r"(?u)\b\w\w+\b")  # scikit-learn's default token pattern
_NOT_WORD = re.compile(r"[^\w\s]|_")  # what str.isalnum() and str.isspace() both refuse


def normalise(text: str) -> str:
    """NFKC, case-folded, each link one token, white space collapsed."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return _SPACE.sub(" ", LINK.sub(f" {LINK_TOKEN} ", folded)).strip()


def link_count(text: str) -> int:
    return len(LINK.findall(text))


def capital_ratio(text: str) -> float:
    """Upper-case letters over all letters (a Roman numeral such as "Ⅳ" is upper case but no letter)."""
    letters = list(filter(str.isalpha, text))
    return sum(map(str.isupper, letters)) / len(letters) if letters else 0.0


def length_feature(text: str) -> float:
    return math.log1p(len(text.strip()))


def _phrase_text(text: str) -> str:
    """The words only: links out, punctuation as spaces, so "check-out" and "check out" read the same."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    kept = _NOT_WORD.sub(" ", LINK.sub(" ", folded))
    return f" {_SPACE.sub(' ', kept).strip()} "


@lru_cache(maxsize=16)
def _phrase_keys(phrases: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(key for phrase in phrases if (key := _phrase_text(phrase)).strip())


def phrase_count(text: str, phrases: Sequence[str]) -> int:
    """How many of the phrases appear as whole words."""
    words = _phrase_text(text)
    return sum(1 for key in _phrase_keys(tuple(phrases)) if key in words)


def word_grams(normalised: str) -> list[str]:
    tokens = _WORD.findall(normalised)
    grams = list(tokens)
    grams += [f"{a} {b}" for a, b in pairwise(tokens)]
    return grams


def char_grams(normalised: str) -> list[str]:
    """scikit-learn's "char" analyzer on the normalised text: every 3- to 5-character slice."""
    low, high = CHAR_GRAMS
    grams: list[str] = []
    for n in range(low, min(high + 1, len(normalised) + 1)):
        grams += [normalised[i : i + n] for i in range(len(normalised) - n + 1)]
    return grams


def similarity(left: str, right: str) -> float:
    """rapidfuzz's ratio over 100 for two normalised texts. 0 when either is empty: two blanks are not copies."""
    if not left or not right:
        return 0.0
    return float(fuzz.ratio(left, right)) / 100.0


def near_duplicates(normalised: Sequence[str], at: float = NEAR_DUPLICATE_AT) -> tuple[list[float], list[int]]:
    """Each text's highest similarity to another in the set, and the size of its cluster of copies (1 when alone).
    Every pair's similarity() in one rapidfuzz call: the same numbers as a loop over the pairs, much faster."""
    import numpy as np
    from rapidfuzz import process

    count = len(normalised)
    if count < 2:
        return [0.0] * count, [1] * count
    matrix = process.cdist(normalised, normalised, scorer=fuzz.ratio, dtype=np.float64, workers=-1) / 100.0
    empty = [i for i, text in enumerate(normalised) if not text]
    matrix[empty, :] = 0.0
    matrix[:, empty] = 0.0
    np.fill_diagonal(matrix, 0.0)
    parent = list(range(count))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in zip(*np.nonzero(np.triu(matrix >= at)), strict=True):
        parent[root(int(i))] = root(int(j))
    roots = [root(i) for i in range(count)]
    counts = Counter(roots)
    return [float(x) for x in matrix.max(axis=1)], [counts[r] for r in roots]


def dense_features(text: str, near_duplicate: float, phrases: Sequence[str]) -> list[float]:
    """In DENSE_NAMES order."""
    return [
        float(link_count(text)),
        near_duplicate,
        length_feature(text),
        capital_ratio(text),
        float(phrase_count(text, phrases)),
    ]


def rules_flag(text: str, near_duplicate: float, phrases: Sequence[str], at: float = NEAR_DUPLICATE_AT) -> bool:
    """US-13's simple rules, the baseline (DECIDED 5, fixed before testing): a link, a near-duplicate, or a
    promotional phrase. Any one flags the comment."""
    return link_count(text) > 0 or near_duplicate >= at or phrase_count(text, phrases) > 0
