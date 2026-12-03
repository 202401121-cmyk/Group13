"""The Sprint 5 chapter's generator (DOC-02, Sprint 5; Yashkumar Patel).

Writes every table and number of docs/submission/02-sprint-5/ into its generated/ folder, from:

- git, between the tags sprint-4 and sprint-5: the merge commits (pull requests, branches, commit authors), the
  commits, and the files added in the sprint; the contract version at both tags;
- docs/submission/02-sprint-5/source/prs-sprint-5.json: the pull requests' titles and merge times (saved gh output);
- docs/submission/02-sprint-5/source/ci-sprint-5.txt: the CI runs on the sprint-5 commit (saved gh output);
- docs/submission/02-sprint-5/source/plans.yaml: the two written plans, quoted word for word;
- docs/reviews/sprint-5-check.md at tag sprint-5: the Sprint 5 review check;
- backlog/stories.yaml at tag sprint-5, and the final status in docs/reviews/sprint-6-check.md (through stories.py);
- docs/submission/common/sources/decision-register.md: D-81, D-84 and D-105.

Run: python docs/submission/tools/gen_02_sprint_5.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories
from gen_helpers import Raw

GENERATOR = "gen_02_sprint_5.py"
TAG = "sprint-5"
PREVIOUS = "sprint-4"
DOC = "docs/submission/02-sprint-5"
PRS_PATH = f"{DOC}/source/prs-sprint-5.json"
CI_PATH = f"{DOC}/source/ci-sprint-5.txt"
PLANS_PATH = f"{DOC}/source/plans.yaml"
CHECK_PATH = "docs/reviews/sprint-5-check.md"
CHECK_AT = f"{TAG}:{CHECK_PATH}"  # a file at a tag, as git writes it
STORIES_AT = f"{TAG}:{stories.STORIES_PATH}"
REGISTER_PATH = "docs/submission/common/sources/decision-register.md"
CONTRACT_PATH = "backend/app/contracts/common.py"
GIT_SOURCE = f"git:{PREVIOUS}..{TAG}"
ADDED_SOURCE = f"git:{PREVIOUS}..{TAG}:added"
ADDED_FOLDERS = ("backend/app", "frontend/src/lib", "nli_service", "supabase")
DEFAULT_OUT = stories.repo_root() / DOC / "generated"
IST = timezone(timedelta(hours=5, minutes=30))  # India time, where the team works

# Git's author spellings (after .mailmap) and the display names in common/sources/team-roles.md.
DISPLAY_NAMES = {
    "paljalodara": "Pal Jalodara",
    "JenishKavad": "Jenish Kavad",
    "Harsh Kodavala": "Harshkumar Kodavala",
    "Yash Patel": "Yashkumar Patel",
}
_STORY_RE = re.compile(r"US-\d+")
_MERGE_RE = re.compile(r"^Merge pull request #(\d+) from [^/]+/(\S+)$")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_PROGRESS_RE = re.compile(r"^([.sxFE]+)\s+\[ *\d+%\]$")

Git = Callable[..., str]


# --------------------------------------------------------------------------------------------- small helpers


def display_name(git_name: str) -> str:
    """The team-roles display name for a git author spelling; other names are already display names."""
    return DISPLAY_NAMES.get(git_name, git_name)


def plain(markdown: str) -> str:
    """Markdown cell text as plain text: links keep their words; bold and code marks go."""
    return _LINK_RE.sub(r"\1", markdown).replace("**", "").replace("`", "")


def split_row(line: str) -> list[str]:
    """The cells of a Markdown table row (a pipe written as \\| stays in its cell)."""
    inner = line.strip().removeprefix("|").removesuffix("|")
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", inner)]


def tables_in(text: str) -> list[list[list[str]]]:
    """Every Markdown table in `text`, each a list of rows (header first, the --- row left out)."""
    found: list[list[list[str]]] = []
    current: list[list[str]] = []
    for line in [*text.splitlines(), ""]:
        if line.strip().startswith("|"):
            cells = split_row(line)
            if not all(set(c) <= set("-: ") for c in cells):
                current.append(cells)
        elif current:
            found.append(current)
            current = []
    return found


def section(text: str, heading: str) -> str:
    """The text under a heading line, up to the next heading of the same or a higher level."""
    level = len(heading.split(" ")[0])
    start = text.index(heading + "\n") + len(heading) + 1
    end = re.search(f"^#{{1,{level}}} ", text[start:], re.MULTILINE)
    return text[start : start + end.start()] if end else text[start:]


def result_word(cell: str) -> str:
    """PASS, FAIL, BLOCKED or N/A from a result cell such as "**FAIL** (S5-F1)"."""
    return plain(cell).split(" ")[0]


def run_git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    return out.stdout.decode("utf-8")


def schema_version(text: str) -> str:
    """SCHEMA_VERSION from backend/app/contracts/common.py."""
    m = re.search(r'^SCHEMA_VERSION = "([\d.]+)"', text, re.MULTILINE)
    if m is None:
        raise ValueError(f"no SCHEMA_VERSION in {CONTRACT_PATH}")
    return m.group(1)


# --------------------------------------------------------------------------------------------- pull requests


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    branch: str
    merged_at: str
    authors: tuple[str, ...]

    @property
    def story(self) -> str | None:
        """The story the branch (or else the title) names, or None for sprint and test-only work."""
        found = _STORY_RE.search(self.branch) or _STORY_RE.match(self.title)
        return found.group(0) if found else None

    @property
    def group(self) -> str:
        if self.story is not None:
            return self.story
        return "Sprint 5 contracts and review" if self.title.startswith("S5:") else "Test fix"


Merges = dict[int, tuple[str, str, tuple[str, ...]]]


def merges(git: Git) -> Merges:
    """Each pull request merged on the first-parent line between the two tags: number -> (merge commit, branch, the
    display names of its commits' authors). Raises ValueError for a merge that is not a pull request's."""
    out: Merges = {}
    log = git("log", "--merges", "--first-parent", "--format=%H%x09%s", f"{PREVIOUS}..{TAG}")
    for line in log.splitlines():
        sha, subject = line.split("\t", 1)
        m = _MERGE_RE.match(subject)
        if m is None:
            raise ValueError(f"merge {sha[:7]} is not a pull request's: {subject}")
        names = git("log", "--format=%aN", f"{sha}^1..{sha}^2").splitlines()
        out[int(m.group(1))] = (sha, m.group(2), tuple(dict.fromkeys(display_name(n) for n in names)))
    return out


def pull_requests(saved: dict[str, Any], merged: Merges) -> list[PullRequest]:
    """The saved gh list joined to git's merges. Raises ValueError when the two disagree."""
    rows = saved["pull_requests"]
    if sorted(r["number"] for r in rows) != sorted(merged):
        raise ValueError(f"{PRS_PATH} and {GIT_SOURCE} list different pull requests")
    prs = []
    for r in rows:
        sha, branch, authors = merged[r["number"]]
        if r["mergeCommit"] != sha or r["headRefName"] != branch:
            raise ValueError(f"PR #{r['number']}: the saved merge commit or branch differs from git's")
        prs.append(PullRequest(r["number"], r["title"], branch, r["mergedAt"], authors))
    return sorted(prs, key=lambda p: p.number)


def group_order(group: str) -> tuple[int, int, str]:
    """Stories first, in number order; then the other groups by name."""
    if _STORY_RE.fullmatch(group):
        return (0, int(group.split("-")[1]), "")
    return (1, 0, group)


def pr_rows(prs: Sequence[PullRequest]) -> list[list[object]]:
    """The PR table, grouped by story; each group's name on its first row only; merge dates in UTC."""
    rows: list[list[object]] = []
    for group in sorted({p.group for p in prs}, key=group_order):
        name: object = Raw(rf"\story{{{group}}}") if _STORY_RE.fullmatch(group) else group
        for i, p in enumerate(p for p in prs if p.group == group):
            rows.append(
                [name if i == 0 else "", f"#{p.number}", p.title, ", ".join(p.authors), gh.format_date(p.merged_at)]
            )
    return rows


# --------------------------------------------------------------------------------------------- the review check


@dataclass
class Check:
    """What the chapter reads from the Sprint 5 review check."""

    verdict: str
    checked_on: str
    commit: str
    backend: tuple[int, int, int, int]
    summary: list[list[str]]
    failures: list[list[str]]
    became: list[str]
    per_story: dict[str, dict[str, int]] = field(default_factory=dict)
    carried: list[list[str]] = field(default_factory=list)
    drills: list[list[str]] = field(default_factory=list)
    demo: list[list[str]] = field(default_factory=list)
    ci: list[list[str]] = field(default_factory=list)
    coverage: list[list[str]] = field(default_factory=list)


def parse_check(text: str) -> Check:
    verdict = re.search(r"\*\*Verdict: (.+?)\*\*", text)
    when = re.search(r"\*\*Checked by:\*\* .*? on (\d{1,2} \w+ \d{4}), (.+? UTC)\.", text)
    commit = re.search(r"\*\*Commit:\*\* `main` at \*\*`([0-9a-f]+)`\*\*", text)
    backend = re.search(r"([\d,]+) cases: ([\d,]+) passed, (\d+) failed, (\d+) skipped", text)
    if verdict is None or when is None or commit is None or backend is None:
        raise ValueError(f"{CHECK_PATH}: the verdict, date, commit or backend count is missing")
    total, passed, failed, skipped = (int(g.replace(",", "")) for g in backend.groups())
    summary = section(text, "## 1. Summary")
    summary_tables = tables_in(summary)
    check = Check(
        verdict=verdict.group(1),
        checked_on=f"{when.group(1)}, {when.group(2)}",
        commit=commit.group(1),
        backend=(total, passed, failed, skipped),
        summary=summary_tables[0],
        failures=summary_tables[1],
        became=re.findall(r"^- (S4-[FB]\d+ .+)$", summary, re.MULTILINE),
    )
    c1 = section(text, "### C1. Acceptance criteria")
    for m in re.finditer(r"^\*\*(US-\d+) [^*]+\*\*.*?\n\n(\|.*?)(?=\n\n|\Z)", c1, re.MULTILINE | re.DOTALL):
        counts: dict[str, int] = {}
        for row in tables_in(m.group(2))[0][1:]:
            word = result_word(row[1])
            counts[word] = counts.get(word, 0) + 1
        check.per_story[m.group(1)] = counts
    check.carried = tables_in(c1[c1.index("**D-81's carried items") :])[0]
    check.drills = tables_in(section(text, "### C2. Live drills and staging"))[0]
    check.demo = tables_in(section(text, "### C3. Demo items"))[0]
    check.ci = tables_in(section(text, "### C4. CI, regression and scans"))[0]
    check.coverage = tables_in(section(text, "## 8. Coverage"))[0]
    return check


def check_cell(story: str, check: Check) -> str:
    """The story's result in the Sprint 5 check: its criteria counted, or the carried row that names it."""
    counts = check.per_story.get(story)
    if counts is not None:
        parts = [f"{counts[w]} {w}" for w in ("PASS", "FAIL", "BLOCKED") if counts.get(w)]
        return f"{sum(counts.values())} criteria: " + ", ".join(parts)
    for row in check.carried[1:]:
        item = plain(row[0]).split(":")[0]
        if item.startswith(story + " "):
            return f"{item.removeprefix(story + ' ')}: {result_word(row[1])} (carried from Sprint 4)"
    return "not in the Sprint 5 check"


# --------------------------------------------------------------------------------------------- CI


@dataclass
class Job:
    workflow: str
    name: str
    conclusion: str
    steps: dict[str, list[str]] = field(default_factory=dict)

    def step(self, prefix: str) -> list[str]:
        for cmd, lines in self.steps.items():
            if cmd.startswith(prefix):
                return lines
        raise KeyError(f"{self.workflow} / {self.name}: no step starting {prefix!r}")


def parse_ci(text: str) -> tuple[list[dict[str, Any]], list[Job]]:
    """The runs (the saved gh run list) and each job's steps, with the log lines kept under each step."""
    lines = text.splitlines()
    runs: list[dict[str, Any]] = json.loads(lines[lines.index("## runs") + 1])
    jobs: list[Job] = []
    for line in lines:
        if line.startswith("## job "):
            workflow, name, _, conclusion = line.removeprefix("## job ").split(" / ")
            jobs.append(Job(workflow, name, conclusion))
        elif line.startswith("##[group]Run "):
            jobs[-1].steps[line.removeprefix("##[group]Run ")] = []
        elif jobs and jobs[-1].steps:
            jobs[-1].steps[list(jobs[-1].steps)[-1]].append(line)
    return runs, jobs


def progress_counts(lines: Sequence[str]) -> dict[str, int]:
    """pytest -q's progress marks counted: passed (.), skipped (s), failed (F), errors (E), xfailed (x)."""
    names = {".": "passed", "s": "skipped", "F": "failed", "E": "errors", "x": "xfailed"}
    counts = dict.fromkeys(names.values(), 0)
    for line in lines:
        m = _PROGRESS_RE.match(line)
        if m:
            for ch in m.group(1):
                counts[names[ch]] += 1
    return counts


def number_in(lines: Sequence[str], pattern: str) -> float:
    """The first number `pattern` (one group) finds in the lines. Raises ValueError when none matches."""
    for line in lines:
        m = re.search(pattern, line)
        if m:
            return float(m.group(1))
    raise ValueError(f"no line matching {pattern!r}")


@dataclass(frozen=True)
class CiNumbers:
    run_id: int
    e2e_run_id: int
    jobs: int
    all_success: bool
    backend: dict[str, int]
    backend_cov: float
    backend_gate: float
    backend_stmts: int
    backend_missed: int
    nli: dict[str, int]
    nli_cov: float
    nli_gate: float
    windows: dict[str, int]
    frontend_files: int
    frontend_tests: int
    ml_passed: int
    ml_skipped: int
    e2e_passed: int
    survival: str
    claims_kept: str
    floors: int
    floor_problems: int


def ci_numbers(text: str) -> CiNumbers:
    runs, jobs = parse_ci(text)
    by = {(j.workflow, j.name): j for j in jobs}
    backend = by[("CI", "backend")]
    tests = backend.step('pytest -q -m "not live" --cov')
    stmts, missed = (int(x) for x in next(line for line in tests if line.startswith("TOTAL")).split()[1:3])
    nli = backend.step("python -m venv")
    gate = dict(line.split(": ", 1) for line in by[("CI", "quality-gate")].step("started=") if ": " in line)
    floors = by[("CI", "quality-gate")].step("python -m evals.thresholds --check")
    ml = by[("CI", "ml")].step("python -m pytest ml/tests")
    frontend = by[("CI", "frontend")].step("npm test")
    return CiNumbers(
        run_id=next(r["databaseId"] for r in runs if r["workflowName"] == "CI"),
        e2e_run_id=next(r["databaseId"] for r in runs if r["workflowName"] == "Merge e2e"),
        jobs=len(jobs),
        all_success=all(j.conclusion == "success" for j in jobs) and all(r["conclusion"] == "success" for r in runs),
        backend=progress_counts(tests),
        backend_cov=number_in(tests, r"Total coverage: ([\d.]+)%"),
        backend_gate=number_in(tests, r"Required test coverage of ([\d.]+)%"),
        backend_stmts=stmts,
        backend_missed=missed,
        nli=progress_counts(nli),
        nli_cov=number_in(nli, r"Total coverage: ([\d.]+)%"),
        nli_gate=number_in(nli, r"Required test coverage of ([\d.]+)%"),
        windows=progress_counts(by[("CI", "backend-windows")].step('pytest -q -m "not live"')),
        frontend_files=int(number_in(frontend, r"Test Files\s+(\d+) passed")),
        frontend_tests=int(number_in(frontend, r"Tests\s+(\d+) passed")),
        ml_passed=int(number_in(ml, r"(\d+) passed")),
        ml_skipped=int(number_in(ml, r"(\d+) skipped")),
        e2e_passed=int(number_in(by[("Merge e2e", "merge-e2e")].step("npx playwright test"), r"(\d+) passed")),
        survival=gate["gate.expected_survival"].split()[0],
        claims_kept=gate["gate.claims_kept"].split()[0],
        floors=int(number_in(floors, r"(\d+) floors")),
        floor_problems=int(number_in(floors, r"(\d+) problems")),
    )


def ci_rows(ci: CiNumbers) -> list[list[object]]:
    n, pct = gh.format_number, gh.format_percent
    none = "not collected in this job"
    return [
        [
            "CI / backend (Linux, with Postgres)",
            f"{n(ci.backend['passed'])} passed, {n(ci.backend['skipped'])} skipped, {n(ci.backend['failed'])} failed",
            Raw(
                f"{pct(ci.backend_cov, 2, ratio=False)} of statements in \\src{{backend/app/}} "
                f"({n(ci.backend_stmts - ci.backend_missed)} of {n(ci.backend_stmts)}); "
                f"gate {pct(ci.backend_gate, 0, ratio=False)}"
            ),
        ],
        [
            "CI / backend: the citation service",
            f"{n(ci.nli['passed'])} passed, {n(ci.nli['skipped'])} skipped",
            Raw(
                f"{pct(ci.nli_cov, 2, ratio=False)} of statements and branches in \\src{{nli_service/}}; "
                f"gate {pct(ci.nli_gate, 0, ratio=False)}"
            ),
        ],
        ["CI / backend-windows", f"{n(ci.windows['passed'])} passed, {n(ci.windows['skipped'])} skipped", none],
        ["CI / frontend (unit tests)", f"{n(ci.frontend_tests)} passed in {n(ci.frontend_files)} files", none],
        ["CI / ml", f"{n(ci.ml_passed)} passed, {n(ci.ml_skipped)} skipped", none],
        [
            "CI / quality-gate (recorded runs)",
            f"expected-product survival {ci.survival}; claims kept {ci.claims_kept}",
            f"{n(ci.floors)} floors, {n(ci.floor_problems)} problems",
        ],
        ["Merge e2e / merge-e2e (browser)", f"{n(ci.e2e_passed)} passed", none],
    ]


# --------------------------------------------------------------------------------------------- the plans


def register_row(register: str, decision: str, cell: int = 1) -> str:
    """One cell of a decision's row in the register (1: the decision, 3: who decided and when), Markdown kept."""
    m = re.search(rf"^\| {re.escape(decision)} \|.*$", register, re.MULTILINE)
    if m is None:
        raise ValueError(f"{decision} is not in {REGISTER_PATH}")
    return split_row(m.group(0))[cell]


def requirements_match(lab6: str, planned: Sequence[stories.Story]) -> bool:
    """True when the Lab 6 Sprint 5 row names exactly the requirements the backlog's Sprint 5 stories link."""
    return {r.strip() for r in lab6.split(",")} == {r for s in planned for r in s.req}


@dataclass(frozen=True)
class StoryTables:
    planned: list[list[object]]
    status: list[list[object]]
    ids: list[str]


def story_tables(
    backlog: stories.Backlog,
    final: stories.Backlog,
    v2: Sequence[str],
    carried: Sequence[str],
    prs: Sequence[PullRequest],
    check: Check,
    started: Sequence[str] = (),
) -> StoryTables:
    """The planned stories (both plans), and every story planned, carried in or merged in the sprint with its pull
    requests, its Sprint 5 check result and its final status."""
    backlog_ids = [s.id for s in backlog if s.sprint == 5]
    planned_ids = sorted(set(backlog_ids) | set(v2), key=lambda i: backlog.get(i).number)
    planned: list[list[object]] = []
    for sid in planned_ids:
        s = backlog.get(sid)
        planned.append(
            [
                Raw(rf"\story{{{sid}}}"),
                s.title,
                gh.format_number(s.points),
                s.tier,
                final.get(sid).owner or "",
                "yes" if sid in backlog_ids else "",
                "yes" if sid in v2 else "",
            ]
        )
    merged_ids = {p.story for p in prs if p.story is not None}
    ids = sorted(set(planned_ids) | merged_ids | set(carried), key=lambda i: backlog.get(i).number)
    status: list[list[object]] = []
    for sid in ids:
        where = [w for w, group in (("backlog", backlog_ids), ("Plan v2", v2), ("D-81", carried)) if sid in group]
        if sid in started:
            where.append("Plan v2 (start only)")
        status.append(
            [
                Raw(rf"\story{{{sid}}}"),
                ", ".join(where) or "neither plan",
                ", ".join(f"#{p.number}" for p in prs if p.story == sid) or "none",
                check_cell(sid, check),
                final.get(sid).status or "",
            ]
        )
    return StoryTables(planned, status, ids)


def added_rows(name_status: str) -> list[list[object]]:
    """Files added in the sprint (test files left out), counted by the folder that holds them."""
    counts: dict[str, int] = {}
    for line in name_status.splitlines():
        path = line.split("\t")[-1]
        if "test" in path:
            continue
        folder = path.rsplit("/", 1)[0] + "/"
        counts[folder] = counts.get(folder, 0) + 1
    return [[Raw(rf"\src{{{k}}}"), gh.format_number(v)] for k, v in sorted(counts.items())]


# --------------------------------------------------------------------------------------------- writing


def table(out: Path, name: str, headers: list[str], rows: Sequence[Sequence[object]], **kwargs: Any) -> Path:
    return gh.write_table(out / f"{name}.tex", headers, rows, label=f"02-5:tab:{name}", generator=GENERATOR, **kwargs)


def check_tables(out: Path, check: Check) -> list[Path]:
    """The review check's own tables, in its words."""
    return [
        table(
            out,
            "summary",
            [plain(h) for h in check.summary[0]],
            [[plain(c) for c in row] for row in check.summary[1:]],
            caption="The Sprint 5 review check's results by group of checks.",
            source=[CHECK_AT],
            colspec=r"L{0.42\linewidth} r r r r",
            long=True,
        ),
        table(
            out,
            "failures",
            ["Item", "Failure", "Owner"],
            [[plain(c) for c in row] for row in check.failures[1:]],
            caption="The failures and blocked items the Sprint 5 review check found, in its words.",
            source=[CHECK_AT],
            colspec=r"l L{0.56\linewidth} L{0.24\linewidth}",
            long=True,
        ),
        table(
            out,
            "checks",
            ["Group", "Check", "Result"],
            [["C2 drill", plain(r[0]), result_word(r[1])] for r in check.drills[1:]]
            + [["C3 demo", plain(r[0]), result_word(r[1])] for r in check.demo[1:]]
            + [["C4 CI and scans", plain(r[0]), result_word(r[1])] for r in check.ci[1:]],
            caption="The drills, demo items, CI and scans the Sprint 5 review check ran, and each result.",
            source=[CHECK_AT],
            colspec=r"L{0.13\linewidth} L{0.62\linewidth} l",
            long=True,
        ),
        table(
            out,
            "became",
            ["Sprint 4 item", "What it became in Sprint 5"],
            [b.split(" ", 1) for b in check.became],
            caption="What the Sprint 4 review check's failures became, as the Sprint 5 check reports them.",
            source=[CHECK_AT],
            colspec=r"l L{0.72\linewidth}",
        ),
        table(
            out,
            "check-coverage",
            ["Scope", "Lines", "Branches"],
            [[plain(c) for c in row[:3]] for row in check.coverage[1:]],
            caption="Backend coverage from the review check's one full run with the database tests, on its commit.",
            source=[CHECK_AT],
            colspec="l l l",
        ),
    ]


def generate(out: Path, root: Path) -> list[Path]:
    def git(*args: str) -> str:
        return run_git(root, *args)

    backlog = stories.load(TAG, str(root))
    final = stories.load(None, str(root))
    plans = gh.read_data(root / PLANS_PATH)
    register = (root / REGISTER_PATH).read_text(encoding="utf-8")
    check = parse_check(git("show", f"{TAG}:{CHECK_PATH}"))
    prs = pull_requests(gh.read_data(root / PRS_PATH), merges(git))
    ci = ci_numbers((root / CI_PATH).read_text(encoding="utf-8"))
    carried = sorted(set(_STORY_RE.findall(register_row(register, "D-81"))))
    v2 = list(plans["plan_v2"]["stories"])
    st = story_tables(
        backlog, final, v2, carried, prs, check, re.findall(r"US-\d{2}", plans["plan_v2"]["started_not_finished"])
    )
    backlog_planned = [s for s in backlog if s.sprint == 5]
    paths = [
        table(
            out,
            "planned",
            ["Story", "Title", "Points", "Tier", "Owner", "Backlog", "Plan v2"],
            st.planned,
            caption="The stories planned for Sprint 5: the backlog's sprint field (the sprint plan of 14 Oct 2026) "
            "and the team's Plan v2. The owner is the one the release check names.",
            source=[STORIES_AT, PLANS_PATH, stories.STATUS_PATH],
            colspec=r"l L{0.29\linewidth} r l L{0.15\linewidth} l l",
            long=True,
        ),
        table(
            out,
            "status",
            ["Story", "Planned in", "Pull requests", "Sprint 5 check", "Final status"],
            st.status,
            caption="Every story planned, carried in or merged in Sprint 5: its pull requests, its result in the "
            "Sprint 5 review check, and its final status in the Sprint 6 release check.",
            source=[GIT_SOURCE, CHECK_AT, stories.STATUS_PATH, REGISTER_PATH],
            colspec=r"l L{0.12\linewidth} L{0.14\linewidth} L{0.30\linewidth} L{0.22\linewidth}",
            long=True,
        ),
        table(
            out,
            "prs",
            ["Story", "PR", "Title", "Author", "Merged (UTC)"],
            pr_rows(prs),
            caption="Every pull request merged in Sprint 5, grouped by story. The author is the author of its commits.",
            source=[GIT_SOURCE, PRS_PATH],
            colspec=r"L{0.09\linewidth} l L{0.43\linewidth} L{0.13\linewidth} l",
            long=True,
        ),
        table(
            out,
            "added",
            ["Folder", "Files added"],
            added_rows(git("diff", "--name-status", "--diff-filter=A", PREVIOUS, TAG, "--", *ADDED_FOLDERS)),
            caption="Files added in Sprint 5 in the application, the citation service and the database folders, "
            "test files left out, by folder.",
            source=[ADDED_SOURCE],
            colspec="l r",
        ),
        *check_tables(out, check),
        table(
            out,
            "ci",
            ["Workflow / job", "Tests", "Coverage and gates"],
            ci_rows(ci),
            caption="CI on the sprint-5 commit: tests and coverage per job. Where pytest prints no total, its "
            "progress marks are counted.",
            source=[CI_PATH],
            colspec=r"L{0.27\linewidth} L{0.30\linewidth} L{0.35\linewidth}",
        ),
        table(
            out,
            "coverage-stories",
            ["Story", "Where this chapter covers it"],
            [[Raw(rf"\story{{{sid}}}"), Raw(r"Tables~\ref{02-5:tab:status} and \ref{02-5:tab:prs}")] for sid in st.ids],
            caption="Coverage of this chapter: every story planned, carried in or merged in Sprint 5.",
            source=[GIT_SOURCE, STORIES_AT, PLANS_PATH, REGISTER_PATH],
            colspec="l l",
        ),
    ]
    first, last = prs[0], prs[-1]
    first_at, last_at = (datetime.fromisoformat(p.merged_at.replace("Z", "+00:00")) for p in (first, last))
    fails = [r[0] for r in check.failures[1:]]
    values: dict[str, object] = {
        "02-5-tag-commit": git("rev-parse", "--short=7", f"{TAG}^{{commit}}").strip(),
        "02-5-previous-commit": git("rev-parse", "--short=7", f"{PREVIOUS}^{{commit}}").strip(),
        "02-5-pr-count": len(prs),
        "02-5-pr-first": f"#{first.number}",
        "02-5-pr-last": f"#{last.number}",
        "02-5-first-merge": gh.format_datetime(first.merged_at),
        "02-5-last-merge": gh.format_datetime(last.merged_at),
        "02-5-first-merge-ist": gh.format_date(first_at.astimezone(IST)),
        "02-5-last-merge-ist": gh.format_date(last_at.astimezone(IST)),
        "02-5-commit-count": int(git("rev-list", "--no-merges", "--count", f"{PREVIOUS}..{TAG}")),
        "02-5-author-count": len({a for p in prs for a in p.authors}),
        "02-5-story-count": len({p.story for p in prs if p.story is not None}),
        "02-5-version-before": schema_version(git("show", f"{PREVIOUS}:{CONTRACT_PATH}")),
        "02-5-version-after": schema_version(git("show", f"{TAG}:{CONTRACT_PATH}")),
        "02-5-d84": plain(register_row(register, "D-84")),
        "02-5-carried-in": ", ".join(carried),
        "02-5-d81-who": plain(register_row(register, "D-81", 3)),
        "02-5-d84-who": plain(register_row(register, "D-84", 3)),
        "02-5-mergers": ", ".join(
            sorted(set(git("log", "--merges", "--first-parent", "--format=%aN", f"{PREVIOUS}..{TAG}").splitlines()))
        ),
        "02-5-d105-who": plain(register_row(register, "D-105", 3)),
        "02-5-plan-dates": plans["original_plan"]["planned_dates"],
        "02-5-plan-review": plans["original_plan"]["review"],
        "02-5-plan-points": plans["original_plan"]["story_points"],
        "02-5-plan-goal": plans["original_plan"]["goal"],
        "02-5-plan-demo": plans["original_plan"]["demonstration"],
        "02-5-plan-drill": plans["original_plan"]["drill"],
        "02-5-scrum-master": plans["original_plan"]["scrum_master"],
        "02-5-v2-dates": plans["plan_v2"]["heading"].split("(")[1].rstrip(")"),
        "02-5-v2-review": plans["plan_v2"]["review"],
        "02-5-v2-goal": plans["plan_v2"]["goal"],
        "02-5-v2-drills": plans["plan_v2"]["drills"].removeprefix("Drills: "),
        "02-5-v2-later": plans["plan_v2"]["started_not_finished"],
        "02-5-lab6-dates": plans["lab6"]["planned_dates"],
        "02-5-lab6-reqs": plans["lab6"]["requirements"],
        "02-5-lab6-match": "the same as"
        if requirements_match(plans["lab6"]["requirements"], backlog_planned)
        else "not the same as",
        "02-5-backlog-count": len(backlog_planned),
        "02-5-backlog-points": sum(s.points for s in backlog_planned),
        "02-5-v2-count": len(v2),
        "02-5-v2-points": sum(backlog.get(i).points for i in v2),
        "02-5-overlap-count": len({s.id for s in backlog_planned} & set(v2)),
        "02-5-verdict": check.verdict,
        "02-5-checked-on": check.checked_on,
        "02-5-check-commit": check.commit,
        "02-5-fail-count": sum(1 for f in fails if f.startswith("S5-F")),
        "02-5-blocked-count": sum(1 for f in fails if f.startswith("S5-B")),
        "02-5-check-total": check.backend[0],
        "02-5-check-passed": check.backend[1],
        "02-5-check-failed": check.backend[2],
        "02-5-ci-run": str(ci.run_id),
        "02-5-e2e-run": str(ci.e2e_run_id),
        "02-5-ci-jobs": ci.jobs,
        "02-5-ci-result": "succeeded" if ci.all_success else "did not all succeed",
        "02-5-ci-backend-passed": ci.backend["passed"],
        "02-5-ci-backend-cov": Raw(gh.format_percent(ci.backend_cov, 2, ratio=False)),
        "02-5-ci-frontend-tests": ci.frontend_tests,
        "02-5-ci-ml-passed": ci.ml_passed,
    }
    paths.append(
        gh.write_values(
            out / "values.tex",
            values,
            source=[GIT_SOURCE, PRS_PATH, CI_PATH, PLANS_PATH, CHECK_AT, STORIES_AT, REGISTER_PATH, CONTRACT_PATH],
            generator=GENERATOR,
        )
    )
    return paths


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, stories.repo_root()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
