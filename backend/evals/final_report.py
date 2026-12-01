"""The final evaluation report (S6-11, US-51, #83): every US-51 metric before and after, and the 20-brief study's
tables, in one generated report for the final submission.

Run from backend/:  python -m evals.final_report
    writes evals/results/final_report.json and evals/results/final_report.md

Offline, and from recorded runs only:
- evals/results/us51-live-final.json.gz: S6-11's fresh US-51 record (`python -m evals.us51_live --final`), "after";
- evals/results/us51-live.json.gz: S5-13's record, kept as it was, "before";
- evals/results/final-study.json: the 20-brief study (`python -m evals.final_study`);
- evals/results/us49-gate.json and the by-hand files in evals/briefs/.

Each metric is measured as evals/metrics_report.py measures it, with the same targets, fixed before any result: a
target not met is reported not met. The personas measure is judged on the first five, as agreed (Om, 27 Nov 2026);
the picks of every persona the team wrote are reported beside it, and judge nothing. Nothing here is typed by hand:
every number comes from a record, with the date and commit it was recorded on. Nothing is sent anywhere, and the same
records, decided again with the same decide code (`decided_with`, shown in the report), always give the same report.

The commit a record shows is the one checked out when the searches ran: the app's code. The runners that made the
S6-11 records (evals/us51_live.py --final and evals/final_study.py) were committed with them, in S6-11's own commit.
"""

from __future__ import annotations

import io
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import metrics_report as metrics
from .final_study import CONFIDENCE, STUDY_OUT, study_tables
from .final_study import load_record as load_study
from .run_baselines import RESULTS_DIR, _rel
from .us51_inputs import Inputs, Persona, read_all, read_every_persona
from .us51_live import FINAL_RECORD, LIVE_RECORD, load_record

FINAL_JSON = RESULTS_DIR / "final_report.json"
FINAL_MD = RESULTS_DIR / "final_report.md"
RUNNER = "python -m evals.final_report (from the recorded runs, offline)"
NOT_RUN = metrics.NOT_RUN


def build(
    after: Mapping[str, Any],
    before: Mapping[str, Any],
    study: Mapping[str, Any],
    inputs: Inputs,
    every_persona: Sequence[Persona],
    decided_with: str | None = None,
) -> dict[str, Any]:
    """The report's data: US-51 after and before, every persona's pick, and the study's tables."""
    now = metrics.report(after, inputs, decided_with=decided_with)
    then = metrics.report(before, inputs, decided_with=decided_with)
    everyone = metrics.personas(after, replace(inputs, personas=list(every_persona)))
    tables = study_tables(study, inputs.briefs)
    dates = [d for d in (now["generated"], *tables["dates"]) if d]
    return {
        "story": "US-51 and #83 (S6-11): the final evaluation tables",
        "runner": RUNNER,
        "generated": max(dates, default=None),
        "commit": now["commit"],
        "decided_with": decided_with,
        "us51": {
            "after": {
                "record": _rel(FINAL_RECORD),
                "metrics": now["metrics"],
                "calls_used": now["calls_used"],
                "per_search": (after.get("budget") or {}).get("per_search"),
            },
            "before": {"record": _rel(LIVE_RECORD), "metrics": then["metrics"], "calls_used": then["calls_used"]},
            "inputs": now["inputs"],
        },
        "every_persona": {
            "judged": [p.id for p in inputs.personas],
            "count": everyone["count"],
            "of": len(every_persona),
            "date": everyone["date"],
            "commit": everyone["commit"],
            "rows": everyone["rows"],
        },
        "study": {
            "record": _rel(STUDY_OUT),
            "budget": study.get("budget"),
            "calls_used": study.get("calls_used"),
            **tables,
        },
    }


# --- the markdown -----------------------------------------------------------------------------------------------------


def _cell(value: Any) -> str:
    return "-" if value is None else str(value)


def _when(m: Mapping[str, Any]) -> str:
    return f"{m['date'] or '-'} | {m['commit'] or '-'}"


def _us51(data: Mapping[str, Any]) -> list[str]:
    after, before = data["us51"]["after"]["metrics"], data["us51"]["before"]["metrics"]
    lines = [
        "## US-51 metrics, before and after",
        "",
        f"After: `{data['us51']['after']['record']}`. Before: `{data['us51']['before']['record']}`, kept as it was.",
        f"After's share for each search: {_cell(data['us51']['after'].get('per_search'))}; calls used in all: "
        f"{_cell(data['us51']['after']['calls_used'])}. Personas and popularity were decided again on the recorded "
        f"inputs with the decide code at commit {_cell(data.get('decided_with'))}.",
        "",
        "| Metric | Before | Before: date, commit | After | Target | Result | Date | Commit |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for now, then in zip(after, before, strict=True):
        lines.append(
            f"| {now['name']} | {metrics._count(then)} | {then['date'] or '-'}, {then['commit'] or '-'} | "
            f"{metrics._count(now)} | {now['target']} | {metrics._yes(now['met'])} | {_when(now)} |"
        )
    lines += ["", "### What each counts", ""]
    lines += [f"- **{m['name']}:** {m['what_it_counts']}" for m in after]
    para, pers, pop = after[:3]
    lines += ["", "### Paraphrase pairs (after)", "", "| Pair | Category | Top pick (a) | Top pick (b) | Result |"]
    lines += ["|---|---|---|---|---|"]
    lines += [f"| {r['pair']} | {r['category']} | {r['a']} | {r['b']} | {r['result']} |" for r in para["rows"]]
    lines += ["", "### Personas, judged (after)", "", "| Persona | Top pick | Note |", "|---|---|---|"]
    lines += [f"| {r['persona']} | {r['top_pick']} | {r['note'] or ''} |" for r in pers["rows"]]
    lines += metrics._differs(pers["differs_from_live"], "persona")
    every = data["every_persona"]
    shown = NOT_RUN if every["count"] is None else f"{every['count']} different top picks of {every['of']}"
    lines += [
        "",
        "### Every persona the team wrote (reported, not judged)",
        "",
        f"{shown}, decided on the same recorded input ({every['date'] or '-'}, {every['commit'] or '-'}). The measure "
        f"is judged on {', '.join(every['judged'])} only.",
        "",
        "| Persona | Top pick | Note |",
        "|---|---|---|",
    ]
    lines += [f"| {r['persona']} | {r['top_pick']} | {r['note'] or ''} |" for r in every["rows"]]
    lines += ["", "### Popularity scenarios (after)", "", "| Scenario | Most-mentioned wins while fitting worst |"]
    lines += ["|---|---|"]
    lines += [f"| {r['scenario']} | {'yes' if r['wins'] else 'no'} |" for r in pop["rows"]]
    if pop["not_built"]:
        lines.append(f"\n{pop['not_built']} recorded searches gave no scenario (see the metrics report's rule).")
    lines += metrics._differs(pop["differs_from_live"], "scenario")
    return lines


def _confidence(counts: Mapping[str, int]) -> str:
    return " / ".join(str(counts.get(level, 0)) for level in CONFIDENCE)


def _providers(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{p} {n}" for p, n in counts.items()) or "-"


def _total_row(name: str, t: Mapping[str, Any]) -> str:
    return (
        f"| {name} | {t['finished']} of {t['briefs']} | {t['with_a_ranked_product']} | {t['found']} | {t['priced']} | "
        f"{t['ranked_checked']} | {t['ranked_unchecked']} | {_cell(t['top5_coverage_median'])} | "
        f"{_confidence(t['confidence'])} | {_cell(t['seconds_median'])} | {_cell(t['seconds_max'])} | "
        f"{_providers(t['fallbacks'])} |"
    )


def _study(data: Mapping[str, Any]) -> list[str]:
    study = data["study"]
    lines = [
        "## The 20-brief study (#83)",
        "",
        f"Record: `{study['record']}`. Each brief once, on an empty research cache. Each brief's share: "
        f"{_cell((study.get('budget') or {}).get('per_brief'))}. Calls used in all: {_cell(study.get('calls_used'))}.",
        f"Recorded on {', '.join(study['dates']) or '-'}, at commit {', '.join(study['commits']) or '-'}. Unseen "
        f"categories: {', '.join(study['unseen_categories']) or '-'}.",
        "",
        "Ranked counts products with a score: the checked tier, and the unchecked tier (D-103). Products decide lists "
        "with no score are left out of the ranked counts, the top five and the confidence. Confidence is the ranked "
        "products' high / medium / low. Top-5 coverage is the mean of decide's coverage (the share of a product's "
        "score backed by real evidence, not estimates) over the first five ranked. Calls are the brief's Serper "
        "queries and Firecrawl credits.",
        "",
        "| Brief | Category | Unseen | Found | Priced | Ranked, checked | Ranked, unchecked | Top-5 coverage | "
        "Confidence | Time (s) | Fell back | Providers answered | Calls (Serper / Firecrawl) | Date | Commit |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in study["rows"]:
        unseen = "yes" if r["unseen"] else "no"
        if not r["finished"]:
            lines.append(
                f"| {r['id']} | {r['category']} | {unseen} | did not finish: {r['why']} | | | | | | | | | | "
                f"{_cell(r['date'])} | {_cell(r['commit'])} |"
            )
            continue
        cells = [
            r["id"],
            r["category"],
            unseen,
            r["found"],
            r["priced"],
            r["ranked_checked"],
            r["ranked_unchecked"],
            _cell(r["top5_coverage"]),
            _confidence(r["confidence"]),
            r["seconds"],
            ", ".join(r["fallbacks"]) or "-",
            _providers(r["providers_answered"]),
            f"{r['calls'].get('serper', 0)} / {r['calls'].get('firecrawl', 0)}",
            r["date"],
            r["commit"],
        ]
        lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    if study["not_run"]:
        lines.append(f"\nNot run yet: {', '.join(study['not_run'])}.")
    lines += [
        "",
        "### Totals",
        "",
        "Counts are summed over the finished briefs; coverage and time are medians, with the slowest beside them.",
        "",
        "| Briefs | Finished | With a ranked product | Found | Priced | Ranked, checked | Ranked, unchecked | "
        "Top-5 coverage (median) | Confidence | Time, median (s) | Time, slowest (s) | Stages that fell back |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
        _total_row("all", study["totals"]["all"]),
        _total_row("seen categories", study["totals"]["seen"]),
        _total_row("unseen categories", study["totals"]["unseen"]),
    ]
    lines += [_total_row(category, t) for category, t in study["by_category"].items()]
    answered = study["totals"]["all"]["providers_answered"]
    lines += ["", f"Model requests answered, by provider, in all: {_providers(answered)}."]
    return lines


def markdown(data: Mapping[str, Any]) -> str:
    lines = [
        "# Final evaluation report (US-51, #83)",
        "",
        "Generated by `python -m evals.final_report` from the recorded runs. Do not edit by hand. Every number is "
        "read from a record and shown with the date and commit it was recorded on.",
        "",
        *_us51(data),
        "",
        *_study(data),
    ]
    return "\n".join(lines) + "\n"


def write(data: Mapping[str, Any], json_path: Path = FINAL_JSON, md_path: Path = FINAL_MD) -> None:
    json_path.write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))  # LF only
    md_path.write_bytes(markdown(data).encode("utf-8"))


def main(
    argv: Sequence[str] = (),
    after: Path = FINAL_RECORD,
    before: Path = LIVE_RECORD,
    study: Path = STUDY_OUT,
    out: Path = FINAL_JSON,
    md: Path = FINAL_MD,
) -> int:
    if argv:
        print("usage: python -m evals.final_report", file=sys.stderr)
        return 2
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from scripts.eval_trust import current_commit

    records = [load_record(path) if path.exists() else {} for path in (after, before)]
    _, every, _ = read_every_persona()
    data = build(records[0], records[1], load_study(study), read_all(), every, decided_with=current_commit())
    write(data, out, md)
    for m in data["us51"]["after"]["metrics"]:
        print(f"{m['name']}: {metrics._count(m)} ({metrics._yes(m['met'])})")
    t = data["study"]["totals"]["all"]
    print(
        f"20-brief study: {t['finished']} of {t['briefs']} finished, {t['with_a_ranked_product']} with a ranked product"
    )
    print(f"Written: {_rel(out)} and {_rel(md)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
