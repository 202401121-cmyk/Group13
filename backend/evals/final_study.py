"""The final 20-brief study (S6-11, #83, US-51): b01 to b20 from evals/briefs/twenty.yaml, each once, cold.

Run from backend/:  python -m evals.final_study   (adds to evals/results/final-study.json; resumes where it stopped)

It calls real APIs: run it by hand, never in CI or pytest, and only after 05:30 IST (00:00 UTC, when the day's caps
start again). Each brief, in file order, goes through the CLI's flow as evals/live_briefs.py runs one (intake,
criteria, an interview answered "Skip", then the pipeline, results in memory only), on an empty research cache: the
cache's folders are moved aside before the brief and back after it, never deleted, and its usage counts stay.

Each brief's share, fixed before any result (S6-11, D-101, D-107): Serper at most 6 (research's own cap; what Serper
can't serve goes to Firecrawl), Firecrawl 7 credits, Reddit's archive 14, Jina 10 pages and 40 model requests. Every
call through httpx is counted and refused past its share. Before each brief it checks today's counts in usage.json
(only read, never edited) against the day caps: without room for one more brief it stops for the day, and the next
run carries on. A brief that fails is recorded as failed, with a fixed reason, and is not run again.

The record holds, per brief, its id, category and whether the category is unseen, then numbers and fixed labels only
(live_briefs's own record: stages, statuses, counts, providers). No request, quote, product name or link is written,
so no Reddit text reaches the repository (D-53); the write is refused if any string is not a fixed label.

`row(brief)` reads one brief's table row: products found and priced, ranked in the checked and the unchecked tier, the
top five's coverage, the ranked products' confidence, the time, the stages that fell back and the providers that
answered. `totals(rows)` adds them up, for all briefs and for the two unseen categories apart.
"""

from __future__ import annotations

import io
import json
import re
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .run_baselines import RESULTS_DIR
from .us51_inputs import Brief, read_all
from .us51_live import after_day_start, utc_now

STUDY_OUT = RESULTS_DIR / "final-study.json"
RUNNER = "python -m evals.final_study (live)"
PER_BRIEF = {"llm": 40, "serper": 6, "reddit": 14, "jina": 10, "firecrawl": 7}  # fixed before any result (D-107)
DAY_NAMES = {"serper": "serper", "reddit": "reddit_archive", "jina": "jina", "firecrawl": "firecrawl"}  # usage.json's
MAX_SOURCES = 8  # EXTRACT_MAX_SOURCES, as the live briefs
TOP = 5
FAILED_RUN = "the search failed"
COLD_REFUSED = "the research cache could not be set aside"
REFUSED = "refused to write: its record held free text"  # recorded with no numbers, so the brief is never run again
ALL_RUN = "every brief has run"
NOT_OK = ("fallback", "timeout", "failed")  # a stage's status that is not its own answer
CONFIDENCE = ("high", "medium", "low")
_ID = re.compile(r"[a-z0-9-]{1,12}")  # twenty.yaml's ids: short, letters, digits and dashes
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_COMMIT = re.compile(r"([0-9a-f]{7,40}|unknown)( \(with changes not committed to the labels or the trust code\))?")


def new_record() -> dict[str, Any]:
    return {
        "story": "#83 (S6-11): the final 20-brief study, each brief once, cold",
        "runner": RUNNER,
        "budget": {"per_brief": dict(PER_BRIEF), "extract_max_sources": MAX_SOURCES, "cache": "cold"},
        "calls_used": dict.fromkeys(PER_BRIEF, 0),
        "runs": [],
        "briefs": {},
    }


def load_record(path: Path = STUDY_OUT) -> dict[str, Any]:
    if not path.exists():
        return new_record()
    record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return record


def write_record(record: Mapping[str, Any], path: Path = STUDY_OUT) -> None:
    """Written whole or not at all: a copy first, then moved over the record."""
    copy = path.with_name(f"{path.name}.writing")
    copy.write_bytes((json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))  # LF only
    copy.replace(path)


def day_room(today: Mapping[str, int], per_day: Mapping[str, int | None]) -> list[str]:
    """What today's caps can't fit for one more brief at its share. Empty when it fits."""
    short: list[str] = []
    for service, name in DAY_NAMES.items():
        cap = per_day.get(name)
        left = None if cap is None else cap - today.get(name, 0)
        if left is not None and left < PER_BRIEF[service]:
            short.append(f"{name} ({left} left today, {PER_BRIEF[service]} needed)")
    return short


# --- one brief's row, and the totals ---------------------------------------------------------------------------------


def _answered(brief: Mapping[str, Any]) -> dict[str, int]:
    """Each provider's answered model requests in the brief (live_briefs's attempts by minute)."""
    counts: Counter[str] = Counter()
    for minute in brief.get("attempts_by_minute", []):
        for provider, kinds in minute["providers"].items():
            counts[provider] += int(kinds.get("answered", 0))
    return {provider: n for provider, n in sorted(counts.items()) if n}


def row(brief: Mapping[str, Any]) -> dict[str, Any]:
    """One brief's table row, read from its record. A brief that did not finish has its reason and no numbers."""
    base = {
        "id": brief["id"],
        "category": brief["category"],
        "unseen": brief["unseen"],
        "finished": brief["finished"],
        "date": brief.get("date"),
        "commit": brief.get("commit"),
    }
    if not brief["finished"]:
        return {**base, "why": brief.get("why")}
    products = brief["products"]
    # Products decide lists with no score (S3-10b) carry a placeholder coverage of 0 and a low confidence, and come
    # first (the contract: every checked product before the tier, and all checked ones unscored or none). They are
    # not ranked, so the top five and the confidence counts start after them.
    unscored = int(products.get("not_ranked", 0))
    top = products["coverage"][unscored:][:TOP]
    confidence = {level: int(products["confidence"].get(level, 0)) for level in CONFIDENCE}
    confidence["low"] = max(0, confidence["low"] - unscored)
    presearch = sum(brief.get("presearch_seconds", {}).values())
    return {
        **base,
        "why": None,
        "found": int(brief["steps"]["products_kept"]),
        "priced": int(products["priced"]),
        "ranked_checked": int(products["checked_tier"]),
        "ranked_unchecked": int(products["unchecked_tier"]),
        "top5_coverage": round(statistics.fmean(top), 4) if top else None,
        "confidence": confidence,
        "calls": {service: int(n) for service, n in brief.get("calls", {}).items()},
        "seconds": round(presearch + brief["search_seconds"], 1),
        "search_seconds": brief["search_seconds"],
        "fallbacks": sorted(stage for stage, report in brief["stages"].items() if report["status"] in NOT_OK),
        "providers_answered": _answered(brief),
    }


def totals(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The rows added up: counts summed, the top five's coverage and the times as medians over finished briefs."""
    done = [r for r in rows if r["finished"]]
    covered = [r["top5_coverage"] for r in done if r["top5_coverage"] is not None]
    confidence: Counter[str] = Counter()
    answered: Counter[str] = Counter()
    fallbacks: Counter[str] = Counter()
    for r in done:
        confidence.update(r["confidence"])
        answered.update(r["providers_answered"])
        fallbacks.update(r["fallbacks"])
    return {
        "briefs": len(rows),
        "finished": len(done),
        "with_a_ranked_product": sum(1 for r in done if r["ranked_checked"] + r["ranked_unchecked"]),
        "found": sum(r["found"] for r in done),
        "priced": sum(r["priced"] for r in done),
        "ranked_checked": sum(r["ranked_checked"] for r in done),
        "ranked_unchecked": sum(r["ranked_unchecked"] for r in done),
        "top5_coverage_median": round(statistics.median(covered), 4) if covered else None,
        "confidence": {level: confidence[level] for level in CONFIDENCE},
        "seconds_median": round(statistics.median(r["seconds"] for r in done), 1) if done else None,
        "seconds_max": max((r["seconds"] for r in done), default=None),
        "fallbacks": dict(sorted(fallbacks.items())),
        "providers_answered": dict(sorted(answered.items())),
    }


def study_tables(record: Mapping[str, Any], briefs: Sequence[Brief]) -> dict[str, Any]:
    """Every brief's row in file order (a brief not yet run is listed as such), then the totals: all, seen, unseen."""
    rows = [row(record["briefs"][b.id]) for b in briefs if b.id in record["briefs"]]
    not_run = [b.id for b in briefs if b.id not in record["briefs"]]
    unseen = sorted({b.category for b in briefs if b.unseen})
    categories = list(dict.fromkeys(b.category for b in briefs))
    dated = sorted({(r["date"], r["commit"]) for r in rows if r["date"]})
    return {
        "rows": rows,
        "not_run": not_run,
        "unseen_categories": unseen,
        "dates": [date for date, _ in dated],
        "commits": sorted({commit for _, commit in dated}),
        "totals": {
            "all": totals(rows),
            "seen": totals([r for r in rows if not r["unseen"]]),
            "unseen": totals([r for r in rows if r["unseen"]]),
        },
        "by_category": {c: totals([r for r in rows if r["category"] == c]) for c in categories},
    }


# --- the run ---------------------------------------------------------------------------------------------------------


@dataclass
class Study:
    """The live pieces, one brief's worth each. Tests pass fakes."""

    run_brief: Callable[[str, str], dict[str, Any]]  # category, request -> live_briefs's record of the brief
    today: Callable[[], Mapping[str, int]]
    per_day: Mapping[str, int | None]
    budget: Any  # evals.live_briefs.LiveBudget, installed
    commit: str
    save: Callable[[Mapping[str, Any]], None]
    set_aside: Callable[[], int]
    restore: Callable[[], None]
    text_in: Callable[[Any], list[str]]
    now: Callable[[], datetime] = utc_now
    base: dict[str, int] = field(default_factory=dict)


def one(study: Study, brief: Brief) -> dict[str, Any]:
    """One brief, cold, inside its share. Any failure is this brief's, recorded with a fixed reason."""
    before = dict(study.budget.used)
    with study.budget.share(**PER_BRIEF):
        why = COLD_REFUSED
        try:
            print(f"   research cache set aside ({study.set_aside()} folders)")
            why = FAILED_RUN
            done = study.run_brief(brief.category, brief.request)
        except Exception as exc:  # one brief failing must not lose the others
            print(f"   failed: {type(exc).__name__}")
            done = {"category": brief.category, "finished": False, "why": why}
        finally:
            study.restore()
    done = {**done, "id": brief.id, "category": brief.category, "unseen": brief.unseen}
    done["calls"] = {s: study.budget.used.get(s, 0) - before.get(s, 0) for s in PER_BRIEF}
    done["cache"] = "cold"
    done["date"] = study.now().date().isoformat()
    done["commit"] = study.commit
    return done


def free_text(done: Mapping[str, Any], text_in: Callable[[Any], list[str]]) -> list[str]:
    """Every string in a brief's record that is not a fixed label (live_briefs's text_in), with this study's own
    fields checked here: the brief's id (a short id, never text), its date, its commit and its fixed reasons."""
    own = {k: v for k, v in done.items() if k not in ("id", "date", "commit")}
    if own.get("why") in (FAILED_RUN, COLD_REFUSED, REFUSED):
        own["why"] = None
    shaped = [
        bool(_ID.fullmatch(str(done.get("id", "")))),
        bool(_DATE.fullmatch(str(done.get("date", "")))),
        bool(_COMMIT.fullmatch(str(done.get("commit", "")))),
    ]
    return text_in(own) + [name for name, ok in zip(("id", "date", "commit"), shaped, strict=True) if not ok]


def counted(study: Study, record: dict[str, Any]) -> None:
    """The record's counts: what it held when this process began, and everything the guard counted since, a stage
    thread finishing after its brief included."""
    record["calls_used"] = {s: study.base.get(s, 0) + study.budget.used.get(s, 0) for s in PER_BRIEF}


def run(study: Study, record: dict[str, Any], briefs: Sequence[Brief]) -> str:
    """Every brief still to run, in order, until the day has no room. The record is saved after each brief."""
    if not study.base:
        study.base = dict(record["calls_used"])
    if not after_day_start(study.now()):
        return "before 05:30 IST: run after the day's caps start again"
    for brief in briefs:
        if brief.id in record["briefs"]:
            continue
        short = day_room(study.today(), study.per_day)
        if short:
            return f"no room today for {brief.id}: {'; '.join(short)}"
        print(f"\n== {brief.id} ({brief.category})")
        done = one(study, brief)
        leaked = free_text(done, study.text_in)
        if (
            leaked
        ):  # never write text that could be a quote, a name or a link: the brief is kept as refused, numbers out
            kept = ("id", "category", "unseen", "calls", "cache", "date", "commit")
            record["briefs"][brief.id] = {**{k: done[k] for k in kept}, "finished": False, "why": REFUSED}
            counted(study, record)
            study.save(record)
            return f"refused to write {brief.id}: {len(leaked)} strings are not fixed labels"
        record["briefs"][brief.id] = done
        counted(study, record)
        study.save(record)
        print(f"   {json.dumps(row(done))}")
    return ALL_RUN


def main(argv: Sequence[str] | None = None, study: Study | None = None, path: Path = STUDY_OUT) -> int:
    if list(sys.argv[1:] if argv is None else argv):
        print("usage: python -m evals.final_study", file=sys.stderr)
        return 2
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    briefs = read_all().briefs
    record = load_record(path)
    study = study or live_study(record, path)
    study.base = study.base or dict(record["calls_used"])  # the guard counts from here
    why = "stopped before it finished"  # an interrupt or this script's own fault: what ran is still saved
    try:
        why = run(study, record, briefs)
    finally:
        counted(study, record)
        record["runs"].append({"date": study.now().date().isoformat(), "commit": study.commit, "stopped": why})
        study.save(record)
    print(f"\n{why}. Calls used in all: {record['calls_used']}")
    return 0


def live_study(record: Mapping[str, Any], path: Path = STUDY_OUT) -> Study:
    """The real flow, counts, caps and guard: every httpx call in the process is counted and refused past its share."""
    import os
    from functools import partial

    from dotenv import load_dotenv

    from app.research.settings import load_research_settings
    from app.research.usage import UsageBook
    from scripts.eval_trust import current_commit

    from . import live_briefs

    load_dotenv()  # the keys stay in the environment; nothing here prints them
    os.environ["EXTRACT_MAX_SOURCES"] = str(MAX_SOURCES)
    os.environ["MATCHER"] = "fuzzy"  # the default (S3-15), stated so a developer's .env can't change it
    caps = load_research_settings().caps
    budget = live_briefs.LiveBudget({s: 10**6 for s in PER_BRIEF})  # each brief's share is what holds it
    budget.install()
    live_briefs.restore_research_cache()  # anything an earlier cold run left aside goes back under the cache's expiry
    per_day = {name: caps[name].per_day for name in DAY_NAMES.values() if name in caps}
    return Study(
        run_brief=live_briefs.run_brief,
        today=UsageBook(caps).today,
        per_day=per_day,
        budget=budget,
        commit=current_commit(),
        save=partial(write_record, path=path),
        set_aside=live_briefs.set_aside_research_cache,
        restore=live_briefs._restore_or_say,
        text_in=live_briefs.text_in,
    )


if __name__ == "__main__":
    raise SystemExit(main())
