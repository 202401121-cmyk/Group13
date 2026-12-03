"""The Sprint 6 chapter's generator (DOC-02, Sprint 6): every table and number in docs/submission/02-sprint-6/.

Sources, all in the repository:

- backlog/stories.yaml and docs/reviews/sprint-6-check.md section 5, through stories.py: the stories planned for
  Sprint 6, their points, owners and final status;
- docs/reviews/sprint-6-check.md: the release check's verdict, date, checks, demo steps and failures;
- docs/reviews/sprint-5-check.md: the Sprint 5 failures carried into Sprint 6 (D-105);
- docs/submission/common/sources/team-roles.md: each member's display name;
- docs/submission/02-sprint-6/source/: evidence saved from outside the repository on 3 Dec 2026: the pull requests
  merged between tags sprint-5 and sprint-6 (pull-requests.json), CI on the sprint-6 commit
  (ci-run-46985233791.txt), the contracts' schema version at both tags (schema-versions.json) and Sprint 6 in the
  team's three plans (plans.yaml).

Run: python docs/submission/tools/gen_02_sprint_6.py [--out DIR]
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import banned_words
import gen_helpers as gh
import stories

GENERATOR = "gen_02_sprint_6.py"
SPRINT = 6
ROOT = stories.repo_root()
DOC = "docs/submission/02-sprint-6"
DEFAULT_OUT = ROOT / DOC / "generated"

CHECK_PATH = "docs/reviews/sprint-6-check.md"
CHECK5_PATH = "docs/reviews/sprint-5-check.md"
ROLES_PATH = "docs/submission/common/sources/team-roles.md"
PRS_PATH = f"{DOC}/source/pull-requests.json"
CI_PATH = f"{DOC}/source/ci-run-46985233791.txt"
SCHEMA_PATH = f"{DOC}/source/schema-versions.json"
PLANS_PATH = f"{DOC}/source/plans.yaml"

# Git author names that differ from the display names in team-roles.md. The release check joins the first two
# (section 4, "One person, one name") and names the last two as git spellings of the register's names.
ALIASES = {
    "JenishKavad": "Jenish Kavad",
    "paljalodara": "Pal Jalodara",
    "Yash Patel": "Yashkumar Patel",
    "Harsh Kodavala": "Harshkumar Kodavala",
}

# The Sprint 5 failures and blocked items D-105 carried into Sprint 6, with the story each is about (from the ID's
# own row in docs/reviews/sprint-5-check.md); None for one that is about no single story.
CARRIED = (
    ("S5-F1", "US-22"),
    ("S5-F2", "US-51"),
    ("S5-F3", "US-51"),
    ("S5-F4", "US-04"),
    ("S5-F5", "US-19"),
    ("S5-F6", "US-24"),
    ("S5-F7", None),
    ("S5-F8", "US-41"),
    ("S5-B1", "US-33"),
    ("S5-B2", None),
)
# The Sprint 6 release check's summary row that answers a carried item with no story.
CARRIED_CHECK_ROW = {"S5-B2": "Staging health"}

WITHHELD = "(title withheld: names a tool)"
_STORY_RE = re.compile(r"US-\d+")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_QUOTE_RE = re.compile(r'"([^"]*)"')
_PROGRESS_RE = re.compile(r"^([.sxXEF]+)(\s+\[\s*\d+%\])?$")


# --------------------------------------------------------------------------------------------- reading the sources


def read_text(path: str, root: Path = ROOT) -> str:
    return (root / path).read_text(encoding="utf-8")


def members(roles_text: str) -> list[str]:
    """The members in team-roles.md's table, in its order."""
    out: list[str] = []
    for line in roles_text.splitlines():
        if line.startswith("|"):
            cells = stories._split_row(line)
            if cells[0] not in ("Member", "") and not set(cells[0]) <= {"-", ":"}:
                out.append(cells[0])
    if not out:
        raise ValueError("team-roles.md has no member table")
    return out


def display_name(git_name: str, roster: Sequence[str]) -> str:
    """A git author name as team-roles.md writes it. Raises ValueError for a name it can't place."""
    name = ALIASES.get(git_name, git_name)
    if name not in roster:
        raise ValueError(f"{git_name!r} is not a member in {ROLES_PATH}")
    return name


def owner_display(owner: str | None, roster: Sequence[str]) -> str:
    """The release check's owner text with every git spelling replaced: "Yash Patel" gives "Yashkumar Patel"."""
    if owner is None:
        return ""
    for git_name, name in ALIASES.items():
        owner = re.sub(rf"\b{re.escape(git_name)}\b", name, owner)
    for part in re.split(r" \(with |\)|, ", owner):
        if part and part not in roster:
            raise ValueError(f"owner {part!r} is not a member in {ROLES_PATH}")
    return owner


def find_table(text: str, headers: Sequence[str]) -> list[list[str]]:
    """The rows of the first Markdown table whose header row is exactly `headers`. Raises ValueError if none."""
    rows: list[list[str]] = []
    inside = False
    for line in text.splitlines():
        if not line.startswith("|"):
            if inside:
                break
            continue
        cells = stories._split_row(line)
        if not inside:
            inside = cells == list(headers)
            continue
        if set("".join(cells)) <= {"-", ":"}:
            continue
        rows.append(cells)
    if not rows:
        raise ValueError(f"no table headed {' | '.join(headers)}")
    return rows


def plain(cell: str) -> str:
    """A Markdown cell as plain text: links keep their words, and bold and code marks go."""
    return _LINK_RE.sub(r"\1", cell).replace("**", "").replace("`", "")


def check_facts(text: str) -> dict[str, str]:
    """The release check's verdict, date and the pull-request range it counts as Sprint 6."""
    verdict = re.search(r"\*\*Verdict: ([^*]+?)\.?\*\*", text)
    date = re.search(r"\*\*Checked by:\*\*.*? on (\d{1,2} \w+ \d{4})", text)
    span = re.search(r"\*\*Sprint 6\*\* is #(\d+) to #(\d+): (\d+) pull requests", text)
    if verdict is None or date is None or span is None:
        raise ValueError(f"{CHECK_PATH}: verdict, date or Sprint 6 range not found")
    return {
        "verdict": verdict.group(1),
        "date": date.group(1),
        "first": span.group(1),
        "last": span.group(2),
        "count": span.group(3),
    }


# ----------------------------------------------------------------------------------------------- pull requests


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    branch: str
    merged_at: str
    authors: tuple[str, ...]

    @property
    def stories(self) -> list[str]:
        """Every story the branch or the title names, branch first, without repeats."""
        found = _STORY_RE.findall(self.branch) + _STORY_RE.findall(self.title)
        return list(dict.fromkeys(found))

    @property
    def story(self) -> str | None:
        """The story it belongs to: the branch's, else the first the title names."""
        named = self.stories
        return named[0] if named else None


def pull_requests(data: Mapping[str, Any], roster: Sequence[str]) -> list[PullRequest]:
    out = [
        PullRequest(
            number=int(p["number"]),
            title=str(p["title"]),
            branch=str(p["branch"]),
            merged_at=str(p["merged_at"]),
            authors=tuple(display_name(a, roster) for a in p["commit_authors"]),
        )
        for p in data["pull_requests"]
    ]
    return sorted(out, key=lambda p: p.number)


def title_tex(title: str, hashes: frozenset[str], allow: frozenset[str]) -> gh.Raw:
    """A title as LaTeX, without its "US-xx: " prefix and with typographic quotes; withheld if it names a tool."""
    if any(True for _ in banned_words.check_line(title, hashes, allow)):
        return gh.Raw(gh.latex_escape(WITHHELD))
    text = gh.latex_escape(re.sub(r"^US-\d+: ", "", title)).replace("--", "-{}-")  # "--write" stays two hyphens
    return gh.Raw(_QUOTE_RE.sub("“\\1”", text))


def prs_by_story(prs: Iterable[PullRequest]) -> dict[str, list[PullRequest]]:
    """Each story's pull requests: every one that names it, in its branch or title."""
    out: dict[str, list[PullRequest]] = {}
    for pr in prs:
        for story in pr.stories:
            out.setdefault(story, []).append(pr)
    return out


def pr_list(prs: Sequence[PullRequest]) -> str:
    return ", ".join(f"#{p.number}" for p in prs) if prs else "none"


def story_tex(story_id: str) -> gh.Raw:
    return gh.Raw(rf"\story{{{story_id}}}")


# ------------------------------------------------------------------------------------------------------------- CI


@dataclass(frozen=True)
class CiStep:
    job: str
    command: str
    lines: tuple[str, ...]

    def tests(self) -> tuple[int, int]:
        """(tests, skipped) from pytest's progress lines: one character a test, s for a skipped one."""
        run = skipped = 0
        for line in self.lines:
            m = _PROGRESS_RE.match(line)
            if m:
                run += len(m.group(1))
                skipped += m.group(1).count("s")
        return run, skipped

    def find(self, pattern: str) -> re.Match[str]:
        for line in self.lines:
            m = re.search(pattern, line)
            if m:
                return m
        raise ValueError(f"{CI_PATH}: {pattern!r} not found in {self.job} :: {self.command}")


@dataclass(frozen=True)
class CiRecord:
    runs: dict[str, tuple[str, str]]  # run id -> (workflow, conclusion)
    jobs: list[tuple[str, str, str]]  # (run id, job, conclusion)
    steps: list[CiStep]

    def step(self, job: str, command_start: str) -> CiStep:
        for s in self.steps:
            if s.job == job and s.command.startswith(command_start):
                return s
        raise ValueError(f"{CI_PATH}: no step {job} :: {command_start}")


def parse_ci(text: str) -> CiRecord:
    runs: dict[str, tuple[str, str]] = {}
    jobs: list[tuple[str, str, str]] = []
    steps: list[CiStep] = []
    current: tuple[str, str] | None = None
    lines: list[str] = []
    run_id = ""

    def close() -> None:
        if current is not None:
            steps.append(CiStep(current[0], current[1], tuple(lines)))

    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        if line.startswith("run "):
            parts = [p.strip() for p in line.removeprefix("run ").split("|")]
            run_id = parts[0]
            runs[run_id] = (parts[1], parts[3])
        elif line.startswith("job "):
            parts = [p.strip() for p in line.removeprefix("job ").split("|")]
            jobs.append((run_id, parts[1], parts[2]))
        elif line.startswith("== "):
            close()
            job, command = line.removeprefix("== ").split(" :: ", 1)
            current, lines = (job, command), []
        else:
            lines.append(line)
    close()
    return CiRecord(runs, jobs, steps)


def ci_values(ci: CiRecord) -> dict[str, object]:
    fast = ci.step("backend", 'pytest -q -m "not live and not timing"')
    timing = ci.step("backend", 'pytest -q -m "timing and not live"')
    windows = ci.step("backend-windows", "pytest -q")
    front = ci.step("frontend", "npm test")
    ml = ci.step("ml", "python -m pytest ml/tests")
    nli = ci.step("backend", "python -m venv")
    e2e = ci.step("merge-e2e", "npx playwright test")
    gates = ci.step("backend", "python -m scripts.check_coverage")
    markers = ci.step("backend", "python -m scripts.coverage_exclusions")
    fast_n, fast_s = fast.tests()
    timing_n, timing_s = timing.tests()
    win_n, win_s = windows.tests()
    ml_n, _ = ml.tests()
    nli_n, nli_s = nli.tests()
    total = fast.find(r"^TOTAL\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)%")
    ml_total = ml.find(r"^TOTAL\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)%")
    ml_summary = ml.find(r"^(\d+) passed, (\d+) skipped")
    nli_cov = nli.find(r"Total coverage: ([\d.]+)%")
    nli_gate = nli.find(r"Required test coverage of ([\d.]+)%")
    front_files = front.find(r"Test Files\s+(\d+) passed")
    front_tests = front.find(r"Tests\s+(\d+) passed")
    front_cov = front.find(r"^All files\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)")
    if ml_n != int(ml_summary.group(1)) + int(ml_summary.group(2)):
        raise ValueError(f"{CI_PATH}: ml progress counts {ml_n}, but its summary says otherwise")
    if fast_n + timing_n != win_n:
        raise ValueError(f"{CI_PATH}: Linux runs {fast_n} + {timing_n} tests, Windows {win_n}")
    gate_rows = [line for line in gates.lines if "statements, gate" in line]
    ci_jobs = [j for j in ci.jobs if ci.runs[j[0]][0] == "CI"]
    passed = sum(1 for j in ci_jobs if j[2] == "success")
    return {
        "02-6-ci-jobs": len(ci_jobs),
        "02-6-ci-jobs-passed": passed,
        "02-6-be-fast-tests": fast_n,
        "02-6-be-fast-skipped": fast_s,
        "02-6-be-timing-tests": timing_n,
        "02-6-be-timing-skipped": timing_s,
        "02-6-be-tests": fast_n + timing_n,
        "02-6-be-win-tests": win_n,
        "02-6-be-win-skipped": win_s,
        "02-6-be-statements": int(total.group(1)),
        "02-6-be-missed": int(total.group(2)),
        "02-6-be-branches": int(total.group(3)),
        "02-6-be-partial": int(total.group(4)),
        "02-6-be-cover": gh.Raw(gh.format_percent(float(total.group(5)), 0, ratio=False)),
        "02-6-be-gate-count": len(gate_rows),
        "02-6-be-markers": int(markers.find(r"up to date: (\d+) marker").group(1)),
        "02-6-nli-tests": nli_n,
        "02-6-nli-skipped": nli_s,
        "02-6-nli-cover": gh.Raw(gh.format_percent(float(nli_cov.group(1)), 2, ratio=False)),
        "02-6-nli-gate": gh.Raw(gh.format_percent(float(nli_gate.group(1)), 0, ratio=False)),
        "02-6-fe-files": int(front_files.group(1)),
        "02-6-fe-tests": int(front_tests.group(1)),
        "02-6-fe-stmts": gh.Raw(gh.format_percent(float(front_cov.group(1)), ratio=False, decimals=0)),
        "02-6-fe-branch": gh.Raw(gh.format_percent(float(front_cov.group(2)), ratio=False, decimals=0)),
        "02-6-fe-funcs": gh.Raw(gh.format_percent(float(front_cov.group(3)), ratio=False, decimals=2)),
        "02-6-fe-lines": gh.Raw(gh.format_percent(float(front_cov.group(4)), ratio=False, decimals=0)),
        "02-6-ml-tests": ml_n,
        "02-6-ml-passed": int(ml_summary.group(1)),
        "02-6-ml-skipped": int(ml_summary.group(2)),
        "02-6-ml-statements": int(ml_total.group(1)),
        "02-6-ml-branches": int(ml_total.group(3)),
        "02-6-ml-cover": gh.Raw(gh.format_percent(float(ml_total.group(5)), 0, ratio=False)),
        "02-6-e2e-passed": int(e2e.find(r"^(\d+) passed").group(1)),
    }


def ci_job_rows(ci: CiRecord) -> list[list[object]]:
    """One row per job: workflow, job, result, and what its log says it ran."""
    what = {
        "backend": gh.Raw(
            r"\val{02-6-be-fast-tests} tests with coverage (\val{02-6-be-fast-skipped} skipped), then "
            r"\val{02-6-be-timing-tests} timing tests; \val{02-6-be-statements} statements and "
            r"\val{02-6-be-branches} branches at \val{02-6-be-cover}; \val{02-6-be-gate-count} module gates; "
            r"citation service \val{02-6-nli-tests} tests at \val{02-6-nli-cover}"
        ),
        "backend-windows": gh.Raw(r"\val{02-6-be-win-tests} tests (\val{02-6-be-win-skipped} skipped)"),
        "frontend": gh.Raw(
            r"\val{02-6-fe-tests} tests in \val{02-6-fe-files} files; statements \val{02-6-fe-stmts}, branches "
            r"\val{02-6-fe-branch}, functions \val{02-6-fe-funcs}, lines \val{02-6-fe-lines}"
        ),
        "ml": gh.Raw(
            r"\val{02-6-ml-passed} passed, \val{02-6-ml-skipped} skipped; \val{02-6-ml-statements} statements and "
            r"\val{02-6-ml-branches} branches at \val{02-6-ml-cover}"
        ),
        "merge-e2e": gh.Raw(r"\val{02-6-e2e-passed} browser journeys passed"),
    }
    return [
        [ci.runs[run][0], job, conclusion, what.get(job, "no test counts saved")] for run, job, conclusion in ci.jobs
    ]


def gate_rows(ci: CiRecord) -> list[list[object]]:
    gates = ci.step("backend", "python -m scripts.check_coverage")
    rows: list[list[object]] = []
    for line in gates.lines:
        m = re.match(r"^(\S+)\s+([\d.]+)%\s+\((\d+) of (\d+) statements, gate (\d+)%\)", line)
        if m:
            rows.append(
                [
                    gh.Raw(rf"\src{{backend/{m.group(1)}}}"),
                    gh.format_number(int(m.group(4))),
                    gh.format_number(int(m.group(3))),
                    gh.Raw(gh.format_percent(float(m.group(2)), 1, ratio=False)),
                    gh.Raw(gh.format_percent(float(m.group(5)), 0, ratio=False)),
                ]
            )
    return rows


# ------------------------------------------------------------------------------------------------------- tables


def status_counts(backlog: stories.Backlog) -> dict[str, int]:
    counts = {"met": 0, "partly": 0, "not": 0, "cancelled": 0, "other": 0}
    for s in backlog:
        status = s.status or ""
        if status.startswith("met"):
            counts["met"] += 1
        elif status.startswith("partly met"):
            counts["partly"] += 1
        elif status == "not met":
            counts["not"] += 1
        elif status == "cancelled":
            counts["cancelled"] += 1
        else:
            counts["other"] += 1
    return counts


def planned_rows(
    backlog: stories.Backlog, by_story: Mapping[str, list[PullRequest]], roster: Sequence[str]
) -> list[list[object]]:
    rows: list[list[object]] = []
    for s in backlog:
        if s.sprint == SPRINT:
            rows.append(
                [
                    story_tex(s.id),
                    s.title,
                    s.tier,
                    gh.format_number(s.points),
                    owner_display(s.owner, roster),
                    pr_list(by_story.get(s.id, [])),
                    s.status or "not in the release check",
                ]
            )
    return rows


def other_rows(backlog: stories.Backlog, by_story: Mapping[str, list[PullRequest]]) -> list[list[object]]:
    """Stories with Sprint 6 pull requests that were planned for another sprint, in backlog order."""
    rows: list[list[object]] = []
    for s in backlog:
        if s.sprint != SPRINT and s.id in by_story:
            rows.append([story_tex(s.id), s.title, gh.format_number(s.sprint), pr_list(by_story[s.id]), s.status or ""])
    return rows


def requirement_rows(
    requirements: Sequence[str], backlog: stories.Backlog, by_story: Mapping[str, list[PullRequest]]
) -> list[list[object]]:
    """Each Lab 6 Sprint 6 requirement, the stories that link it, and which of those had Sprint 6 pull requests."""
    rows: list[list[object]] = []
    for req in requirements:
        linked = [s for s in backlog if req in s.req]
        cells = ", ".join(rf"\story{{{s.id}}} (S{s.sprint})" for s in linked) or "none"
        worked = ", ".join(rf"\story{{{s.id}}}" for s in linked if s.id in by_story) or "none"
        rows.append([gh.Raw(rf"\req{{{req}}}"), gh.Raw(cells), gh.Raw(worked)])
    return rows


def pr_rows(
    prs: Sequence[PullRequest], backlog: stories.Backlog, hashes: frozenset[str], allow: frozenset[str]
) -> list[list[object]]:
    """Every pull request, grouped by its story in backlog order (none last), then by number."""
    order = {sid: i for i, sid in enumerate(backlog.ids())}
    ranked = sorted(prs, key=lambda p: (order.get(p.story or "", len(order)), p.number))
    rows: list[list[object]] = []
    last: str | None = "start"
    for pr in ranked:
        group = pr.story
        first = group != last
        last = group
        label: object = (story_tex(group) if group else "none") if first else ""
        rows.append(
            [
                label,
                f"#{pr.number}",
                title_tex(pr.title, hashes, allow),
                ", ".join(pr.authors),
                gh.format_datetime(pr.merged_at).removesuffix(" UTC"),
            ]
        )
    return rows


def member_rows(prs: Sequence[PullRequest], roster: Sequence[str]) -> list[list[object]]:
    rows: list[list[object]] = []
    for member in roster:
        own = [p for p in prs if member in p.authors]
        rows.append([member, gh.format_number(len(own)), pr_list(own)])
    return rows


def check_rows(check_text: str) -> list[list[object]]:
    return [[plain(c), plain(r)] for c, r in find_table(check_text, ["Check", "Result"])]


def demo_rows(check_text: str) -> list[list[object]]:
    rows = find_table(check_text, ["Demo step", "Time", "What the shopper saw", "Result"])
    return [[plain(step), plain(time) or "not timed", plain(saw), plain(result)] for step, time, saw, result in rows]


def failure_rows(check_text: str, roster: Sequence[str]) -> list[list[object]]:
    rows = find_table(check_text, ["ID", "Failure", "Owner"])
    out: list[list[object]] = []
    for fid, failure, owner in rows:
        named = re.sub(r" \([^)]*\)", "", owner)
        for part in re.split(r", with |, ", named):
            display_name(part, roster)
        out.append([fid, plain(failure), plain(owner)])
    return out


def carried_rows(
    check5_text: str, check_text: str, backlog: stories.Backlog, by_story: Mapping[str, list[PullRequest]]
) -> list[list[object]]:
    failures = {r[0]: r for r in find_table(check5_text, ["ID", "Failure", "Owner"])}
    checks = {plain(r[0]): plain(r[1]) for r in find_table(check_text, ["Check", "Result"])}
    rows: list[list[object]] = []
    for fid, story_id in CARRIED:
        if fid not in failures:
            raise ValueError(f"{CHECK5_PATH} has no row {fid}")
        if story_id is None:
            row_name = CARRIED_CHECK_ROW.get(fid)
            outcome = f"{row_name}: {checks[row_name]}" if row_name else "Not named in the Sprint 6 release check"
            rows.append([fid, "none", "none", outcome])
        else:
            s = backlog.get(story_id)
            rows.append([fid, story_tex(story_id), pr_list(by_story.get(story_id, [])), s.status or ""])
    return rows


def not_completed_rows(backlog: stories.Backlog, roster: Sequence[str]) -> list[list[object]]:
    rows: list[list[object]] = []
    for s in backlog:
        status = s.status or ""
        if not status.startswith("met"):
            rows.append([story_tex(s.id), s.title, gh.format_number(s.sprint), owner_display(s.owner, roster), status])
    return rows


def dates_rows(plans: Mapping[str, Any], facts: Mapping[str, str], prs: Sequence[PullRequest]) -> list[list[object]]:
    first, last = prs[0], prs[-1]
    orig, v2, lab6 = plans["original_plan"], plans["plan_v2"], plans["lab6"]
    return [
        [f"Sprint plan {orig['version']} ({gh.format_date(orig['date'])})", gh.format_date(orig["start"]),
         gh.format_date(orig["end"]), gh.format_date(orig["review"])],
        ["Lab 6 requirements by sprint", gh.format_date(lab6["start"]), gh.format_date(lab6["end"]), "not stated"],
        [f"Plan v2 ({gh.format_date(v2['date'])})", gh.format_date(v2["start"]), gh.format_date(v2["end"]),
         gh.format_date(v2["review"])],
        ["What happened", f"#{first.number}: {gh.format_datetime(first.merged_at)}",
         f"#{last.number}: {gh.format_datetime(last.merged_at)}", f"release check, {facts['date']}"],
    ]  # fmt: skip


# ------------------------------------------------------------------------------------------------------ coverage

COVERAGE_ITEMS = (
    ("Sprint goal, dates and the demo shown", "02-6:sec:goal"),
    ("Planned stories against what merged, with each story's status", "02-6:sec:planned"),
    ("Every pull request in the sprint, grouped by story", "02-6:sec:merged"),
    ("The architecture as it stood", "02-6:sec:arch"),
    ("Sequence diagram of the main flow, with its fallbacks", "02-6:sec:sequence"),
    ("Class diagram of the contracts and main classes", "02-6:sec:classes"),
    ("Review: verdict, checks, drill, failures, carried forward", "02-6:sec:review"),
    ("Retrospective", "02-6:sec:retro"),
    ("Numbers at the sprint's end: tests and coverage", "02-6:sec:numbers"),
    ("Sources", "02-6:sec:sources"),
)


def coverage_rows(backlog: stories.Backlog, by_story: Mapping[str, list[PullRequest]]) -> list[list[object]]:
    rows: list[list[object]] = [[item, gh.Raw(rf"Section~\ref{{{label}}}")] for item, label in COVERAGE_ITEMS]
    for s in backlog:
        if s.sprint == SPRINT:
            rows.append([gh.Raw(rf"\story{{{s.id}}} (planned for Sprint 6)"), gh.Raw(r"Table~\ref{02-6:tab:planned}")])
        elif s.id in by_story:
            rows.append([gh.Raw(rf"\story{{{s.id}}} (worked on in Sprint 6)"), gh.Raw(r"Table~\ref{02-6:tab:other}")])
    return rows


# ------------------------------------------------------------------------------------------------------ writing


def generate(out: Path, backlog: stories.Backlog, root: Path = ROOT) -> list[Path]:
    roster = members(read_text(ROLES_PATH, root))
    check_text = read_text(CHECK_PATH, root)
    check5_text = read_text(CHECK5_PATH, root)
    facts = check_facts(check_text)
    prs = pull_requests(gh.read_data(root / PRS_PATH), roster)
    plans = gh.read_data(root / PLANS_PATH)
    schema = gh.read_data(root / SCHEMA_PATH)
    ci = parse_ci(read_text(CI_PATH, root))
    hashes, allow = banned_words.load_hashes(), banned_words.load_allow()
    by_story = prs_by_story(prs)
    counts = status_counts(backlog)
    planned = [s for s in backlog if s.sprint == SPRINT]
    planned_counts = status_counts(stories.Backlog(tuple(planned)))
    tiers = {t: sum(s.points for s in planned if s.tier == t) for t in ("core", "plus", "stretch")}
    if sum(tiers.values()) != plans["original_plan"]["points"]:
        raise ValueError(f"{PLANS_PATH}: the plan's points differ from {stories.STORIES_PATH}'s Sprint 6 points")
    authors = {a for p in prs for a in p.authors}
    in_check = [p for p in prs if int(facts["first"]) <= p.number <= int(facts["last"])]
    after_check = [p for p in prs if p.number > int(facts["last"])]
    ci_vals = ci_values(ci)
    st = stories.STORIES_PATH
    paths: list[Path] = []

    def table(name: str, headers: list[str], rows: list[list[object]], **kw: Any) -> None:
        paths.append(gh.write_table(out / f"{name}.tex", headers, rows, generator=GENERATOR, **kw))

    table(
        "dates",
        ["Source", "Start", "End", "Review"],
        dates_rows(plans, facts, prs),
        caption="Sprint 6's dates in the plans, and what happened (merge times in UTC).",
        source=[PLANS_PATH, PRS_PATH, CHECK_PATH],
        label="02-6:tab:dates",
        colspec=r"L{0.27\linewidth} L{0.22\linewidth} L{0.22\linewidth} L{0.18\linewidth}",
    )
    table(
        "planned",
        ["ID", "Story", "Tier", "Points", "Owner", "Sprint 6 PRs", "Status at the end"],
        planned_rows(backlog, by_story, roster),
        caption="The stories planned for Sprint 6, the pull requests that name them, and their status at the end.",
        source=[st, CHECK_PATH, PRS_PATH],
        label="02-6:tab:planned",
        colspec=r"l L{0.17\linewidth} l r L{0.14\linewidth} L{0.1\linewidth} L{0.19\linewidth}",
        long=True,
    )
    table(
        "other",
        ["ID", "Story", "Planned sprint", "Sprint 6 PRs", "Status at the end"],
        other_rows(backlog, by_story),
        caption="Stories planned for an earlier sprint that Sprint 6 pull requests worked on.",
        source=[st, CHECK_PATH, PRS_PATH],
        label="02-6:tab:other",
        colspec=r"l L{0.28\linewidth} L{0.08\linewidth} L{0.2\linewidth} L{0.24\linewidth}",
        long=True,
    )
    table(
        "requirements",
        ["Requirement", "Stories that link it (planned sprint)", "Of those, worked on in Sprint 6"],
        requirement_rows(plans["lab6"]["requirements"], backlog, by_story),
        caption="The Lab 6 requirements planned for Sprint 6, and the stories that link them.",
        source=[PLANS_PATH, st, PRS_PATH],
        label="02-6:tab:requirements",
        colspec=r"l L{0.45\linewidth} L{0.3\linewidth}",
        long=True,
    )
    table(
        "pull-requests",
        ["Story", "PR", "Title", "Author", "Merged (UTC)"],
        pr_rows(prs, backlog, hashes, allow),
        caption="Every pull request merged between tags sprint-5 and sprint-6, grouped by story.",
        source=[PRS_PATH, st],
        label="02-6:tab:pull-requests",
        colspec=r"l l L{0.45\linewidth} L{0.13\linewidth} L{0.15\linewidth}",
        long=True,
        note=(
            "Story: the story the branch names, else the first the title names. Title: without its story prefix. "
            "Author: the git authors of the commits the merge brought in, by their names in team-roles.md."
        ),
    )
    table(
        "members",
        ["Member", "PRs", "PR numbers"],
        member_rows(prs, roster),
        caption="Sprint 6 pull requests by member (commit authors).",
        source=[PRS_PATH, ROLES_PATH],
        label="02-6:tab:members",
        colspec=r"L{0.28\linewidth} r L{0.5\linewidth}",
    )
    table(
        "demo",
        ["Demo step", "Time", "What the shopper saw", "Result"],
        demo_rows(check_text),
        caption="The demo script timed on staging during the release check.",
        source=CHECK_PATH,
        label="02-6:tab:demo",
        colspec=r"L{0.19\linewidth} L{0.1\linewidth} L{0.45\linewidth} l",
        long=True,
    )
    table(
        "checks",
        ["Check", "Result"],
        check_rows(check_text),
        caption="The release check's checks and results, as it wrote them.",
        source=CHECK_PATH,
        label="02-6:tab:checks",
        colspec=r"L{0.3\linewidth} L{0.63\linewidth}",
        long=True,
    )
    table(
        "failures",
        ["ID", "Failure", "Owner"],
        failure_rows(check_text, roster),
        caption="The failures and blocked items the release check found.",
        source=CHECK_PATH,
        label="02-6:tab:failures",
        colspec=r"l L{0.6\linewidth} L{0.22\linewidth}",
        long=True,
    )
    table(
        "carried-in",
        ["Item", "Story", "Sprint 6 PRs", "At the end of Sprint 6"],
        carried_rows(check5_text, check_text, backlog, by_story),
        caption="The Sprint 5 failures carried into Sprint 6 (D-105), and where each ended.",
        source=[CHECK5_PATH, CHECK_PATH, PRS_PATH],
        label="02-6:tab:carried-in",
        colspec=r"l l L{0.2\linewidth} L{0.5\linewidth}",
        long=True,
    )
    table(
        "not-completed",
        ["ID", "Story", "Planned sprint", "Owner", "Status"],
        not_completed_rows(backlog, roster),
        caption="Stories not fully met at the end of Sprint 6, carried to the final report.",
        source=[st, CHECK_PATH],
        label="02-6:tab:not-completed",
        colspec=r"l L{0.25\linewidth} L{0.08\linewidth} L{0.2\linewidth} L{0.2\linewidth}",
        long=True,
    )
    table(
        "ci-jobs",
        ["Workflow", "Job", "Result", "What its log shows"],
        ci_job_rows(ci),
        caption="CI on the sprint-6 commit: every job of both workflows.",
        source=CI_PATH,
        label="02-6:tab:ci-jobs",
        colspec=r"l l l L{0.5\linewidth}",
        long=True,
    )
    table(
        "gates",
        ["Module", "Statements", "Covered", "Coverage", "Gate"],
        gate_rows(ci),
        caption="The backend's coverage gates on the sprint-6 commit.",
        source=CI_PATH,
        label="02-6:tab:gates",
        colspec=r"l r r r r",
        long=True,
    )
    table(
        "coverage",
        ["Item", "Where"],
        coverage_rows(backlog, by_story),
        caption="Coverage of this chapter: each item of its brief and each story it covers.",
        source=[st, PRS_PATH],
        label="02-6:tab:coverage",
        colspec=r"L{0.6\linewidth} L{0.3\linewidth}",
        long=True,
    )

    values: dict[str, object] = {
        "02-6-plan-start": gh.format_date(plans["original_plan"]["start"]),
        "02-6-plan-end": gh.format_date(plans["original_plan"]["end"]),
        "02-6-plan-review": gh.format_date(plans["original_plan"]["review"]),
        "02-6-plan-points": plans["original_plan"]["points"],
        "02-6-plan-version": plans["original_plan"]["version"],
        "02-6-plan-date": gh.format_date(plans["original_plan"]["date"]),
        "02-6-v2-date": gh.format_date(plans["plan_v2"]["date"]),
        "02-6-plan-theme": plans["original_plan"]["theme"],
        "02-6-plan-goal": plans["original_plan"]["goal"],
        "02-6-plan-sm": plans["original_plan"]["scrum_master"],
        "02-6-plan-review-plan": " ".join(plans["original_plan"]["review_plan"]),
        "02-6-plan-freeze": plans["original_plan"]["freeze"],
        "02-6-v2-goal": plans["plan_v2"]["goal"],
        "02-6-v2-start": gh.format_date(plans["plan_v2"]["start"]),
        "02-6-v2-review": gh.format_date(plans["plan_v2"]["review"]),
        "02-6-v2-points": plans["plan_v2"]["core_points"],
        "02-6-lab6-count": len(plans["lab6"]["requirements"]),
        "02-6-planned-count": len(planned),
        "02-6-planned-points": sum(s.points for s in planned),
        "02-6-core-points": tiers["core"],
        "02-6-plus-points": tiers["plus"],
        "02-6-stretch-points": tiers["stretch"],
        "02-6-planned-met": planned_counts["met"],
        "02-6-planned-partly": planned_counts["partly"],
        "02-6-planned-cancelled": planned_counts["cancelled"],
        "02-6-planned-with-prs": sum(1 for s in planned if s.id in by_story),
        "02-6-other-count": len(other_rows(backlog, by_story)),
        "02-6-pr-count": len(prs),
        "02-6-pr-first": f"#{prs[0].number}",
        "02-6-pr-last": f"#{prs[-1].number}",
        "02-6-first-merge": gh.format_datetime(prs[0].merged_at),
        "02-6-last-merge": gh.format_datetime(prs[-1].merged_at),
        "02-6-author-count": len(authors),
        "02-6-member-count": len(roster),
        "02-6-check-date": facts["date"],
        "02-6-check-verdict": facts["verdict"],
        "02-6-check-first": f"#{facts['first']}",
        "02-6-check-last": f"#{facts['last']}",
        "02-6-check-count": int(facts["count"]),
        "02-6-in-check": len(in_check),
        "02-6-after-check": pr_list(after_check),
        "02-6-story-count": len(backlog),
        "02-6-met": counts["met"],
        "02-6-partly": counts["partly"],
        "02-6-not-met": counts["not"],
        "02-6-cancelled": counts["cancelled"],
        "02-6-not-completed": len(not_completed_rows(backlog, roster)),
        "02-6-schema-before": schema["sprint-5"],
        "02-6-schema-after": schema["sprint-6"],
        **ci_vals,
    }
    paths.append(
        gh.write_values(
            out / "values.tex",
            values,
            source=[st, CHECK_PATH, PRS_PATH, PLANS_PATH, SCHEMA_PATH, CI_PATH, ROLES_PATH],
            generator=GENERATOR,
        )
    )
    return paths


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, stories.load()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
