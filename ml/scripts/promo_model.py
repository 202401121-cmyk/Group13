"""Scores comments with an exported promotional-risk model (US-36, S6-17 DECIDED 7), in plain Python.

The model file is plain JSON, never a pickle: vocabularies with idf and coefficients, the dense features' scaling and
coefficients, the embedding coefficients when the model uses them, the calibration and the threshold. The app's
backend/app/promo/model.py is a copy of this logic; the made-up check sentences in the file hold the probabilities
computed here, and both sides' tests hold them to it.

A member's score is its intercept plus the dot product of its coefficients with:
- word 1-2-gram and character 3-5-gram TF-IDF of the normalised text: 1 + ln(count), times idf, then each block
  scaled to length 1 (scikit-learn's sublinear TF-IDF with l2 norm);
- the dense features, each less its mean and over its scale;
- the 384-dimension sentence embedding, when the member uses one.
One member: its score is the model's. Two: each member's calibrated probability is averaged, and the model's score is
that average's log-odds. The probability is then 1 / (1 + exp(-(a x score + b))) (Platt), and a comment is flagged at
the threshold or above.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from promo_features import char_grams, dense_features, normalise, word_grams

FORMAT = "shopsense-promo-risk/1"

# An export rule: the repository never writes an AI tool's name in any file. Its pre-push guard refuses six names
# (in the team's local hooks: whole words, any case, letters and digits on neither side). A vocabulary term holding one
# is dropped from the exported model, never escaped or encoded. The names are not written here either: these are the
# SHA-256 of each name in lower case, and a term's words are compared by their hashes. A text without a dropped term
# scores exactly as before; one with it loses that term's part of its TF-IDF.
BANNED_WORD_HASHES = frozenset(
    {
        "c857d09db23e6822e3600bc06ad8d58f92ed62bc8efd81c753f77048662cb97d",
        "c70eca6b0f88f44d81a41311647e50fda1ac454ec04ffd442b0eb4743a993131",
        "2f9cb7cda5222087ae8774bc7a30bd0ac7de094e8aa354059072eece2217bbf8",
        "60965168ce762e949600281ba6d01fee136e5b6e8257b1f216f9025ed324474c",
        "3ea125d0bff386e6754b3782b300016fc79a9cf8f8669c0a5c3db64467ddb681",
        "7cdbc9084feb6ac0aa4c3d310416ec3b95de1aa8454cae6ca6f228c233a5582c",
    }
)
_NOT_ALNUM = re.compile(r"[^A-Za-z0-9]+")


def is_banned(text: str, banned: frozenset[str] = BANNED_WORD_HASHES) -> bool:
    """Does any whole word of the text (a run of ASCII letters and digits, any case) hash to a banned name?"""
    return any(
        hashlib.sha256(word.lower().encode("utf-8")).hexdigest() in banned for word in _NOT_ALNUM.split(text) if word
    )


def _strings(value: Any) -> list[str]:
    """Every string in a parsed JSON value: keys and values, at any depth."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [s for k, v in value.items() for s in (*_strings(k), *_strings(v))]
    if isinstance(value, list | tuple):
        return [s for item in value for s in _strings(item)]
    return []


def drop_banned(model: dict[str, Any], banned: frozenset[str] = BANNED_WORD_HASHES) -> list[str]:
    """Drops every TF-IDF term holding a banned word from the model, in place, and returns them. Raises ValueError when
    a banned word is anywhere else in the model (a phrase, a check sentence, a licence): those are never dropped."""
    dropped: list[str] = []
    for member in model["members"]:
        for block in ("word", "char"):
            table = member.get(block)
            if table is None:
                continue
            gone = sorted(term for term in table if is_banned(term, banned))
            for term in gone:
                del table[term]
            dropped += gone
    left = [s for s in _strings(model) if is_banned(s, banned)]
    if left:
        raise ValueError(f"{len(left)} string(s) outside the vocabulary hold a banned word")
    return dropped


_EPS = 1e-12


def sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def logit(p: float) -> float:
    p = min(max(p, _EPS), 1.0 - _EPS)
    return math.log(p / (1.0 - p))


def tfidf_dot(grams: Sequence[str], table: Mapping[str, Sequence[float]]) -> float:
    """The l2-normalised sublinear TF-IDF of these grams, dotted with the table's coefficients ([idf, coef] a term)."""
    counts = Counter(grams)
    products: list[float] = []
    squares: list[float] = []
    for gram in counts.keys() & table.keys():
        idf, coef = table[gram]
        weight = (1.0 + math.log(counts[gram])) * idf
        squares.append(weight * weight)
        products.append(weight * coef)
    norm = math.sqrt(math.fsum(squares))  # fsum: exact, so the order of the terms can never change a score
    return math.fsum(products) / norm if norm else 0.0


def member_score(
    member: Mapping[str, Any], text: str, dense: Sequence[float], embedding: Sequence[float] | None
) -> float:
    total = float(member["intercept"])
    norm = normalise(text)
    if member.get("word") is not None:
        total += tfidf_dot(word_grams(norm), member["word"])
    if member.get("char") is not None:
        total += tfidf_dot(char_grams(norm), member["char"])
    block = member["dense"]
    for value, mean, scale, coef in zip(dense, block["mean"], block["scale"], block["coef"], strict=True):
        total += (value - float(mean)) / float(scale) * float(coef)
    if member.get("embedding") is not None:
        if embedding is None:
            raise ValueError("this model needs the sentence embedding")
        total += sum(float(c) * float(v) for c, v in zip(member["embedding"], embedding, strict=True))
    return total


def uses_embedding(model: Mapping[str, Any]) -> bool:
    return any(member.get("embedding") is not None for member in model["members"])


def probability(
    model: Mapping[str, Any], text: str, near_duplicate: float, embedding: Sequence[float] | None = None
) -> float:
    dense = dense_features(text, near_duplicate, model["phrases"])
    members = model["members"]
    if len(members) == 1:
        score = member_score(members[0], text, dense, embedding)
    else:
        calibrated = [
            sigmoid(float(m["platt"][0]) * member_score(m, text, dense, embedding) + float(m["platt"][1]))
            for m in members
        ]
        score = logit(sum(calibrated) / len(calibrated))
    a, b = model["calibration"]["a"], model["calibration"]["b"]
    return sigmoid(float(a) * score + float(b))


def probabilities(
    model: Mapping[str, Any],
    texts: Sequence[str],
    near_duplicates: Sequence[float],
    embed: Callable[[Sequence[str]], Sequence[Sequence[float]]] | None = None,
) -> list[float]:
    vectors: Sequence[Sequence[float] | None] = (
        embed(texts) if uses_embedding(model) and embed is not None else [None] * len(texts)
    )
    return [probability(model, t, d, v) for t, d, v in zip(texts, near_duplicates, vectors, strict=True)]
