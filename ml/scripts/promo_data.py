"""Reads the US-36 datasets from ml/data/raw/ as data, and splits them (S6-17 DECIDED 1).

- YouTube Spam Collection: five videos. Videos 1 to 3 train; videos 4 (Eminem) and 5 (Shakira) are the held-out test,
  scored in one final run (an earlier debug run also scored them: promo_train.HELD_OUT_RUNS). The split is by video,
  fixed by file number before anything was looked at. The AUTHOR column is never read: no commenter's name enters
  anything we make.
- SMS Spam Collection and WikiSQE: 70/15/15 by group, where exact and near-duplicates (ratio 0.9 or more on the
  normalised text) form one group, so no copy of a text sits on both sides of a split. A group's split comes from the
  SHA-256 of its first text, so the same files always give the same split.
- WikiSQE: the sentences Wikipedia editors tagged "promotion", "peacock term" or "marketing material" are promotional;
  an equal number of untagged sentences (label 0 of WikiSQE_experiment's "all" group, its val and test files), drawn
  with a fixed seed, are not.
- Stress tests only, never in the shipped weights: Ott's deceptive opinion spam v1.4 (positive reviews: 400 deceptive,
  400 truthful) and POPS v1.0 (400 paraphrased deceptive positive reviews, against Ott's 400 truthful positive ones).

Nothing here is ever run from the downloads: CSV, plain text and Parquet are parsed as data.
"""

from __future__ import annotations

import csv
import hashlib
import random
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from promo_features import NEAR_DUPLICATE_AT, normalise
from rapidfuzz import fuzz, process

SEED = 36
YOUTUBE_TRAIN = ("Youtube01-Psy", "Youtube02-KatyPerry", "Youtube03-LMFAO")
YOUTUBE_TEST = ("Youtube04-Eminem", "Youtube05-Shakira")
WIKI_TAGS = ("promotion.parquet", "peacock_term.parquet", "marketing_material.parquet")
WIKI_UNTAGGED = ("all_val.parquet", "all_test.parquet")
TRAIN_SHARE, VAL_SHARE = 70, 15  # of 100 buckets; the rest is test


@dataclass(frozen=True)
class Item:
    text: str
    label: int  # 1 promotional, 0 genuine
    dataset: str  # youtube, sms, wikisqe, ott, pops
    group: str  # the video, or the near-duplicate group
    split: str  # train, val, test, or stress
    near_duplicate: float = 0.0  # set later, within the item's own set (see near_duplicate_sets)


class MissingData(Exception):
    """A raw file is not there: run ml/scripts/fetch_promo_data.py first."""


def _need(path: Path) -> Path:
    if not path.exists():
        raise MissingData(f"{path} is missing: run python ml/scripts/fetch_promo_data.py")
    return path


def load_youtube(raw_dir: Path) -> list[Item]:
    items: list[Item] = []
    for video in (*YOUTUBE_TRAIN, *YOUTUBE_TEST):
        path = _need(raw_dir / "youtube_spam" / "youtube" / f"{video}.csv")
        split = "train" if video in YOUTUBE_TRAIN else "test"
        with path.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                items.append(Item(row["CONTENT"], int(row["CLASS"]), "youtube", video, split))
    return items


def load_sms(raw_dir: Path) -> list[Item]:
    path = _need(raw_dir / "sms_spam" / "sms" / "SMSSpamCollection")
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        tag, _, text = line.partition("\t")
        if tag in ("ham", "spam"):
            items.append(Item(text, int(tag == "spam"), "sms", "", ""))
    return assign_splits(items)


def _parquet_rows(path: Path) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq  # type: ignore[import-untyped]  # only for WikiSQE's files; no type hints

    rows: list[dict[str, Any]] = pq.read_table(_need(path)).to_pylist()
    return rows


def load_wikisqe(raw_dir: Path) -> list[Item]:
    folder = raw_dir / "wikisqe"
    tagged = sorted({str(row["text"]) for name in WIKI_TAGS for row in _parquet_rows(folder / name)})
    untagged = sorted(
        {str(row["text"]) for name in WIKI_UNTAGGED for row in _parquet_rows(folder / name) if not row["label"]}
        - set(tagged)
    )
    sample = random.Random(SEED).sample(untagged, k=min(len(tagged), len(untagged)))
    items = [Item(t, 1, "wikisqe", "", "") for t in tagged] + [Item(t, 0, "wikisqe", "", "") for t in sorted(sample)]
    return assign_splits(items)


def _reviews(folder: Path, label: int, dataset: str) -> list[Item]:
    return [
        Item(path.read_text(encoding="utf-8", errors="replace").strip(), label, dataset, "", "stress")
        for path in sorted(folder.rglob("*.txt"))
    ]


def load_ott(raw_dir: Path) -> list[Item]:
    base = raw_dir / "ott_op_spam" / "op_spam_v1.4" / "op_spam_v1.4" / "positive_polarity"
    deceptive = _reviews(_need(base / "deceptive_from_MTurk"), 1, "ott")
    truthful = _reviews(_need(base / "truthful_from_TripAdvisor"), 0, "ott")
    return deceptive + truthful


def load_pops(raw_dir: Path) -> list[Item]:
    """POPS's 400 paraphrased deceptive reviews against Ott's 400 truthful positive ones."""
    found = sorted((raw_dir / "pops").glob("pops_v1.0/*/POPS_v1.0/positive"))
    if not found:
        raise MissingData(f"{raw_dir / 'pops'} has no POPS_v1.0/positive: run python ml/scripts/fetch_promo_data.py")
    deceptive = _reviews(found[0], 1, "pops")
    truthful = [replace(item, dataset="pops") for item in load_ott(raw_dir) if item.label == 0]
    return deceptive + truthful


def similarity_matrix(normalised: Sequence[str]) -> np.ndarray[Any, np.dtype[np.float64]]:
    """Every pair's promo_features.similarity, in one rapidfuzz call: the same numbers, much faster."""
    matrix = process.cdist(normalised, normalised, scorer=fuzz.ratio, dtype=np.float64, workers=-1) / 100.0
    empty = np.array([not text for text in normalised])
    matrix[empty, :] = 0.0
    matrix[:, empty] = 0.0
    np.fill_diagonal(matrix, 0.0)
    return np.asarray(matrix, dtype=np.float64)


def groups_of(normalised: Sequence[str]) -> list[int]:
    """Each text's near-duplicate group: the smallest index it is chained to at NEAR_DUPLICATE_AT or more."""
    matrix = similarity_matrix(normalised)
    parent = list(range(len(normalised)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in zip(*np.nonzero(matrix >= NEAR_DUPLICATE_AT), strict=True):
        a, b = root(int(i)), root(int(j))
        if a != b:
            parent[max(a, b)] = min(a, b)
    return [root(i) for i in range(len(normalised))]


def split_of(key: str) -> str:
    bucket = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % 100
    return "train" if bucket < TRAIN_SHARE else "val" if bucket < TRAIN_SHARE + VAL_SHARE else "test"


def assign_splits(items: Sequence[Item]) -> list[Item]:
    """Each item in its near-duplicate group's split; the group is named by its first text's normalised form."""
    normalised = [normalise(item.text) for item in items]
    groups = groups_of(normalised)
    out = []
    for item, group in zip(items, groups, strict=True):
        key = f"{item.dataset}:{normalised[group]}"
        out.append(replace(item, group=hashlib.sha256(key.encode("utf-8")).hexdigest()[:12], split=split_of(key)))
    return out


def near_duplicate_sets(items: Sequence[Item]) -> list[Item]:
    """Each item's near-duplicate score within its own set: its video for YouTube, else its dataset and split."""
    sets: dict[tuple[str, str], list[int]] = {}
    for index, item in enumerate(items):
        key = (item.dataset, item.group if item.dataset == "youtube" else item.split)
        sets.setdefault(key, []).append(index)
    scores = [0.0] * len(items)
    for indexes in sets.values():
        matrix = similarity_matrix([normalise(items[i].text) for i in indexes])
        best = matrix.max(axis=1) if len(indexes) > 1 else np.zeros(len(indexes))
        for i, score in zip(indexes, best, strict=True):
            scores[i] = float(score)
    return [replace(item, near_duplicate=score) for item, score in zip(items, scores, strict=True)]
