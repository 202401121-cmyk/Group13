"""The promotional-risk model file (US-36, S6-17 DECIDED 7): read, checked and scored in plain Python.

config/promo_risk_model.json is plain JSON, never a pickle, written by ml/scripts/promo_train.py only when the ship
gate passed (ml/MODELS.md card 7). Scoring is a copy of ml/scripts/promo_model.py: a member's score is its intercept
plus its coefficients times the word and character TF-IDF of the normalised text (1 + ln(count), times idf, each block
scaled to length 1), the scaled dense features, and the sentence embedding when it uses one. Two members average their
calibrated probabilities, and the model's score is that average's log-odds. The probability is
1 / (1 + exp(-(a x score + b))).

A file is used only when its SHA-256 is the one pinned in config/promo.yaml, it reads as this format with finite
numbers only, and it gives the recorded probabilities of its made-up check sentences within CHECK_TOLERANCE (a model
without embeddings must carry checks). Anything else raises ModelUnavailable, and the caller uses the US-13 rules.

For speed (200 comments within the time share), each TF-IDF table is read once into (idf squared, idf x coef) per term,
and a term seen once skips the logarithm: the same sums as tfidf_dot, which stays the plain reference.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from .features import DENSE_NAMES, char_grams, dense_features, normalise, word_grams

FORMAT = "shopsense-promo-risk/1"
CHECK_TOLERANCE = 1e-9
EMBEDDING_DIMENSIONS = 384
_EPS = 1e-12


class ModelUnavailable(Exception):
    """The model file can't be used. `reason` is plain words for the log line."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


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


Table = dict[str, tuple[float, float]]  # a term's (idf squared, idf x coef)


def fast_table(table: Mapping[str, Sequence[float]]) -> Table:
    return {term: (float(v[0]) * float(v[0]), float(v[0]) * float(v[1])) for term, v in table.items()}


def fast_dot(grams: Sequence[str], table: Table) -> float:
    """tfidf_dot's value from a fast_table: the weight is (1 + ln count) x idf, so its square and its product with
    the coefficient are that factor (squared) times the precomputed idf squared and idf x coef."""
    counts = Counter(grams)
    products: list[float] = []
    squares: list[float] = []
    for gram in counts.keys() & table.keys():
        idf2, idf_coef = table[gram]
        count = counts[gram]
        if count == 1:
            squares.append(idf2)
            products.append(idf_coef)
        else:
            factor = 1.0 + math.log(count)
            squares.append(factor * factor * idf2)
            products.append(factor * idf_coef)
    norm = math.sqrt(math.fsum(squares))
    return math.fsum(products) / norm if norm else 0.0


@dataclass(frozen=True)
class PromoModel:
    data: Mapping[str, Any]

    @property
    def threshold(self) -> float:
        return float(self.data["threshold"])

    @cached_property
    def phrases(self) -> tuple[str, ...]:
        return tuple(str(p) for p in self.data["phrases"])

    @cached_property
    def _tables(self) -> list[tuple[Table | None, Table | None]]:
        return [
            (
                fast_table(m["word"]) if m.get("word") is not None else None,
                fast_table(m["char"]) if m.get("char") is not None else None,
            )
            for m in self.data["members"]
        ]

    @property
    def calibration_prevalence(self) -> float | None:
        """The share of promotional comments in the rows Platt was fitted on: the prior inside p (H1)."""
        value = self.data.get("calibration_prevalence")
        return float(value) if value is not None else None

    @property
    def length_p99(self) -> float | None:
        """The 99th percentile of the training YouTube comments' length, in characters: past it, p is out of range."""
        value = self.data.get("length_p99")
        return float(value) if value is not None else None

    @property
    def uses_embedding(self) -> bool:
        return any(member.get("embedding") is not None for member in self.data["members"])

    def _member_score(self, at: int, norm: str, dense: Sequence[float], embedding: Sequence[float] | None) -> float:
        member = self.data["members"][at]
        word, char = self._tables[at]
        total = float(member["intercept"])
        if word is not None:
            total += fast_dot(word_grams(norm), word)
        if char is not None:
            total += fast_dot(char_grams(norm), char)
        block = member["dense"]
        for value, mean, scale, coef in zip(dense, block["mean"], block["scale"], block["coef"], strict=True):
            total += (value - float(mean)) / float(scale) * float(coef)
        if member.get("embedding") is not None:
            if embedding is None:
                raise ModelUnavailable("this model needs the sentence embedding")
            total += sum(float(c) * float(v) for c, v in zip(member["embedding"], embedding, strict=True))
        return total

    def probability(
        self, text: str, near_duplicate: float, embedding: Sequence[float] | None = None, normalised: str | None = None
    ) -> float:
        """`normalised` is normalise(text), when the caller has it already."""
        norm = normalise(text) if normalised is None else normalised
        dense = dense_features(text, near_duplicate, self.phrases)
        members = self.data["members"]
        if len(members) == 1:
            score = self._member_score(0, norm, dense, embedding)
        else:
            calibrated = [
                sigmoid(float(m["platt"][0]) * self._member_score(i, norm, dense, embedding) + float(m["platt"][1]))
                for i, m in enumerate(members)
            ]
            score = logit(sum(calibrated) / len(calibrated))
        calibration = self.data["calibration"]
        return sigmoid(float(calibration["a"]) * score + float(calibration["b"]))


def _check_shape(data: Any) -> None:
    """Raises ModelUnavailable unless the parsed file has the format's fields, of the right kinds."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ModelUnavailable("the model file is not in the expected format")
    members = data.get("members")
    calibration = data.get("calibration")
    if not isinstance(members, list) or len(members) not in (1, 2) or not isinstance(calibration, dict):
        raise ModelUnavailable("the model file has no usable members or calibration")
    for member in members:
        dense = member.get("dense") if isinstance(member, dict) else None
        if not isinstance(dense, dict) or any(len(dense.get(k) or ()) != len(DENSE_NAMES) for k in ("mean", "scale")):
            raise ModelUnavailable("a model member has no usable dense features")
        if len(dense.get("coef") or ()) != len(DENSE_NAMES) or any(float(s) == 0.0 for s in dense["scale"]):
            raise ModelUnavailable("a model member has no usable dense features")
        embedding = member.get("embedding")
        if embedding is not None and len(embedding) != EMBEDDING_DIMENSIONS:
            raise ModelUnavailable("a model member's embedding is not 384 wide")
        if len(members) == 2 and len(member.get("platt") or ()) != 2:
            raise ModelUnavailable("an averaged member has no calibration")
        float(member["intercept"])
    float(calibration["a"]), float(calibration["b"]), float(data["threshold"])
    if not isinstance(data.get("phrases"), list):
        raise ModelUnavailable("the model file has no phrase list")
    if not data.get("checks") and not any(m.get("embedding") is not None for m in members):
        raise ModelUnavailable("the model file has no check sentences")
    for key in ("calibration_prevalence", "length_p99"):
        value = data.get(key)
        if value is not None and not (isinstance(value, int | float) and float(value) > 0):
            raise ModelUnavailable(f"the model file's {key} is not a positive number")
    if data.get("calibration_prevalence") is not None and not float(data["calibration_prevalence"]) < 1:
        raise ModelUnavailable("the model file's calibration_prevalence is not below 1")


def _refuse_constant(name: str) -> float:
    """json.loads calls this for NaN, Infinity and -Infinity: a model file never holds them."""
    raise ValueError(f"a non-finite number ({name})")


def read_model(path: Path, sha256: str | None = None) -> PromoModel:
    """The model in `path`, checked. Raises ModelUnavailable when it is missing, not the pinned file (`sha256`, when
    given), broken, or fails its own checks."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise ModelUnavailable("there is no model file") from exc
    except OSError as exc:
        raise ModelUnavailable(f"the model file can't be read ({type(exc).__name__})") from exc
    if sha256 is not None and hashlib.sha256(raw).hexdigest() != sha256.lower():
        raise ModelUnavailable("the model file is not the pinned one (its SHA-256 differs)")
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=_refuse_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ModelUnavailable(f"the model file can't be read ({type(exc).__name__})") from exc
    try:
        _check_shape(data)
        model = PromoModel(data)
        for check in data.get("checks") or ():
            found = model.probability(str(check["text"]), float(check["near_duplicate"]))
            if not abs(found - float(check["p"])) <= CHECK_TOLERANCE:
                raise ModelUnavailable("the model file does not give its own check probabilities")
    except ModelUnavailable:
        raise
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
        raise ModelUnavailable(f"the model file is broken ({type(exc).__name__})") from exc
    return model
