"""build_all: every training source together, with its counts, shuffled the same way for one seed. Every record and
label here is SYNTHETIC."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import matcher_data
from conftest import write_csv
from test_matcher_data import BRANDS, _leipzig, _own_tree


def _amazon_google(raw: Path) -> None:
    folder = raw / "amazon_google"
    folder.mkdir(parents=True)
    count = 120
    write_csv(
        folder / "Amazon.csv",
        ["id", "title"],
        [{"id": f"m{i}", "title": f"Syn {BRANDS[i % 4]} {i} classic unit"} for i in range(count)],
    )
    write_csv(
        folder / "GoogleProducts.csv",
        ["id", "name"],
        [{"id": f"g{i}", "name": f"Syn {BRANDS[i % 4]} {i} classic set"} for i in range(count)],
    )
    mapping = [{"idAmazon": f"m{i}", "idGoogleBase": f"g{i}"} for i in range(0, count, 2)]
    write_csv(folder / "Amzon_GoogleProducts_perfectMapping.csv", ["idAmazon", "idGoogleBase"], mapping)


def test_build_all_puts_every_source_together_with_its_counts(tmp_path: Path) -> None:
    raw = _leipzig(tmp_path)
    _amazon_google(raw)
    labelling = _own_tree(tmp_path)
    data = matcher_data.build_all(raw, labelling, seed=5)

    parts = [matcher_data.leipzig_train_dev(raw, name, 5) for name in matcher_data.TRAIN_SOURCES]
    own = matcher_data.own_train_dev(labelling)
    assert Counter(data.train) == Counter([p for part in parts for p in part.train] + own.train)
    assert data.dev == [p for part in parts for p in part.dev] + own.dev  # dev keeps its order; only train shuffles

    assert list(data.counts) == ["abt_buy", "amazon_google", "own_pairs (machine labels)"]
    for name, part in zip(matcher_data.TRAIN_SOURCES, parts, strict=True):
        assert data.counts[name] == {
            "train": len(part.train),
            "train_matches": sum(p.label for p in part.train),
            "dev": len(part.dev),
            "dev_matches": sum(p.label for p in part.dev),
        }
    own_counts = data.counts["own_pairs (machine labels)"]
    assert own_counts["left_out_straddling"] == 1
    assert own_counts["left_out_across_train_and_dev"] == own.cross_part
    assert own_counts["test_side_not_used"] == own.test_side
    assert sum(c["train"] for c in data.counts.values()) == len(data.train)
    assert sum(c["dev"] for c in data.counts.values()) == len(data.dev)

    assert matcher_data.build_all(raw, labelling, seed=5).train == data.train  # one seed, one order
