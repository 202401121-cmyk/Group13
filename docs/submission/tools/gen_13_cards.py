"""DOC-13: the model cards of source trust (US-16), the smart interview (US-04), ranking with uncertainty (US-19),
preference memory (US-06) and the citation check (US-22).

Reads the records each card names: ml/results/trust_learned.json and ml/labelling/conflicts.csv; the interview
simulator's records; us19-stability.json and unchecked-tier.json; the memory records; the citation records; the
floors in backend/evals/thresholds.yaml; and the settings in backend/config/ (trust.yaml, memory.yaml, nli.yaml) and
backend/app/decide/simulation.py (SIMULATIONS). Writes tables and values into docs/submission/13-ml/generated/.

Run: python docs/submission/tools/gen_13_cards.py [--out DIR]
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import gen_13_util as u
import gen_helpers as gh

GENERATOR = "gen_13_cards.py"
R = "backend/evals/results/"
TRUST = "ml/results/trust_learned.json"
CONFLICTS = "ml/labelling/conflicts.csv"
TRUST_YAML = "backend/config/trust.yaml"
SIMS = {
    "fixed": R + "interview-sim-fixed.json",
    "smart": R + "interview-sim-smart.json",
    "d69": R + "interview-sim-d69.json",
    "stop": R + "interview-sim-stop.json",
}
TUNE = R + "interview-tune.json"
STOP_TUNE = R + "interview-stop-tune.json"
STABILITY = R + "us19-stability.json"
UNCHECKED = R + "unchecked-tier.json"
SIMULATION = "backend/app/decide/simulation.py"
MEM_SIM = R + "memory-sim.json"
MEM_COST = R + "memory-cost.json"
MEM_CHECK = R + "memory-model-check-avx2.json"
MEM_YAML = "backend/config/memory.yaml"
CITATION = R + "citation.json"
CIT_CHECK = R + "citation-model-check-avx2.json"
EVIDENCE = R + "citation-evidence.json"
EVIDENCE_2 = R + "citation-evidence-2.json"
CIT_MEMORY = R + "citation-memory.json"
CIT_SERVICE = R + "citation-service.json"
SPLIT = "backend/evals/citation/split.json"
NLI_YAML = "backend/config/nli.yaml"
THRESHOLDS = "backend/evals/thresholds.yaml"

PLANNERS = {
    "fixed": "Fixed order (baseline)",
    "smart": "Smart planner, tuned (in the app)",
    "d69": "Smart planner, D-69's first numbers",
    "stop": "Product-aware stop (simulator only)",
}
METHODS = {"learned": "Learned trust", "tier_order": "Tier order (fallback)", "majority_vote": "Majority vote"}


# ---------------------------------------------------------------- source trust (US-16)


def trust_rows(record: Any) -> list[list[object]]:
    """Correct, wrong and unanswered conflicts per method, on all conflicts and on the fairer subset."""
    rows: list[list[object]] = []
    fair = record["source_not_a_claim"]["methods"]
    for key, name in METHODS.items():
        a, f = record["methods"][key], fair[key]
        rows.append(
            [
                name,
                u.count(a["correct"]),
                u.count(a["wrong"]),
                u.count(a["no_answer"]),
                u.num(a["accuracy"], 2),
                u.count(f["correct"]),
                u.count(f["wrong"]),
                u.count(f["no_answer"]),
                u.num(f["accuracy"], 2),
            ]
        )
    return rows


def _answer(value: str | None, correct: bool | None) -> str:
    if value is None:
        return "no answer"
    return f"{value} ({'right' if correct else 'wrong'})"


def conflict_rows(record: Any) -> list[list[object]]:
    """Each seeded conflict: its known answer and what each method chose."""
    return [
        [
            c["conflict_id"],
            c["category"].replace("_", " "),
            c["criterion"].replace("_", " "),
            u.count(c["claims"]),
            "yes" if c["answer_source_is_a_claim"] else "no",
            c["known_answer"],
            _answer(c["learned_answer"], c["learned_correct"]),
            _answer(c["tier_order_answer"], c["tier_order_correct"]),
            _answer(c["majority_vote_answer"], c["majority_vote_correct"]),
        ]
        for c in record["per_conflict"]
    ]


def weight_rows(record: Any) -> list[list[object]]:
    """The learned weight of each site that took part, highest first."""
    weights = record["learned_weights"]
    return [[site, u.num(w, 3)] for site, w in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))]


def conflict_people(conflicts_csv: str) -> str:
    """Who approved the known answers, as the file's added_by column names them."""
    names = sorted({row["added_by"] for row in csv.DictReader(io.StringIO(conflicts_csv))})
    return ", ".join(names)


# ---------------------------------------------------------------- smart interview (US-04)


def interview_rows(sims: dict[str, Any]) -> list[list[object]]:
    """Each planner on the test seed: questions, accuracy, weight error and how many fewer questions than fixed."""
    fixed_q = sims["fixed"]["summary"]["overall"]["questions_mean"]
    rows: list[list[object]] = []
    for key, name in PLANNERS.items():
        rec = sims[key]
        o = rec["summary"]["overall"]
        fewer = 1 - o["questions_mean"] / fixed_q
        rows.append(
            [
                name,
                f"{gh.format_date(rec['generated'])}, {rec['commit']}",
                u.count(o["shoppers"]),
                u.num(o["questions_mean"], 2),
                u.pct(fewer),
                u.num(o["accuracy"], 3),
                u.num(o["mae_mean"], 3),
            ]
        )
    return rows


def stop_tune_rows(record: Any) -> list[list[object]]:
    """The product-aware stop's tuning: the lowest share, every tenth, D-75's start and the chosen share."""
    chosen = record["chosen"]["share"]
    start = record["start"]["share"]
    first = record["rows"][0]["share"]
    rows: list[list[object]] = []
    for r in record["rows"]:
        share = r["share"]
        tenth = round(share * 100) % 10 == 0
        if not (tenth or share in (chosen, start, first)):
            continue
        note = "chosen" if share == chosen else ("D-75's start" if share == start else "")
        rows.append(
            [u.num(share, 2), u.num(r["questions"], 2), u.num(r["accuracy"], 4), u.num(r["mae"], 3), note or "-"]
        )
    return rows


# ---------------------------------------------------------------- ranking with uncertainty (US-19)


def stability_rows(record: Any) -> list[list[object]]:
    """Each decide brief, then the close brief: today's Spearman and the tie-aware one."""
    rows: list[list[object]] = []
    for brief, b in record["per_brief"].items():
        if not b["counted"]:
            rows.append([brief.replace("_", " "), u.count(b["shown"]), "not counted", "-", "-", "-"])
            continue
        t = b["untied"]
        rows.append(
            [
                brief.replace("_", " "),
                u.count(b["shown"]),
                u.num(b["median"], 4),
                u.num(b["lowest"], 4),
                u.num(t["median"], 4),
                u.num(t["lowest"], 4),
            ]
        )
    c = record["close"]
    rows.append(
        [
            gh.Raw(r"\textbf{close earbuds (D-74)}"),
            u.count(c["shown"]),
            u.num(c["median"], 4),
            u.num(c["lowest"], 4),
            u.num(c["untied"]["median"], 4),
            u.num(c["untied"]["lowest"], 4),
        ]
    )
    return rows


def unchecked_rows(record: Any) -> list[list[object]]:
    """Decide rerun on recorded inputs, without and with the unchecked tier (D-103)."""
    rows: list[list[object]] = []
    for label, key in (("US-51 searches", "us51_totals"), ("recorded gate runs", "gate_totals")):
        for when in ("before", "after"):
            t = record[key][when]
            rows.append(
                [
                    f"{label}, {'without' if when == 'before' else 'with'} the tier",
                    u.count(t["searches"]),
                    u.count(t["ranked"]),
                    u.count(t["checked"]),
                    u.count(t["tier"]),
                    u.count(t["cant_tell"]),
                    u.count(t["with_a_pick"]),
                ]
            )
    return rows


def simulations(code: str) -> int:
    """The number of simulations decide runs, read from its code."""
    return int(u.first_match(r"(?m)^SIMULATIONS = (\d+)", code).split("= ")[1])


# ---------------------------------------------------------------- memory (US-06) and citation (US-22) files


def memory_file_rows(record: Any) -> list[list[object]]:
    """Each ONNX file of the embedding model against the full model, smallest first."""
    files = sorted(record["files"].items(), key=lambda kv: kv[1]["bytes"])
    return [
        [
            gh.Raw(rf"\src{{{name}}}"),
            u.count(f["bytes"]),
            u.num(f["cosine_min"], 6),
            u.num(f["cosine_mean"], 6),
            u.count(f["under_min"]),
            u.num(f["ms_per_sentence"], 2),
        ]
        for name, f in files
    ]


def nli_file_rows(record: Any) -> list[list[object]]:
    """Each ONNX file of the NLI model against the full model, smallest first (ties by name)."""
    files = sorted(record["files"].items(), key=lambda kv: (kv[1]["bytes"], kv[0]))
    return [
        [
            gh.Raw(rf"\src{{{name}}}"),
            u.count(f["bytes"]),
            u.num(f["difference_max"], 4),
            u.num(f["difference_mean"], 4),
            u.count(f["over_tolerance"]),
            u.num(f["ms_per_pair"], 2),
        ]
        for name, f in files
    ]


def memory_rows(record: Any) -> list[list[object]]:
    s = record["summary"]
    return [
        [
            "Questions in the second session (mean)",
            u.num(s["questions_without_mean"], 1),
            u.num(s["questions_with_mean"], 1),
        ],
        ["Repeated questions, all shoppers", u.count(s["repeated_without"]), u.count(s["repeated_with"])],
        [
            "Accuracy (best match as the true weights give it)",
            u.num(s["accuracy_without"], 2),
            u.num(s["accuracy_with"], 2),
        ],
    ]


def citation_rows(record: Any, targets: Any) -> list[list[object]]:
    """The citation check on its 40 tuning pairs and its 60 held-out pairs, with the targets."""
    tune, test = record["tuning"], record["test"]
    ci = test["intervals_95"]
    return [
        [
            "Wrong sentences caught",
            u.pct(tune["caught"]),
            u.pct(test["caught"]) + " " + _pct_interval(ci["caught"]),
            "at least " + u.pct(targets["caught"], 0),
            u.verdict(test["caught"] >= targets["caught"]),
        ],
        [
            "Right sentences wrongly rejected",
            u.pct(tune["wrongly_rejected"]),
            u.pct(test["wrongly_rejected"]) + " " + _pct_interval(ci["wrongly_rejected"]),
            "at most " + u.pct(targets["wrongly_rejected"], 0),
            u.verdict(test["wrongly_rejected"] <= targets["wrongly_rejected"]),
        ],
    ]


def _pct_interval(bounds: Sequence[float]) -> str:
    return f"[{u.pct(bounds[0])}, {u.pct(bounds[1])}]"


def misjudged_rows(record: Any) -> list[list[object]]:
    return [
        [m["id"], u.num(m["entailment"], 4), "yes" if m["numbers_ok"] else "no"]
        for m in record["test"]["misjudged"]["rejected_right"]
    ]


def _sheet_row(name: str, sentences: int, part: Any) -> list[object]:
    ci = part["intervals_95"]
    return [
        name,
        u.count(sentences),
        f"{u.count(part['supported'])} / {u.count(part['unsupported'])}",
        u.pct(part["kept_supported"]) + " " + _pct_interval(ci["kept_supported"]),
        u.pct(part["caught_unsupported"]) + " " + _pct_interval(ci["caught_unsupported"]),
    ]


def sheet_rows(first: Any, second: Any) -> list[list[object]]:
    """The two people-labelled evidence sheets: the model and the 6-word rule."""
    n1, n2 = first["sentences"], second["sentences"]
    app_only = second["model_app_sentences_only"]
    return [
        _sheet_row("Sheet 1, the model", n1, first["model"]),
        _sheet_row("Sheet 1, the 6-word rule", n1, first["quote_rule"]),
        _sheet_row("Sheet 2, the model", n2, second["model"]),
        _sheet_row(
            "Sheet 2, the model, the app's sentences only", app_only["supported"] + app_only["unsupported"], app_only
        ),
        _sheet_row("Sheet 2, the 6-word rule", n2, second["quote_rule"]),
    ]


def floor(thresholds: Any, measure: str) -> Any:
    return thresholds["measures"][measure]


# ---------------------------------------------------------------- values


def values(d: dict[str, Any]) -> dict[str, object]:
    trust, table, conflicts_csv = d["trust"], d["trust_yaml"], d["conflicts"]
    sims, tune, stop_tune = d["sims"], d["tune"], d["stop_tune"]
    stab, unchecked, th = d["stability"], d["unchecked"], d["thresholds"]
    mem, cost, mem_check, mem_yaml = d["mem_sim"], d["mem_cost"], d["mem_check"], d["mem_yaml"]
    cit, ev1, ev2, cmem, svc, split, nli = (
        d["citation"],
        d["evidence"],
        d["evidence_2"],
        d["cit_memory"],
        d["cit_service"],
        d["split"],
        d["nli_yaml"],
    )
    stop = sims["stop"]
    s_settings = sims["smart"]["settings"]
    close = stab["close"]
    fixed_q = sims["fixed"]["summary"]["overall"]["questions_mean"]
    d69_q = sims["d69"]["summary"]["overall"]["questions_mean"]
    peak = cit["peak_memory"]
    m_peak = cost["peak_memory"]
    writers = cit["writers"]
    labelled = ev1["labelled_by"]
    target_ev = ev1["targets"]
    return {
        # source trust
        "13-t-date": gh.format_date(trust["date"]),
        "13-t-commit": trust["commit"].split(" ")[0],
        "13-t-conflicts": trust["conflicts"],
        "13-t-claims": trust["claims"],
        "13-t-fair": trust["source_not_a_claim"]["conflicts"],
        "13-t-rounds": trust["learned_rounds"],
        "13-t-sites": len(trust["learned_weights"]),
        "13-t-learned-correct": trust["methods"]["learned"]["correct"],
        "13-t-majority-correct": trust["methods"]["majority_vote"]["correct"],
        "13-t-tier-correct": trust["methods"]["tier_order"]["correct"],
        "13-t-prior-strength": table["prior_strength"],
        "13-t-max-rounds": table["max_rounds"],
        "13-t-min-change": u.num(table["min_weight_change"], 2),
        "13-t-min-sites": table["min_sites_to_learn"],
        "13-t-unknown-below": table["unknown_below"],
        "13-t-dispute-share": u.num(table["dispute_share"], 2),
        "13-t-approved-by": conflict_people(conflicts_csv),
        "13-t-floor": u.num(floor(th, "trust.learned_minus_majority")["floor"], 0),
        # smart interview
        "13-i-shoppers": sims["smart"]["summary"]["overall"]["shoppers"],
        "13-i-per-category": s_settings["shoppers_per_category"],
        "13-i-categories": len(s_settings["categories"]),
        "13-i-test-seed": str(s_settings["seed"]),
        "13-i-tune-seed": str(tune["settings"]["seed"]),
        "13-i-noise-sd": u.num(s_settings["noise_sd"], 1),
        "13-i-flip-rate": u.pct(s_settings["flip_rate"], 0),
        "13-i-products": s_settings["products_per_brief"],
        "13-i-grid": len(tune["rows"]),
        "13-i-prior-sd": u.num(tune["chosen"]["prior_sd"], 1),
        "13-i-exact-sd": u.num(tune["chosen"]["exact_sd"], 1),
        "13-i-settled-sd": u.num(tune["chosen"]["settled_sd"], 1),
        "13-i-d69-settled-sd": u.num(tune["d69"]["settled_sd"], 1),
        "13-i-fixed-q": u.num(fixed_q, 1),
        "13-i-fixed-acc": u.num(sims["fixed"]["summary"]["overall"]["accuracy"], 2),
        "13-i-d69-q": u.num(d69_q, 2),
        "13-i-d69-fewer": u.pct(1 - d69_q / fixed_q, 0),
        "13-i-d69-acc": u.num(sims["d69"]["summary"]["overall"]["accuracy"], 2),
        "13-i-stop-share": u.num(stop["stop"]["share"], 2),
        "13-i-stop-min": stop["stop"]["min_answers"],
        "13-i-stop-sims": stop["stop"]["simulations"],
        "13-i-stop-q": u.num(stop["bar"]["questions"], 2),
        "13-i-stop-acc": u.num(stop["bar"]["accuracy"], 3),
        "13-i-stop-fewer": u.pct(stop["bar"]["fewer_questions"]),
        "13-i-target-fewer": u.pct(stop["bar"]["target_fewer_questions"], 0),
        "13-i-target-q": u.num(fixed_q * (1 - stop["bar"]["target_fewer_questions"]), 1),
        "13-i-start-share": u.num(stop_tune["start"]["share"], 2),
        "13-i-start-q": u.num(stop_tune["start"]["questions"], 2),
        "13-i-tuned-q": u.num(stop_tune["chosen"]["questions"], 2),
        "13-i-tuned-acc": u.num(stop_tune["chosen"]["accuracy"], 3),
        "13-i-lowest-share": u.num(stop_tune["rows"][0]["share"], 2),
        "13-i-lowest-q": u.num(stop_tune["rows"][0]["questions"], 2),
        "13-i-lowest-acc": u.num(stop_tune["rows"][0]["accuracy"], 3),
        "13-i-floor": u.num(floor(th, "interview.fixed.accuracy")["floor"], 2),
        # ranking with uncertainty
        "13-r-simulations": d["simulations"],
        "13-r-changes": stab["changes_per_brief"],
        "13-r-shift": u.pct(stab["shift"], 0),
        "13-r-seed": str(stab["change_seed"]),
        "13-r-target": u.num(stab["target_median"], 1),
        "13-r-close-median": u.num(close["median"], 4),
        "13-r-close-lowest": u.num(close["lowest"], 4),
        "13-r-close-shown": close["shown"],
        "13-r-close-reordered": close["top3_reordered"],
        "13-r-close-positions": close["untied"]["positions"],
        "13-r-tie-groups": len(close["untied"]["tie_groups"]),
        "13-r-floor": u.num(floor(th, "decide.stability.close_median")["floor"], 4),
        "13-r-untied-floor": u.num(floor(th, "decide.stability.close_untied_median")["floor"], 2),
        "13-r-date": gh.format_date(stab["generated"]),
        "13-r-commit": stab["commit"],
        "13-r-unchecked-date": gh.format_date(unchecked["generated"]),
        "13-r-us51-picks-before": unchecked["us51_totals"]["before"]["with_a_pick"],
        "13-r-us51-picks-after": unchecked["us51_totals"]["after"]["with_a_pick"],
        "13-r-us51-ranked-before": unchecked["us51_totals"]["before"]["ranked"],
        "13-r-us51-ranked-after": unchecked["us51_totals"]["after"]["ranked"],
        # preference memory
        "13-e-revision": mem_yaml["revision"][:8],
        "13-e-file": mem_yaml["model_file"],
        "13-e-dimensions": mem_yaml["dimensions"],
        "13-e-top-k": mem_yaml["top_k"],
        "13-e-min-score": u.num(mem_yaml["min_score"], 1),
        "13-e-half-life": mem_yaml["half_life_days"],
        "13-e-share": u.num(mem_yaml["time_share_s"], 1),
        "13-e-check-cosine": u.num(mem_yaml["check_min_cosine"], 2),
        "13-e-sentences": mem_check["sentences"],
        "13-e-shoppers": mem["settings"]["shoppers"],
        "13-e-seed": str(mem["settings"]["seed"]),
        "13-e-gap": mem["settings"]["gap_days"],
        "13-e-reduction": u.pct(mem["summary"]["repeated_reduction"]),
        "13-e-remembered": u.num(mem["summary"]["remembered_mean"], 0),
        "13-e-target": u.pct(floor(th, "memory.repeated_reduction")["target"]["value"], 0),
        "13-e-date": gh.format_date(mem["generated"]),
        "13-e-commit": mem["commit"],
        "13-e-load": u.num(m_peak["memory_load_s"], 2),
        "13-e-matcher-now": u.num(m_peak["with_matcher_now_mb"], 0),
        "13-e-both-now": u.num(m_peak["with_both_now_mb"], 0),
        "13-e-after-embed": u.num(m_peak["after_embedding_now_mb"], 0),
        "13-e-peak": u.num(m_peak["with_both_peak_mb"], 0),
        "13-e-embed-median": u.num(cost["embed_10_criteria_ms"]["median"], 1),
        "13-e-embed-slowest": u.num(cost["embed_10_criteria_ms"]["slowest"], 1),
        "13-e-embed-runs": cost["embed_10_criteria_ms"]["runs"],
        # citation check
        "13-c-revision": nli["revision"][:8],
        "13-c-file": nli["model_file"],
        "13-c-threshold": u.num(nli["threshold"], 4),
        "13-c-entailment-index": nli["entailment_index"],
        "13-c-premise-tokens": nli["premise_tokens"],
        "13-c-overlap": nli["premise_overlap"],
        "13-c-limit": u.num(nli["time_limit_s"], 0),
        "13-c-quoted-words": nli["quoted_words"],
        "13-c-tolerance": u.num(nli["reference_tolerance"], 2),
        "13-c-references": len(nli["reference"]),
        "13-c-pairs": cit["tuning"]["pairs"] + cit["test"]["pairs"],
        "13-c-tune": len(split["tune"]),
        "13-c-test": len(split["test"]),
        "13-c-draw-seed": str(split["draw_seed"]),
        "13-c-split-seed": str(split["split_seed"]),
        "13-c-writer-rushiraj": writers["Rushiraj Navar"],
        "13-c-writer-jhanvi": writers["Jhanvi Barot"],
        "13-c-test-wrong": cit["test"]["wrong"],
        "13-c-test-right": cit["test"]["right"],
        "13-c-rejected": len(cit["test"]["misjudged"]["rejected_right"]),
        "13-c-passed-wrong": len(cit["test"]["misjudged"]["passed_wrong"]),
        "13-c-date": gh.format_date(cit["generated"]),
        "13-c-commit": cit["commit"],
        "13-c-load": u.num(cit["model"]["load_s"], 1),
        "13-c-time-median": u.num(cit["time"]["seconds_median"], 3),
        "13-c-time-slowest": u.num(cit["time"]["seconds_slowest"], 3),
        "13-c-time-products": cit["time"]["products"],
        "13-c-matcher-now": u.num(peak["with_matcher_now_mb"], 0),
        "13-c-both-now": u.num(peak["with_both_now_mb"], 0),
        "13-c-after-timing": u.num(peak["after_timing_now_mb"], 0),
        "13-c-alone-default": u.num(cmem["peak_mb"]["default"], 1),
        "13-c-alone-lean": u.num(cmem["peak_mb"]["lean"], 1),
        "13-c-alone-limit": u.num(cmem["limit_mb"], 0),
        "13-c-alone-pairs": cmem["batch"]["pairs"],
        "13-c-svc-ready": u.num(svc["ready_after_s"], 1),
        "13-c-svc-peak": u.num(svc["peak_mb"], 1),
        "13-c-svc-pairs": svc["batch"]["pairs"],
        "13-c-svc-batch": u.num(max(svc["seconds_per_batch"]), 2),
        "13-c-svc-worst-peak": u.num(svc["worst_case"]["peak_mb"], 1),
        "13-c-svc-worst-pairs": svc["worst_case"]["pairs"],
        "13-c-svc-worst-chars": u.count(svc["worst_case"]["chars_each_side"]),
        "13-c-svc-worst-slowest": u.num(max(svc["worst_case"]["seconds"]), 1),
        "13-c-svc-date": gh.format_date(svc["generated"]),
        "13-c-ev1-sentences": ev1["sentences"],
        "13-c-ev1-rushiraj": labelled["Rushiraj Navar"],
        "13-c-ev1-jhanvi": labelled["Jhanvi Barot"],
        "13-c-ev1-date": gh.format_date(ev1["generated"]),
        "13-c-ev-target": u.pct(target_ev["kept_supported"], 0),
        "13-c-ev2-sentences": ev2["sentences"],
        "13-c-ev2-hand": ev2["hand_written"],
        "13-c-ev2-app-caught": u.pct(ev2["model_app_sentences_only"]["caught_unsupported"]),
        "13-c-ev2-app-unsupported": ev2["model_app_sentences_only"]["unsupported"],
        "13-c-ev2-labelled": ev2["labelled_by"],
        "13-c-ev2-date": gh.format_date(ev2["generated"]),
        "13-c-rejected-floor": u.pct(floor(th, "citation.test.wrongly_rejected")["floor"]),
        "13-c-caught-floor": u.pct(floor(th, "citation.test.caught_wrong")["floor"], 0),
    }


SOURCES_ALL = [
    TRUST,
    CONFLICTS,
    TRUST_YAML,
    *SIMS.values(),
    TUNE,
    STOP_TUNE,
    STABILITY,
    UNCHECKED,
    SIMULATION,
    MEM_SIM,
    MEM_COST,
    MEM_CHECK,
    MEM_YAML,
    CITATION,
    CIT_CHECK,
    EVIDENCE,
    EVIDENCE_2,
    CIT_MEMORY,
    CIT_SERVICE,
    SPLIT,
    NLI_YAML,
    THRESHOLDS,
]


def read_all(root: Path) -> dict[str, Any]:
    return {
        "trust": u.load(TRUST, root),
        "conflicts": u.text(CONFLICTS, root),
        "trust_yaml": u.load(TRUST_YAML, root),
        "sims": {k: u.load(p, root) for k, p in SIMS.items()},
        "tune": u.load(TUNE, root),
        "stop_tune": u.load(STOP_TUNE, root),
        "stability": u.load(STABILITY, root),
        "unchecked": u.load(UNCHECKED, root),
        "simulations": simulations(u.text(SIMULATION, root)),
        "mem_sim": u.load(MEM_SIM, root),
        "mem_cost": u.load(MEM_COST, root),
        "mem_check": u.load(MEM_CHECK, root),
        "mem_yaml": u.load(MEM_YAML, root),
        "citation": u.load(CITATION, root),
        "cit_check": u.load(CIT_CHECK, root),
        "evidence": u.load(EVIDENCE, root),
        "evidence_2": u.load(EVIDENCE_2, root),
        "cit_memory": u.load(CIT_MEMORY, root),
        "cit_service": u.load(CIT_SERVICE, root),
        "split": u.load(SPLIT, root),
        "nli_yaml": u.load(NLI_YAML, root),
        "thresholds": u.load(THRESHOLDS, root),
    }


def generate(out: Path, root: Path = u.ROOT) -> list[Path]:
    d = read_all(root)
    g = GENERATOR
    return [
        u.write_table(
            out / "trust-results.tex",
            ["Method", "Right", "Wrong", "None", "Acc.", "Right", "Wrong", "None", "Acc."],
            trust_rows(d["trust"]),
            caption="Seeded conflicts resolved: all conflicts (left), and only those whose known answer's page is not "
            "one of the claims (right, the fairer test).",
            source=TRUST,
            label="13:tab:trust-results",
            colspec="l r r r r r r r r",
            generator=g,
        ),
        u.write_table(
            out / "trust-conflicts.tex",
            [
                "ID",
                "Category",
                "Criterion",
                "Claims",
                "Answer page a claim",
                "Known",
                "Learned",
                "Tier order",
                "Majority",
            ],
            conflict_rows(d["trust"]),
            caption="Each seeded conflict, its known answer and each method's answer.",
            source=TRUST,
            label="13:tab:trust-conflicts",
            colspec="l L{1.9cm} L{1.8cm} r L{1.5cm} L{1.3cm} L{1.8cm} L{1.8cm} L{1.8cm}",
            generator=g,
        ),
        u.write_table(
            out / "trust-weights.tex",
            ["Site", "Learned weight"],
            weight_rows(d["trust"]),
            caption="The weight learned for each site in the seeded conflicts.",
            source=TRUST,
            label="13:tab:trust-weights",
            colspec="l r",
            generator=g,
        ),
        u.write_table(
            out / "interview-results.tex",
            ["Planner", "Record (date, commit)", "Shoppers", "Questions", "Fewer", "Accuracy", "Weight error"],
            interview_rows(d["sims"]),
            caption="The interview planners on the simulator's test seed.",
            source=list(SIMS.values()),
            label="13:tab:interview-results",
            colspec="L{3.6cm} L{2.6cm} r r r r r",
            generator=g,
        ),
        u.write_table(
            out / "interview-stop-tune.tex",
            ["Share", "Questions", "Accuracy", "Weight error", "Note"],
            stop_tune_rows(d["stop_tune"]),
            caption="Tuning the product-aware stop on the tuning seed: the lowest share, every tenth, D-75's start "
            "and the share chosen.",
            source=STOP_TUNE,
            label="13:tab:interview-stop-tune",
            colspec="r r r r l",
            generator=g,
        ),
        u.write_table(
            out / "stability.tex",
            ["Brief", "Shown", "Median", "Lowest", "Tie-aware median", "Tie-aware lowest"],
            stability_rows(d["stability"]),
            caption="Spearman's rank correlation under random weight changes, per decide brief.",
            source=STABILITY,
            label="13:tab:stability",
            colspec="l r r r r r",
            generator=g,
        ),
        u.write_table(
            out / "unchecked-tier.tex",
            ["Recorded input", "Searches", "Ranked", "Checked", "In the tier", "Can't tell", "With a pick"],
            unchecked_rows(d["unchecked"]),
            caption="Decide run again on recorded inputs, without and with the unchecked tier (D-103).",
            source=UNCHECKED,
            label="13:tab:unchecked-tier",
            colspec="L{3.8cm} r r r r r r",
            generator=g,
        ),
        u.write_table(
            out / "memory-files.tex",
            ["File", "Bytes", "Lowest cosine", "Mean cosine", "Under the bar", "ms a sentence"],
            memory_file_rows(d["mem_check"]),
            caption="The embedding model's ONNX files against the full model, on an AVX2 laptop.",
            source=MEM_CHECK,
            label="13:tab:memory-files",
            colspec="L{4.2cm} r r r r r",
            generator=g,
        ),
        u.write_table(
            out / "memory-results.tex",
            ["Measure", "Without memory", "With memory"],
            memory_rows(d["mem_sim"]),
            caption="Returning shoppers' second session, without and with memory.",
            source=MEM_SIM,
            label="13:tab:memory-results",
            colspec="L{7.5cm} r r",
            generator=g,
        ),
        u.write_table(
            out / "nli-files.tex",
            ["File", "Bytes", "Largest diff.", "Mean diff.", "Over the bar", "ms a pair"],
            nli_file_rows(d["cit_check"]),
            caption="The NLI model's ONNX files against the full model, on the 40 tuning pairs, on an AVX2 laptop.",
            source=CIT_CHECK,
            label="13:tab:nli-files",
            colspec="L{4.2cm} r r r r r",
            generator=g,
        ),
        u.write_table(
            out / "citation-test.tex",
            ["Measure", "Tuning pairs", "Held-out pairs, 95% interval", "Target", "Result"],
            citation_rows(d["citation"], d["citation"]["test"]["targets"]),
            caption="The citation check on its tuning pairs and, once, on its held-out pairs.",
            source=CITATION,
            label="13:tab:citation-test",
            colspec="L{3.6cm} r L{4.0cm} l l",
            generator=g,
        ),
        u.write_table(
            out / "citation-misjudged.tex",
            ["Pair", "Entailment", "Numbers rule passed"],
            misjudged_rows(d["citation"]),
            caption="The right sentences the check rejected on the held-out pairs, with the model's probability.",
            source=CITATION,
            label="13:tab:citation-misjudged",
            colspec="l r r",
            generator=g,
        ),
        u.write_table(
            out / "citation-sheets.tex",
            ["Sheet and check", "Sentences", "Supported / not", "Supported kept", "Unsupported caught"],
            sheet_rows(d["evidence"], d["evidence_2"]),
            caption="Evidence sentences the app wrote, labelled by people: the model against the 6-word rule.",
            source=[EVIDENCE, EVIDENCE_2],
            label="13:tab:citation-sheets",
            colspec="L{4.3cm} r r L{3.0cm} L{3.0cm}",
            generator=g,
        ),
        gh.write_values(out / "values-cards.tex", values(d), source=SOURCES_ALL, generator=g),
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
