"""DOC-13: the product matcher's model card (US-15) and the fuzzy title baseline it must beat.

Reads ml/results/matcher_v1.json, matcher_v1_training.json, matcher_v1_onnx.json and matching_baseline.json, the
matcher's settings in backend/config/matcher.yaml, and the serving table in ml/MODELS.md (card 1, "Measured"). Writes
the matcher's tables and values into docs/submission/13-ml/generated/.

Run: python docs/submission/tools/gen_13_matcher.py [--out DIR]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import gen_13_util as u
import gen_helpers as gh

GENERATOR = "gen_13_matcher.py"
V1 = "ml/results/matcher_v1.json"
TRAINING = "ml/results/matcher_v1_training.json"
ONNX = "ml/results/matcher_v1_onnx.json"
BASELINE = "ml/results/matching_baseline.json"
CONFIG = "backend/config/matcher.yaml"
MODELS = "ml/MODELS.md"

SOURCE_NAMES = {"abt_buy": "Abt-Buy", "amazon_google": "Amazon-Google", "own_pairs (machine labels)": "Our own pairs"}
SET_NAMES = {"own_pairs": "Our own pairs (machine labels)"}


def set_name(dataset: str) -> str:
    """A test set's name as the tables print it: WDC sets by their subset code."""
    if dataset in SET_NAMES:
        return SET_NAMES[dataset]
    return "WDC " + dataset.split(" ", 1)[1]


def data_rows(record: Any) -> list[list[object]]:
    """Training and dev pairs per source, then the totals."""
    rows: list[list[object]] = []
    totals = [0, 0, 0, 0]
    for key, name in SOURCE_NAMES.items():
        part = record["counts"][key]
        cells = [part["train"], part["train_matches"], part["dev"], part["dev_matches"]]
        totals = [a + b for a, b in zip(totals, cells, strict=True)]
        rows.append([name, *(u.count(c) for c in cells)])
    rows.append([gh.Raw(r"\textbf{All}"), *(u.count(c) for c in totals)])
    return rows


def training_rows(record: Any) -> list[list[object]]:
    """One row per epoch: minutes, mean loss and the dev threshold, precision and recall it gave."""
    return [
        [
            str(h["epoch"]),
            u.num(h["minutes"], 2),
            u.num(h["mean_loss"], 4),
            u.num(h["dev_threshold"], 4),
            u.num(h["dev_precision"], 3),
            u.num(h["dev_recall"], 4),
        ]
        for h in record["history"]
    ]


def _metric(row: Any, name: str) -> str:
    return u.with_interval(row[name], row["intervals_95"][name][:2])


def test_rows(record: Any) -> list[list[object]]:
    """The matcher and fuzzy rows of each test set, then the comparison-only rows at the best-F1 dev threshold."""
    rows: list[list[object]] = []
    comparison = {r["dataset"]: r for r in record["comparison"]["results"]}
    for row in record["results"]:
        method = "Matcher" if row["method"] == "matcher" else "Fuzzy"
        rows.append(_test_row(row, method))
        if row["method"] == "matcher":
            rows.append(_test_row(comparison[row["dataset"]], "Matcher, comparison only"))
    return rows


def _test_row(row: Any, method: str) -> list[object]:
    return [
        set_name(row["dataset"]),
        method,
        u.num(row["threshold"], 4),
        u.count(row["tp"]),
        u.count(row["fp"]),
        u.count(row["fn"]),
        _metric(row, "precision"),
        _metric(row, "recall"),
        _metric(row, "f1"),
    ]


def baseline_rows(record: Any) -> list[list[object]]:
    """Every fuzzy baseline test row (ml/MODELS.md card 8), from its record."""
    rows: list[list[object]] = []
    for r in record["results"]:
        t = r["test"]
        own = r["dataset"] == "own_pairs"
        name = (
            "Our own pairs" if own else {"wdc_products": "WDC", "abt_buy": "Abt-Buy"}.get(r["dataset"], "Amazon-Google")
        )
        subset = r["subset"].replace("threshold chosen on dev", "dev choice").replace(" threshold", "")
        hard = (
            f"{u.count(t['hard_negatives_called_match'])} of {u.count(t['hard_negatives'])}"
            if t.get("hard_negatives")
            else "n/a"
        )
        rows.append(
            [
                f"{name} {subset}",
                r["text"],
                u.num(r["threshold"], 2),
                u.num(r["dev_f1"], 3),
                u.count(t["pairs"]),
                u.count(t["true_matches"]),
                u.num(t["precision"], 3),
                u.num(t["recall"], 3),
                u.num(t["f1"], 3),
                hard,
            ]
        )
    return rows


def own_entry(record: Any, subset_start: str) -> Any:
    """One of the two own-pairs entries of the baseline record."""
    return next(r for r in record["results"] if r["dataset"] == "own_pairs" and r["subset"].startswith(subset_start))


def called_rows(record: Any) -> list[list[object]]:
    """Pairs called a match on our own test side, by true label, at the dev choice and at the WDC choice."""
    dev = own_entry(record, "family split, threshold")["called_match_rates"]["by_kind"]
    wdc = own_entry(record, "family split, at")["called_match_rates"]["by_kind"]
    return [
        [kind, u.count(dev[kind]["pairs"]), u.count(dev[kind]["called_match"]), u.count(wdc[kind]["called_match"])]
        for kind in ("same", "variant", "different")
    ]


def serving_rows(models_md: str) -> list[list[object]]:
    """The serving measurements of card 1 (ml/MODELS.md), the only record of them."""
    return [[c or "-" for c in row] for row in u.md_table(models_md, "**Measured** (`tests/live/test_matcher_live.py`")]


def values(v1: Any, training: Any, onnx: Any, base: Any, config: Any) -> dict[str, object]:
    th = v1["threshold"]
    cmp = v1["comparison"]
    counts = training["counts"]
    own = counts["own_pairs (machine labels)"]
    dev_matches = sum(p["dev_matches"] for p in counts.values())
    train_matches = sum(p["train_matches"] for p in counts.values())
    pairs = own_entry(base, "family split, threshold")["pairs"]
    gate = own_entry(base, "family split, threshold")["gate"]
    own_row = next(r for r in v1["results"] if r["dataset"] == "own_pairs" and r["method"] == "matcher")
    return {
        "13-m-date": gh.format_date(v1["date"]),
        "13-m-commit": v1["commit"],
        "13-m-base": training["base_model"],
        "13-m-seed": str(training["seed"]),
        "13-m-epochs": training["epochs"],
        "13-m-batch": training["batch"],
        "13-m-lr": gh.Raw(rf"\num{{{training['learning_rate']}}}"),
        "13-m-train-pairs": training["train_pairs"],
        "13-m-train-matches": train_matches,
        "13-m-own-train": own["train"],
        "13-m-own-train-matches": own["train_matches"],
        "13-m-dev-pairs": training["dev_pairs"],
        "13-m-dev-matches": dev_matches,
        "13-m-own-dev-matches": own["dev_matches"],
        "13-m-threshold": u.num(th["value"], 4),
        "13-m-dev-precision": u.num(th["dev_precision"], 3),
        "13-m-dev-recall": u.num(th["dev_recall"], 3),
        "13-m-target-precision": u.num(th["target_precision"], 2),
        "13-m-cmp-threshold": u.num(cmp["threshold"], 4),
        "13-m-cmp-dev-f1": u.num(cmp["dev_f1"], 3),
        "13-m-cmp-dev-precision": u.num(cmp["dev_precision"], 3),
        "13-m-cmp-dev-recall": u.num(cmp["dev_recall"], 3),
        "13-m-cmp-called": cmp["dev_pairs_called"],
        "13-m-resamples": v1["bootstrap"]["resamples"],
        "13-m-eval-seconds": u.num(v1["seconds"], 1),
        "13-m-own-tp": own_row["tp"],
        "13-m-own-true": own_row["true_matches"],
        "13-m-own-test-pairs": own_row["pairs"],
        "13-m-onnx-pairs": onnx["pairs_checked"],
        "13-m-onnx-diff": gh.Raw(rf"\num{{{onnx['largest_score_difference']:.1e}}}"),
        "13-m-onnx-tol": gh.Raw(rf"\num{{{onnx['tolerance']:.0e}}}"),
        "13-m-onnx-timed": onnx["pairs_timed"],
        "13-m-onnx-seconds": u.num(onnx["seconds_for_1000_pairs"], 2),
        "13-m-onnx-peak": onnx["peak_memory_mb"],
        "13-m-onnxruntime": onnx["onnxruntime"],
        "13-m-threads": onnx["cpu_threads"],
        "13-m-revision": config["revision"][:8],
        "13-m-default": config["default"],
        "13-m-config-threshold": u.num(config["threshold"], 4),
        "13-m-labelled": pairs["labelled"],
        "13-m-usable": pairs["usable"],
        "13-m-unsure": pairs["dropped"]["unsure"],
        "13-m-split-dev": pairs["dev"],
        "13-m-split-test": pairs["test"],
        "13-m-split-out": pairs["left_out_across_the_split"],
        "13-m-dev-families": pairs["dev_families"],
        "13-m-test-families": pairs["test_families"],
        "13-m-kappa": u.num(gate["agree1_four_class_kappa"], 3),
        "13-m-kappa-needed": u.num(gate["kappa_needed"], 2),
        "13-m-rapidfuzz": base["rapidfuzz_version"],
        "13-m-baseline-date": gh.format_date(base["created"]),
    }


def generate(out: Path, root: Path = u.ROOT) -> list[Path]:
    v1 = u.load(V1, root)
    training = u.load(TRAINING, root)
    onnx = u.load(ONNX, root)
    base = u.load(BASELINE, root)
    config = u.load(CONFIG, root)
    models_md = u.text(MODELS, root)
    common: dict[str, Any] = {"generator": GENERATOR}
    return [
        u.write_table(
            out / "matcher-data.tex",
            ["Source", "Train pairs", "Train matches", "Dev pairs", "Dev matches"],
            data_rows(training),
            caption="The matcher's training and dev pairs, by source.",
            source=TRAINING,
            label="13:tab:matcher-data",
            colspec="l r r r r",
            **common,
        ),
        u.write_table(
            out / "matcher-training.tex",
            ["Epoch", "Minutes", "Mean loss", "Dev threshold", "Dev precision", "Dev recall"],
            training_rows(training),
            caption="Training history: each epoch's loss and what its checkpoint gave on dev.",
            source=TRAINING,
            label="13:tab:matcher-training",
            colspec="r r r r r r",
            **common,
        ),
        u.write_table(
            out / "matcher-test.tex",
            ["Test set", "Method", "Threshold", "TP", "FP", "FN", "Precision", "Recall", "F1"],
            test_rows(v1),
            caption="The matcher against fuzzy matching on the test sets, with 95% bootstrap intervals.",
            source=V1,
            label="13:tab:matcher-test",
            colspec="L{2.3cm} L{1.9cm} r r r r L{1.75cm} L{1.75cm} L{1.75cm}",
            long=True,
            **common,
        ),
        u.write_table(
            out / "fuzzy-baseline.tex",
            ["Test set", "Text", "Thr.", "Dev F1", "Pairs", "Matches", "P", "R", "F1", "Hard negatives matched"],
            baseline_rows(base),
            caption="The fuzzy title baseline on every test set (scorer token_set_ratio).",
            source=BASELINE,
            label="13:tab:fuzzy-baseline",
            colspec="L{2.9cm} L{1.3cm} r r r r r r r L{1.5cm}",
            long=True,
            **common,
        ),
        u.write_table(
            out / "own-called.tex",
            ["True label", "Test pairs", "Called a match, dev choice", "Called a match, WDC choice"],
            called_rows(base),
            caption="Fuzzy matching on our own test side: pairs called a match, by true label.",
            source=BASELINE,
            label="13:tab:own-called",
            colspec="l r r r",
            **common,
        ),
        u.write_table(
            out / "matcher-serving.tex",
            ["What", "Time", "Method", "Peak memory"],
            serving_rows(models_md),
            caption="The matcher in the match stage, measured on a Windows laptop with 16 threads.",
            source=MODELS,
            label="13:tab:matcher-serving",
            colspec="L{5.6cm} l L{3.2cm} L{3.6cm}",
            **common,
        ),
        gh.write_values(
            out / "values-matcher.tex",
            values(v1, training, onnx, base, config),
            source=[V1, TRAINING, ONNX, BASELINE, CONFIG],
            generator=GENERATOR,
        ),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=u.OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
