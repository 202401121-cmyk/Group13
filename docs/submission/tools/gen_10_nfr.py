"""DOC-10's generator: every number and table of the non-functional testing document.

It reads the recorded results only (never measures anything): the Lab 6 NFR table and DOC-10's verdicts (both saved in
docs/submission/10-nfr-testing/source/), backlog/stories.yaml with the release check's story status (through
stories.py), backend/evals/results/, the review checks in docs/reviews/, docs/drills.md, docs/testing/, the config
files, and the saved GitHub Actions records of the CI runs on the tagged commit. It writes the .tex files in
docs/submission/10-nfr-testing/generated/.

A number inside a sentence is a value (\\val{10-...}) found by a pattern in its source file (FACTS) or computed from a
JSON record. A pattern that no longer matches stops the build, so a changed source can never leave a stale number.

Run: python docs/submission/tools/gen_10_nfr.py [--out DIR]
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

GENERATOR = "gen_10_nfr.py"
DOC = "docs/submission/10-nfr-testing"
DEFAULT_OUT = stories.repo_root() / DOC / "generated"

LAB6 = f"{DOC}/source/lab6-nfr.yaml"
VERDICTS = f"{DOC}/source/nfr-verdicts.yaml"
CI_RUN = f"{DOC}/source/ci-run-46985233791.json"
E2E_RUN = f"{DOC}/source/merge-e2e-run-46985233743.json"
CI_LOG = f"{DOC}/source/ci-8cb6d25-log-excerpts.txt"
NIGHTLY = f"{DOC}/source/nightly-runs.json"
SPEED = "backend/evals/results/speed.json"
CITATION = "backend/evals/results/citation.json"
CITATION_MEMORY = "backend/evals/results/citation-memory.json"
CITATION_SERVICE = "backend/evals/results/citation-service.json"
MEMORY_COST = "backend/evals/results/memory-cost.json"
GATE = "backend/evals/results/us49-gate.json"
FINAL_REPORT = "backend/evals/results/final_report.json"
THRESHOLDS = "backend/evals/thresholds.yaml"
RESEARCH_YAML = "backend/config/research.yaml"
RATE_LIMITS = "backend/config/rate_limits.yaml"
CI_YML = ".github/workflows/ci.yml"
E2E_YML = ".github/workflows/merge-e2e.yml"
DRILLS = "docs/drills.md"
MUTATION = "docs/testing/mutation-report.md"
MODELS_MD = "ml/MODELS.md"
DEPLOY = "docs/deploy.md"
S1V = "docs/reviews/sprint-1-verification.md"
S2 = "docs/reviews/sprint-2-check.md"
S3 = "docs/reviews/sprint-3-check.md"
S4 = "docs/reviews/sprint-4-check.md"
S5 = "docs/reviews/sprint-5-check.md"
S6 = "docs/reviews/sprint-6-check.md"
E2E_RUNS = ("docs/reviews/sprint-6-check/e2e-merge-run-1.txt", "docs/reviews/sprint-6-check/e2e-merge-run-2.txt")

# The grouped summaries, in the order the document gives them, with the label of each one's section.
GROUPS = {
    "performance": "Performance",
    "memory": "Memory on the free hosting",
    "reliability": "Reliability",
    "security": "Security",
    "privacy": "Privacy and data retention",
    "accessibility": "Plain language and accessibility",
    "maintainability": "Maintainability and quality",
    "portability": "Portability",
    "cost": "Cost",
}

VERDICTS_ALLOWED = ("met", "partly met", "not met")
_ID_RE = re.compile(r"\b(?:US|NFR|FR|DR|D|P)-\d+\b")


@dataclass(frozen=True)
class Fact:
    """One number or phrase read from a source file: the first match of `pattern`, its group `group`, read as
    `kind` (text as written, int with its commas dropped, num as a decimal, or a long date such as 4 November 2026)."""

    name: str
    path: str
    pattern: str
    group: int = 1
    kind: str = "text"


_REVIEW_DATE = r"on (\d{1,2} \w+ \d{4})"
_READING = r"\(\"(\d+) blocks of \d\+ words; median grade ([\d.]+); above (\d+): (\d+)\"\)"
_REVIEW_COMMIT = r"`main` at \*\*`([0-9a-f]{7})`\*\*"

FACTS: tuple[Fact, ...] = (
    # The review checks: when and on which commit each ran.
    Fact("s1v-date", S1V, r"\*\*Date:\*\* (\d{1,2} \w+ \d{4})", kind="date"),
    Fact("s1v-commit", S1V, r"\*\*Commit tested:\*\* `([0-9a-f]{7})"),
    Fact("s2-date", S2, _REVIEW_DATE, kind="date"),
    Fact("s2-commit", S2, _REVIEW_COMMIT),
    Fact("s3-date", S3, _REVIEW_DATE, kind="date"),
    Fact("s3-commit", S3, _REVIEW_COMMIT),
    Fact("s4-date", S4, _REVIEW_DATE, kind="date"),
    Fact("s4-commit", S4, _REVIEW_COMMIT),
    Fact("s5-date", S5, _REVIEW_DATE, kind="date"),
    Fact("s5-commit", S5, _REVIEW_COMMIT),
    Fact("s6-date", S6, r"on (\d{1,2} \w+ \d{4}) \(India time\)", kind="date"),
    Fact("s6-commit", S6, _REVIEW_COMMIT),
    # Sprint 1 verification.
    Fact("s1v-repo-secrets", S1V, r"CI needs none \((\d+) repository secrets\)", kind="int"),
    # Sprint 2 check.
    Fact("s2-pool-tasks", S2, r"(\d+) tasks on a pool of (\d+) never run more than (\d+) at once", 1, "int"),
    Fact("s2-pool-size", S2, r"(\d+) tasks on a pool of (\d+) never run more than (\d+) at once", 2, "int"),
    Fact("s2-r1-slowest", S2, r"live R1: slowest ([\d.]+) s, total ([\d.]+) s", 1, "num"),
    Fact("s2-r1-total", S2, r"live R1: slowest ([\d.]+) s, total ([\d.]+) s", 2, "num"),
    Fact("s2-token-cap", S2, r"a ([\d,]+)-token cap from config", kind="int"),
    Fact("s2-hostile-pages", S2, r"Each of the (\d+) hostile pages", kind="int"),
    Fact("s2-breaker-failures", S2, r"(\d+) failures in (\d+) s cool it for (\d+) s", 1, "int"),
    Fact("s2-breaker-window", S2, r"(\d+) failures in (\d+) s cool it for (\d+) s", 2, "int"),
    Fact("s2-breaker-cool", S2, r"(\d+) failures in (\d+) s cool it for (\d+) s", 3, "int"),
    Fact("s2-golden-cases", S2, r"(\d+) cases give their expected outcome; none raised", kind="int"),
    Fact("s2-fast-suite", S2, r"The fast suite took \*\*([\d.]+) s\*\* on Python 3\.11", kind="num"),
    # Sprint 3 check.
    Fact(
        "s3-offline-cases", S3, r"([\d,]+) cases across the decide, interview, recommender and match tests", kind="int"
    ),
    Fact("s3-fast-suite", S3, r"\*\*([\d.]+) s\*\* on 3\.11 and \*\*([\d.]+) s\*\* on 3\.13", 1, "num"),
    Fact("s3-fast-suite-cases", S3, r"([\d,]+) cases, 0 failures: \*\*", kind="int"),
    # Sprint 4 check.
    Fact("s4-us30-cases", S4, r"sprint-4-check/c1-us-30\.txt\): (\d+) cases pass", kind="int"),
    Fact("s4-db-cases", S4, r"c4-db-tests\.txt\): (\d+) database cases pass", kind="int"),
    Fact("s4-us31-cases", S4, r"sprint-4-check/c1-us-31\.txt\): (\d+) cases pass", kind="int"),
    Fact("s4-gate-ci-seconds", S4, r"(\d+) s from start to end", kind="int"),
    Fact("s4-nightly-seconds", S4, r"passed every step in (\d+) s", kind="int"),
    # Sprint 5 check.
    Fact("s5-reading-blocks", S5, _READING, 1, "int"),
    Fact("s5-reading-median", S5, _READING, 2, "num"),
    Fact("s5-reading-grade", S5, _READING, 3, "int"),
    Fact("s5-reading-above", S5, _READING, 4, "int"),
    Fact("s5-lighthouse-home", S5, r"Lighthouse accessibility: home (\d+) \(mobile\)", kind="int"),
    Fact("s5-lighthouse-results", S5, r"live results page (\d+) \(mobile and desktop\)", kind="int"),
    Fact("s5-contrast-text", S5, r"text ([\d.]+:1), control edges ([\d.]+:1)", 1),
    Fact("s5-contrast-edges", S5, r"text ([\d.]+:1), control edges ([\d.]+:1)", 2),
    Fact("s5-inp-median", S5, r"median (\d+) ms\. It is measured", kind="int"),
    Fact("s5-inp-budget", S5, r"slower CPU, (\d+) ms or less", kind="int"),
    Fact("s5-us29-cases", S5, r"sprint-5-check/c1-us-29\.txt\): (\d+) cases pass", kind="int"),
    Fact("s5-us29-claims", S5, r"seed \d+, (\d+) claims from each of (\d+) recorded runs", 1, "int"),
    Fact("s5-us29-runs", S5, r"seed \d+, (\d+) claims from each of (\d+) recorded runs", 2, "int"),
    Fact("s5-us34-cases", S5, r"sprint-5-check/c1-us-34\.txt\): (\d+) cases pass", kind="int"),
    Fact("s5-us35-cases", S5, r"sprint-5-check/c1-us-35\.txt\): (\d+) cases pass", kind="int"),
    Fact("s5-boundary-tests", S5, r"(\d+) boundary tests in", kind="int"),
    Fact("s5-r1b-server", S5, r"the run took ([\d.]+) s on the server", kind="num"),
    Fact("s5-l1-groq-calls", S5, r"Groq answered all (\d+) calls that succeeded", kind="int"),
    Fact("s5-l1-seconds", S5, r"The search finished in ([\d.]+) s with (\d+) products scored", 1, "num"),
    Fact("s5-backend-cases", S5, r"([\d,]+) cases: ([\d,]+) passed, (\d+) failed", 1, "int"),
    Fact("s5-backend-passed", S5, r"([\d,]+) cases: ([\d,]+) passed, (\d+) failed", 2, "int"),
    Fact("s5-backend-failed", S5, r"([\d,]+) cases: ([\d,]+) passed, (\d+) failed", 3, "int"),
    Fact("s5-trufflehog-verified", S5, r"`main`'s full history: (\d+) verified, (\d+) unverified", 1, "int"),
    Fact("s5-trufflehog-unverified", S5, r"`main`'s full history: (\d+) verified, (\d+) unverified", 2, "int"),
    Fact("s5-browser-passed", S5, r"(\d+) passed, (\d+) failed, (\d+) skipped, (\d+) did not run", 1, "int"),
    Fact("s5-browser-failed", S5, r"(\d+) passed, (\d+) failed, (\d+) skipped, (\d+) did not run", 2, "int"),
    # Sprint 6 release check.
    Fact("s6-journeys-passed", S6, r"PASS: (\d+) of (\d+) tests, twice in a row", 1, "int"),
    Fact("s6-journeys-total", S6, r"PASS: (\d+) of (\d+) tests, twice in a row", 2, "int"),
    Fact("s6-axe-rows", S6, r"(\d+) axe rows, (\d+) violations", 1, "int"),
    Fact("s6-axe-violations", S6, r"(\d+) axe rows, (\d+) violations", 2, "int"),
    Fact("s6-staging-minutes", S6, r"steps 1-2 and 4-9 took (\d+) min (\d+) s", 1, "int"),
    Fact("s6-staging-seconds", S6, r"steps 1-2 and 4-9 took (\d+) min (\d+) s", 2, "int"),
    Fact("s6-met", S6, r"\| Story status \| (\d+) met, (\d+) partly met, (\d+) not met, (\d+) cancelled", 1, "int"),
    Fact("s6-partly", S6, r"\| Story status \| (\d+) met, (\d+) partly met, (\d+) not met, (\d+) cancelled", 2, "int"),
    Fact("s6-not-met", S6, r"\| Story status \| (\d+) met, (\d+) partly met, (\d+) not met, (\d+) cancelled", 3, "int"),
    Fact(
        "s6-cancelled", S6, r"\| Story status \| (\d+) met, (\d+) partly met, (\d+) not met, (\d+) cancelled", 4, "int"
    ),
    Fact("s6-reconnect-waits", S6, r"after waits of ([\d, and]+?) s and resumes"),
    Fact("s6-no-update-seconds", S6, r"After (\d+) s with no update", kind="int"),
    Fact("s6-fast-suite", S6, r"the fast suite took ([\d.]+) s on Python 3\.11", kind="num"),
    Fact("s6-reviewed-prs", S6, r"on only (\d+) of (\d+) merged pull requests", 1, "int"),
    Fact("s6-merged-prs", S6, r"on only (\d+) of (\d+) merged pull requests", 2, "int"),
    Fact("s6-golden-each", S6, r"with (\d+) or more cases each", kind="int"),
    Fact("s6-worst-rows", S6, r"one test per worst-case row \((\d+) rows\)", kind="int"),
    Fact("s6-us07-above", S6, r"But (\d+) of (\d+) laptop explanations stayed above grade (\d+)", 1, "int"),
    Fact("s6-us07-of", S6, r"But (\d+) of (\d+) laptop explanations stayed above grade (\d+)", 2, "int"),
    Fact("s6-us07-grade", S6, r"But (\d+) of (\d+) laptop explanations stayed above grade (\d+)", 3, "int"),
    # Hosting and models.
    Fact("render-cpu", DEPLOY, r"the `free` plan is \*\*([\d.]+) CPU and (\d+) MB\*\*", 1, "num"),
    Fact("render-mb", DEPLOY, r"the `free` plan is \*\*([\d.]+) CPU and (\d+) MB\*\*", 2, "int"),
    Fact("render-idle-minutes", DEPLOY, r"spins down after \*\*(\d+) minutes without inbound traffic\*\*", kind="int"),
    Fact("cli-search-model-mb", MODELS_MD, r"\| A CLI search, model loaded \| \| \| (\d+) MB \|", kind="int"),
    Fact("cli-search-plain-mb", MODELS_MD, r"\| A CLI search, no model \| \| \| (\d+) MB \|", kind="int"),
    # The CI runs on the tagged commit (saved log excerpts).
    Fact("ci-survival", CI_LOG, r"gate\.expected_survival: ([\d.]+) rate", kind="num"),
    Fact("ci-no-quote", CI_LOG, r"gate\.claims_without_quote: (\d+) claims", kind="int"),
    Fact("ci-no-source", CI_LOG, r"gate\.shown_without_source: (\d+) products", kind="int"),
    Fact("ci-claims-kept", CI_LOG, r"gate\.claims_kept: (\d+) claims", kind="int"),
    Fact("ci-label-disagreements", CI_LOG, r"gate\.label_disagreements: (\d+) briefs", kind="int"),
    Fact("ci-gate-seconds", CI_LOG, r"The gate took ([\d.]+) s \((\d+) recordings\)", 1, "num"),
    Fact("ci-gate-recordings", CI_LOG, r"The gate took ([\d.]+) s \((\d+) recordings\)", 2, "int"),
    Fact("ci-gate-step-seconds", CI_LOG, r"Gate step took (\d+) s", kind="int"),
    Fact("ci-floors", CI_LOG, r"(\d+) floors, (\d+) problems", 1, "int"),
    Fact("ci-floor-problems", CI_LOG, r"(\d+) floors, (\d+) problems", 2, "int"),
    Fact("ci-backend-statements", CI_LOG, r"backend\t.*TOTAL\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)%", 1, "int"),
    Fact("ci-backend-branches", CI_LOG, r"backend\t.*TOTAL\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)%", 3, "int"),
    Fact("ci-backend-percent", CI_LOG, r"Total coverage: ([\d.]+)%", kind="num"),
    Fact("ci-frontend-files", CI_LOG, r"Test Files\s+(\d+) passed", kind="int"),
    Fact("ci-frontend-tests", CI_LOG, r"Tests\s+(\d+) passed \(\d+\)", kind="int"),
    Fact("ci-ml-tests", CI_LOG, r"(\d+) passed, (\d+) skipped in ([\d.]+)s", 1, "int"),
    Fact("ci-e2e-tests", CI_LOG, r"Running (\d+) tests using", kind="int"),
    Fact("ci-e2e-passed", CI_LOG, r"  (\d+) passed \(([\d.]+)m\)", 1, "int"),
)


def _convert(fact: Fact, raw: str) -> object:
    if fact.kind == "int":
        return int(raw.replace(",", ""))
    if fact.kind == "num":
        return float(raw)
    if fact.kind == "date":
        return gh.format_date(datetime.strptime(raw, "%d %B %Y").date())
    if fact.kind == "text":
        return raw
    raise ValueError(f"{fact.name}: unknown kind {fact.kind!r}")


def extract(fact: Fact, root: Path, texts: dict[str, str]) -> object:
    """The fact's value, read from its source file (each file read once into `texts`). Raises ValueError when the
    pattern no longer matches, so a source that changed stops the build instead of leaving a stale number."""
    if fact.path not in texts:
        texts[fact.path] = (root / fact.path).read_text(encoding="utf-8")
    match = re.search(fact.pattern, texts[fact.path], re.MULTILINE)
    if match is None:
        raise ValueError(f"{fact.name}: no match for its pattern in {fact.path}")
    return _convert(fact, match.group(fact.group))


def fact_values(root: Path, facts: Sequence[Fact] = FACTS) -> dict[str, object]:
    texts: dict[str, str] = {}
    return {f"10-{f.name}": extract(f, root, texts) for f in facts}


def pct(ratio: float, decimals: int = 0) -> str:
    r"""A share as plain text, 1.0 giving 100% (escaped to 100\% when written)."""
    return f"{ratio * 100:.{decimals}f}%"


def mb(value: float) -> str:
    """Megabytes as the record gives them, a whole number without its .0 (450.0 gives 450)."""
    return gh.format_number(int(value)) if float(value).is_integer() else gh.format_number(value)


def read(root: Path, path: str) -> Any:
    return gh.read_data(root / path)


def seconds(value: float) -> str:
    """A time in seconds as the records give it, to three decimals at most (68.452 stays 68.452; 0.2 stays 0.2)."""
    return gh.format_number(round(value, 3))


# ---------------------------------------------------------------------------------------------------- Lab 6 and stories


def load_nfrs(root: Path) -> list[dict[str, Any]]:
    data = read(root, LAB6)
    nfrs: list[dict[str, Any]] = data["nfrs"]
    return nfrs


def load_verdicts(root: Path, nfr_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """DOC-10's verdicts, checked: one per NFR, an allowed word, a known group, and no digit in the basis (numbers
    come from sources, never from this file)."""
    verdicts: dict[str, dict[str, Any]] = read(root, VERDICTS)["nfrs"]
    if sorted(verdicts) != sorted(nfr_ids):
        raise ValueError(f"{VERDICTS} must give one verdict for each of {', '.join(nfr_ids)}")
    for nid, v in verdicts.items():
        if v["verdict"] not in VERDICTS_ALLOWED:
            raise ValueError(f"{nid}: verdict {v['verdict']!r} is not one of {VERDICTS_ALLOWED}")
        if v["group"] not in GROUPS:
            raise ValueError(f"{nid}: unknown group {v['group']!r}")
        if re.search(r"\d", _ID_RE.sub("", v["basis"])):
            raise ValueError(f"{nid}: the basis holds a digit; numbers belong in the generated values")
    return verdicts


def story_links(backlog: stories.Backlog) -> dict[str, list[str]]:
    """The stories that link to each NFR through `req:` in backlog/stories.yaml, in backlog order."""
    links: dict[str, list[str]] = {}
    for s in backlog:
        for r in s.req:
            if r.startswith("NFR-"):
                links.setdefault(r, []).append(s.id)
    return links


def link_mismatches(nfrs: Sequence[Mapping[str, Any]], links: Mapping[str, Sequence[str]]) -> list[str]:
    """NFRs whose Lab 6 story list differs from the backlog's links (an empty list when the two sources agree)."""
    return [n["id"] for n in nfrs if sorted(n["stories"]) != sorted(links.get(n["id"], []))]


def criteria_ref(story_id: str, numbers: Sequence[int]) -> str:
    """\\story{US-34}, criteria 1, 2, 3 and 5 (or criterion 1)."""
    nums = [str(n) for n in numbers]
    if len(nums) == 1:
        return rf"\story{{{story_id}}}, criterion {nums[0]}"
    return rf"\story{{{story_id}}}, criteria {', '.join(nums[:-1])} and {nums[-1]}"


def stories_cell(ids: Sequence[str], backlog: stories.Backlog) -> gh.Raw:
    parts = [rf"\story{{{i}}} ({gh.latex_escape(backlog.get(i).status or 'no status')})" for i in ids]
    return gh.Raw("; ".join(parts))


def nfr_values(
    nfrs: Sequence[Mapping[str, Any]], verdicts: Mapping[str, Mapping[str, Any]], backlog: stories.Backlog
) -> dict[str, object]:
    values: dict[str, object] = {"10-nfr-count": len(nfrs)}
    linked: list[str] = []
    for n in nfrs:
        nid = n["id"]
        v = verdicts[nid]
        values[f"10-req-{nid}"] = n["requirement"]
        values[f"10-cat-{nid}"] = n["category"]
        values[f"10-pri-{nid}"] = n["priority"]
        values[f"10-verdict-{nid}"] = v["verdict"]
        values[f"10-targets-{nid}"] = gh.Raw("; ".join(criteria_ref(s, c) for s, c in v["targets"].items()))
        values[f"10-stories-{nid}"] = stories_cell(n["stories"], backlog)
        linked += [s for s in n["stories"] if s not in linked]
    for sid in linked:
        story = backlog.get(sid)
        values[f"10-status-{sid}"] = story.status or "no status"
        for i, text in enumerate(story.criteria, start=1):
            values[f"10-crit-{sid}-{i}"] = text
    for word in VERDICTS_ALLOWED:
        values[f"10-count-{word.replace(' ', '-')}"] = sum(1 for v in verdicts.values() if v["verdict"] == word)
    return values


def verdict_counts_by_priority(
    nfrs: Sequence[Mapping[str, Any]], verdicts: Mapping[str, Mapping[str, Any]]
) -> dict[str, object]:
    out: dict[str, object] = {}
    for priority in ("Must", "Should"):
        ids = [n["id"] for n in nfrs if n["priority"] == priority]
        out[f"10-{priority.lower()}-count"] = len(ids)
        out[f"10-{priority.lower()}-met"] = sum(1 for i in ids if verdicts[i]["verdict"] == "met")
    return out


# ---------------------------------------------------------------------------------------------------------- the records


def speed_values(data: Mapping[str, Any]) -> dict[str, object]:
    """US-34's speed run on the 20 briefs and the typed turns (backend/evals/results/speed.json)."""
    summary = data["summary"]
    run = data["runs"][-1]
    briefs = data["briefs"]
    turns = [t for b in briefs for t in b["turns"]]
    searches = [b["search"]["seconds"] for b in briefs]
    cached = [b["repeat"]["seconds"] for b in briefs if b["repeat"]["cached"]]
    typed = data["typed"]
    tsum = typed["summary"]
    b2b = typed["back_to_back"]["summary"]
    return {
        "10-speed-date": gh.format_date(run["date"]),
        "10-speed-commit": run["commit"],
        "10-speed-briefs": summary["briefs_recorded"],
        "10-speed-turns": summary["turns"],
        "10-speed-turns-within": pct(summary["turns_within_5s"]),
        "10-speed-turn-slowest": seconds(max(turns)),
        "10-speed-searches": summary["searches"],
        "10-speed-searches-within": pct(summary["searches_within_120s"]),
        "10-speed-search-min": seconds(min(searches)),
        "10-speed-search-max": seconds(max(searches)),
        "10-speed-past-150": len(summary["past_150s"]),
        "10-speed-slowest-stage": summary["slowest_stage"],
        "10-speed-slowest-median": seconds(summary["stage_median_seconds"][summary["slowest_stage"]]),
        "10-speed-research-median": seconds(summary["stage_median_seconds"]["research"]),
        "10-speed-repeats": summary["repeats"],
        "10-speed-repeats-cached": summary["repeats_cached"],
        "10-speed-repeats-within": summary["repeats_within_3s"],
        "10-speed-repeats-not-cached": summary["repeats"] - summary["repeats_cached"],
        "10-speed-repeat-min": seconds(min(cached)),
        "10-speed-repeat-max": seconds(max(cached)),
        "10-typed-date": gh.format_date(typed["runs"][-1]["date"]),
        "10-typed-commit": typed["runs"][-1]["commit"],
        "10-typed-briefs": tsum["briefs"],
        "10-typed-turns": tsum["turns"],
        "10-typed-within": pct(tsum["within_5s"]),
        "10-typed-median": seconds(tsum["median_seconds"]),
        "10-typed-p90": seconds(tsum["p90_seconds"]),
        "10-typed-slowest": seconds(tsum["slowest"]["seconds"]),
        "10-typed-not-measured": tsum["not_measured"],
        "10-typed-groq": tsum["read_by"].get("llm", 0),
        "10-b2b-turns": b2b["turns"],
        "10-b2b-fallbacks": b2b["fallbacks"],
    }


STAGE_ORDER = ("research", "extract", "match", "verify", "enrich", "decide", "explain", "commerce")


def stage_rows(data: Mapping[str, Any]) -> list[list[object]]:
    medians = data["summary"]["stage_median_seconds"]
    slowest = data["summary"]["slowest_stage"]
    rows: list[list[object]] = []
    for stage in STAGE_ORDER:
        times = [b["search"]["stages"][stage] for b in data["briefs"]]
        rows.append([stage, seconds(medians[stage]), seconds(max(times)), "yes" if stage == slowest else ""])
    return rows


def speed_rows(data: Mapping[str, Any], backlog: stories.Backlog) -> list[list[object]]:
    """The speed table: each measure of US-34, its criterion word for word, and the recorded result."""
    s = data["summary"]
    t = data["typed"]["summary"]
    turns = [x for b in data["briefs"] for x in b["turns"]]
    searches = [b["search"]["seconds"] for b in data["briefs"]]
    cached = [b["repeat"]["seconds"] for b in data["briefs"] if b["repeat"]["cached"]]
    crit = backlog.get("US-34").criteria
    run, typed_run = data["runs"][-1], data["typed"]["runs"][-1]
    rec = f"{gh.format_date(run['date'])}, {run['commit']}"
    rec_typed = f"{gh.format_date(typed_run['date'])}, {typed_run['commit']}"
    return [
        [
            "Interview turns, button answers",
            crit[0],
            f"{round(s['turns_within_5s'] * s['turns'])} of {s['turns']} turns ({pct(s['turns_within_5s'])})"
            f" within the limit; "
            f"slowest {seconds(max(turns))} s",
            rec,
        ],
        [
            "Interview turns, typed and read by the model",
            crit[0],
            f"{round(t['within_5s'] * t['turns'])} of {t['turns']} turns ({pct(t['within_5s'])})"
            f" within the limit; median "
            f"{seconds(t['median_seconds'])} s, 90th percentile {seconds(t['p90_seconds'])} s, slowest "
            f"{seconds(t['slowest']['seconds'])} s",
            rec_typed,
        ],
        [
            "Full search",
            crit[1],
            f"{round(s['searches_within_120s'] * s['searches'])} of {s['searches']} ({pct(s['searches_within_120s'])})"
            f" within the limit "
            f"({seconds(min(searches))} to {seconds(max(searches))} s); {len(s['past_150s'])} past the stop",
            rec,
        ],
        [
            "Repeat within the cache's life",
            crit[2],
            f"{s['repeats_cached']} of {s['repeats']} repeats came from the cache, {s['repeats_within_3s']} of them "
            f"within the limit ({seconds(min(cached))} to {seconds(max(cached))} s); "
            f"{s['repeats'] - s['repeats_cached']} first searches were not kept",
            rec,
        ],
        [
            "Measured on the briefs, slowest stage named",
            crit[4],
            f"{s['briefs_recorded']} briefs; slowest stage {s['slowest_stage']}, median "
            f"{seconds(s['stage_median_seconds'][s['slowest_stage']])} s",
            rec,
        ],
    ]


def memory_rows(root: Path) -> list[list[object]]:
    """Peak memory of each part the hosted backend may load, against the line it must stay under."""
    citation = read(root, CITATION)
    alone = read(root, CITATION_MEMORY)
    service = read(root, CITATION_SERVICE)
    cost = read(root, MEMORY_COST)
    limit = fact_values(root, [f for f in FACTS if f.name == "render-mb"])["10-render-mb"]
    cli = fact_values(root, [f for f in FACTS if f.name in ("cli-search-model-mb", "cli-search-plain-mb")])
    assert isinstance(limit, int)

    def row(what: str, peak: Any, line: Any, where: str, when: str) -> list[object]:
        return [what, mb(peak), mb(line), "yes" if peak <= line else "no", where.rsplit("/", 1)[-1], when]

    pm = citation["peak_memory"]
    return [
        row("A CLI search, matcher model loaded", cli["10-cli-search-model-mb"], limit, MODELS_MD, "no date"),
        row("A CLI search, no model", cli["10-cli-search-plain-mb"], limit, MODELS_MD, "no date"),
        row(
            "Matcher and memory model loaded, then an embedding",
            cost["peak_memory"]["after_embedding_peak_mb"],
            limit,
            MEMORY_COST,
            gh.format_date(cost["generated"]),
        ),
        row(
            "Matcher and NLI model in one process",
            pm["with_both_peak_mb"],
            limit,
            CITATION,
            gh.format_date(citation["generated"]),
        ),
        row(
            "The same, after the timing run",
            pm["after_timing_peak_mb"],
            limit,
            CITATION,
            gh.format_date(citation["generated"]),
        ),
        row(
            "NLI model alone, lean settings",
            alone["peak_mb"]["lean"],
            alone["limit_mb"],
            CITATION_MEMORY,
            gh.format_date(alone["generated"]),
        ),
        row(
            "NLI service, the batches a search sends",
            service["peak_mb"],
            service["limit_mb"],
            CITATION_SERVICE,
            gh.format_date(service["generated"]),
        ),
        row(
            "NLI service, its worst accepted batch",
            service["worst_case"]["peak_mb"],
            service["limit_mb"],
            CITATION_SERVICE,
            gh.format_date(service["generated"]),
        ),
    ]


def memory_values(root: Path) -> dict[str, object]:
    service = read(root, CITATION_SERVICE)
    citation = read(root, CITATION)
    return {
        "10-nli-line-mb": mb(service["limit_mb"]),
        "10-nli-service-peak": mb(service["peak_mb"]),
        "10-nli-service-worst": mb(service["worst_case"]["peak_mb"]),
        "10-nli-service-pairs": service["worst_case"]["pairs"],
        "10-nli-service-date": gh.format_date(service["generated"]),
        "10-nli-both-peak": mb(citation["peak_memory"]["with_both_peak_mb"]),
        "10-nli-after-timing": mb(citation["peak_memory"]["after_timing_peak_mb"]),
        "10-nli-both-date": gh.format_date(citation["generated"]),
    }


LANGUAGE_KEYS = {"python-version": "Python", "node-version": "Node", "node-version-file": "Node from"}


def ci_job_rows(root: Path) -> list[list[object]]:
    """Every job of the CI and Merge e2e runs on the tagged commit: its runner, language version, result and time."""
    ci_yml = read(root, CI_YML)["jobs"]
    e2e_yml = read(root, E2E_YML)["jobs"]
    rows: list[list[object]] = []
    for path, spec in ((CI_RUN, ci_yml), (E2E_RUN, e2e_yml)):
        run = read(root, path)
        for job in sorted(run["jobs"], key=lambda j: str(j["name"])):
            conf = spec[job["name"]]
            versions = [
                f"{LANGUAGE_KEYS[key]} {step['with'][key]}"
                for step in conf["steps"]
                for key in LANGUAGE_KEYS
                if key in step.get("with", {})
            ]
            if not versions:
                versions = ["none"]
            took = datetime.fromisoformat(job["completedAt"].replace("Z", "+00:00")) - datetime.fromisoformat(
                job["startedAt"].replace("Z", "+00:00")
            )
            rows.append(
                [
                    f"{run['name']}: {job['name']}",
                    conf["runs-on"],
                    ", ".join(versions),
                    job["conclusion"],
                    gh.format_number(round(took.total_seconds() / 60, 1)),
                ]
            )
    return rows


def ci_values(root: Path) -> dict[str, object]:
    ci = read(root, CI_RUN)
    e2e = read(root, E2E_RUN)
    nightly = read(root, NIGHTLY)
    return {
        "10-ci-run": str(ci["databaseId"]),
        "10-ci-date": gh.format_datetime(ci["createdAt"]),
        "10-ci-sha": ci["headSha"][:7],
        "10-ci-conclusion": ci["conclusion"],
        "10-ci-jobs": len(ci["jobs"]),
        "10-ci-jobs-ok": sum(1 for j in ci["jobs"] if j["conclusion"] == "success"),
        "10-e2e-run": str(e2e["databaseId"]),
        "10-e2e-conclusion": e2e["conclusion"],
        "10-nightly-runs": len(nightly),
        "10-nightly-ok": sum(1 for r in nightly if r["conclusion"] == "success"),
        "10-nightly-last": gh.format_date(max(r["createdAt"] for r in nightly)),
    }


VITEST = "frontend/vitest.config.ts"
_TOTAL = r"TOTAL\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)%[^\n]*\n[^\n]*Required test coverage of ([\d.]+)% reached"


def coverage_rows(root: Path) -> list[list[object]]:
    """The coverage each CI job reported on the tagged commit, from the saved log excerpts, with the gate each job
    printed (the frontend's gate is its thresholds in frontend/vitest.config.ts)."""
    log = (root / CI_LOG).read_text(encoding="utf-8")
    vitest = (root / VITEST).read_text(encoding="utf-8")
    totals = list(re.finditer(rf"^(backend|ml)\t.*{_TOTAL}", log, re.MULTILINE))
    fe = re.search(r"All files\s+\|\s+([\d.]+)\s+\|\s+([\d.]+)\s+\|\s+([\d.]+)\s+\|\s+([\d.]+)", log)
    gates = dict(re.findall(r"^\s+(lines|statements|branches|functions): ([\d.]+),", vitest, re.MULTILINE))
    if len(totals) != 3 or fe is None or len(gates) != 4:
        raise ValueError(f"{CI_LOG} or {VITEST} no longer gives three Python totals, the frontend line and its gates")

    def py(name: str, m: re.Match[str]) -> list[object]:
        st, miss, br, part, total = (int(x) for x in m.groups()[1:6])
        return [
            name,
            f"{gh.format_number(st - miss)} of {gh.format_number(st)} statements; "
            f"{gh.format_number(br - part)} of {gh.format_number(br)} branches",
            f"{total}%",
            f"{float(m.group(7)):g}%",
        ]

    return [
        py("Backend (app, evals, scripts), Linux job", totals[0]),
        py("Citation service (nli_service)", totals[1]),
        py("ML scripts (ml/scripts)", totals[2]),
        [
            "Frontend (Vitest)",
            f"statements {fe.group(1)}%, branches {fe.group(2)}%, functions {fe.group(3)}%, lines {fe.group(4)}%",
            f"{fe.group(4)}% of lines",
            ", ".join(f"{k} {v}%" for k, v in gates.items()),
        ],
    ]


def gate_rows(data: Mapping[str, Any]) -> list[list[object]]:
    rows: list[list[object]] = []
    for name, r in sorted(data["recordings"].items()):
        rows.append(
            [
                name,
                r["expected"],
                r["survived"],
                r["claims"],
                r["claims_without_quote"],
                r["shown"],
                r["shown_without_source"],
            ]
        )
    return [[str(c) for c in row] for row in rows]


def gate_values(data: Mapping[str, Any]) -> dict[str, object]:
    recs = data["recordings"].values()
    expected = sum(r["expected"] for r in recs)
    survived = sum(r["survived"] for r in recs)
    return {
        "10-gate-date": gh.format_date(data["generated"]),
        "10-gate-commit": data["commit"],
        "10-gate-expected": expected,
        "10-gate-survived": survived,
        "10-gate-target": pct(data["survival_target"]),
    }


def us51_rows(data: Mapping[str, Any]) -> list[list[object]]:
    rows: list[list[object]] = []
    for m in data["us51"]["after"]["metrics"]:
        if m["id"].startswith("us51."):
            rows.append(
                [
                    m["name"],
                    f"{m['count']} of {m['of']} {m['unit']}",
                    m["target"],
                    "met" if m["met"] else "not met",
                    f"{gh.format_date(m['date'])}, {m['commit']}",
                ]
            )
    return rows


def thresholds_values(data: Mapping[str, Any]) -> dict[str, object]:
    return {"10-threshold-measures": len(data["measures"])}


def _md_table(text: str, header_start: str) -> list[list[str]]:
    """The rows of the first Markdown table whose header row starts with `header_start` (separator row dropped)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(header_start):
            rows: list[list[str]] = []
            for row in lines[i + 2 :]:
                if not row.startswith("|"):
                    break
                rows.append([c.strip() for c in row.strip().strip("|").split("|")])
            return rows
    raise ValueError(f"no table starting {header_start!r}")


def mutation_rows(text: str) -> list[list[object]]:
    rows = _md_table(text, "| Module | Mutants |")
    return [[gh.Raw(rf"\src{{{r[0].strip('`')}}}"), r[1], r[2], r[3], r[4], r[6], r[7], r[8]] for r in rows]


def mutation_values(text: str) -> dict[str, object]:
    m = re.search(r"Run time: mutmut (\d+) s, Stryker (\d+) s", text)
    if m is None:
        raise ValueError(f"no run time line in {MUTATION}")
    rows = _md_table(text, "| Module | Mutants |")
    scores = [float(r[6].rstrip("%")) for r in rows]
    return {
        "10-mutation-modules": len(rows),
        "10-mutation-met": sum(1 for r in rows if r[8] == "met"),
        "10-mutation-lowest": f"{min(scores)}%",
        "10-mutation-mutmut-seconds": int(m.group(1)),
        "10-mutation-stryker-seconds": int(m.group(2)),
    }


def drill_rows(text: str) -> list[list[object]]:
    rows = _md_table(text, "| Row | Test | State | Checked |")
    out: list[list[object]] = []
    for r in rows:
        test = r[1].strip("`")
        broken = gh.latex_escape(test).replace("\\_", "\\_\\allowbreak{}")
        out.append([r[0], gh.Raw(rf"\texttt{{{broken}}}"), r[2], r[3]])
    return out


def a11y_values(root: Path) -> dict[str, object]:
    """The axe rows each run of the release check's merge suite printed: how many, and how many did not pass."""
    rows: list[int] = []
    failed = 0
    for path in E2E_RUNS:
        lines = [x.rstrip() for x in (root / path).read_text(encoding="utf-8").splitlines() if x.startswith("[a11y] ")]
        rows.append(len(lines))
        failed += sum(1 for x in lines if not x.endswith("| pass"))
    return {"10-a11y-rows-run1": rows[0], "10-a11y-rows-run2": rows[1], "10-a11y-fail": failed}


def config_values(root: Path) -> dict[str, object]:
    research = read(root, RESEARCH_YAML)
    limits = read(root, RATE_LIMITS)
    return {
        "10-pool-size": research["pool_size"],
        "10-source-tokens": research["max_source_tokens"],
        "10-rate-window": limits["window_seconds"],
        "10-rate-searches": limits["searches_per_window"],
        "10-rate-requests": limits["requests_per_window"],
    }


# -------------------------------------------------------------------------------------------------------------- writing


def summary_rows(nfrs: Sequence[Mapping[str, Any]], verdicts: Mapping[str, Mapping[str, Any]]) -> list[list[object]]:
    rows: list[list[object]] = []
    for n in nfrs:
        v = verdicts[n["id"]]
        target = gh.Raw("; ".join(criteria_ref(s, c) for s, c in v["targets"].items()))
        if not v["numeric"]:
            target = gh.Raw(target + r"; no number, so judged on its stated behaviour")
        rows.append(
            [
                gh.Raw(rf"\req{{{n['id']}}} (Section~\ref{{10:sec:{n['id'].lower()}}})"),
                n["category"],
                n["priority"],
                target,
                gh.Raw(rf"\textbf{{{v['verdict']}}}"),
                v["basis"],
            ]
        )
    return rows


def list_rows(nfrs: Sequence[Mapping[str, Any]], backlog: stories.Backlog) -> list[list[object]]:
    return [
        [
            gh.Raw(rf"\req{{{n['id']}}}"),
            n["category"],
            n["priority"],
            ", ".join(str(s) for s in n["sprints"]),
            stories_cell(n["stories"], backlog),
        ]
        for n in nfrs
    ]


def coverage_doc_rows(nfrs: Sequence[Mapping[str, Any]]) -> list[list[object]]:
    rows: list[list[object]] = [
        [
            gh.Raw(rf"\req{{{n['id']}}}: {gh.latex_escape(n['category'])}"),
            gh.Raw(rf"Section~\ref{{10:sec:{n['id'].lower()}}}"),
        ]
        for n in nfrs
    ]
    for key, title in GROUPS.items():
        rows.append([f"Grouped summary: {title}", gh.Raw(rf"Section~\ref{{10:sec:g-{key}}}")])
    rows.append(["The summary of every NFR and its verdict", gh.Raw(r"Table~\ref{10:tab:summary}")])
    return rows


def generate(out: Path, root: Path, backlog: stories.Backlog) -> list[Path]:
    nfrs = load_nfrs(root)
    ids = [n["id"] for n in nfrs]
    verdicts = load_verdicts(root, ids)
    mismatches = link_mismatches(nfrs, story_links(backlog))
    if mismatches:
        raise ValueError(f"Lab 6 and {stories.STORIES_PATH} link different stories to {', '.join(mismatches)}")
    speed = read(root, SPEED)
    gate = read(root, GATE)
    final = read(root, FINAL_REPORT)
    mutation = (root / MUTATION).read_text(encoding="utf-8")
    drills = (root / DRILLS).read_text(encoding="utf-8")

    values: dict[str, object] = {}
    values.update(fact_values(root))
    values.update(nfr_values(nfrs, verdicts, backlog))
    values.update(verdict_counts_by_priority(nfrs, verdicts))
    values.update(speed_values(speed))
    values.update(memory_values(root))
    values.update(ci_values(root))
    values.update(gate_values(gate))
    values.update(thresholds_values(read(root, THRESHOLDS)))
    values.update(mutation_values(mutation))
    values.update(a11y_values(root))
    values.update(config_values(root))
    values["10-worst-rows"] = len(drill_rows(drills))

    stories_src = [stories.STORIES_PATH, stories.STATUS_PATH]
    w = gh.write_table
    written = [
        w(
            out / "nfr-list.tex",
            ["NFR", "Category", "Priority", "Sprints", "Linked stories (final status)"],
            list_rows(nfrs, backlog),
            caption="The NFRs of Lab 6, the stories that carry them, and each story's final status.",
            source=[LAB6, *stories_src],
            label="10:tab:nfr-list",
            generator=GENERATOR,
            colspec=r"l l l l L{0.46\linewidth}",
            long=True,
        ),
        w(
            out / "speed.tex",
            ["Measure", "Target (US-34, word for word)", "Recorded result", "Recorded on"],
            speed_rows(speed, backlog),
            caption="Speed: each US-34 target and the recorded result.",
            source=[SPEED, stories.STORIES_PATH],
            label="10:tab:speed",
            generator=GENERATOR,
            colspec=r"L{0.16\linewidth} L{0.26\linewidth} L{0.31\linewidth} L{0.13\linewidth}",
            long=True,
        ),
        w(
            out / "stages.tex",
            ["Stage", "Median (s)", "Slowest (s)", "Slowest stage"],
            stage_rows(speed),
            caption="Time per search stage over the 20 recorded briefs.",
            source=SPEED,
            label="10:tab:stages",
            generator=GENERATOR,
            colspec="l r r l",
        ),
        w(
            out / "memory.tex",
            ["Measurement", "Peak (MB)", "Line (MB)", "Under", "Record", "Date"],
            memory_rows(root),
            caption="Peak memory against the free plan's limit (or the citation service's own line).",
            source=[CITATION, CITATION_MEMORY, CITATION_SERVICE, MEMORY_COST, MODELS_MD, DEPLOY],
            label="10:tab:memory",
            generator=GENERATOR,
            colspec=r"L{0.24\linewidth} r r l L{0.2\linewidth} L{0.11\linewidth}",
            long=True,
        ),
        w(
            out / "worst-case.tex",
            ["Worst-case row", "Automated test", "State", "Checked"],
            drill_rows(drills),
            caption="One automated fault test per row of the worst-case table.",
            source=DRILLS,
            label="10:tab:worst-case",
            generator=GENERATOR,
            colspec=r"L{0.26\linewidth} L{0.4\linewidth} L{0.08\linewidth} L{0.12\linewidth}",
            long=True,
        ),
        w(
            out / "ci-jobs.tex",
            ["Run: job", "Runner", "Language", "Result", "Minutes"],
            ci_job_rows(root),
            caption="Every CI job on the tagged commit, with its runner and language version.",
            source=[CI_RUN, E2E_RUN, CI_YML, E2E_YML],
            label="10:tab:ci-jobs",
            generator=GENERATOR,
            colspec=r"L{0.27\linewidth} L{0.2\linewidth} L{0.14\linewidth} L{0.1\linewidth} r",
        ),
        w(
            out / "coverage.tex",
            ["Part", "Covered", "Total", "Gate"],
            coverage_rows(root),
            caption="Test coverage reported by CI on the tagged commit.",
            source=[CI_LOG, VITEST],
            label="10:tab:coverage",
            generator=GENERATOR,
            colspec=r"L{0.24\linewidth} L{0.34\linewidth} L{0.12\linewidth} L{0.14\linewidth}",
        ),
        w(
            out / "mutation.tex",
            ["Module", "Mutants", "Killed", "Survived", "Timed out", "Score", "First run", "80% line"],
            mutation_rows(mutation),
            caption="Mutation scores of the core decision and checking code.",
            source=MUTATION,
            label="10:tab:mutation",
            generator=GENERATOR,
            colspec=r"L{0.2\linewidth} r r r r r r L{0.07\linewidth}",
        ),
        w(
            out / "gate.tex",
            ["Recording", "Expected", "Survived", "Claims", "No quote", "Shown", "No source"],
            gate_rows(gate),
            caption="The replay gate: each recorded run, replayed offline.",
            source=GATE,
            label="10:tab:gate",
            generator=GENERATOR,
            colspec="l r r r r r r",
        ),
        w(
            out / "us51.tex",
            ["Metric", "Count", "Target", "Result", "Recorded on"],
            us51_rows(final),
            caption="The recommendation metrics of US-51, final record.",
            source=FINAL_REPORT,
            label="10:tab:us51",
            generator=GENERATOR,
            colspec=r"L{0.18\linewidth} L{0.09\linewidth} L{0.27\linewidth} L{0.14\linewidth} L{0.14\linewidth}",
        ),
        w(
            out / "summary.tex",
            ["NFR", "Category", "Priority", "Target taken from", "Verdict", "Why"],
            summary_rows(nfrs, verdicts),
            caption="Every NFR and its verdict.",
            source=[LAB6, VERDICTS, stories.STORIES_PATH],
            label="10:tab:summary",
            generator=GENERATOR,
            colspec=r"L{0.12\linewidth} L{0.16\linewidth} L{0.09\linewidth}"
            r" L{0.16\linewidth} L{0.09\linewidth} L{0.2\linewidth}",
            long=True,
        ),
        w(
            out / "coverage-doc.tex",
            ["Item in scope", "Where"],
            coverage_doc_rows(nfrs),
            caption="Coverage of this document: every NFR and every grouped summary.",
            source=[LAB6, VERDICTS],
            label="10:tab:coverage-doc",
            generator=GENERATOR,
            colspec=r"L{0.6\linewidth} l",
            long=True,
        ),
    ]
    sources = sorted(
        {LAB6, VERDICTS, *stories_src, SPEED, CITATION, CITATION_MEMORY, CITATION_SERVICE, MEMORY_COST, GATE}
        | {FINAL_REPORT, THRESHOLDS, RESEARCH_YAML, RATE_LIMITS, DRILLS, MUTATION, CI_RUN, E2E_RUN, CI_LOG, NIGHTLY}
        | {f.path for f in FACTS}
        | set(E2E_RUNS)
    )
    written.append(gh.write_values(out / "values.tex", values, source=sources, generator=GENERATOR))
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, stories.repo_root(), stories.load()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
