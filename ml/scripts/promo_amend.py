"""Adds the S6-17 review's facts to the shipped promotional model and its results, with no retraining (US-36).

Usage (from the repository root, after python ml/scripts/fetch_promo_data.py and promo_train.py):
  python ml/scripts/promo_amend.py

1. The model file (backend/config/promo_risk_model.json) gets promo_train.training_metadata(): the calibration's
   prevalence and the 99th percentile of comment length, both from the training videos only, and the licences. No
   weight, threshold or check changes: the file scores every comment exactly as before.
2. ml/results/promo_risk.json gets the new file's size and SHA-256, the held-out runs as they happened (HELD_OUT_RUNS),
   and an analysis (M5): F1 on the held-out comments with no near-copy (0.9 or more) in the training videos, scored by
   the exported file. It is an analysis only: no choice is made on it. promo_risk.md is written again from the JSON.
3. The export rule (promo_model.drop_banned): a vocabulary term holding an AI tool's name is dropped. The results get
   how many texts of each set hold a dropped term, proof that every other text scores exactly as before, and what the
   held-out numbers become (a disclosed extra scoring of the held-out videos; no choice is made on it).
4. ml/data/interim/promo_honest.jsonl (git-ignored, never committed) gets the texts the app's honest-text check reads
   (backend/evals/promo_risk.py): Ott's truthful reviews, WikiSQE's untagged validation and test sentences, genuine
   comments with a link, and the held-out spam (for its weights only).
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from check_labels import use_utf8_stdout
from promo_data import Item
from promo_features import NEAR_DUPLICATE_AT, char_grams, link_count, normalise, rules_flag, word_grams
from promo_model import drop_banned, probabilities
from promo_train import (
    HELD_OUT_RUNS,
    MODEL_OUT,
    RAW_DIR,
    REPORT,
    RESULTS,
    ROOT,
    Data,
    confusion,
    f1_of,
    load_data,
    load_phrases,
    report_md,
    training_metadata,
)
from rapidfuzz import fuzz, process

HONEST = ROOT / "ml" / "data" / "interim" / "promo_honest.jsonl"


def dump(model: Mapping[str, Any]) -> bytes:
    """The model file's bytes, written as promo_train.run() writes them."""
    return (json.dumps(model, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")


def unseen(held: Sequence[Item], train: Sequence[Item]) -> list[Item]:
    """The held-out comments with no near-copy (NEAR_DUPLICATE_AT or more) among the training comments."""
    if not held or not train:
        return list(held)
    left, right = [normalise(i.text) for i in held], [normalise(i.text) for i in train]
    matrix = process.cdist(left, right, scorer=fuzz.ratio, dtype=np.float64, workers=-1) / 100.0
    empty = np.array([not t for t in right])
    matrix[:, empty] = 0.0
    best = matrix.max(axis=1)
    return [item for item, text, score in zip(held, left, best, strict=True) if not text or score < NEAR_DUPLICATE_AT]


def analysis(model: Mapping[str, Any], data: Data, phrases: Sequence[str]) -> dict[str, Any]:
    """M5: model and rules F1 on the held-out comments unseen in the training videos. No choice is made on it."""
    subset = unseen(data.youtube_test, data.youtube_train)
    y = np.array([i.label for i in subset], dtype=np.int64)
    p = np.array(probabilities(model, [i.text for i in subset], [i.near_duplicate for i in subset]))
    rules = np.array([rules_flag(i.text, i.near_duplicate, phrases) for i in subset], dtype=bool)
    return {
        "what": "held-out comments with no near-copy (ratio 0.9 or more) in videos 1 to 3; an analysis, no choice made",
        "comments": len(subset),
        "promotional": int(y.sum()),
        "model_f1": round(f1_of(confusion(y, p >= float(model["threshold"]))), 4),
        "rules_f1": round(f1_of(confusion(y, rules)), 4),
    }


def holds(text: str, terms: set[str]) -> bool:
    norm = normalise(text)
    return bool(terms) and not terms.isdisjoint({*word_grams(norm), *char_grams(norm)})


def banned_report(
    before: Mapping[str, Any], after: Mapping[str, Any], dropped: Sequence[str], data: Data
) -> dict[str, Any]:
    """Which texts the export rule touches, by set, and proof that no other text's score moved. Never a term or text."""
    terms = set(dropped)
    sets = {
        "training": [*data.youtube_train, *data.side("train")],
        "validation": [*data.youtube_train, *data.side("val")],  # the out-of-fold videos, and SMS and WikiSQE's val
        "held_out": data.youtube_test,
        "stress": [*data.side("test"), *data.ott, *data.pops],
    }
    counts = {name: sum(holds(i.text, terms) for i in items) for name, items in sets.items()}
    every = {i.text: i for items in sets.values() for i in items}
    without = [i for i in every.values() if not holds(i.text, terms)]
    p_before = probabilities(before, [i.text for i in without], [i.near_duplicate for i in without])
    p_after = probabilities(after, [i.text for i in without], [i.near_duplicate for i in without])
    held = data.youtube_test
    y = np.array([i.label for i in held], dtype=np.int64)
    threshold = float(after["threshold"])
    old = np.array(probabilities(before, [i.text for i in held], [i.near_duplicate for i in held])) >= threshold
    new = np.array(probabilities(after, [i.text for i in held], [i.near_duplicate for i in held])) >= threshold
    return {
        "rule": "a TF-IDF term holding an AI tool's name (the repository's banned list) is dropped at export",
        "terms_dropped": len(terms),
        "texts_holding_a_dropped_term": counts,
        "texts_without_one": len(without),
        "largest_score_change_without_one": max(
            (abs(a - b) for a, b in zip(p_before, p_after, strict=True)), default=0.0
        ),
        "held_out_flags_changed": int(np.sum(old != new)),
        "held_out_f1_before": round(f1_of(confusion(y, old)), 4),
        "held_out_f1_after": round(f1_of(confusion(y, new)), 4),
        "note": "the held-out videos were scored again for this check only; no choice was made on it",
    }


def honest_rows(data: Data) -> list[dict[str, str]]:
    """The texts of the app's honest-text check, by group. Written to a git-ignored file, never committed."""
    rows = [{"group": "ott_truthful", "text": i.text} for i in data.ott if i.label == 0]
    rows += [
        {"group": "wikisqe_untagged", "text": i.text} for i in data.wiki if i.label == 0 and i.split in ("val", "test")
    ]
    genuine = [*data.youtube_train, *data.youtube_test, *data.sms, *data.wiki, *data.ott]
    rows += [{"group": "genuine_with_link", "text": i.text} for i in genuine if i.label == 0 and link_count(i.text)]
    rows += [{"group": "held_out_spam", "text": i.text} for i in data.youtube_test if i.label == 1]
    return rows


def amend(
    data: Data,
    phrases: Sequence[str],
    model_path: Path,
    results_path: Path,
    report_path: Path,
    honest_path: Path,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    model = json.loads(model_path.read_text(encoding="utf-8"))
    original = copy.deepcopy(model)
    checks = model.get("checks", [])
    texts, near = [c["text"] for c in checks], [c["near_duplicate"] for c in checks]
    before = probabilities(model, texts, near)
    model.update(training_metadata(data))
    dropped = drop_banned(model)
    assert probabilities(model, texts, near) == before  # neither the facts added nor the export rule moves a check
    body = dump(model)
    model_path.write_bytes(body)
    results: dict[str, Any] = json.loads(results_path.read_text(encoding="utf-8"))
    results["export"] = {**results["export"], "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    results["held_out_runs"] = HELD_OUT_RUNS
    results["held_out_analysis"] = analysis(model, data, phrases)
    results["metadata"] = {k: model[k] for k in ("calibration_prevalence", "length_p99")}
    results["export_rules"] = banned_report(original, model, dropped, data)
    results_path.write_bytes((json.dumps(results, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    report_path.write_bytes(report_md(results).encode("utf-8"))
    honest_path.parent.mkdir(parents=True, exist_ok=True)
    honest_path.write_bytes(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in honest_rows(data)).encode("utf-8")
    )
    log(f"model file: {len(body)} bytes, sha256 {results['export']['sha256']}")
    log(f"analysis: {results['held_out_analysis']}")
    return results


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_stdout()
    del argv
    amend(load_data(RAW_DIR), load_phrases(), MODEL_OUT, RESULTS, REPORT, HONEST)
    return 0


if __name__ == "__main__":
    sys.exit(main())
