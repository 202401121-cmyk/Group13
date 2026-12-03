"""The Sprint 3 chapter's generator (DOC-02, Sprint 3): every number and table in docs/submission/02-sprint-3/.

Sources, all read from files (the generator needs no network and no git):
- docs/submission/02-sprint-3/source/plan-sprint-3.yaml: the plan, transcribed from the team's Sprint Plan v1.0,
  Plan v2 and the Lab 6 requirements file;
- docs/submission/02-sprint-3/source/prs-81-113.json: the merged pull requests (gh pr list);
- docs/submission/02-sprint-3/source/merges-sprint-2..sprint-3.tsv: the merges between the tags and their commit
  authors (git log);
- docs/submission/02-sprint-3/source/ci-run-43708504101.txt: CI at tag sprint-3 (gh run view);
- docs/reviews/sprint-3-check.md: the Sprint 3 review check;
- backlog/stories.yaml and docs/reviews/sprint-6-check.md (through stories.py): titles, points, final status;
- docs/submission/common/sources/decision-register.md: D-68's dates for Sprint 3;
- docs/submission/common/sources/team-roles.md: members' display names.

Run: python docs/submission/tools/gen_02_sprint_3.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

GENERATOR = "gen_02_sprint_3.py"
ROOT = stories.repo_root()
DOC = "docs/submission/02-sprint-3"
DEFAULT_OUT = ROOT / DOC / "generated"

PLAN = f"{DOC}/source/plan-sprint-3.yaml"
PRS = f"{DOC}/source/prs-81-113.json"
MERGES = f"{DOC}/source/merges-sprint-2..sprint-3.tsv"
CI = f"{DOC}/source/ci-run-43708504101.txt"
CHECK = "docs/reviews/sprint-3-check.md"
REGISTER = "docs/submission/common/sources/decision-register.md"
ROLES = "docs/submission/common/sources/team-roles.md"

# Stories worked on in Sprint 3 that its plan did not list, in the order the review check lists them: the note shown
# after the title, and the owner the team's plans name (None: Plan v2's pull-in owner, or not named).
ADDED: dict[str, tuple[str, str | None]] = {
    "US-07": ("pull-in from Plan v2", None),
    "US-38": ("page half only, D-64", "Harshkumar Kodavala (D-64)"),
    "US-46": ("S3-1 additions, D-63 and D-64", None),
}
# Groups of pull requests that belong to no story, in the order the PR table shows them.
OTHER_GROUPS = (
    ("S3", "Sprint 3 contracts, baselines and review check"),
    ("DEP-1", "DEP-1: staging deploy"),
    ("ML-1", "ML-1: labelled pairs and their evaluation"),
    ("other", "Fixes and documentation"),
)
# Git spellings of members' names (commit authors and the release check) against team-roles.md's display names.
GIT_NAMES = {
    "paljalodara": "Pal Jalodara",
    "JenishKavad": "Jenish Kavad",
    "Yash Patel": "Yashkumar Patel",
    "Harsh Kodavala": "Harshkumar Kodavala",
}

_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_STORY_HEAD = re.compile(r"^\*\*(US-\d+) ([^*]+)\*\* \(.*?([\d,]+) cases pass\)")
_PROGRESS = re.compile(r"Z ([.sxXFE]+) +\[ *\d+%\]$")


def display_name(name: str) -> str:
    """A member's display name (team-roles.md) for a git spelling; other names are already display names."""
    return GIT_NAMES.get(name, name)


def plain(cell: str) -> str:
    """A Markdown cell as plain text: links become their text, and bold and code marks go."""
    text = _LINK.sub(r"\1", cell)
    return text.replace("**", "").replace("`", "").strip()


def split_row(line: str) -> list[str]:
    inner = line.strip().removeprefix("|").removesuffix("|")
    return [c.strip().replace("\\|", "|") for c in _CELL_SPLIT.split(inner)]


def table_after(text: str, marker: str) -> list[list[str]]:
    """The rows (header and separator left out) of the first Markdown table after the line that starts with
    `marker`, or of the table that line heads when it is a table row. Raises ValueError when the marker or its table
    is missing."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(marker)), None)
    if start is None:
        raise ValueError(f"{CHECK}: no line starting {marker!r}")
    if not marker.startswith("|"):
        start += 1
    rows: list[list[str]] = []
    in_table = False
    for line in lines[start:]:
        if line.startswith("|"):
            in_table = True
            rows.append(split_row(line))
        elif in_table:
            break
    if len(rows) < 3:
        raise ValueError(f"{CHECK}: no table after {marker!r}")
    return rows[2:]


@dataclass
class StoryCheck:
    """One story's acceptance criteria in the review check's C1."""

    id: str
    title: str
    cases: int
    results: list[str] = field(default_factory=list)

    def count(self, kind: str) -> int:
        return sum(1 for r in self.results if result_kind(r) == kind)

    def summary(self) -> str:
        parts = [f"PASS {self.count('pass')} of {len(self.results)}"]
        if self.count("fail"):
            parts.append(f"FAIL {self.count('fail')}")
        if self.count("not met"):
            parts.append(f"not met yet {self.count('not met')}")
        return "; ".join(parts)


def result_kind(result: str) -> str:
    """PASS, FAIL or "Not met yet, as it stands", from a result cell of the review check."""
    text = plain(result)
    if text.startswith("PASS"):
        return "pass"
    if "FAIL" in text:
        return "fail"
    if text.startswith("Not met yet"):
        return "not met"
    raise ValueError(f"{CHECK}: unknown result {text!r}")


def parse_criteria(text: str) -> dict[str, StoryCheck]:
    """C1 of the review check: each story's heading, its test case count and the result of each criterion."""
    start = text.index("### C1.")
    end = text.index("### C2.")
    checks: dict[str, StoryCheck] = {}
    current: StoryCheck | None = None
    for line in text[start:end].splitlines():
        head = _STORY_HEAD.match(line)
        if head:
            current = StoryCheck(head.group(1), head.group(2).strip(), int(head.group(3).replace(",", "")))
            checks[current.id] = current
        elif current is not None and line.startswith("|"):
            cells = split_row(line)
            if cells[0] != "Story and criterion" and not set(cells[0]) <= {"-"}:
                current.results.append(cells[1])
    return checks


@dataclass(frozen=True)
class Summary:
    verdict: str
    checked_by: str
    date: str
    commit: str
    ci_run: str
    rows: list[list[str]]
    failures: list[list[str]]


def parse_summary(text: str) -> Summary:
    verdict = re.search(r"\*\*Verdict: (.+?)\*\*", text)
    who = re.search(r"\*\*Checked by:\*\* ([^,]+), .*? on (\d+ \w+ \d{4})", text)
    commit = re.search(r"\*\*Commit:\*\* `main` at \*\*`([0-9a-f]+)`\*\*.*?CI run (\d+)", text, re.S)
    if not (verdict and who and commit):
        raise ValueError(f"{CHECK}: the header or the verdict is not where it was")
    return Summary(
        verdict=verdict.group(1).rstrip("."),
        checked_by=who.group(1).replace(" (QA)", ""),
        date=gh.format_date(_long_date(who.group(2))),
        commit=commit.group(1),
        ci_run=commit.group(2),
        rows=table_after(text, "**Verdict:"),
        failures=table_after(text, "| ID | Failure |"),
    )


def _long_date(text: str) -> str:
    """ "15 November 2026" as an ISO date."""
    day, month, year = text.split()
    months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December")  # fmt: skip
    return f"{year}-{months.index(month) + 1:02d}-{int(day):02d}"


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    branch: str
    merged_at: str
    authors: tuple[str, ...]

    @property
    def group(self) -> str:
        """The story the branch names (US-xx), else S3, DEP-1 or ML-1 from the title's prefix, else other."""
        story = re.search(r"US-\d+", self.branch)
        if story:
            return story.group(0)
        prefix = self.title.split(":", 1)[0]
        return prefix if prefix in ("S3", "DEP-1", "ML-1") else "other"


def load_prs(prs: list[dict[str, Any]], merges_text: str) -> list[PullRequest]:
    """The merged pull requests, with the commit authors of each one's branch from the merges file."""
    authors: dict[int, tuple[str, ...]] = {}
    for line in merges_text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        _sha, _when, number, _subject, names = line.split("\t")
        authors[int(number)] = tuple(display_name(n.rsplit(":", 1)[0]) for n in names.split(";"))
    out = []
    for pr in prs:
        if pr["number"] not in authors:
            raise ValueError(f"{MERGES}: no merge for pull request #{pr['number']}")
        out.append(PullRequest(pr["number"], pr["title"], pr["headRefName"], pr["mergedAt"], authors[pr["number"]]))
    if len(out) != len(authors):
        raise ValueError(f"{MERGES} and {PRS} list different pull requests")
    return sorted(out, key=lambda p: p.number)


@dataclass(frozen=True)
class CiJob:
    name: str
    conclusion: str
    passed: int | None = None
    skipped: int | None = None
    coverage: str | None = None


def parse_ci(text: str) -> list[CiJob]:
    """The jobs of the CI run, each with its test counts and coverage where its log shows them."""
    jobs: dict[str, str] = {}
    logs: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if line.startswith("job\t"):
            _, name, conclusion, _start, _end = line.split("\t")
            jobs[name] = conclusion
        elif line.startswith("## log "):
            current = line.removeprefix("## log ").strip()
            logs[current] = []
        elif current is not None and not line.startswith("#"):
            logs[current].append(line)
    out = []
    for name, conclusion in sorted(jobs.items()):
        out.append(_job(name, conclusion, logs.get(name, [])))
    return out


def _job(name: str, conclusion: str, lines: list[str]) -> CiJob:
    """A summary line wins (vitest's "Tests N passed", pytest's "N passed, M skipped"): a test's own output can split
    a progress line. With no summary (pytest -q with coverage prints none), each progress character is one case."""
    joined = "\n".join(lines)
    coverage = re.search(r"Total coverage: ([\d.]+)%", joined)
    cover = coverage.group(1) if coverage else None
    vitest = re.search(r"Tests +(\d+) passed", joined)
    if vitest:
        return CiJob(name, conclusion, int(vitest.group(1)), 0, cover)
    pytest_summary = re.search(r"(\d+) passed(?:, (\d+) skipped)?", joined)
    if pytest_summary:
        return CiJob(name, conclusion, int(pytest_summary.group(1)), int(pytest_summary.group(2) or 0), cover)
    marks: Counter[str] = Counter()
    for line in lines:
        m = _PROGRESS.search(line)
        if m:
            marks.update(m.group(1))
    if marks:
        return CiJob(name, conclusion, marks["."], marks["s"], cover)
    return CiJob(name, conclusion)


def d68_range(register_text: str) -> str:
    """The dates D-68 gives for Sprint 3 ("Sprint 3 ran 11 to 15 Nov")."""
    m = re.search(r"Sprint 3 ran (\d+ to \d+ \w+)", register_text)
    if not m:
        raise ValueError(f"{REGISTER}: D-68 no longer says when Sprint 3 ran")
    return m.group(1)


# --- tables -------------------------------------------------------------------------------------------------------


def story_rows(
    backlog: stories.Backlog, plan: dict[str, Any], checks: dict[str, StoryCheck], prs: list[PullRequest]
) -> list[list[object]]:
    """One row per planned or added story: ID, title, points, planned owner, pull requests, review result, final."""
    by_story: dict[str, list[int]] = {}
    for pr in prs:
        by_story.setdefault(pr.group, []).append(pr.number)
    rows: list[list[object]] = []
    planned = [(s["id"], s["owner"], None) for s in plan["sprint_plan_v1"]["stories"]]
    owners_v2 = {s["id"]: s["owner"] for s in plan["plan_v2"]["pull_ins"]}
    added = [(sid, owner or owners_v2.get(sid, "not named in the plans"), note) for sid, (note, owner) in ADDED.items()]
    for sid, owner, note in planned + added:
        story = backlog.get(sid)
        title = story.title if note is None else f"{story.title} ({note})"
        check = checks.get(sid)
        rows.append(
            [
                gh.Raw(rf"\story{{{sid}}}"),
                title,
                gh.format_number(story.points),
                owner,
                ", ".join(f"#{n}" for n in by_story.get(sid, [])) or "none",
                check.summary() if check else "not checked",
                story.status or "no status",
            ]
        )
    return rows


def pr_rows(prs: list[PullRequest], backlog: stories.Backlog, plan: dict[str, Any]) -> list[list[object]]:
    """The pull requests, grouped by story in the plan's order, then the added stories, then the other groups."""
    order = [s["id"] for s in plan["sprint_plan_v1"]["stories"]] + list(ADDED)
    groups: list[tuple[str, str]] = [(sid, f"{sid} {backlog.get(sid).title}") for sid in order]
    extra = sorted({p.group for p in prs if p.group.startswith("US-") and p.group not in order})
    groups += [(sid, f"{sid} {backlog.get(sid).title}") for sid in extra]
    groups += list(OTHER_GROUPS)
    rows: list[list[object]] = []
    for key, label in groups:
        members = [p for p in prs if p.group == key]
        if not members:
            continue
        # A group heading spans the row. table_tex writes four cells, so the heading ends its own row and a comment
        # hides the three empty cells after it.
        heading = rf"\multicolumn{{4}}{{l}}{{\textbf{{{gh.latex_escape(label)}}}}} \\ %"
        rows.append([gh.Raw(heading), *([gh.Raw("")] * 3)])
        rows += [[f"#{p.number}", p.title, ", ".join(p.authors), gh.format_date(p.merged_at)] for p in members]
    return rows


def ci_rows(jobs: list[CiJob]) -> list[list[object]]:
    rows: list[list[object]] = []
    for job in jobs:
        if job.passed is None:
            tests: object = gh.Raw(r"\notmeasured{this job runs no tests}")
        else:
            tests = f"{gh.format_number(job.passed)} passed, {gh.format_number(job.skipped or 0)} skipped"
        if job.coverage is None:
            cover: object = gh.Raw(r"\notmeasured{the job does not report it}")
        else:
            cover = gh.Raw(gh.format_percent(float(job.coverage), 2, ratio=False))
        rows.append([job.name, job.conclusion, tests, cover])
    return rows


def generate(out: Path, root: Path, backlog: stories.Backlog) -> list[Path]:
    def read(rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")

    plan = gh.read_data(root / PLAN)
    check_text = read(CHECK)
    summary = parse_summary(check_text)
    checks = parse_criteria(check_text)
    raw_prs = json.loads(read(PRS))
    prs = load_prs(raw_prs, read(MERGES))
    jobs = parse_ci(read(CI))
    written: list[Path] = []

    written.append(
        gh.write_table(
            out / "stories.tex",
            ["ID", "Story", "Points", "Planned owner", "Pull requests", "Review check (C1)", "Final status (Sprint 6)"],
            story_rows(backlog, plan, checks, prs),
            caption="Sprint 3 stories: the plan, what merged, the review check's result and the final status.",
            source=[PLAN, stories.STORIES_PATH, PRS, CHECK, stories.STATUS_PATH],
            label="02s3:tab:stories",
            generator=GENERATOR,
            colspec=r"l L{0.17\linewidth} r L{0.13\linewidth} L{0.11\linewidth} L{0.13\linewidth} L{0.1\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "prs.tex",
            ["PR", "Title", "Commit author", "Merged"],
            pr_rows(prs, backlog, plan),
            caption="Every pull request merged in Sprint 3, by story; merge dates in Coordinated Universal Time.",
            source=[PRS, MERGES],
            label="02s3:tab:prs",
            generator=GENERATOR,
            colspec=r"l L{0.5\linewidth} L{0.16\linewidth} l",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "review-summary.tex",
            ["Check", "PASS", "FAIL", "BLOCKED", "Not met yet"],
            [[plain(c) for c in row] for row in summary.rows],
            caption="The Sprint 3 review check's results by check.",
            source=CHECK,
            label="02s3:tab:review-summary",
            generator=GENERATOR,
            colspec=r"L{0.5\linewidth} r r r r",
        )
    )
    written.append(
        gh.write_table(
            out / "failures.tex",
            ["ID", "Failure", "Suggested owner"],
            [[plain(c) for c in row] for row in summary.failures],
            caption="The failures the Sprint 3 review check found.",
            source=CHECK,
            label="02s3:tab:failures",
            generator=GENERATOR,
            colspec=r"l L{0.55\linewidth} L{0.25\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "criteria.tex",
            ["Story", "Criteria", "PASS", "FAIL", "Not met yet", "Test cases"],
            [
                [
                    gh.Raw(rf"\story{{{c.id}}}"),
                    gh.format_number(len(c.results)),
                    gh.format_number(c.count("pass")),
                    gh.format_number(c.count("fail")),
                    gh.format_number(c.count("not met")),
                    gh.format_number(c.cases),
                ]
                for c in checks.values()
            ],
            caption="Acceptance criteria checked in C1 of the review check, by story.",
            source=CHECK,
            label="02s3:tab:criteria",
            generator=GENERATOR,
            colspec="l r r r r r",
        )
    )
    written.append(
        gh.write_table(
            out / "checks.tex",
            ["Check", "Result", "Detail"],
            [[plain(r[0]), plain(r[1]), plain(r[2])] for r in table_after(check_text, "### C3.")],
            caption="C3 of the review check: CI and the regression suites, run on main at the check's commit.",
            source=CHECK,
            label="02s3:tab:checks",
            generator=GENERATOR,
            colspec=r"L{0.22\linewidth} L{0.14\linewidth} L{0.56\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "drills.tex",
            ["Drill", "Result", "Detail"],
            [[plain(r[0]), plain(r[1]), plain(r[2])] for r in table_after(check_text, "### C5.")],
            caption="C5 of the review check: the Sprint 3 drills.",
            source=CHECK,
            label="02s3:tab:drills",
            generator=GENERATOR,
            colspec=r"L{0.25\linewidth} L{0.08\linewidth} L{0.58\linewidth}",
        )
    )
    written.append(
        gh.write_table(
            out / "ci.tex",
            ["Job", "Result", "Test cases", "Line coverage"],
            ci_rows(jobs),
            caption="CI at tag sprint-3: each job, its test cases and its coverage.",
            source=CI,
            label="02s3:tab:ci",
            generator=GENERATOR,
            colspec=r"l l L{0.3\linewidth} L{0.3\linewidth}",
        )
    )

    v1, v2, lab6 = plan["sprint_plan_v1"], plan["plan_v2"], plan["lab6"]
    merged = sorted(p.merged_at for p in prs)
    first = next(p for p in prs if p.merged_at == merged[0])
    last = next(p for p in prs if p.merged_at == merged[-1])
    planned_ids = [s["id"] for s in v1["stories"]]
    yaml_sprint3 = [s for s in backlog if s.sprint == 3]
    req_union = sorted({r for s in yaml_sprint3 for r in s.req})
    total = next(r for r in summary.rows if "Total" in r[0])
    members = {a for p in prs for a in p.authors}
    backend = next(j for j in jobs if j.name == "backend")
    values = {
        "02s3-first-merge": gh.format_date(first.merged_at),
        "02s3-first-pr": f"#{first.number}",
        "02s3-last-merge": gh.format_date(last.merged_at),
        "02s3-last-pr": f"#{last.number}",
        "02s3-pr-count": len(prs),
        "02s3-author-count": len(members),
        "02s3-d68-range": d68_range(read(REGISTER)),
        "02s3-v1-start": gh.format_date(v1["dates"]["start"]),
        "02s3-v1-end": gh.format_date(v1["dates"]["end"]),
        "02s3-v1-review": gh.format_date(v1["dates"]["review"]),
        "02s3-v2-start": gh.format_date(v2["dates"]["start"]),
        "02s3-v2-end": gh.format_date(v2["dates"]["end"]),
        "02s3-v2-review": gh.format_date(v2["dates"]["review"]),
        "02s3-v2-points": v2["points"],
        "02s3-v1-points": v1["points"],
        "02s3-v1-story-count": len(planned_ids),
        "02s3-yaml-story-count": len(yaml_sprint3),
        "02s3-yaml-points": sum(s.points for s in yaml_sprint3),
        "02s3-yaml-agrees": "the same" if sorted(planned_ids) == sorted(s.id for s in yaml_sprint3) else "different",
        "02s3-lab6-count": len(lab6["requirements"]),
        "02s3-lab6-reqs": ", ".join(lab6["requirements"]),
        "02s3-req-agrees": "exactly the same" if sorted(lab6["requirements"]) == req_union else "not the same",
        "02s3-scrum-master": v1["scrum_master"],
        "02s3-goal": v1["goal"],
        "02s3-demo": v1["demo"],
        "02s3-drill": v1["drill"],
        "02s3-verdict": summary.verdict,
        "02s3-checked-by": summary.checked_by,
        "02s3-review-date": summary.date,
        "02s3-check-commit": summary.commit,
        "02s3-check-ci-run": summary.ci_run,
        "02s3-pass": int(total[1].strip("*")),
        "02s3-fail": int(total[2].strip("*")),
        "02s3-blocked": int(total[3].strip("*")),
        "02s3-not-met": int(total[4].strip("*")),
        "02s3-ci-backend-passed": backend.passed or 0,
        "02s3-ci-backend-coverage": gh.Raw(gh.format_percent(float(backend.coverage or 0), 2, ratio=False)),
        "02s3-ci-jobs": len(jobs),
        "02s3-ci-jobs-ok": sum(1 for j in jobs if j.conclusion == "success"),
        "02s3-gh-author-count": len({p["author"] for p in raw_prs}),
        "02s3-titles-cut": sum(1 for p in raw_prs if p.get("title_cut_by_github")),
        "02s3-lab6-dates": "the same" if lab6["dates"] == {k: v1["dates"][k] for k in ("start", "end")} else "other",
        **{f"02s3-{sid}-sprint": backlog.get(sid).sprint for sid in ADDED},
    }
    written.append(
        gh.write_values(
            out / "values.tex",
            values,
            source=[PLAN, PRS, MERGES, CI, CHECK, REGISTER, stories.STORIES_PATH],
            generator=GENERATOR,
        )
    )
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, ROOT, stories.load()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
