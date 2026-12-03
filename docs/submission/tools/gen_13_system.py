"""DOC-13: the system-level evaluation (US-51 before and after the Sprint 6 fixes, and the final 20-brief study), and
the summary of every machine-learning target.

Reads backend/evals/results/final_report.json (US-51, before and after, and the study), speed.json (the same 20 briefs'
times on 27 Nov 2026), the release check's story status (through stories.py) and the ML records each target is judged
on. Writes tables and values into docs/submission/13-ml/generated/.

Run: python docs/submission/tools/gen_13_system.py [--out DIR]
"""

from __future__ import annotations

import argparse
import statistics
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import gen_13_util as u
import gen_helpers as gh
import stories

GENERATOR = "gen_13_system.py"
FINAL = "backend/evals/results/final_report.json"
SPEED = "backend/evals/results/speed.json"
MATCHER = "ml/results/matcher_v1.json"
TRUST = "ml/results/trust_learned.json"
STOP = "backend/evals/results/interview-sim-stop.json"
STABILITY = "backend/evals/results/us19-stability.json"
MEMORY = "backend/evals/results/memory-sim.json"
CITATION = "backend/evals/results/citation.json"
PROMO = "ml/results/promo_risk.json"
THRESHOLDS = "backend/evals/thresholds.yaml"
ML_STORIES = ("US-15", "US-16", "US-04", "US-19", "US-06", "US-22", "US-36")


def target_of(story: stories.Story) -> str:
    """The story's target criterion, as the backlog words it (the one that names a target, else its F1 criterion)."""
    marked = [c for c in story.criteria if "target" in c]
    return marked[0] if marked else next(c for c in story.criteria if "F1" in c)


def measured(d: dict[str, Any], backlog: stories.Backlog) -> dict[str, tuple[str, bool]]:
    """What each ML target measured, in words built from its record, and whether the target is met."""
    seeded = int(u.first_match(r"\d+(?= seeded conflicts)", target_of(backlog.get("US-16"))))
    fpr_target = d["thresholds"]["measures"]["promo.held_out.fpr_genuine"]["target"]["value"]
    m = d["matcher"]
    own = [r for r in m["results"] if r["dataset"] == "own_pairs"]
    model, fuzzy = own[0], own[1]
    t = d["trust"]
    stop = d["stop"]["bar"]
    close = d["stability"]["close"]
    mem = d["memory"]["summary"]
    cit = d["citation"]["test"]
    targets = cit["targets"]
    h = d["promo"]["held_out"]
    return {
        "US-15": (
            f"Own test pairs: precision {u.num(model['precision'], 3)} from {u.count(model['tp'] + model['fp'])} pair "
            f"called; F1 {u.num(model['f1'], 3)} against fuzzy's {u.num(fuzzy['f1'], 3)}",
            model["precision"] >= m["threshold"]["target_precision"] and model["f1"] > fuzzy["f1"],
        ),
        "US-16": (
            f"{u.count(t['conflicts'])} of the {seeded} conflicts entered; "
            f"learned {u.count(t['methods']['learned']['correct'])} "
            f"right, majority {u.count(t['methods']['majority_vote']['correct'])}",
            t["conflicts"] >= seeded and t["methods"]["learned"]["correct"] > t["methods"]["majority_vote"]["correct"],
        ),
        "US-04": (
            f"Product-aware stop: {u.pct(stop['fewer_questions'])} fewer questions at accuracy "
            f"{u.num(stop['accuracy'], 3)} (fixed {u.num(stop['fixed_accuracy'], 3)}); the app's planner: none fewer",
            bool(stop["met"]),
        ),
        "US-19": (
            f"Close brief: median {u.num(close['median'], 4)}; tie-aware {u.num(close['untied']['median'], 4)}",
            close["median"] >= close["target_median"],
        ),
        "US-06": (
            f"{u.pct(mem['repeated_reduction'])} fewer repeated questions; accuracy {u.num(mem['accuracy_with'], 2)} "
            f"against {u.num(mem['accuracy_without'], 2)}",
            bool(mem["target_met"]),
        ),
        "US-22": (
            f"Held out: caught {u.pct(cit['caught'])}, wrongly rejected {u.pct(cit['wrongly_rejected'])}",
            cit["caught"] >= targets["caught"] and cit["wrongly_rejected"] <= targets["wrongly_rejected"],
        ),
        "US-36": (
            f"Held-out F1 {u.num(h['model']['f1'], 3)} against the rules' {u.num(h['rules']['f1'], 3)}; "
            "false positives "
            f"{u.num(h['model']['fpr_genuine'], 4)}",
            h["model"]["f1"] > h["rules"]["f1"] and h["model"]["fpr_genuine"] <= fpr_target,
        ),
    }


def target_rows(backlog: stories.Backlog, d: dict[str, Any]) -> list[list[object]]:
    found = measured(d, backlog)
    rows: list[list[object]] = []
    for sid in ML_STORIES:
        s = backlog.get(sid)
        words, met = found[sid]
        rows.append([gh.Raw(rf"\story{{{sid}}}"), target_of(s), words, u.verdict(met), s.status or "not in the check"])
    return rows


def us51_rows(final: Any) -> list[list[object]]:
    before = {m["id"]: m for m in final["us51"]["before"]["metrics"]}
    rows: list[list[object]] = []
    for after in final["us51"]["after"]["metrics"]:
        b = before[after["id"]]
        rows.append(
            [
                after["name"],
                f"{_shown(b)} ({gh.format_date(b['date'])}, {b['commit']})",
                f"{_shown(after)} ({gh.format_date(after['date'])}, {after['commit']})",
                after["target"],
                u.verdict(after["met"]),
            ]
        )
    return rows


def _shown(metric: Any) -> str:
    if metric["unit"] == "rate":
        return u.pct(metric["count"], 2)
    return f"{u.count(metric['count'])} of {u.count(metric['of'])}"


def paraphrase_rows(final: Any) -> list[list[object]]:
    before = next(m for m in final["us51"]["before"]["metrics"] if m["id"] == "us51.paraphrase_matches")
    after = next(m for m in final["us51"]["after"]["metrics"] if m["id"] == "us51.paraphrase_matches")
    b_rows = {r["pair"]: r for r in before["rows"]}
    return [
        [r["pair"], r["category"].replace("_", " "), b_rows[r["pair"]]["result"], r["a"], r["b"], r["result"]]
        for r in after["rows"]
    ]


def persona_rows(final: Any) -> list[list[object]]:
    before = next(m for m in final["us51"]["before"]["metrics"] if m["id"] == "us51.persona_top_picks")
    after = next(m for m in final["us51"]["after"]["metrics"] if m["id"] == "us51.persona_top_picks")
    b_rows = {r["persona"]: r["top_pick"] for r in before["rows"]}
    return [[r["persona"].replace("_", " "), b_rows[r["persona"]], r["top_pick"]] for r in after["rows"]]


def _confidence(c: Any) -> str:
    return f"{c['high']} / {c['medium']} / {c['low']}"


def study_rows(final: Any) -> list[list[object]]:
    rows: list[list[object]] = []
    for r in final["study"]["rows"]:
        cov = r["top5_coverage"]
        rows.append(
            [
                r["id"],
                r["category"].replace("_", " "),
                "yes" if r["unseen"] else "no",
                u.count(r["found"]),
                u.count(r["priced"]),
                u.count(r["ranked_checked"]),
                u.count(r["ranked_unchecked"]),
                "-" if cov is None else u.num(cov, 2),
                _confidence(r["confidence"]),
                u.num(r["seconds"], 1),
                ", ".join(r["fallbacks"]) or "-",
            ]
        )
    return rows


def total_rows(final: Any) -> list[list[object]]:
    study = final["study"]
    groups = [("All briefs", study["totals"]["all"]), ("Seen categories", study["totals"]["seen"])]
    groups.append(("Unseen categories", study["totals"]["unseen"]))
    groups += [(k.replace("_", " "), v) for k, v in study["by_category"].items()]
    rows: list[list[object]] = []
    for name, t in groups:
        rows.append(
            [
                name,
                f"{u.count(t['finished'])} of {u.count(t['briefs'])}",
                u.count(t["with_a_ranked_product"]),
                u.count(t["found"]),
                u.count(t["priced"]),
                u.count(t["ranked_checked"]),
                u.count(t["ranked_unchecked"]),
                u.num(t["seconds_median"], 1),
                u.num(t["seconds_max"], 1),
            ]
        )
    return rows


def values(final: Any, speed: Any) -> dict[str, object]:
    study = final["study"]
    rows = study["rows"]
    after_search = statistics.median(r["search_seconds"] for r in rows)
    before_search = statistics.median(b["search"]["seconds"] for b in speed["briefs"])
    budget = study["budget"]["per_brief"]
    used = study["calls_used"]
    us51_used = final["us51"]["after"]["calls_used"]
    providers = study["totals"]["all"]["providers_answered"]
    return {
        "13-s-date": gh.format_date(final["generated"]),
        "13-s-commit": final["commit"],
        "13-s-study-date": gh.format_date(study["dates"][0]),
        "13-s-study-commit": study["commits"][0],
        "13-s-briefs": len(rows),
        "13-s-finished": study["totals"]["all"]["finished"],
        "13-s-with-ranked": study["totals"]["all"]["with_a_ranked_product"],
        "13-s-found": study["totals"]["all"]["found"],
        "13-s-priced": study["totals"]["all"]["priced"],
        "13-s-ranked-checked": study["totals"]["all"]["ranked_checked"],
        "13-s-ranked-unchecked": study["totals"]["all"]["ranked_unchecked"],
        "13-s-high": study["totals"]["all"]["confidence"]["high"],
        "13-s-medium": study["totals"]["all"]["confidence"]["medium"],
        "13-s-unseen": ", ".join(c.replace("_", " ") for c in study["unseen_categories"]),
        "13-s-budget-llm": budget["llm"],
        "13-s-budget-serper": budget["serper"],
        "13-s-budget-reddit": budget["reddit"],
        "13-s-budget-jina": budget["jina"],
        "13-s-budget-firecrawl": budget["firecrawl"],
        "13-s-used-llm": used["llm"],
        "13-s-used-serper": used["serper"],
        "13-s-used-firecrawl": used["firecrawl"],
        "13-s-groq": providers.get("groq", 0),
        "13-s-fallbacks": ", ".join(f"{k} (in {v} briefs)" for k, v in study["totals"]["all"]["fallbacks"].items()),
        "13-s-gemini": providers.get("gemini", 0),
        "13-s-time-median": u.num(study["totals"]["all"]["seconds_median"], 1),
        "13-s-time-max": u.num(study["totals"]["all"]["seconds_max"], 1),
        "13-s-search-after": u.num(after_search, 1),
        "13-s-search-before": u.num(before_search, 1),
        "13-s-speed-date": gh.format_date(speed["runs"][0]["date"]),
        "13-s-speed-commit": speed["runs"][0]["commit"],
        "13-s-us51-llm": us51_used["llm"],
        "13-s-us51-serper": us51_used["serper"],
        "13-s-personas-all": final["every_persona"]["count"],
        "13-s-personas-of": final["every_persona"]["of"],
    }


def read_all(root: Path) -> dict[str, Any]:
    return {
        "final": u.load(FINAL, root),
        "speed": u.load(SPEED, root),
        "matcher": u.load(MATCHER, root),
        "trust": u.load(TRUST, root),
        "stop": u.load(STOP, root),
        "stability": u.load(STABILITY, root),
        "memory": u.load(MEMORY, root),
        "citation": u.load(CITATION, root),
        "promo": u.load(PROMO, root),
        "thresholds": u.load(THRESHOLDS, root),
    }


def generate(out: Path, backlog: stories.Backlog, root: Path = u.ROOT) -> list[Path]:
    d = read_all(root)
    final = d["final"]
    g = GENERATOR
    return [
        u.write_table(
            out / "targets.tex",
            ["Story", "Target (backlog words)", "Measured", "Target", "Release check status"],
            target_rows(backlog, d),
            caption="Every machine-learning target, what was measured and the story's final status.",
            source=[
                stories.STORIES_PATH,
                stories.STATUS_PATH,
                MATCHER,
                TRUST,
                STOP,
                STABILITY,
                MEMORY,
                CITATION,
                PROMO,
                THRESHOLDS,
            ],
            label="13:tab:targets",
            colspec="L{1.0cm} L{4.0cm} L{4.6cm} L{1.2cm} L{2.6cm}",
            long=True,
            generator=g,
        ),
        u.write_table(
            out / "us51.tex",
            ["Measure", "Before", "After", "Target", "Result"],
            us51_rows(final),
            caption="US-51's measures before and after the Sprint 6 fixes, and US-49's survival.",
            source=FINAL,
            label="13:tab:us51",
            colspec="L{2.6cm} L{2.6cm} L{2.6cm} L{4.0cm} l",
            generator=g,
        ),
        u.write_table(
            out / "paraphrase.tex",
            ["Pair", "Category", "Before: result", "After: pick (a)", "After: pick (b)", "After: result"],
            paraphrase_rows(final),
            caption="Paraphrase pairs: the result before, and each side's top pick after.",
            source=FINAL,
            label="13:tab:paraphrase",
            colspec="l L{1.8cm} L{2.4cm} L{2.9cm} L{2.9cm} L{2.3cm}",
            long=True,
            generator=g,
        ),
        u.write_table(
            out / "personas.tex",
            ["Persona", "Top pick before", "Top pick after"],
            persona_rows(final),
            caption="The five judged personas' top picks, before and after.",
            source=FINAL,
            label="13:tab:personas",
            colspec="l L{5.2cm} L{5.2cm}",
            generator=g,
        ),
        u.write_table(
            out / "study.tex",
            ["Brief", "Category", "New", "Found", "Priced", "Ranked", "Unch.", "Cov.", "H/M/L", "s", "Fell back"],
            study_rows(final),
            caption="The final 20-brief study, each brief once on an empty research cache. New: an unseen category; "
            "Ranked: checked tier; Unch.: unchecked tier; Cov.: top-5 coverage; H/M/L: confidence high, medium, low; "
            "s: seconds.",
            source=FINAL,
            label="13:tab:study",
            colspec="l L{1.8cm} l r r r r r l r L{1.5cm}",
            long=True,
            generator=g,
        ),
        u.write_table(
            out / "study-totals.tex",
            ["Group", "Finished", "Any ranked", "Found", "Priced", "Ranked", "Unch.", "Median s", "Slowest s"],
            total_rows(final),
            caption="The 20-brief study's totals: all briefs, seen and unseen categories, and each category. "
            "Any ranked: "
            "briefs that ranked at least one product; Ranked: checked tier; Unch.: unchecked tier.",
            source=FINAL,
            label="13:tab:study-totals",
            colspec="L{2.4cm} r r r r r r r r",
            generator=g,
        ),
        gh.write_values(out / "values-system.tex", values(final, d["speed"]), source=[FINAL, SPEED], generator=g),
        gh.write_values(
            out / "values-stories.tex",
            story_values(backlog),
            source=[stories.STORIES_PATH, stories.STATUS_PATH],
            generator=g,
        ),
    ]


def story_values(backlog: stories.Backlog) -> dict[str, object]:
    """Each ML story's front, title, owner and final status, quoted from the backlog and the release check."""
    out: dict[str, object] = {}
    for sid in ML_STORIES:
        s = backlog.get(sid)
        key = "13-" + sid.lower().replace("-", "")
        out[key + "-front"] = s.front
        out[key + "-title"] = s.title
        out[key + "-owner"] = s.owner or "not in the check"
        out[key + "-status"] = s.status or "not in the check"
        out[key + "-req"] = ", ".join(s.req) or "none"
        out[key + "-target"] = target_of(s)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=u.OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, stories.load()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
