"""Match metrics' refusals and the empty-dev case: made-up scores and pairs only."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import pytest
from match_metrics import THRESHOLDS, Sweep, evaluate, evaluate_pairs, sweep_pairs
from pairsets import Pair, PairScorer


@dataclass(frozen=True)
class ShortScorer:
    """A made-up scorer that drops the last pair's score."""

    name: str = "short"

    def score_pairs(self, pairs: Sequence[Pair]) -> list[float]:
        return [0.5] * (len(pairs) - 1)


@dataclass(frozen=True)
class HalfScorer:
    name: str = "half"

    def score_pairs(self, pairs: Sequence[Pair]) -> list[float]:
        return [0.5] * len(pairs)


def _pairs(labels: Sequence[bool], split: str) -> list[Pair]:
    return [Pair(f"{split}{i}", "a", "b", label, "made-up", "test") for i, label in enumerate(labels)]


def test_histograms_of_the_wrong_length_are_refused() -> None:
    with pytest.raises(ValueError, match=f"histograms must have {len(THRESHOLDS)} buckets"):
        Sweep.from_histograms([1, 2], [0, 0])


@pytest.mark.parametrize(
    ("scores", "labels", "hard"),
    [([0.1, 0.2], [True], None), ([0.1], [True], [None, True])],
)
def test_scores_labels_and_flags_of_different_lengths_are_refused(
    scores: list[float], labels: list[bool], hard: list[bool | None] | None
) -> None:
    with pytest.raises(ValueError, match="must have the same length"):
        Sweep.from_scores(scores, labels, hard)


def test_a_scorer_that_returns_too_few_scores_is_refused() -> None:
    with pytest.raises(ValueError, match="short returned 1 scores for 2 pairs"):
        sweep_pairs(ShortScorer(), _pairs([True, False], "dev"))


def test_an_empty_dev_split_gives_no_evaluation_and_never_scores_test() -> None:
    scored_test: list[str] = []

    def test_sweep(scorer: PairScorer) -> Sweep:
        scored_test.append(scorer.name)
        return sweep_pairs(scorer, _pairs([True], "test"))

    assert evaluate([HalfScorer()], lambda scorer: sweep_pairs(scorer, []), test_sweep) is None
    assert scored_test == []


def test_evaluate_pairs_chooses_on_dev_and_scores_test_at_that_choice() -> None:
    result = evaluate_pairs([HalfScorer()], _pairs([True, False], "dev"), _pairs([True, True, False], "test"))
    assert result is not None
    assert result.choice.scorer == "half" and result.choice.threshold == 0.5
    assert (result.test.tp, result.test.fp, result.test.fn, result.test.tn) == (2, 1, 0, 0)
    assert result.test_pairs == 3
    assert evaluate_pairs([HalfScorer()], [], _pairs([True], "test")) is None
