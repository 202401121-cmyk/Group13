"""The promotional comment classifier's record for the floors (US-36, S6-17): its held-out F1, how far that beats the
US-13 rules, its false positives on genuine comments, the weight honest text keeps in the app, and the time to score
200 comments.

Run from backend/:  python -m evals.promo_risk     (writes evals/results/promo-risk.json)

The quality numbers come from ml/results/promo_risk.json, which ml/scripts/promo_train.py wrote when it trained the
model and scored the two held-out YouTube videos in one final run (an earlier debug run also scored them; the results
file says exactly how: held_out_runs). It is read as data, never imported: the backend never imports from ml/. They
become floors only for the model that ships: the record is written only when config/promo_risk_model.json is the file
the results name (the same SHA-256) and passes its own checks. If the gate kept the model back, the record says so and
holds no floor, as the app then uses the rules.

The honest-text check (S6-17 review H1) runs the app's own scoring (app/promo/) on texts people wrote honestly: Ott's
truthful hotel reviews (long), WikiSQE's untagged sentences (short) and genuine comments with a link, plus the held-out
spam for its weights only. They come from ml/data/interim/promo_honest.jsonl, which ml/scripts/promo_amend.py writes
from the raw data (git-ignored, never committed). Each group is scored as one search, as the app scores it now and as
it did before the review (no prior shift, no length guard, no minimum length for near-copies), with time enough for
the model to score every text. Their mean weights become floors, never below the 0.9 target once met.

The time is measured here, on this machine: the app's own scoring of 200 made-up comments, median and slowest of RUNS
runs. It is reported, not held to a floor: it depends on the machine and on what else runs on it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import random
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.promo.model import ModelUnavailable, PromoModel, read_model
from app.promo.risk import as_read, score_comments
from app.promo.settings import CONFIG_DIR, PromoSettings, load_promo_settings

from .run_baselines import BACKEND, RESULTS_DIR

PROMO_OUT = RESULTS_DIR / "promo-risk.json"
ML_RESULTS = BACKEND.parent / "ml" / "results" / "promo_risk.json"
HONEST = BACKEND.parent / "ml" / "data" / "interim" / "promo_honest.jsonl"
RUNNER = "python -m evals.promo_risk"
RUNS = 15
SOURCE = (
    "ml/results/promo_risk.json (ml/scripts/promo_train.py, the two held-out YouTube videos, scored in one final run; "
    "an earlier debug run also scored them, see held_out_runs there)"
)
HONEST_SOURCE = (
    "ml/data/interim/promo_honest.jsonl (ml/scripts/promo_amend.py, from the raw data; not committed), app.promo"
)
COMMENTS = 200
MEASURE_COMMENTS = 100_000  # every text of a group is scored by the model
SEED = 36
MEASURE_SHARE_S = 10.0  # the most a share may be: the honest-text check measures the model, never the time share
# The honest groups that become floors, by measure id; the held-out spam is reported, never floored.
FLOORED = {
    "ott_truthful": ("promo.honest_long.mean_weight", "Ott's truthful hotel reviews (long)"),
    "wikisqe_untagged": ("promo.honest_short.mean_weight", "WikiSQE's untagged validation and test sentences (short)"),
    "genuine_with_link": ("promo.honest_with_link.mean_weight", "genuine comments with a link, from every set"),
}
# Made-up words for made-up comments of 2 to 80 words (never dataset text).
_WORDS_TEXT = (
    "the battery lasts all day and the keyboard is good but screen is dim for coding work i bought it last year "
    "price was fine fan noise heat under load ram ssd laptop returned replaced service centre warranty speakers "
    "webcam trackpad charger weight thin light build quality display brightness"
)


class MissingHonestTexts(Exception):
    """The honest-text file is not there: python ml/scripts/promo_amend.py writes it."""


def made_up_comments(count: int = COMMENTS, seed: int = SEED) -> list[str]:
    rng = random.Random(seed)
    words = _WORDS_TEXT.split()
    return [" ".join(rng.choice(words) for _ in range(rng.randint(2, 80))) for _ in range(count)]


def timing(runs: int = RUNS) -> dict[str, Any]:
    """The app's scoring of 200 made-up comments, as one search scores them: near-copies, features and the model."""
    settings = load_promo_settings()
    model = read_model(CONFIG_DIR / settings.model_file, settings.model_sha256)
    texts = made_up_comments()
    seconds = []
    for _ in range(runs):
        started = time.perf_counter()
        score_comments(texts, settings, model)
        seconds.append(time.perf_counter() - started)
    return {
        "comments": len(texts),
        "mean_characters": round(statistics.mean(len(t) for t in texts), 1),
        "runs": runs,
        "median_ms": round(statistics.median(seconds) * 1000, 1),
        "fastest_ms": round(min(seconds) * 1000, 1),
        "slowest_ms": round(max(seconds) * 1000, 1),
        "target_ms": 100,
        "embedding_ms": 0.0,
        "covers": "near-copies, features, TF-IDF and the calibrated probability; the shipped model uses no embedding",
        "machine": f"{platform.processor() or platform.machine()}, Python {platform.python_version()}",
    }


def _with(settings: PromoSettings, **changes: Any) -> PromoSettings:
    return PromoSettings.model_validate({**settings.model_dump(), **changes})


def before_review(settings: PromoSettings) -> PromoSettings:
    """The app's settings as they were before the review: no prior shift, no length guard, any length a near-copy."""
    return _with(
        settings,
        weight_prior=None,
        length_guard=False,
        near_copy_min_chars=0,
        near_copy_min_words=0,
        time_share_s=MEASURE_SHARE_S,
        max_comments=MEASURE_COMMENTS,
    )


def _mean_weight(texts: list[str], settings: PromoSettings, model: PromoModel) -> float:
    return round(statistics.mean(v.weight for v in score_comments(texts, settings, model)), 4)


def honest_weights(path: Path, settings: PromoSettings, model: PromoModel) -> dict[str, Any]:
    """Each group's mean weight in the app, now and before the review, with its size. Never a text."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as exc:
        raise MissingHonestTexts("run python ml/scripts/promo_amend.py first") from exc
    groups: dict[str, list[str]] = {}
    for row in (json.loads(line) for line in lines if line.strip()):
        groups.setdefault(str(row["group"]), []).append(str(row["text"]))
    now = _with(settings, time_share_s=MEASURE_SHARE_S, max_comments=MEASURE_COMMENTS)
    return {
        group: {
            "texts": len(texts),
            "before": _mean_weight(texts, before_review(settings), model),
            "after": _mean_weight([as_read(t, youtube=False) for t in texts], now, model),
        }
        for group, texts in sorted(groups.items())
    }


def _measure(measure_id: str, value: float, unit: str, detail: str, source: str = SOURCE) -> dict[str, Any]:
    return {"id": measure_id, "value": value, "unit": unit, "status": "measured", "source": source, "detail": detail}


def measures(ml: dict[str, Any], honest: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    held = ml["held_out"]
    model, rules = held["model"], held["rules"]
    found = [
        _measure(
            "promo.held_out.f1",
            model["f1"],
            "rate",
            f"F1 for the promotional class on {model['n']} held-out YouTube comments ({model['promotional']} "
            "promotional), at the threshold set on validation",
        ),
        _measure(
            "promo.held_out.f1_over_rules",
            round(model["f1"] - rules["f1"], 4),
            "difference",
            f"the model's held-out F1 less the US-13 rules' ({rules['f1']}); paired bootstrap 95% interval "
            f"{held['bootstrap']['f1_difference']}",
        ),
        _measure(
            "promo.held_out.fpr_genuine",
            model["fpr_genuine"],
            "rate",
            f"share of the {model['confusion']['fp'] + model['confusion']['tn']} genuine held-out comments flagged",
        ),
    ]
    for group, (measure_id, what) in FLOORED.items():
        entry = (honest or {}).get(group)
        if entry is not None:
            detail = f"mean weight the app gives {entry['texts']} {what}; {entry['before']} before the review"
            found.append(_measure(measure_id, entry["after"], "rate", detail, HONEST_SOURCE))
    return found


def build(
    ml: dict[str, Any], shipped: Path, commit: str, runs: int = RUNS, honest_path: Path = HONEST
) -> dict[str, Any]:
    """The record. Floors only for the model that ships: the file the results name, passing its checks."""
    record: dict[str, Any] = {
        "generated": datetime.now(UTC).date().isoformat(),
        "commit": commit,
        "runner": RUNNER,
        "trained": {"generated": ml["generated"], "commit": ml["commit"], "chosen": ml["chosen"]["model"]},
        "held_out_runs": ml.get("held_out_runs"),
        "gate": ml["gate"],
        "measures": [],
    }
    if not ml["gate"]["ships"]:
        record["note"] = "The ship gate kept the model back, so the app uses the US-13 rules and no floor is set."
        return record
    digest = hashlib.sha256(shipped.read_bytes()).hexdigest() if shipped.exists() else None
    if digest != ml["export"]["sha256"]:
        raise ModelUnavailable("config/promo_risk_model.json is not the file the training results name")
    settings = load_promo_settings()
    model = read_model(shipped, settings.model_sha256)  # the pin, and its own made-up checks
    record["honest_weights"] = honest_weights(honest_path, settings, model)
    record["measures"] = measures(ml, record["honest_weights"])
    record["timing"] = timing(runs)
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.promo_risk", description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out-dir", type=Path, default=None, help=f"default: {RESULTS_DIR.as_posix()}")
    args = parser.parse_args(argv)
    from scripts.eval_trust import current_commit

    ml = json.loads(ML_RESULTS.read_text(encoding="utf-8"))
    try:
        record = build(ml, CONFIG_DIR / load_promo_settings().model_file, current_commit())
    except ModelUnavailable as exc:
        print(f"Not written: {exc.reason}")
        return 1
    except MissingHonestTexts as exc:
        print(f"Not written: {exc}")
        return 1
    for m in record["measures"]:
        print(f"{m['id']:36} {m['value']}")
    for group, entry in record.get("honest_weights", {}).items():
        print(f"{group:20} {entry['texts']:4} texts: mean weight {entry['before']} before, {entry['after']} now")
    if "timing" in record:
        print(f"200 comments scored in {record['timing']['median_ms']} ms (median of {record['timing']['runs']})")
    out = (args.out_dir or RESULTS_DIR) / PROMO_OUT.name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes((json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print(f"Written: {out.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
