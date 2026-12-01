"""Trains, compares, calibrates and tests the promotional-comment classifier (US-36, S6-17), then applies the ship gate.

Usage (from the repository root, after python ml/scripts/fetch_promo_data.py):
  python ml/scripts/promo_train.py
  python ml/scripts/promo_train.py --no-embeddings       skip the embedding models (no model file needed)

Everything follows S6-17's DECIDED items, fixed before the test data was touched:
1. Splits (promo_data.py): YouTube by video, videos 1-3 to train and 4-5 held out; SMS and WikiSQE 70/15/15 by
   near-duplicate group. Every vectoriser, scaler and model is fitted on training rows only.
2. Features: word 1-2-gram and character 3-5-gram TF-IDF (links one token), link count, near-duplicate score within
   the same set, length, capital ratio, promotional-phrase count, and the 384-dimension embedding of the model memory
   loads. No source gives an author's account age, so it is not used (D-110: only where a source gives it).
3. Models, compared by leave-one-video-out cross-validation on the three training videos (each fold also trains on
   SMS and WikiSQE's training rows) with a small search over C: logistic regression on TF-IDF, a linear SVM on TF-IDF,
   logistic regression on embeddings, and the calibrated average of the best two. Picked on validation F1 (the
   out-of-fold YouTube comments, the closest to ours) at a threshold whose false positives on genuine comments are
   10% or less.
4. Platt calibration and the threshold, both on that validation.
5. The held-out videos are scored in one final run (see HELD_OUT_RUNS), with the US-13 rules beside the model:
   precision, recall, F1, false positives
   on genuine comments and on genuine comments with links, PR-AUC, confusion matrices, paired bootstrap 95% intervals,
   a run with links stripped, and precision rescaled to 5% and 10% prevalence. Then each stress test.
6. Ship gate: the model ships only if its held-out F1 beats the rules' and its false-positive rate is 10% or less.
7. Export: plain JSON (never pickle) to backend/config/promo_risk_model.json when the gate passes.
Results: ml/results/promo_risk.json and ml/results/promo_risk.md, written here. No comment text is in either.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import sklearn  # type: ignore[import-untyped]  # scikit-learn ships no type hints
import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from check_labels import use_utf8_stdout
from promo_data import (
    SEED,
    YOUTUBE_TEST,
    YOUTUBE_TRAIN,
    Item,
    load_ott,
    load_pops,
    load_sms,
    load_wikisqe,
    load_youtube,
    near_duplicate_sets,
)
from promo_features import (
    DENSE_NAMES,
    LINK,
    NEAR_DUPLICATE_AT,
    char_grams,
    dense_features,
    link_count,
    normalise,
    rules_flag,
    word_grams,
)
from promo_model import FORMAT, drop_banned, logit, probabilities
from scipy import sparse  # type: ignore[import-untyped]  # nor does scipy
from sklearn.feature_extraction.text import TfidfVectorizer  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from sklearn.metrics import average_precision_score  # type: ignore[import-untyped]
from sklearn.preprocessing import StandardScaler  # type: ignore[import-untyped]
from sklearn.svm import LinearSVC  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "ml" / "data" / "raw"
PROMO_CONFIG = ROOT / "backend" / "config" / "promo.yaml"
MODEL_OUT = ROOT / "backend" / "config" / "promo_risk_model.json"
RESULTS = ROOT / "ml" / "results" / "promo_risk.json"
REPORT = ROOT / "ml" / "results" / "promo_risk.md"

MAX_FPR = 0.10
WORD_FEATURES = 3000
CHAR_FEATURES = 6000
GRID: dict[str, tuple[float, ...]] = {
    "lr_tfidf": (0.3, 1.0, 3.0, 10.0),
    "svm_tfidf": (0.03, 0.1, 0.3, 1.0),
    "lr_embedding": (0.3, 1.0, 3.0, 10.0),
}
SIMPLEST_FIRST = ("lr_tfidf", "svm_tfidf", "lr_embedding", "average")
BOOTSTRAP = 2000
LENGTH_PERCENTILE = 99
# What the held-out videos went through (S6-17 review M4): said wherever their numbers are.
HELD_OUT_RUNS = (
    "Scored in one final run on 1 Dec 2026. An earlier debug run the same day, without the embedding model, also "
    "scored them. Between the two runs only these changed: the embedding model joined the comparison (it lost on "
    "validation), the exported numbers were rounded to 7 significant digits, a check that the exported file scores as "
    "the trained model was added, and lint and type fixes. Both runs chose the same model on validation, with the same "
    "held-out numbers; no choice was made after either run."
)
# The licences the exported file is made from (S6-17 review L3): attribution travels with the file.
LICENCES = (
    {
        "dataset": "YouTube Spam Collection (Alberto, Lochter and Almeida), UCI Machine Learning Repository",
        "licence": "CC BY 4.0",
        "url": "https://archive.ics.uci.edu/dataset/380/youtube+spam+collection",
    },
    {
        "dataset": "SMS Spam Collection v.1 (Almeida and Gomez Hidalgo), UCI Machine Learning Repository",
        "licence": "CC BY 4.0",
        "url": "https://archive.ics.uci.edu/dataset/228/sms+spam+collection",
    },
    {
        "dataset": "WikiSQE (Ando, Sekine and Komachi, AAAI 2024): promotion, peacock term, marketing material",
        "licence": "CC BY-SA 4.0",
        "url": "https://huggingface.co/datasets/ando55/WikiSQE",
    },
)
PREVALENCES = (0.05, 0.10)
# Made-up comments for the export's checks: both sides' tests score them and must agree (never dataset text).
CHECK_TEXTS = (
    "I bought the Nova Book 14 last year and the battery still lasts a full day of coding.",
    "Check out my channel for the best laptop deals!!! https://example.com/deals use code SAVE10",
    "SUBSCRIBE AND WIN A FREE PHONE http://example.org/win",
    "Battery is fine, keyboard is a bit mushy. Returned it after a week.",
    "",
    "https://example.com/a https://example.com/b",
    "Muy buen portátil, la batería dura todo el día.",
    "Great value for money, would recommend to anyone on a budget.",
)

Matrix = np.ndarray[Any, np.dtype[np.float64]]
Labels = np.ndarray[Any, np.dtype[np.int64]]


def load_phrases(path: Path = PROMO_CONFIG) -> list[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    phrases = data.get("promo_phrases") if isinstance(data, dict) else None
    if not isinstance(phrases, list) or not all(isinstance(p, str) for p in phrases):
        raise ValueError(f"{path.name} has no promo_phrases list")
    return [str(p) for p in phrases]


# --- features --------------------------------------------------------------------------------------------------------


@dataclass
class Featurizer:
    """TF-IDF vocabularies and the dense scaler, fitted on one training set only."""

    phrases: Sequence[str]
    word: TfidfVectorizer | None = None
    char: TfidfVectorizer | None = None
    scaler: StandardScaler | None = None

    def fit(self, items: Sequence[Item]) -> Featurizer:
        texts = [normalise(i.text) for i in items]
        self.word = TfidfVectorizer(
            analyzer=word_grams, sublinear_tf=True, min_df=2, max_features=WORD_FEATURES, dtype=np.float64
        ).fit(texts)
        self.char = TfidfVectorizer(
            analyzer=char_grams, sublinear_tf=True, min_df=2, max_features=CHAR_FEATURES, dtype=np.float64
        ).fit(texts)
        self.scaler = StandardScaler().fit(self.dense(items))
        return self

    def dense(self, items: Sequence[Item]) -> Matrix:
        return np.array([dense_features(i.text, i.near_duplicate, self.phrases) for i in items], dtype=np.float64)

    def scaled(self, items: Sequence[Item]) -> Matrix:
        assert self.scaler is not None
        return np.asarray(self.scaler.transform(self.dense(items)), dtype=np.float64)

    def tfidf(self, items: Sequence[Item]) -> Any:
        assert self.word is not None and self.char is not None
        texts = [normalise(i.text) for i in items]
        return sparse.hstack(
            [self.word.transform(texts), self.char.transform(texts), sparse.csr_matrix(self.scaled(items))]
        ).tocsr()

    def embedded(self, items: Sequence[Item], vectors: Mapping[str, Matrix]) -> Matrix:
        rows = np.array([vectors[i.text] for i in items], dtype=np.float64).reshape(len(items), -1)
        return np.hstack([rows, self.scaled(items)])


def make_model(name: str, c: float) -> Any:
    if name == "svm_tfidf":
        return LinearSVC(C=c, max_iter=20000, random_state=SEED)
    return LogisticRegression(C=c, max_iter=5000)


def view(name: str, featurizer: Featurizer, items: Sequence[Item], vectors: Mapping[str, Matrix]) -> Any:
    return featurizer.embedded(items, vectors) if name == "lr_embedding" else featurizer.tfidf(items)


def raw_scores(model: Any, x: Any) -> Matrix:
    return np.asarray(model.decision_function(x), dtype=np.float64)


# --- metrics ---------------------------------------------------------------------------------------------------------


def confusion(y: Labels, flagged: np.ndarray[Any, np.dtype[np.bool_]]) -> dict[str, int]:
    return {
        "tp": int(np.sum(flagged & (y == 1))),
        "fp": int(np.sum(flagged & (y == 0))),
        "fn": int(np.sum(~flagged & (y == 1))),
        "tn": int(np.sum(~flagged & (y == 0))),
    }


def f1_of(c: Mapping[str, int]) -> float:
    return 2 * c["tp"] / (2 * c["tp"] + c["fp"] + c["fn"]) if c["tp"] else 0.0


def rescaled_precision(recall: float, fpr: float, prevalence: float) -> float | None:
    """Precision had promotional comments been `prevalence` of all: recall x π / (recall x π + fpr x (1 - π))."""
    found = recall * prevalence + fpr * (1 - prevalence)
    return round(recall * prevalence / found, 4) if found else None


def metrics(
    y: Labels, flagged: np.ndarray[Any, np.dtype[np.bool_]], scores: Matrix, links: Sequence[bool]
) -> dict[str, Any]:
    c = confusion(y, flagged)
    precision = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else 0.0
    recall = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else 0.0
    fpr = c["fp"] / (c["fp"] + c["tn"]) if c["fp"] + c["tn"] else 0.0
    genuine_links = np.array([lk and label == 0 for lk, label in zip(links, y, strict=True)])
    linked = int(genuine_links.sum())
    return {
        "n": len(y),
        "promotional": int(y.sum()),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1_of(c), 4),
        "fpr_genuine": round(fpr, 4),
        "fpr_genuine_with_links": round(float(flagged[genuine_links].mean()), 4) if linked else None,
        "genuine_with_links": linked,
        "pr_auc": round(float(average_precision_score(y, scores)), 4) if 0 < y.sum() < len(y) else None,
        "confusion": c,
        "precision_at_prevalence": {f"{p:.2f}": rescaled_precision(recall, fpr, p) for p in PREVALENCES},
    }


def best_threshold(y: Labels, p: Matrix, max_fpr: float = MAX_FPR) -> tuple[float, float, float] | None:
    """The threshold with the best F1 among those whose false-positive rate is at most max_fpr; ties go to the higher
    threshold. (threshold, f1, fpr), or None when no threshold keeps the rate."""
    best: tuple[float, float, float] | None = None
    negatives = max(int((y == 0).sum()), 1)
    for t in sorted(set(np.round(p, 10).tolist()), reverse=True):
        flagged = p >= t
        c = confusion(y, flagged)
        fpr = c["fp"] / negatives
        if fpr > max_fpr:
            continue
        f1 = f1_of(c)
        if best is None or f1 > best[1]:
            best = (float(t), f1, fpr)
    return best


def fit_platt(scores: Matrix, y: Labels) -> tuple[float, float]:
    platt = LogisticRegression(C=1e6, max_iter=5000).fit(scores.reshape(-1, 1), y)
    return float(platt.coef_[0][0]), float(platt.intercept_[0])


def paired_bootstrap(
    y: Labels, model: np.ndarray[Any, np.dtype[np.bool_]], rules: np.ndarray[Any, np.dtype[np.bool_]]
) -> dict[str, Any]:
    """95% percentile intervals, over the same resampled comments, of each F1 and of the model's F1 less the rules'."""
    rng = np.random.default_rng(SEED)
    diffs, mine, theirs, fprs = [], [], [], []
    for _ in range(BOOTSTRAP):
        idx = rng.integers(0, len(y), len(y))
        cm, cr = confusion(y[idx], model[idx]), confusion(y[idx], rules[idx])
        mine.append(f1_of(cm))
        theirs.append(f1_of(cr))
        diffs.append(mine[-1] - theirs[-1])
        fprs.append(cm["fp"] / (cm["fp"] + cm["tn"]) if cm["fp"] + cm["tn"] else 0.0)

    def interval(values: Sequence[float]) -> list[float]:
        return [round(float(np.percentile(values, 2.5)), 4), round(float(np.percentile(values, 97.5)), 4)]

    return {
        "resamples": BOOTSTRAP,
        "seed": SEED,
        "model_f1": interval(mine),
        "rules_f1": interval(theirs),
        "f1_difference": interval(diffs),
        "model_fpr_genuine": interval(fprs),
        "difference_above_zero_share": round(float(np.mean(np.array(diffs) > 0)), 4),
    }


# --- the steps -------------------------------------------------------------------------------------------------------


@dataclass
class Data:
    youtube_train: list[Item]
    youtube_test: list[Item]
    sms: list[Item]
    wiki: list[Item]
    ott: list[Item]
    pops: list[Item]

    def side(self, split: str) -> list[Item]:
        return [i for i in (*self.sms, *self.wiki) if i.split == split]

    def side_of(self, dataset: str, split: str) -> list[Item]:
        return [i for i in (self.sms if dataset == "sms" else self.wiki) if i.split == split]


def load_data(raw_dir: Path) -> Data:
    youtube = near_duplicate_sets(load_youtube(raw_dir))
    sms = near_duplicate_sets(load_sms(raw_dir))
    wiki = near_duplicate_sets(load_wikisqe(raw_dir))
    stress_ott = near_duplicate_sets(load_ott(raw_dir))
    stress_pops = near_duplicate_sets(load_pops(raw_dir))
    return Data(
        [i for i in youtube if i.split == "train"],
        [i for i in youtube if i.split == "test"],
        sms,
        wiki,
        stress_ott,
        stress_pops,
    )


def labels(items: Sequence[Item]) -> Labels:
    return np.array([i.label for i in items], dtype=np.int64)


@dataclass
class Fold:
    video: str
    train: list[Item]
    held: list[Item]
    featurizer: Featurizer


def folds_for(data: Data, phrases: Sequence[str]) -> list[Fold]:
    """Leave one training video out; each fold trains on the other two and on SMS and WikiSQE's training rows."""
    out = []
    for video in YOUTUBE_TRAIN:
        train = [i for i in data.youtube_train if i.group != video] + data.side("train")
        held = [i for i in data.youtube_train if i.group == video]
        out.append(Fold(video, train, held, Featurizer(phrases).fit(train)))
    return out


def out_of_fold(name: str, c: float, folds: Sequence[Fold], vectors: Mapping[str, Matrix]) -> tuple[Labels, Matrix]:
    ys, ss = [], []
    for fold in folds:
        model = make_model(name, c).fit(view(name, fold.featurizer, fold.train, vectors), labels(fold.train))
        ys.append(labels(fold.held))
        ss.append(raw_scores(model, view(name, fold.featurizer, fold.held, vectors)))
    return np.concatenate(ys), np.concatenate(ss)


def search(
    names: Sequence[str], folds: Sequence[Fold], vectors: Mapping[str, Matrix], log: Callable[[str], None]
) -> tuple[dict[str, Any], dict[str, tuple[float, Labels, Matrix]]]:
    """Every model and C on the out-of-fold YouTube comments. The table, and each model's best (C, y, scores)."""
    table: dict[str, Any] = {}
    best: dict[str, tuple[float, Labels, Matrix]] = {}
    for name in names:
        rows = []
        for c in GRID[name]:
            y, s = out_of_fold(name, c, folds, vectors)
            found = best_threshold(y, s)
            f1 = found[1] if found else 0.0
            rows.append({"C": c, "validation_f1": round(f1, 4), "fpr_genuine": round(found[2], 4) if found else None})
            log(f"  {name} C={c:g}: validation F1 {f1:.4f}")
            if name not in best or f1 > _f1(best[name]):
                best[name] = (c, y, s)
        table[name] = rows
    return table, best


def _f1(entry: tuple[float, Labels, Matrix]) -> float:
    found = best_threshold(entry[1], entry[2])
    return found[1] if found else 0.0


def average_of(
    best: Mapping[str, tuple[float, Labels, Matrix]], pair: Sequence[str]
) -> tuple[Labels, Matrix, list[tuple[float, float]]]:
    """The calibrated average of two models on the same out-of-fold comments: its log-odds, and each member's Platt."""
    y = best[pair[0]][1]
    platts = [fit_platt(best[name][2], y) for name in pair]
    p = np.mean([1 / (1 + np.exp(-(a * best[name][2] + b))) for name, (a, b) in zip(pair, platts, strict=True)], axis=0)
    return y, np.array([logit(float(v)) for v in p]), platts


@dataclass
class Choice:
    name: str
    members: list[tuple[str, float]]  # (model, C)
    member_platts: list[tuple[float, float]]
    validation: dict[str, Any]
    y: Labels
    scores: Matrix


def choose(
    best: Mapping[str, tuple[float, Labels, Matrix]], log: Callable[[str], None]
) -> tuple[Choice, dict[str, Any]]:
    """The model with the best validation F1 at 10% false positives or less; ties go to the simpler model."""
    candidates: dict[str, Choice] = {}
    for name, (c, y, s) in best.items():
        candidates[name] = Choice(name, [(name, c)], [], {}, y, s)
    ranked = sorted(best, key=lambda n: (-_f1(best[n]), SIMPLEST_FIRST.index(n)))
    if len(ranked) >= 2:
        pair = ranked[:2]
        y, s, platts = average_of(best, pair)
        candidates["average"] = Choice("average", [(n, best[n][0]) for n in pair], platts, {}, y, s)
    summary: dict[str, Any] = {}
    for name, choice in candidates.items():
        found = best_threshold(choice.y, choice.scores)
        choice.validation = {
            "f1": round(found[1], 4) if found else 0.0,
            "fpr_genuine": round(found[2], 4) if found else None,
            "members": [{"model": m, "C": c} for m, c in choice.members],
        }
        summary[name] = choice.validation
        log(f"validation: {name} F1 {choice.validation['f1']}")
    eligible = [n for n, ch in candidates.items() if ch.validation["fpr_genuine"] is not None]
    pick = min(eligible, key=lambda n: (-candidates[n].validation["f1"], SIMPLEST_FIRST.index(n)))
    return candidates[pick], summary


@dataclass
class Trained:
    choice: Choice
    featurizer: Featurizer
    models: list[Any]
    calibration: tuple[float, float]
    threshold: float

    def scores(self, items: Sequence[Item], vectors: Mapping[str, Matrix]) -> Matrix:
        raws = [
            raw_scores(model, view(name, self.featurizer, items, vectors))
            for (name, _), model in zip(self.choice.members, self.models, strict=True)
        ]
        if len(raws) == 1:
            return raws[0]
        p = np.mean(
            [1 / (1 + np.exp(-(a * r + b))) for r, (a, b) in zip(raws, self.choice.member_platts, strict=True)], axis=0
        )
        return np.array([logit(float(v)) for v in p])

    def probabilities(self, items: Sequence[Item], vectors: Mapping[str, Matrix]) -> Matrix:
        a, b = self.calibration
        return np.asarray(1 / (1 + np.exp(-(a * self.scores(items, vectors) + b))), dtype=np.float64)


def train_final(choice: Choice, data: Data, phrases: Sequence[str], vectors: Mapping[str, Matrix]) -> Trained:
    """The chosen model on every training row, Platt-calibrated and thresholded on the validation comments."""
    train = data.youtube_train + data.side("train")
    featurizer = Featurizer(phrases).fit(train)
    models = [make_model(n, c).fit(view(n, featurizer, train, vectors), labels(train)) for n, c in choice.members]
    a, b = fit_platt(choice.scores, choice.y)
    calibrated = 1 / (1 + np.exp(-(a * choice.scores + b)))
    found = best_threshold(choice.y, calibrated)
    assert found is not None  # the choice kept the rate on these very comments
    return Trained(choice, featurizer, models, (a, b), found[0])


def evaluate(
    trained: Trained | None, items: Sequence[Item], vectors: Mapping[str, Matrix], phrases: Sequence[str]
) -> dict[str, Any]:
    y = labels(items)
    links = [link_count(i.text) > 0 for i in items]
    rules = np.array([rules_flag(i.text, i.near_duplicate, phrases) for i in items], dtype=bool)
    out: dict[str, Any] = {"rules": metrics(y, rules, rules.astype(np.float64), links)}
    if trained is not None:
        p = trained.probabilities(items, vectors)
        flagged = p >= trained.threshold
        out["model"] = metrics(y, flagged, p, links)
        out["bootstrap"] = paired_bootstrap(y, flagged, rules)
    return out


def stripped(items: Sequence[Item]) -> list[Item]:
    """The same comments with every link taken out; near-duplicates measured again within each set."""
    plain = [replace(i, text=" ".join(LINK.sub(" ", i.text).split())) for i in items]
    return near_duplicate_sets(plain)


# --- export ----------------------------------------------------------------------------------------------------------


def _r(x: float) -> float:
    """Seven significant digits keep the file small; the checks and the parity test use the rounded file."""
    return float(f"{float(x):.7g}")


def _table(vectorizer: TfidfVectorizer, coefs: Matrix) -> dict[str, list[float]]:
    vocab: dict[str, int] = vectorizer.vocabulary_
    idf = vectorizer.idf_
    return {term: [_r(idf[j]), _r(coefs[j])] for term, j in sorted(vocab.items())}


def training_metadata(data: Data) -> dict[str, Any]:
    """What the app needs to know about the training rows, from training rows only (S6-17 review H1, L3): the share of
    promotional comments in the comments Platt was fitted on (the three training videos), the 99th percentile of their
    length in characters, and the licences."""
    lengths = [len(i.text.strip()) for i in data.youtube_train]
    return {
        "calibration_prevalence": round(sum(i.label for i in data.youtube_train) / len(data.youtube_train), 6),
        "length_p99": float(np.percentile(lengths, LENGTH_PERCENTILE)),
        "licences": [dict(entry) for entry in LICENCES],
    }


def export(
    trained: Trained, phrases: Sequence[str], created: str, commit: str, metadata: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    f = trained.featurizer
    assert f.word is not None and f.char is not None and f.scaler is not None
    n_word, n_char, n_dense = len(f.word.vocabulary_), len(f.char.vocabulary_), len(DENSE_NAMES)
    members = []
    for i, ((name, c), fitted) in enumerate(zip(trained.choice.members, trained.models, strict=True)):
        coef = np.asarray(fitted.coef_, dtype=np.float64).ravel()
        member: dict[str, Any] = {"model": name, "C": c, "intercept": _r(np.ravel(fitted.intercept_)[0])}
        if name == "lr_embedding":
            member.update(word=None, char=None, embedding=[_r(x) for x in coef[:-n_dense]])
        else:
            member.update(
                word=_table(f.word, coef[:n_word]), char=_table(f.char, coef[n_word : n_word + n_char]), embedding=None
            )
        member["dense"] = {
            "names": list(DENSE_NAMES),
            "mean": [_r(x) for x in f.scaler.mean_],
            "scale": [_r(x) for x in f.scaler.scale_],
            "coef": [_r(x) for x in coef[-n_dense:]],
        }
        if trained.choice.member_platts:
            member["platt"] = [_r(x) for x in trained.choice.member_platts[i]]
        members.append(member)
    model: dict[str, Any] = {
        "format": FORMAT,
        "story": "US-36",
        "created": created,
        "trained_at_commit": commit,
        "kind": trained.choice.name,
        "near_duplicate_at": NEAR_DUPLICATE_AT,
        "phrases": list(phrases),
        "members": members,
        "calibration": {"method": "platt", "a": _r(trained.calibration[0]), "b": _r(trained.calibration[1])},
        "threshold": trained.threshold,
        **(metadata or {}),
    }
    drop_banned(model)  # the export rule in promo_model.py: before the checks, so they score the file as written
    if not any(m["embedding"] is not None for m in members):  # checks need no embedder
        checks = [(t, d) for t in CHECK_TEXTS for d in (0.0, 0.95)]
        ps = probabilities(model, [t for t, _ in checks], [d for _, d in checks])
        model["checks"] = [{"text": t, "near_duplicate": d, "p": p} for (t, d), p in zip(checks, ps, strict=True)]
    return model


# --- the run ---------------------------------------------------------------------------------------------------------


def _commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT, check=True
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def embeddings_for(items: Sequence[Item], log: Callable[[str], None]) -> tuple[dict[str, Matrix], float]:
    from promo_embed import check_reference, embed_all, memory_settings, onnx_embedder

    embed = onnx_embedder(memory_settings())
    lowest = check_reference(embed)
    texts = sorted({i.text for i in items})
    vectors = embed_all(texts, embed, log=log)
    return dict(zip(texts, vectors, strict=True)), lowest


def run(
    raw_dir: Path, use_embeddings: bool, log: Callable[[str], None] = print, model_out: Path = MODEL_OUT
) -> dict[str, Any]:
    started = time.monotonic()
    phrases = load_phrases()
    data = load_data(raw_dir)
    stripped_test = stripped(data.youtube_test)
    everything = [
        *data.youtube_train,
        *data.youtube_test,
        *stripped_test,
        *data.sms,
        *data.wiki,
        *data.ott,
        *data.pops,
    ]
    vectors: dict[str, Matrix] = {}
    reference_cosine = None
    if use_embeddings:
        vectors, reference_cosine = embeddings_for(everything, log)
    names = [n for n in GRID if use_embeddings or n != "lr_embedding"]

    log("cross-validating on the three training videos")
    folds = folds_for(data, phrases)
    table, best = search(names, folds, vectors, log)
    choice, summary = choose(best, log)
    trained = train_final(choice, data, phrases, vectors)
    log(f"chosen: {choice.name}, threshold {trained.threshold:.4f}")

    # The held-out videos: scored here, in the final run (HELD_OUT_RUNS).
    held_out = evaluate(trained, data.youtube_test, vectors, phrases)
    per_video = {
        v: evaluate(trained, [i for i in data.youtube_test if i.group == v], vectors, phrases) for v in YOUTUBE_TEST
    }
    links_stripped = evaluate(trained, stripped_test, vectors, phrases)
    model_f1, rules_f1 = held_out["model"]["f1"], held_out["rules"]["f1"]
    fpr = held_out["model"]["fpr_genuine"]
    ships = model_f1 > rules_f1 and fpr <= MAX_FPR
    stress = {
        "sms_test": evaluate(trained, data.side_of("sms", "test"), vectors, phrases),
        "wikisqe_test": evaluate(trained, data.side_of("wikisqe", "test"), vectors, phrases),
        "ott_positive": evaluate(trained, data.ott, vectors, phrases),
        "pops_vs_ott_truthful": evaluate(trained, data.pops, vectors, phrases),
    }
    created = datetime.now(UTC).date().isoformat()
    commit = _commit()
    exported = export(trained, phrases, created, commit, training_metadata(data))
    body = json.dumps(exported, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    model_sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    # The exported file must score as the trained model does.
    sample = data.youtube_test

    def lookup(texts: Sequence[str]) -> list[list[float]]:
        return [[float(x) for x in vectors[t]] for t in texts]

    found = probabilities(exported, [i.text for i in sample], [i.near_duplicate for i in sample], lookup)
    from_file: Matrix = np.array(found, dtype=np.float64)
    in_memory = trained.probabilities(sample, vectors)
    parity = float(np.max(np.abs(from_file - in_memory)))
    flips = int(np.sum((from_file >= trained.threshold) != (in_memory >= trained.threshold)))
    if ships:
        model_out.write_bytes(body.encode("utf-8"))
    elif model_out.exists():
        model_out.unlink()
    counts = {
        "youtube_train": _count(data.youtube_train),
        "youtube_held_out": _count(data.youtube_test),
        **{f"{d}_{s}": _count(data.side_of(d, s)) for d in ("sms", "wikisqe") for s in ("train", "val", "test")},
        "ott_positive": _count(data.ott),
        "pops_vs_ott_truthful": _count(data.pops),
    }
    return {
        "story": "US-36",
        "task": "S6-17",
        "generated": created,
        "commit": commit,
        "seconds": round(time.monotonic() - started, 1),
        "versions": {
            "python": platform.python_version(),
            "scikit-learn": sklearn.__version__,
            "numpy": np.__version__,
        },
        "embedding": {
            "used": use_embeddings,
            "model": "sentence-transformers/all-MiniLM-L6-v2 at the revision in backend/config/memory.yaml (card 5)",
            "reference_lowest_cosine": reference_cosine,
        },
        "author_age": "not used: none of the sources gives an account's age (D-110)",
        "splits": {
            "youtube_train_videos": list(YOUTUBE_TRAIN),
            "youtube_held_out_videos": list(YOUTUBE_TEST),
            "others": "SMS and WikiSQE 70/15/15 by near-duplicate group (ratio 0.9 or more)",
            "counts": counts,
        },
        "rules": {
            "definition": (
                "a link, a near-copy (0.9 or more) in the same set, or a phrase from backend/config/promo.yaml"
            ),
            "phrases": len(phrases),
        },
        "search": table,
        "validation": summary,
        "chosen": {
            "model": choice.name,
            "members": choice.validation["members"],
            "calibration": {
                "method": "platt",
                "a": round(trained.calibration[0], 6),
                "b": round(trained.calibration[1], 6),
            },
            "threshold": round(trained.threshold, 6),
            "validation_f1": choice.validation["f1"],
        },
        "held_out_runs": HELD_OUT_RUNS,
        "held_out": held_out,
        "held_out_per_video": per_video,
        "links_stripped": links_stripped,
        "stress": stress,
        "gate": {
            "rule": "ship only if the model's held-out F1 beats the rules' and its false-positive rate is 10% or less",
            "model_f1": model_f1,
            "rules_f1": rules_f1,
            "model_fpr_genuine": fpr,
            "ships": ships,
        },
        "export": {
            "file": "backend/config/promo_risk_model.json" if ships else None,
            "bytes": len(body.encode("utf-8")),
            "sha256": model_sha,
            "max_difference_from_trained_model": parity,
            "held_out_flags_that_differ": flips,
        },
    }


def _count(items: Sequence[Item]) -> dict[str, int]:
    return {"comments": len(items), "promotional": sum(i.label for i in items)}


def report_md(result: Mapping[str, Any]) -> str:
    """A short report, generated from the results file."""
    h, g = result["held_out"], result["gate"]
    b = h["bootstrap"]
    verdict = "Ships" if g["ships"] else "Does not ship: the app uses the rules"

    def row(name: str, m: Mapping[str, Any]) -> str:
        p = m["precision_at_prevalence"]
        return (
            f"| {name} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} | {m['fpr_genuine']:.3f} | "
            f"{_fmt(m['fpr_genuine_with_links'])} | {_fmt(m['pr_auc'])} | {_fmt(p['0.05'])} | {_fmt(p['0.10'])} |"
        )

    lines = [
        "# Promotional comment classifier (US-36, S6-17)",
        "",
        f"Generated by `python ml/scripts/promo_train.py` on {result['generated']} at commit {result['commit']}. "
        "The numbers are in [promo_risk.json](promo_risk.json); card 7 in [../MODELS.md](../MODELS.md) explains them.",
        "",
        f"**Chosen on validation:** {result['chosen']['model']} (validation F1 {result['chosen']['validation_f1']}), "
        f"Platt-calibrated, threshold {result['chosen']['threshold']}.",
        "",
        f"**Ship gate:** model F1 {g['model_f1']} against the rules' {g['rules_f1']}, false positives "
        f"{g['model_fpr_genuine']} (at most 0.10). **{verdict}.**",
        "",
        "## Held-out YouTube videos (4 and 5), scored in one final run",
        "",
        str(result.get("held_out_runs", HELD_OUT_RUNS)),
        "",
        "| | Precision | Recall | F1 | FP rate, genuine | FP rate, genuine with links | PR-AUC | Precision at 5% "
        "| at 10% |",
        "|---|---|---|---|---|---|---|---|---|",
        row("Model", h["model"]),
        row("US-13 rules", h["rules"]),
        "",
        f"Paired bootstrap ({b['resamples']} resamples), 95% intervals: model F1 {b['model_f1']}, rules F1 "
        f"{b['rules_f1']}, difference {b['f1_difference']}.",
        "",
        *_analysis_lines(result),
        "## Links stripped, stress tests",
        "",
        "| Set | Model F1 | Rules F1 | Model FP rate | Rules FP rate |",
        "|---|---|---|---|---|",
    ]
    sets = {"Held out, links stripped": result["links_stripped"], **result["stress"]}
    for name, m in sets.items():
        lines.append(
            f"| {name} | {m['model']['f1']:.3f} | {m['rules']['f1']:.3f} | {m['model']['fpr_genuine']:.3f} | "
            f"{m['rules']['fpr_genuine']:.3f} |"
        )
    return "\n".join(lines) + "\n"


def _analysis_lines(result: Mapping[str, Any]) -> list[str]:
    """M5: the held-out comments with no near-copy in the training videos, an analysis only (no choice made on it)."""
    found = result.get("held_out_analysis")
    if not found:
        return []
    return [
        f"Analysis only, no choice made on it: on the {found['comments']} held-out comments with no near-copy (0.9 or "
        f"more) in videos 1 to 3 ({found['promotional']} promotional), model F1 {found['model_f1']}, rules F1 "
        f"{found['rules_f1']}.",
        "",
    ]


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_stdout()
    parser = argparse.ArgumentParser(description="Train and test the US-36 promotional-comment classifier.")
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR)
    parser.add_argument("--no-embeddings", action="store_true")
    args = parser.parse_args(argv)
    result = run(args.raw_dir, not args.no_embeddings)
    RESULTS.write_bytes((json.dumps(result, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    REPORT.write_bytes(report_md(result).encode("utf-8"))
    print(f"written: {RESULTS.relative_to(ROOT).as_posix()}, {REPORT.relative_to(ROOT).as_posix()}")
    print(f"gate: {'ships' if result['gate']['ships'] else 'does not ship'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
