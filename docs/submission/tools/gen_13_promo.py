"""DOC-13: the promotional comment risk score's model card (US-36).

Reads ml/results/promo_risk.json (training, choice, held-out results and stress tests), backend/evals/results/
promo-risk.json (the app's weights and speed), backend/config/promo.yaml and promo_risk_model.json (the shipped
settings and model file) and the floors in backend/evals/thresholds.yaml. Writes tables and values into
docs/submission/13-ml/generated/.

Run: python docs/submission/tools/gen_13_promo.py [--out DIR]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import gen_13_util as u
import gen_helpers as gh

GENERATOR = "gen_13_promo.py"
NUMBER_WORDS = {1: "one"}
TRAINED = "ml/results/promo_risk.json"
APP = "backend/evals/results/promo-risk.json"
CONFIG = "backend/config/promo.yaml"
MODEL = "backend/config/promo_risk_model.json"
THRESHOLDS = "backend/evals/thresholds.yaml"

SPLITS = {
    "youtube_train": "YouTube, videos 1 to 3 (training)",
    "youtube_held_out": "YouTube, videos 4 and 5 (held-out test)",
    "sms_train": "SMS, training",
    "sms_val": "SMS, validation (made, never used)",
    "sms_test": "SMS, test (stress)",
    "wikisqe_train": "WikiSQE, training",
    "wikisqe_val": "WikiSQE, validation (made, never used)",
    "wikisqe_test": "WikiSQE, test (stress)",
    "ott_positive": "Ott, deceptive against truthful (stress)",
    "pops_vs_ott_truthful": "POPS against Ott's truthful (stress)",
}
MODELS = {
    "lr_tfidf": "Logistic regression, TF-IDF",
    "svm_tfidf": "Linear SVM, TF-IDF",
    "lr_embedding": "Logistic regression, embeddings",
    "average": "Calibrated average of the best two",
}
STRESS = {
    "sms_test": "SMS test",
    "wikisqe_test": "WikiSQE test",
    "ott_positive": "Ott: deceptive against truthful",
    "pops_vs_ott_truthful": "POPS against Ott's truthful",
}
WEIGHTS = {
    "ott_truthful": ("Ott's truthful hotel reviews (long)", "promo.honest_long.mean_weight"),
    "wikisqe_untagged": ("WikiSQE's untagged sentences (short)", "promo.honest_short.mean_weight"),
    "genuine_with_link": ("Genuine comments with a link", "promo.honest_with_link.mean_weight"),
    "held_out_spam": ("Held-out spam (no floor)", None),
}


def split_rows(record: Any) -> list[list[object]]:
    counts = record["splits"]["counts"]
    return [[name, u.count(counts[k]["comments"]), u.count(counts[k]["promotional"])] for k, name in SPLITS.items()]


def search_rows(record: Any) -> list[list[object]]:
    """Every C tried for each model, with the chosen C of each marked."""
    rows: list[list[object]] = []
    for key, tries in record["search"].items():
        best = record["validation"][key]["members"][0]["C"]
        for t in tries:
            mark = " (best)" if t["C"] == best else ""
            rows.append(
                [MODELS[key], u.num(t["C"], 2) + mark, u.num(t["validation_f1"], 4), u.num(t["fpr_genuine"], 4)]
            )
    return rows


def model_rows(record: Any) -> list[list[object]]:
    """Each model at its best C, as compared on validation, the chosen one first."""
    return [
        [
            MODELS[key],
            u.num(v["f1"], 4),
            u.num(v["fpr_genuine"], 4),
            "chosen" if key == record["chosen"]["model"] else "",
        ]
        for key, v in record["validation"].items()
    ]


def _side(name: str, r: Any, f1_ci: Sequence[float]) -> list[object]:
    c = r["confusion"]
    at = r["precision_at_prevalence"]
    return [
        name,
        u.num(r["precision"], 3),
        u.num(r["recall"], 3),
        u.with_interval(r["f1"], f1_ci),
        f"{u.num(r['fpr_genuine'], 4)} ({u.count(c['fp'])} of {u.count(c['fp'] + c['tn'])})",
        u.num(r["pr_auc"], 3),
        u.num(at["0.05"], 3),
        u.num(at["0.10"], 3),
    ]


def held_out_rows(record: Any) -> list[list[object]]:
    h = record["held_out"]
    b = h["bootstrap"]
    return [_side("Model", h["model"], b["model_f1"]), _side("US-13 rules", h["rules"], b["rules_f1"])]


def confusion_rows(record: Any) -> list[list[object]]:
    h = record["held_out"]
    rows: list[list[object]] = []
    for name, key in (("Model", "model"), ("US-13 rules", "rules")):
        c = h[key]["confusion"]
        rows.append([name, u.count(c["tp"]), u.count(c["fn"]), u.count(c["fp"]), u.count(c["tn"])])
    return rows


def video_rows(record: Any) -> list[list[object]]:
    rows: list[list[object]] = []
    for video, v in record["held_out_per_video"].items():
        b = v["bootstrap"]
        rows.append(
            [
                video.split("-", 1)[1],
                u.count(v["model"]["n"]),
                u.with_interval(v["model"]["f1"], b["model_f1"]),
                u.with_interval(v["rules"]["f1"], b["rules_f1"]),
                u.num(v["model"]["fpr_genuine"], 4),
            ]
        )
    return rows


def stress_rows(record: Any) -> list[list[object]]:
    rows: list[list[object]] = []
    for key, name in STRESS.items():
        s = record["stress"][key]
        rows.append(
            [
                f"{name} ({u.count(s['model']['n'])})",
                u.num(s["model"]["f1"], 3),
                u.num(s["model"]["fpr_genuine"], 3),
                u.num(s["model"]["pr_auc"], 3),
                u.num(s["rules"]["f1"], 3),
                u.num(s["rules"]["fpr_genuine"], 3),
                u.num(s["rules"]["pr_auc"], 3),
            ]
        )
    return rows


def weight_rows(app: Any, thresholds: Any) -> list[list[object]]:
    """The app's mean weight per group of honest text, before the review and now, with each floor and target."""
    rows: list[list[object]] = []
    for key, (name, measure) in WEIGHTS.items():
        w = app["honest_weights"][key]
        if measure is None:
            rows.append([name, u.count(w["texts"]), u.num(w["before"], 3), u.num(w["after"], 3), "-", "-"])
            continue
        m = thresholds["measures"][measure]
        target = m["target"]
        rows.append(
            [
                name,
                u.count(w["texts"]),
                u.num(w["before"], 3),
                u.num(w["after"], 3),
                u.num(m["floor"], 4),
                f"{u.num(target['value'], 1)}, {target['note']}",
            ]
        )
    return rows


def values(trained: Any, app: Any, config: Any, model: Any, thresholds: Any) -> dict[str, object]:
    chosen = trained["chosen"]
    h = trained["held_out"]
    b = h["bootstrap"]
    ex = trained["export"]
    er = trained["export_rules"]
    holding = er["texts_holding_a_dropped_term"]
    t = app["timing"]
    member = model["members"][0]
    analysis = trained["held_out_analysis"]
    stripped = trained["links_stripped"]
    measures = thresholds["measures"]
    counts = trained["splits"]["counts"]
    return {
        "13-p-date": gh.format_date(trained["generated"]),
        "13-p-commit": trained["commit"],
        "13-p-app-date": gh.format_date(app["generated"]),
        "13-p-app-commit": app["commit"],
        "13-p-sklearn": trained["versions"]["scikit-learn"],
        "13-p-seconds": u.num(trained["seconds"], 1),
        "13-p-phrases": trained["rules"]["phrases"],
        "13-p-word-terms": len(member["word"]),
        "13-p-char-terms": len(member["char"]),
        "13-p-c": u.num(chosen["members"][0]["C"], 0),
        "13-p-a": u.num(chosen["calibration"]["a"], 4),
        "13-p-b": u.num(chosen["calibration"]["b"], 4),
        "13-p-threshold": u.num(chosen["threshold"], 4),
        "13-p-val-f1": u.num(chosen["validation_f1"], 4),
        "13-p-train-comments": counts["youtube_train"]["comments"],
        "13-p-train-promo": counts["youtube_train"]["promotional"],
        "13-p-held-comments": h["model"]["n"],
        "13-p-held-promo": h["model"]["promotional"],
        "13-p-held-genuine": h["model"]["n"] - h["model"]["promotional"],
        "13-p-model-f1": u.num(h["model"]["f1"], 3),
        "13-p-rules-f1": u.num(h["rules"]["f1"], 3),
        "13-p-model-fpr": u.num(h["model"]["fpr_genuine"], 4),
        "13-p-rules-fpr": u.num(h["rules"]["fpr_genuine"], 3),
        "13-p-resamples": u.count(b["resamples"]),
        "13-p-seed": str(b["seed"]),
        "13-p-diff-ci": u.interval(b["f1_difference"]),
        "13-p-diff-share": u.pct(b["difference_above_zero_share"], 0),
        "13-p-genuine-links": h["model"]["genuine_with_links"],
        "13-p-unseen": analysis["comments"],
        "13-p-unseen-promo": analysis["promotional"],
        "13-p-unseen-model": u.num(analysis["model_f1"], 3),
        "13-p-unseen-rules": u.num(analysis["rules_f1"], 3),
        "13-p-stripped-model": u.num(stripped["model"]["f1"], 3),
        "13-p-stripped-recall": u.num(stripped["model"]["recall"], 3),
        "13-p-stripped-rules": u.num(stripped["rules"]["f1"], 3),
        "13-p-prevalence": u.num(trained["metadata"]["calibration_prevalence"], 3),
        "13-p-length-p99": u.num(trained["metadata"]["length_p99"], 0),
        "13-p-bytes": u.count(ex["bytes"]),
        "13-p-sha": ex["sha256"][:12],
        "13-p-export-diff": gh.Raw(rf"\num{{{ex['max_difference_from_trained_model']:.1e}}}"),
        "13-p-dropped": er["terms_dropped"],
        "13-p-dropped-word": NUMBER_WORDS.get(er["terms_dropped"], str(er["terms_dropped"])),
        "13-p-dropped-train": holding["training"],
        "13-p-dropped-val": holding["validation"],
        "13-p-dropped-held": holding["held_out"],
        "13-p-dropped-stress": holding["stress"],
        "13-p-without-term": u.count(er["texts_without_one"]),
        "13-p-change-without": u.num(er["largest_score_change_without_one"], 1),
        "13-p-weight-prior": u.pct(config["weight_prior"], 0),
        "13-p-min-weight": u.num(config["min_weight"], 1),
        "13-p-copy-chars": config["near_copy_min_chars"],
        "13-p-copy-words": config["near_copy_min_words"],
        "13-p-near-dup": u.num(config["near_duplicate_at"], 1),
        "13-p-share": u.num(config["time_share_s"], 0),
        "13-p-max-comments": config["max_comments"],
        "13-p-time-comments": t["comments"],
        "13-p-time-chars": u.num(t["mean_characters"], 0),
        "13-p-time-runs": t["runs"],
        "13-p-time-median": u.num(t["median_ms"], 0),
        "13-p-time-fastest": u.num(t["fastest_ms"], 0),
        "13-p-time-slowest": u.num(t["slowest_ms"], 0),
        "13-p-time-target": t["target_ms"],
        "13-p-floor-f1": u.num(measures["promo.held_out.f1"]["floor"], 4),
        "13-p-floor-over": u.num(measures["promo.held_out.f1_over_rules"]["floor"], 4),
        "13-p-floor-fpr": u.num(measures["promo.held_out.fpr_genuine"]["floor"], 4),
        "13-p-target-fpr": u.pct(measures["promo.held_out.fpr_genuine"]["target"]["value"], 0),
        "13-p-ships": "ships" if app["gate"]["ships"] else "does not ship",
    }


def generate(out: Path, root: Path = u.ROOT) -> list[Path]:
    trained = u.load(TRAINED, root)
    app = u.load(APP, root)
    config = u.load(CONFIG, root)
    model = u.load(MODEL, root)
    thresholds = u.load(THRESHOLDS, root)
    g = GENERATOR
    return [
        u.write_table(
            out / "promo-splits.tex",
            ["Split", "Texts", "Promotional"],
            split_rows(trained),
            caption="The promotional classifier's data, by split.",
            source=TRAINED,
            label="13:tab:promo-splits",
            colspec="L{8cm} r r",
            generator=g,
        ),
        u.write_table(
            out / "promo-search.tex",
            ["Model", "C", "Validation F1", "False positives, genuine"],
            search_rows(trained),
            caption="Every C tried for each model, by leave-one-video-out validation.",
            source=TRAINED,
            label="13:tab:promo-search",
            colspec="L{5.6cm} l r r",
            generator=g,
        ),
        u.write_table(
            out / "promo-models.tex",
            ["Model", "Validation F1", "False positives, genuine", "Choice"],
            model_rows(trained),
            caption="The models compared on validation, each at its best C.",
            source=TRAINED,
            label="13:tab:promo-models",
            colspec="L{5.6cm} r r l",
            generator=g,
        ),
        u.write_table(
            out / "promo-held-out.tex",
            ["Method", "P", "R", "F1, 95% interval", "False positives, genuine", "PR-AUC", "P at 5%", "P at 10%"],
            held_out_rows(trained),
            caption="The model against the US-13 rules on the held-out videos, scored in one final run.",
            source=TRAINED,
            label="13:tab:promo-held-out",
            colspec="l r r L{2.4cm} L{2.4cm} r r r",
            generator=g,
        ),
        u.write_table(
            out / "promo-confusion.tex",
            ["Method", "Promotional caught", "Promotional missed", "Genuine flagged", "Genuine kept"],
            confusion_rows(trained),
            caption="Confusion counts on the held-out videos.",
            source=TRAINED,
            label="13:tab:promo-confusion",
            colspec="l r r r r",
            generator=g,
        ),
        u.write_table(
            out / "promo-videos.tex",
            ["Video", "Comments", "Model F1", "Rules F1", "Model false positives"],
            video_rows(trained),
            caption="Each held-out video on its own, with 95% bootstrap intervals.",
            source=TRAINED,
            label="13:tab:promo-videos",
            colspec="l r l l r",
            generator=g,
        ),
        u.write_table(
            out / "promo-stress.tex",
            ["Stress set (texts)", "Model F1", "Model FP", "Model PR-AUC", "Rules F1", "Rules FP", "Rules PR-AUC"],
            stress_rows(trained),
            caption="Stress tests, never trained on. FP is the false-positive rate on genuine texts.",
            source=TRAINED,
            label="13:tab:promo-stress",
            colspec="L{3.8cm} r r r r r r",
            generator=g,
        ),
        u.write_table(
            out / "promo-weights.tex",
            ["Group, each scored as one search", "Texts", "Before", "Now", "Floor", "Target"],
            weight_rows(app, thresholds),
            caption="The weight honest text keeps in the app, before the review and now (mean).",
            source=[APP, THRESHOLDS],
            label="13:tab:promo-weights",
            colspec="L{5.2cm} r r r r l",
            generator=g,
        ),
        gh.write_values(
            out / "values-promo.tex",
            values(trained, app, config, model, thresholds),
            source=[TRAINED, APP, CONFIG, MODEL, THRESHOLDS],
            generator=g,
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
