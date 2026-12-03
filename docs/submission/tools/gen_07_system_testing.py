"""DOC-07's generator (system testing): every generated table and value of the document.

Sources, all in the repository:
- backlog/stories.yaml and docs/reviews/sprint-6-check.md, section 5, through stories.py: the stories, their criteria
  (quoted word for word) and each story's final verdict;
- docs/submission/07-system-testing/data/criteria-map.yaml: one black-box test case per criterion (gen_07_map.py loads
  and checks it; this script refuses to write anything while the map has a problem);
- docs/submission/07-system-testing/data/boundaries.yaml: the boundary-value and decision tables of section 3;
- docs/submission/07-system-testing/source/ci-runs.json: the CI runs on commit 8cb6d25 (saved gh output).

It writes, into docs/submission/07-system-testing/generated/:
- values.tex: the numbers used in sentences;
- tc-epic-N.tex: section 2, one subsection and one table per story of EPIC N;
- bounds-<id>.tex: section 3, one table each;
- acceptance.tex: section 4, one row per story;
- summary-stories.tex, summary-criteria.tex, summary-techniques.tex, summary-evidence.tex: section 5;
- coverage.tex: section 6, every criterion of every story.

Run: python docs/submission/tools/gen_07_system_testing.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import gen_07_map as gmap
import gen_helpers as gh
import stories

GENERATOR = "gen_07_system_testing.py"
DOC = gmap.DOC
BOUNDS_PATH = f"{DOC}/data/boundaries.yaml"
DEFAULT_OUT = stories.repo_root() / DOC / "generated"
CI_RUN = "46985233791"
E2E_RUN = "46985233743"

RESULT_WORDS = {
    "pass": "PASS",
    "fail": "FAIL",
    "blocked": "BLOCKED",
    "unclear": "UNCLEAR",
    "cancelled": "CANCELLED",
}
VERDICTS = ("met", "partly met", "not met", "cancelled")
NUMBERS_SPEC = r"r L{0.18\linewidth} r r r r r r"


class MapError(ValueError):
    """The map or the boundary tables have problems; nothing is written."""


@dataclass(frozen=True)
class Case:
    """One black-box test case: a criterion, its number and its map entry."""

    tc: str
    story: stories.Story
    criterion: str
    entry: gmap.Entry


def tc_id(n: int) -> str:
    return f"TC-{n:03d}"


def cases(backlog: stories.Backlog, entries: Sequence[gmap.Entry]) -> list[Case]:
    """Every criterion of every story, in backlog order, numbered TC-001 onwards, with its map entry."""
    by_key = {(e.story, e.n): e for e in entries}
    out: list[Case] = []
    for story in backlog:
        for i, criterion in enumerate(story.criteria, start=1):
            out.append(Case(tc_id(len(out) + 1), story, criterion, by_key[(story.id, i)]))
    return out


def verdict(status: str | None) -> str:
    """The release check's status as one of VERDICTS: "met (on its pull request only ...)" is met."""
    text = status or ""
    for v in ("partly met", "not met", "cancelled"):
        if text.startswith(v):
            return v
    if text.startswith("met"):
        return "met"
    raise ValueError(f"status {status!r} is not one of {VERDICTS}")


def on_pr_only(status: str | None) -> bool:
    return "on its pull request only" in (status or "")


def sec_label(story_id: str) -> str:
    return f"07:sec:{story_id.lower()}"


# --- formatting cells -------------------------------------------------------------------------------------------------


def _code(name: str) -> str:
    return rf"\code{{{name.replace('_', chr(92) + '_')}}}"


def evidence_tex(ev: gmap.Evidence) -> str:
    """One evidence item as LaTeX: a test's file and name, a record's path, a CI run or a pull request."""
    if ev.kind == "test":
        path, name = ev.value.split("::", 1)
        if path.endswith(".py"):
            parts = name.split("::")
            shown = "".join(gh.latex_escape(p) + "::" for p in parts[:-1]) + _code(parts[-1])
            return rf"\src{{{path}}}: {shown}"
        return rf"\src{{{path}}}: ``{gh.latex_escape(name)}''"
    if ev.kind in ("eval", "doc"):
        return rf"\src{{{ev.value}}}"
    if ev.kind == "ci":
        return f"CI run {gh.latex_escape(ev.value)}"
    return rf"PR \#{gh.latex_escape(ev.value)}"


def _lines(*parts: str) -> gh.Raw:
    return gh.Raw(r"\newline ".join(p for p in parts if p))


def case_row(case: Case) -> list[object]:
    e = case.entry
    head = _lines(rf"\tc{{{case.tc}}}", rf"\emph{{{e.technique}}}")
    criterion = gh.Raw(gh.latex_escape(case.criterion))
    io = _lines(
        r"\textbf{Input:} " + gh.latex_escape(e.input),
        r"\textbf{Expected:} " + gh.latex_escape(e.expected),
    )
    note = r"\textit{Note:} " + gh.latex_escape(e.note) if e.note else ""
    actual = _lines(rf"\textbf{{{RESULT_WORDS[e.result]}}}", gh.latex_escape(e.actual), note)
    evidence = _lines(*(evidence_tex(ev) for ev in e.evidence))
    return [head, criterion, io, actual, evidence]


# --- section 2 --------------------------------------------------------------------------------------------------------

CASE_HEADERS = ["TC and technique", "Criterion (verbatim)", "Input and expected result", "Actual result", "Evidence"]
CASE_COLSPEC = r"L{0.09\linewidth} L{0.17\linewidth} L{0.2\linewidth} L{0.17\linewidth} L{0.22\linewidth}"
CASE_SOURCES = [stories.STORIES_PATH, gmap.MAP_PATH]
# Inside a case table only: a path may also break after a hyphen, as the evidence column is narrow.
URL_HYPHEN_BREAKS = r"\expandafter\def\expandafter\UrlBreaks\expandafter{\UrlBreaks\do\-}%"


def story_block(story: stories.Story, story_cases: Sequence[Case]) -> str:
    """One story's subsection: its front (verbatim), its final verdict, and its test-case table."""
    title = gh.latex_escape(story.title)
    lines = [
        rf"\subsection{{\texorpdfstring{{\story{{{story.id}}}}}{{{story.id}}}: {title}}}"
        rf"\label{{{sec_label(story.id)}}}",
        "",
        rf"\textit{{{gh.latex_escape(story.front)}}}",
        "",
        rf"Final verdict (release check): \textbf{{{gh.latex_escape(story.status or '')}}}.",
        "",
        r"{\footnotesize",
        URL_HYPHEN_BREAKS,
        gh.table_tex(
            CASE_HEADERS,
            [case_row(c) for c in story_cases],
            caption=f"Black-box test cases for {story.id}, {story.title}.",
            source=CASE_SOURCES,
            label=f"07:tab:tc-{story.id.lower()}",
            generator=GENERATOR,
            colspec=CASE_COLSPEC,
            long=True,
        ).rstrip("\n"),
        "}",
        "",
    ]
    return "\n".join(lines)


def epic_file(epic: int, name: str, all_cases: Sequence[Case]) -> str:
    """Section 2's part for one EPIC: a heading and every story's block, in backlog order."""
    mine = [c for c in all_cases if c.story.epic == epic]
    out = [
        gh._header_comment(GENERATOR, CASE_SOURCES).rstrip("\n"),
        rf"\subsection*{{EPIC {epic}: {gh.latex_escape(name)}}}",
        rf"\addcontentsline{{toc}}{{subsection}}{{EPIC {epic}: {gh.latex_escape(name)}}}",
        "",
    ]
    seen: list[str] = []
    for c in mine:
        if c.story.id not in seen:
            seen.append(c.story.id)
            out.append(story_block(c.story, [x for x in mine if x.story.id == c.story.id]))
    return "\n".join(out) + "\n"


# --- section 3 --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BoundTable:
    id: str
    title: str
    technique: str
    stories: tuple[str, ...]
    intro: str
    code: tuple[str, ...]
    columns: tuple[str, ...]
    rows: tuple[tuple[tuple[str, ...], str], ...]  # (cells, test)


def load_bounds(path: Path) -> list[BoundTable]:
    data = gh.read_data(path)
    out: list[BoundTable] = []
    for t in data["tables"]:
        out.append(
            BoundTable(
                id=str(t["id"]),
                title=str(t["title"]),
                technique=str(t["technique"]),
                stories=tuple(str(s) for s in t["stories"]),
                intro=" ".join(str(t["intro"]).split()),
                code=tuple(str(c) for c in t["code"]),
                columns=tuple(str(c) for c in t["columns"]),
                rows=tuple((tuple(str(c) for c in r["cells"]), str(r["test"])) for r in t["rows"]),
            )
        )
    return out


def check_bounds(tables: Sequence[BoundTable], backlog: stories.Backlog, root: Path) -> list[str]:
    """Every problem with the boundary tables: unknown technique or story, a missing test or code file, a row of the
    wrong width, or a number in a row that is in neither its test file nor the table's code."""
    problems: list[str] = []
    known = set(backlog.ids())
    for t in tables:
        if t.technique not in gmap.TECHNIQUES:
            problems.append(f"{t.id}: unknown technique {t.technique!r}")
        problems += [f"{t.id}: {s} is not a story" for s in t.stories if s not in known]
        allowed: set[str] = set(gmap.numbers_in(t.intro))
        for c in t.code:
            if not (root / c).is_file():
                problems.append(f"{t.id}: {c} does not exist")
            allowed |= gmap._file_numbers(str(root / c))
        for i, (cells, test) in enumerate(t.rows, start=1):
            if len(cells) != len(t.columns):
                problems.append(f"{t.id} row {i}: {len(cells)} cells, not {len(t.columns)}")
            miss = gmap.check_evidence(gmap.Evidence("test", test), root, {})
            if miss:
                problems.append(f"{t.id} row {i}: {miss}")
                continue
            here = allowed | gmap._file_numbers(str(root / test.split("::")[0]))
            for n in sorted(gmap.numbers_in(" ".join(cells)) - here):
                problems.append(f"{t.id} row {i}: the number {n} is in neither its test nor the code")
    return problems


def bound_tex(t: BoundTable) -> str:
    headers = ["Case", *t.columns, "Test"]
    rows: list[list[object]] = []
    for i, (cells, test) in enumerate(t.rows, start=1):
        _, name = test.split("::", 1)
        rows.append([str(i), *cells, gh.Raw(_code(name))])
    # The cells share what the page has left after each column's padding (12pt a column on a 455pt line) and the
    # narrow case number.
    width = (0.95 - 12 * (len(t.columns) + 2) / 455) / (len(t.columns) + 1)
    spec = r"r " + " ".join(rf"L{{{width:.3f}\linewidth}}" for _ in range(len(t.columns) + 1))
    tests = sorted({test.split("::")[0] for _, test in t.rows})
    named = ", ".join(rf"\story{{{s}}}" for s in t.stories)
    return (
        rf"\subsection{{{gh.latex_escape(t.title)}}}\label{{07:sec:bounds-{t.id}}}"
        + "\n\n"
        + gh.latex_escape(t.intro)
        + rf" Technique: {gmap.TECHNIQUES[t.technique].lower()}. Stories: {named}."
        + rf" Table~\ref{{07:tab:bounds-{t.id}}} lists the cases."
        + "\n\n"
        + r"{\footnotesize"
        + "\n"
        + gh.table_tex(
            headers,
            rows,
            caption=f"{t.title}: {gmap.TECHNIQUES[t.technique].lower()} test cases.",
            source=[BOUNDS_PATH, *t.code, *tests],
            label=f"07:tab:bounds-{t.id}",
            generator=GENERATOR,
            colspec=spec,
            long=True,
        )
        + "}\n"
    )


# --- section 4 --------------------------------------------------------------------------------------------------------


def tc_range(story_cases: Sequence[Case]) -> str:
    return story_cases[0].tc if len(story_cases) == 1 else f"{story_cases[0].tc} to {story_cases[-1].tc}"


def acceptance_rows(backlog: stories.Backlog, all_cases: Sequence[Case]) -> list[list[object]]:
    rows: list[list[object]] = []
    for s in backlog:
        mine = [c for c in all_cases if c.story.id == s.id]
        passed = sum(1 for c in mine if c.entry.result == "pass")
        rows.append(
            [
                gh.Raw(rf"\story{{{s.id}}}\newline {gh.latex_escape(s.title)}"),
                gh.Raw(rf"\textbf{{{gh.latex_escape(s.status or '')}}}"),
                f"{passed} of {len(mine)}",
                s.evidence or "",
                tc_range(mine),
            ]
        )
    return rows


# --- section 5 --------------------------------------------------------------------------------------------------------


def story_summary(backlog: stories.Backlog) -> list[list[object]]:
    rows: list[list[object]] = []
    total: Counter[str] = Counter()
    for epic, items in backlog.by_epic().items():
        c = Counter(verdict(s.status) for s in items)
        pr = sum(1 for s in items if on_pr_only(s.status))
        c["pr"] = pr
        c["stories"] = len(items)
        total += c
        rows.append([str(epic), backlog.epics.get(epic, ""), *_story_counts(c)])
    rows.append([gh.Raw(r"\textbf{All}"), "", *_story_counts(total)])
    return rows


def _story_counts(c: Counter[str]) -> list[str]:
    return [gh.format_number(c[k]) for k in ("stories", "met", "pr", "partly met", "not met", "cancelled")]


def criteria_summary(backlog: stories.Backlog, all_cases: Sequence[Case]) -> list[list[object]]:
    rows: list[list[object]] = []
    total: Counter[str] = Counter()
    for epic in backlog.by_epic():
        c = Counter(x.entry.result for x in all_cases if x.story.epic == epic)
        total += c
        rows.append([str(epic), backlog.epics.get(epic, ""), *_result_counts(c)])
    rows.append([gh.Raw(r"\textbf{All}"), "", *_result_counts(total)])
    return rows


def _result_counts(c: Counter[str]) -> list[str]:
    return [gh.format_number(sum(c.values()))] + [gh.format_number(c[r]) for r in gmap.RESULTS]


def technique_rows(all_cases: Sequence[Case]) -> list[list[object]]:
    c = Counter(x.entry.technique for x in all_cases)
    rows: list[list[object]] = []
    for key, name in gmap.TECHNIQUES.items():
        mine = [x for x in all_cases if x.entry.technique == key]
        passed = sum(1 for x in mine if x.entry.result == "pass")
        used = list(dict.fromkeys(x.story.id for x in mine))
        where = gh.Raw(", ".join(rf"\story{{{s}}}" for s in used))
        rows.append([key, name, gh.format_number(c[key]), gh.format_number(passed), where])
    return rows


def evidence_kind(case: Case) -> str:
    """Where a case's actual result was recorded: the CI run on 8cb6d25 (or only its Merge e2e run) when the CI record
    is one of its records, else an evaluation record (a results file), else a review check or the release check."""
    record = case.entry.record
    if gmap.CI_PATH in record:
        return "ci" if any(ev.kind == "ci" and ev.value == CI_RUN for ev in case.entry.evidence) else "e2e"
    if any("/results/" in r for r in record):
        return "eval"
    return "review"


EVIDENCE_WORDS = {
    "ci": "The CI run on commit 8cb6d25: the tests named passed there",
    "e2e": "Only the Merge e2e run on commit 8cb6d25: the browser tests named passed there",
    "eval": "An evaluation record: the measured result in a results file",
    "review": "A review check or the release check alone",
}


def evidence_rows(all_cases: Sequence[Case]) -> list[list[object]]:
    c = Counter(evidence_kind(x) for x in all_cases)
    return [[EVIDENCE_WORDS[k], gh.format_number(c[k])] for k in EVIDENCE_WORDS]


def not_passed_rows(all_cases: Sequence[Case]) -> list[list[object]]:
    """Every case whose result is not a pass, in backlog order: its ID, story, result and recorded actual result."""
    return [
        [
            gh.Raw(rf"\tc{{{c.tc}}}"),
            gh.Raw(rf"\story{{{c.story.id}}}, criterion {c.entry.n}"),
            gh.Raw(rf"\textbf{{{RESULT_WORDS[c.entry.result]}}}"),
            c.entry.actual,
        ]
        for c in all_cases
        if c.entry.result != "pass"
    ]


# --- section 6 --------------------------------------------------------------------------------------------------------


def coverage_rows(backlog: stories.Backlog, all_cases: Sequence[Case]) -> list[list[object]]:
    rows: list[list[object]] = []
    for s in backlog:
        mine = [c for c in all_cases if c.story.id == s.id]
        rows.append(
            [
                gh.Raw(rf"\story{{{s.id}}}"),
                str(s.epic),
                gh.format_number(len(s.criteria)),
                gh.format_number(len(mine)),
                tc_range(mine),
                gh.Raw(rf"\ref{{{sec_label(s.id)}}}"),
            ]
        )
    return rows


# --- values -----------------------------------------------------------------------------------------------------------


def ci_values(root: Path) -> dict[str, object]:
    data = json.loads((root / gmap.CI_PATH).read_text(encoding="utf-8"))
    runs = {str(r["databaseId"]): r for r in data["runs"]}
    ci, e2e = runs[CI_RUN], runs[E2E_RUN]
    lines = [x["line"] for r in data["runs"] for x in r["summary_lines"]]

    def count(pattern: str) -> int:
        for line in lines:
            m = re.search(pattern, line)
            if m:
                return int(m.group(1))
        raise ValueError(f"no line matches {pattern!r} in {gmap.CI_PATH}")

    return {
        "07-ci-run": CI_RUN,
        "07-e2e-run": E2E_RUN,
        "07-ci-date": gh.format_datetime(ci["createdAt"]),
        "07-ci-sha": ci["headSha"][:7],
        "07-ci-result": ci["conclusion"],
        "07-e2e-result": e2e["conclusion"],
        "07-ci-jobs": len(ci["jobs"]),
        "07-ci-jobs-passed": sum(1 for j in ci["jobs"] if j["conclusion"] == "success"),
        "07-frontend-tests": count(r"^Tests\s+(\d+) passed"),
        "07-frontend-files": count(r"^Test Files\s+(\d+) passed"),
        "07-ml-tests": count(r"^(\d+) passed, \d+ skipped"),
        "07-e2e-tests": count(r"^(\d+) passed \("),
    }


def values(
    backlog: stories.Backlog, all_cases: Sequence[Case], tables: Sequence[BoundTable], root: Path
) -> dict[str, object]:
    results = Counter(c.entry.result for c in all_cases)
    verdicts = Counter(verdict(s.status) for s in backlog)
    kinds = Counter(evidence_kind(c) for c in all_cases)
    out: dict[str, object] = {
        "07-stories": len(backlog),
        "07-epics": len(backlog.epics),
        "07-criteria": len(all_cases),
        "07-tc-first": all_cases[0].tc,
        "07-tc-last": all_cases[-1].tc,
        "07-techniques": len(gmap.TECHNIQUES),
        "07-bound-tables": len(tables),
        "07-bound-rows": sum(len(t.rows) for t in tables),
        "07-pr-only": sum(1 for s in backlog if on_pr_only(s.status)),
        "07-not-pass": len(all_cases) - results["pass"],
    }
    out.update({f"07-result-{r}": results[r] for r in gmap.RESULTS})
    out.update({f"07-verdict-{v.replace(' ', '-')}": verdicts[v] for v in VERDICTS})
    out.update({f"07-evidence-{k}": kinds[k] for k in EVIDENCE_WORDS})
    out.update(ci_values(root))
    return out


# --- writing ----------------------------------------------------------------------------------------------------------


def generate(out: Path, root: Path, backlog: stories.Backlog, map_paths: Sequence[Path] | None = None) -> list[Path]:
    """Checks the map and the boundary tables, then writes every generated file. Raises MapError on any problem."""
    entries = gmap.load(map_paths or [root / gmap.MAP_PATH])
    tables = load_bounds(root / BOUNDS_PATH)
    problems = gmap.validate(entries, backlog, root) + check_bounds(tables, backlog, root)
    if problems:
        raise MapError("\n".join(problems))
    all_cases = cases(backlog, entries)
    written: list[Path] = []
    for epic, name in sorted(backlog.epics.items()):
        written.append(gh.write_text(out / f"tc-epic-{epic}.tex", epic_file(epic, name, all_cases)))
    for t in tables:
        written.append(gh.write_text(out / f"bounds-{t.id}.tex", bound_tex(t)))
    status_sources = [stories.STORIES_PATH, stories.STATUS_PATH]
    written.append(
        gh.write_text(
            out / "acceptance.tex",
            r"{\footnotesize"
            + "\n"
            + gh.table_tex(
                [
                    "Story",
                    "Final verdict",
                    "Criteria passed here",
                    "Evidence, as the release check gives it",
                    "Test cases",
                ],
                acceptance_rows(backlog, all_cases),
                caption="Acceptance tests: every story's final verdict, as written in the Sprint 6 release check.",
                source=[*status_sources, gmap.MAP_PATH],
                label="07:tab:acceptance",
                generator=GENERATOR,
                colspec=r"L{0.16\linewidth} L{0.13\linewidth} L{0.07\linewidth} L{0.39\linewidth} L{0.1\linewidth}",
                long=True,
            )
            + "}\n",
        )
    )
    written.append(
        gh.write_table(
            out / "summary-stories.tex",
            ["EPIC", "Name", "Stories", "Met", "On PR only", "Partly met", "Not met", "Cancelled"],
            story_summary(backlog),
            caption="Stories by final verdict and EPIC.",
            source=status_sources,
            label="07:tab:summary-stories",
            generator=GENERATOR,
            colspec=NUMBERS_SPEC,
        )
    )
    written.append(
        gh.write_table(
            out / "summary-criteria.tex",
            ["EPIC", "Name", "Criteria", "Pass", "Fail", "Blocked", "Unclear", "Cancelled"],
            criteria_summary(backlog, all_cases),
            caption="Black-box test cases (one per criterion) by result and EPIC.",
            source=[stories.STORIES_PATH, gmap.MAP_PATH],
            label="07:tab:summary-criteria",
            generator=GENERATOR,
            colspec=NUMBERS_SPEC,
        )
    )
    written.append(
        gh.write_table(
            out / "summary-techniques.tex",
            ["Key", "Technique", "Test cases", "Passed", "Stories that use it"],
            technique_rows(all_cases),
            caption="Black-box test cases by technique.",
            source=gmap.MAP_PATH,
            label="07:tab:summary-techniques",
            generator=GENERATOR,
            colspec=r"l L{0.18\linewidth} r r L{0.38\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "summary-evidence.tex",
            ["Where the actual result was recorded", "Test cases"],
            evidence_rows(all_cases),
            caption="Black-box test cases by the strongest record of their actual result.",
            source=[gmap.MAP_PATH, gmap.CI_PATH],
            label="07:tab:summary-evidence",
            generator=GENERATOR,
            colspec=r"L{0.7\linewidth} r",
        )
    )
    written.append(
        gh.write_text(
            out / "not-passed.tex",
            r"{\footnotesize"
            + "\n"
            + gh.table_tex(
                ["Test case", "Story and criterion", "Result", "Actual result, as recorded"],
                not_passed_rows(all_cases),
                caption="Every black-box test case that did not pass.",
                source=[gmap.MAP_PATH, stories.STATUS_PATH],
                label="07:tab:not-passed",
                generator=GENERATOR,
                colspec=r"l L{0.16\linewidth} l L{0.45\linewidth}",
                long=True,
            )
            + "}\n",
        )
    )
    written.append(
        gh.write_table(
            out / "coverage.tex",
            ["Story", "EPIC", "Criteria in the backlog", "Test cases", "Test-case IDs", "Section"],
            coverage_rows(backlog, all_cases),
            caption="Coverage: every criterion of every story has one black-box test case.",
            source=[stories.STORIES_PATH, gmap.MAP_PATH],
            label="07:tab:coverage",
            generator=GENERATOR,
            colspec=r"L{0.1\linewidth} L{0.06\linewidth} L{0.12\linewidth}"
            r" L{0.1\linewidth} L{0.2\linewidth} L{0.1\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_values(
            out / "values.tex",
            values(backlog, all_cases, tables, root),
            source=[stories.STORIES_PATH, stories.STATUS_PATH, gmap.MAP_PATH, BOUNDS_PATH, gmap.CI_PATH],
            generator=GENERATOR,
        )
    )
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    root = stories.repo_root()
    try:
        paths = generate(args.out, root, stories.load())
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    for path in paths:
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
