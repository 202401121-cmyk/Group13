"""The Sprint 2 chapter's generator (DOC-02, Sprint 2): every number and table of docs/submission/02-sprint-2.

It reads, at tag sprint-2 (with git show): backlog/stories.yaml, docs/reviews/sprint-2-check.md,
docs/reviews/sprint-2-demo.md and README.md, and the merge commits between tags sprint-1 and sprint-2. From the working
tree it reads the final story status (docs/reviews/sprint-6-check.md, section 5, through stories.py) and the chapter's
own saved evidence: source/prs.json (gh pr view), source/ci-sprint-2.txt (gh run view) and source/plan.yaml (the plans).

It writes docs/submission/02-sprint-2/generated/: values.tex and one .tex file per table.

Run: python docs/submission/tools/gen_02_sprint_2.py [--out DIR] [--root DIR] [--tag TAG] [--previous TAG]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

import gen_helpers as gh
import stories

GENERATOR = "gen_02_sprint_2.py"
DOC = "docs/submission/02-sprint-2"
DEFAULT_OUT = stories.repo_root() / DOC / "generated"
TAG = "sprint-2"
PREVIOUS = "sprint-1"
SPRINT = 2

CHECK = "docs/reviews/sprint-2-check.md"
DEMO = "docs/reviews/sprint-2-demo.md"
README = "README.md"
PRS = f"{DOC}/source/prs.json"
CI = f"{DOC}/source/ci-sprint-2.txt"
PLAN = f"{DOC}/source/plan.yaml"

_STATUS_RE = re.compile(r"^(PASS|FAIL|BLOCKED)\b(?:\s*\(([FB]-\d+)\))?")
_ITEM_ID_RE = re.compile(r"^([FB]-\d+)\b")
_STORY_RE = re.compile(r"\bUS-\d+\b")
_PR_RE = re.compile(r"#(\d+)(?:\s+to\s+#(\d+))?")
_BRANCH_RE = re.compile(r"`([^`]*/[^`]*)`")
_PROGRESS_RE = re.compile(r"^[.sFExX]+\s*(?:\[\s*\d+%\])?$")


# --- reading -------------------------------------------------------------------------------------------------------


def git(root: Path, *args: str) -> str:
    """Runs git in `root` and returns its output as UTF-8 text. Raises CalledProcessError when git fails."""
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    return result.stdout.decode("utf-8")


def show(root: Path, tag: str, path: str) -> str:
    """A file's text at a tag."""
    return git(root, "show", f"{tag}:{path}")


def merged_pr_numbers(root: Path, previous: str, tag: str) -> list[int]:
    """The pull request numbers of the merge commits between two tags, lowest first."""
    subjects = git(root, "log", "--merges", "--format=%s", f"{previous}..{tag}").splitlines()
    numbers = [int(m.group(1)) for s in subjects if (m := re.match(r"Merge pull request #(\d+)", s))]
    return sorted(numbers)


def tag_commit(root: Path, tag: str) -> tuple[str, str]:
    """The tag's commit, short, and its commit time (ISO 8601)."""
    sha, when = git(root, "log", "-1", "--format=%h %cI", tag).split()
    return sha, when


# --- Markdown ------------------------------------------------------------------------------------------------------


def plain(text: str) -> str:
    """Markdown to plain text: links keep their words; bold, italics and code marks go."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return text.replace("**", "").replace("`", "").strip()


def cell(text: object) -> gh.Raw:
    """Text as LaTeX: escaped, a double hyphen kept as two hyphens (LaTeX would join them), and "straight" double
    quotes turned into opening and closing quotes. A Raw value is kept as it is."""
    if isinstance(text, gh.Raw):
        return text
    escaped = gh.latex_escape(text).replace("--", "-{}-")
    return gh.Raw(re.sub(r'"([^"]*)"', r"``\1''", escaped))


def section(text: str, heading: str) -> str:
    """The text under a heading line (exactly as written, e.g. '### C1. ...'), up to the next heading of the same
    level or higher. Raises ValueError when the heading is missing."""
    lines = text.splitlines()
    level = len(heading) - len(heading.lstrip("#"))
    for i, line in enumerate(lines):
        if line.strip() == heading:
            body: list[str] = []
            for later in lines[i + 1 :]:
                stripped = later.lstrip("#")
                hashes = len(later) - len(stripped)
                if 0 < hashes <= level and stripped.startswith(" "):
                    break
                body.append(later)
            return "\n".join(body)
    raise ValueError(f"no heading {heading!r}")


def split_row(line: str) -> list[str]:
    inner = line.strip().removeprefix("|").removesuffix("|")
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", inner)]


def tables(text: str) -> list[list[list[str]]]:
    """Every Markdown table in the text, each a list of rows (the header first), without separator rows."""
    found: list[list[list[str]]] = []
    current: list[list[str]] = []
    for line in [*text.splitlines(), ""]:
        if line.startswith("|"):
            cells = split_row(line)
            if not all(set(c) <= {"-", ":"} and c for c in cells):
                current.append(cells)
        elif current:
            found.append(current)
            current = []
    return found


def table(text: str, heading: str, index: int = 0) -> list[list[str]]:
    """The index-th table under a heading, without its header row."""
    return tables(section(text, heading))[index][1:]


# --- the review check ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Criterion:
    story: str
    status: str  # PASS, FAIL or BLOCKED
    item: str | None  # F-1, B-2, ...


@dataclass(frozen=True)
class Review:
    """What docs/reviews/sprint-2-check.md says."""

    checkers: tuple[str, ...]
    dates: tuple[str, ...]
    commits: tuple[str, ...]
    first_verdict: str
    final_verdict: str
    summary: list[list[str]]
    failures: list[list[str]]
    criteria: list[Criterion]
    done_lines: list[list[str]]
    live: list[list[str]]
    outcomes: dict[str, str]


def status_of(cell: str) -> tuple[str, str | None]:
    """PASS, FAIL or BLOCKED and the item ID from a result cell such as '**FAIL** (F-1)'."""
    m = _STATUS_RE.match(plain(cell))
    if m is None:
        raise ValueError(f"no result in {cell[:40]!r}")
    return m.group(1), m.group(2)


def parse_review(text: str) -> Review:
    checked = re.findall(r"\*\*Checked by:\*\* ([^,(]+?)\s*(?:\([^)]*\))?, task #\d+, on (\d{1,2} \w+ \d{4})", text)
    commits = re.findall(r"\*\*Commit:\*\* `main` at \*\*`([0-9a-f]+)`\*\*", text)
    first = re.search(r"\*\*Verdict: ([^*]+)\*\*", text)
    final = re.search(r"\*\*(Sprint \d+ verified[^*]*)\*\*", section(text, "### Verdict"))
    if not checked or not commits or first is None or final is None:
        raise ValueError("the review check lacks its checker, commit or verdict lines")
    criteria = []
    for row in table(text, "### C1. Acceptance criteria and done-lines"):
        story = _STORY_RE.search(row[0])
        if story is None:
            raise ValueError(f"criterion row without a story: {row[0][:40]!r}")
        status, item = status_of(row[1])
        criteria.append(Criterion(story.group(0), status, item))
    live = [[plain(r[0]), _result_words(r[1])] for r in table(text, "### C3. The demo, live")]
    live += [[plain(r[0]), _result_words(r[2])] for r in table(text, "### C4. Drills")]
    return Review(
        checkers=tuple(c[0] for c in checked),
        dates=tuple(gh.format_date(datetime.strptime(c[1], "%d %B %Y").date()) for c in checked),
        commits=tuple(commits),
        first_verdict=first.group(1).strip().rstrip("."),
        final_verdict=final.group(1).strip().rstrip("."),
        summary=[[plain(c) for c in r] for r in table(text, "## 1. Summary", 0)],
        failures=[[plain(c) for c in r] for r in table(text, "## 1. Summary", 1)],
        criteria=criteria,
        done_lines=[
            [plain(r[0]), plain(r[1]), plain(r[2])]
            for r in table(text, "### C1. Acceptance criteria and done-lines", 1)
        ],
        live=live,
        outcomes=outcomes(text),
    )


def _result_words(cell: str) -> str:
    status, item = status_of(cell)
    return f"{status} ({item})" if item else status


def outcomes(text: str) -> dict[str, str]:
    """Each failure's (F-x) and blocked item's (B-x) outcome at the re-check: its verdict row, or its acceptance."""
    found: dict[str, str] = {}
    for item, result in table(text, "### Verdict"):
        m = _ITEM_ID_RE.match(plain(item))
        if m:
            found[m.group(1)] = plain(result)
    for row in table(text, "### Accepted by the Product Owner, 10 Nov"):
        m = _ITEM_ID_RE.match(plain(row[0]))
        if m:
            reason = plain(row[2])
            found[m.group(1)] = f"Accepted by the Product Owner; reason: {reason[:1].lower()}{reason[1:]}"
    return found


def outcome_kind(outcome: str) -> str:
    """PASS, accepted or moved, from an outcome's words."""
    if outcome.startswith("PASS"):
        return "PASS"
    if outcome.startswith("Accepted"):
        return "accepted"
    if outcome.startswith("Moved"):
        return "moved"
    raise ValueError(f"unknown outcome {outcome!r}")


def tally(entries: Sequence[tuple[str, str | None]]) -> str:
    """'2 PASS, 1 FAIL (F-1)' from (status, item) pairs, statuses in the order of ORDER."""
    items: dict[str, list[str]] = {}
    count: Counter[str] = Counter()
    for status, item in entries:
        if status not in ORDER:
            raise ValueError(f"unknown status {status!r}")
        count[status] += 1
        if item:
            items.setdefault(status, []).append(item)
    parts = []
    for status in (s for s in ORDER if count[s]):
        ids = items.get(status)
        parts.append(f"{count[status]} {status}" + (f" ({', '.join(ids)})" if ids else ""))
    return ", ".join(parts)


def after_recheck(criteria: Sequence[Criterion], found: dict[str, str]) -> list[tuple[str, str | None]]:
    """Each criterion's result once the re-check and the Product Owner's acceptance are applied."""
    out: list[tuple[str, str | None]] = []
    for c in criteria:
        if c.status == "PASS":
            out.append(("PASS", None))
        else:
            item = c.item or ""
            if item not in found:
                raise ValueError(f"{c.story}: {c.status} has no outcome at the re-check")
            kind = outcome_kind(found[item])
            out.append((kind, None if kind == "PASS" else item))
    return out


# --- the pull requests ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str | None
    branch: str | None
    opened_by: str
    merged_at: str
    authors: tuple[str, ...]


@dataclass
class Group:
    label: str
    where: str
    numbers: list[int] = field(default_factory=list)


def load_prs(data: dict[str, Any]) -> list[PullRequest]:
    return sorted(
        (
            PullRequest(
                number=int(p["number"]),
                title=p["title"],
                branch=p["branch"],
                opened_by=str(p["opened_by"]),
                merged_at=str(p["merged_at"]),
                authors=tuple(p["commit_authors"]),
            )
            for p in data["pull_requests"]
        ),
        key=lambda p: p.number,
    )


def pr_refs(cell: str) -> tuple[set[int], set[str]]:
    """The pull request numbers ('#52, #75', '#33 to #46') and branch names (in backticks) a README cell lists."""
    numbers: set[int] = set()
    for m in _PR_RE.finditer(cell):
        low = int(m.group(1))
        high = int(m.group(2)) if m.group(2) else low
        numbers.update(range(low, high + 1))
    return numbers, set(_BRANCH_RE.findall(cell))


UNLISTED = "Not in the README's status tables"
ORDER = ("PASS", "FAIL", "BLOCKED", "accepted", "moved")


def group_prs(prs: Sequence[PullRequest], readme: str) -> list[Group]:
    """Groups the pull requests by the README row (Sprint 2 table first, then Sprint 1's) that lists each one, by
    number or by branch. Groups are ordered by their lowest pull request number."""
    rows: list[tuple[str, str, set[int], set[str]]] = []
    for heading, where in (("## Sprint 2 status", "Sprint 2"), ("## Sprint 1 status", "Sprint 1")):
        for row in table(readme, heading):
            numbers, branches = pr_refs(row[3])
            rows.append((plain(row[0]), where, numbers, branches))
    groups: dict[tuple[str, str], Group] = {}
    for pr in prs:
        key = next(
            ((label, where) for label, where, nums, branches in rows if pr.number in nums or pr.branch in branches),
            (UNLISTED, "neither"),
        )
        groups.setdefault(key, Group(*key)).numbers.append(pr.number)
    return sorted(groups.values(), key=lambda g: min(g.numbers))


def story_prs(groups: Sequence[Group], story: str) -> list[int]:
    """The pull requests of every group whose label names the story."""
    return sorted(n for g in groups if story in _STORY_RE.findall(g.label) for n in g.numbers)


def pr_list(numbers: Sequence[int]) -> str:
    return ", ".join(f"#{n}" for n in numbers) if numbers else "none"


# --- CI --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CiRun:
    conclusion: str
    created: str
    jobs: dict[str, str]
    results: dict[str, Counter[str]]
    frontend_files: int
    frontend_tests: int
    total_coverage: str
    gates: list[list[str]]


def parse_ci(text: str) -> CiRun:
    jobs: dict[str, str] = {}
    results: dict[str, Counter[str]] = {}
    run: dict[str, str] = {}
    gates: list[list[str]] = []
    files = tests = -1
    coverage = ""
    for line in text.splitlines():
        if line.startswith("#") or "\t" not in line:
            continue
        job, body = line.split("\t", 1)
        if job == "run":
            key, value = body.split(" ", 1)
            run[key] = value
        elif job == "job":
            name, conclusion = body.rsplit(" ", 1)
            jobs[name] = conclusion
        elif _PROGRESS_RE.match(body):
            results.setdefault(job, Counter()).update(body.split()[0])
        elif m := re.match(r"Test Files\s+(\d+) passed", body):
            files = int(m.group(1))
        elif m := re.match(r"Tests\s+(\d+) passed", body):
            tests = int(m.group(1))
        elif m := re.match(r"Required test coverage of [\d.]+% reached\. Total coverage: ([\d.]+)%", body):
            coverage = m.group(1)
        elif m := re.match(r"(app/\S+)\s+([\d.]+)%\s+\((\d+) of (\d+) statements, gate (\d+)%\)", body):
            gates.append(list(m.groups()))
    if not jobs or files < 0 or tests < 0 or not coverage or "backend" not in results:
        raise ValueError("the CI record lacks its jobs, the frontend summary, the coverage or the backend tests")
    return CiRun(run.get("conclusion", ""), run.get("created", ""), jobs, results, files, tests, coverage, gates)


# --- writing ---------------------------------------------------------------------------------------------------------


def grouped_longtable(
    headers: Sequence[str],
    groups: Sequence[tuple[str, Sequence[Sequence[object]]]],
    *,
    caption: str,
    source: Sequence[str],
    label: str,
    colspec: str,
) -> str:
    """A booktabs longtable whose rows come in titled groups, in the shared tables' style (gen_helpers.table_tex)."""
    n = len(headers)
    head = " & ".join(rf"\textbf{{{gh.latex_escape(h)}}}" for h in headers) + r" \\"
    short = gh.latex_escape(caption)
    out = [
        f"% Generated by docs/submission/tools/{GENERATOR} from {', '.join(source)}. Do not edit by hand; "
        "rebuild instead.",
        rf"\begin{{longtable}}{{{colspec}}}",
        rf"\caption[{short}]{{{short} {gh.source_note(source)}}}\label{{{label}}}\\",
        r"\toprule",
        head,
        r"\midrule",
        r"\endfirsthead",
        rf"\multicolumn{{{n}}}{{l}}{{\small\itshape (continued)}}\\",
        r"\toprule",
        head,
        r"\midrule",
        r"\endhead",
        r"\bottomrule",
        r"\endfoot",
    ]
    for i, (title, rows) in enumerate(groups):
        if i:
            out.append(r"\addlinespace")
        width = r">{\raggedright\arraybackslash}p{0.95\linewidth}"
        out.append(rf"\multicolumn{{{n}}}{{{width}}}{{\textbf{{{cell(title)}}}}} \\*")
        for row in rows:
            if len(row) != n:
                raise ValueError(f"a row of {label} has {len(row)} cells, not {n}")
            out.append(" & ".join(cell(c) for c in row) + r" \\")
    out.append(r"\end{longtable}")
    return "\n".join(out) + "\n"


@dataclass(frozen=True)
class Inputs:
    """Everything the chapter is generated from."""

    backlog: stories.Backlog
    final: stories.Backlog
    check: str
    demo: str
    readme: str
    merged: list[int]
    tag_sha: str
    tag_time: str
    prs: dict[str, Any]
    ci: str
    plan: dict[str, Any]
    tag: str = TAG


def load_inputs(root: Path, tag: str = TAG, previous: str = PREVIOUS) -> Inputs:
    sha, when = tag_commit(root, tag)
    return Inputs(
        backlog=stories.load(tag, str(root)),
        final=stories.load(None, str(root)),
        check=show(root, tag, CHECK),
        demo=show(root, tag, DEMO),
        readme=show(root, tag, README),
        merged=merged_pr_numbers(root, previous, tag),
        tag_sha=sha,
        tag_time=when,
        prs=json.loads((root / PRS).read_text(encoding="utf-8")),
        ci=(root / CI).read_text(encoding="utf-8"),
        plan=yaml.safe_load((root / PLAN).read_text(encoding="utf-8")),
        tag=tag,
    )


def at(path: str, tag: str) -> str:
    return f"{tag}:{path}"


def plan_rows(
    plan: dict[str, Any], prs: Sequence[PullRequest], first_sprint_pr: int, review: Review
) -> list[list[str]]:
    rows = []
    for p in plan["plans"]:
        dates = f"{gh.format_date(p['start'])} to {gh.format_date(p['end'])}"
        rows.append(
            [
                p["name"],
                dates,
                gh.format_date(p["review"]) if p["review"] else "not given",
                gh.format_number(p["points"]) if p["points"] is not None else "not given",
            ]
        )
    sprint_prs = [p for p in prs if p.number >= first_sprint_pr]
    rows.append(
        [
            "What happened (git and the review check)",
            f"{gh.format_date(sprint_prs[0].merged_at)} to {gh.format_date(sprint_prs[-1].merged_at)}",
            f"review check {review.dates[0]}",
            gh.Raw(r"Table~\ref{02s2:tab:status}"),
        ]
    )
    return rows


def generate(out: Path, inputs: Inputs) -> list[Path]:
    """Writes every generated file of the chapter and returns their paths."""
    tag = inputs.tag
    review = parse_review(inputs.check)
    prs = load_prs(inputs.prs)
    numbers = [p.number for p in prs]
    if numbers != inputs.merged:
        raise ValueError(f"{PRS} lists {numbers}, but git has the merges {inputs.merged}")
    groups = group_prs(prs, inputs.readme)
    ci = parse_ci(inputs.ci)
    plan = inputs.plan
    planned = [s for s in inputs.backlog if s.sprint == SPRINT]
    final = {s.id: s for s in inputs.final}
    by_number = {p.number: p for p in prs}
    sprint_two = [g for g in groups if g.where == "Sprint 2"]
    first_sprint_pr = min(min(g.numbers) for g in sprint_two)
    s2_prs = [p for p in prs if p.number >= first_sprint_pr]
    carried = [p for p in prs if p.number < first_sprint_pr]
    src_check, src_demo, src_readme = at(CHECK, tag), at(DEMO, tag), at(README, tag)
    src_stories = at(stories.STORIES_PATH, tag)
    written: list[Path] = []

    def put(name: str, text: str) -> None:
        written.append(gh.write_text(out / f"{name}.tex", text))

    # Planned against delivered: dates, review and points.
    put(
        "plan",
        gh.table_tex(
            ["Source", "Sprint dates", "Review", "Points"],
            plan_rows(plan, prs, first_sprint_pr, review),
            caption="Sprint 2 as each plan dated it, and as it happened.",
            source=[PLAN, PRS, src_check],
            label="02s2:tab:plan",
            generator=GENERATOR,
            colspec="L{0.30\\linewidth} L{0.30\\linewidth} L{0.18\\linewidth} r",
        ),
    )

    # The planned stories.
    put(
        "stories",
        gh.table_tex(
            ["Story", "Title", "Requirements", "Priority", "Points", "Planned owner"],
            [
                [
                    gh.Raw(rf"\story{{{s.id}}}"),
                    cell(s.title),
                    gh.Raw(", ".join(rf"\req{{{r}}}" for r in s.req)),
                    s.priority,
                    gh.format_number(s.points),
                    plan["owners"].get(s.id, "not named"),
                ]
                for s in planned
            ],
            caption="The stories planned for Sprint 2, with their points and planned owners.",
            source=[src_stories, PLAN],
            label="02s2:tab:stories",
            generator=GENERATOR,
            colspec="l L{0.26\\linewidth} L{0.17\\linewidth} l r L{0.20\\linewidth}",
        ),
    )

    # Each story's pull requests and status.
    status_rows = []
    for s in planned:
        mine = [c for c in review.criteria if c.story == s.id]
        status_rows.append(
            [
                gh.Raw(rf"\story{{{s.id}}}"),
                pr_list(story_prs(groups, s.id)),
                tally([(c.status, c.item) for c in mine]),
                tally(after_recheck(mine, review.outcomes)),
                final[s.id].status or "not listed",
            ]
        )
    put(
        "status",
        gh.table_tex(
            ["Story", "Pull requests", "First check", "After the re-check", "Final status"],
            status_rows,
            caption="Each planned story: its pull requests, its acceptance criteria at the first review check and "
            "after the re-check, and its final status in the Sprint 6 release check.",
            source=[src_readme, src_check, stories.STATUS_PATH],
            label="02s2:tab:status",
            generator=GENERATOR,
            colspec="l L{0.17\\linewidth} L{0.23\\linewidth} L{0.23\\linewidth} L{0.17\\linewidth}",
        ),
    )

    # The story fronts, verbatim.
    fronts = [
        f"% Generated by docs/submission/tools/{GENERATOR} from {src_stories}. Do not edit by hand; rebuild instead.",
        r"\begin{itemize}[itemsep=1pt]",
        *(rf"\item \story{{{s.id}}} {cell(s.title)}: \emph{{{cell(s.front)}}}" for s in planned),
        r"\end{itemize}",
    ]
    put("fronts", "\n".join(fronts) + "\n")

    # Every pull request, grouped.
    put(
        "prs",
        grouped_longtable(
            ["PR", "Title", "Commit authors", "Merged"],
            [
                (
                    f"{g.label} (README, {g.where} table)" if g.where != "neither" else g.label,
                    [
                        [
                            f"#{n}",
                            by_number[n].title or "(title withheld: names a tool)",
                            ", ".join(by_number[n].authors),
                            gh.format_date(by_number[n].merged_at),
                        ]
                        for n in g.numbers
                    ],
                )
                for g in groups
            ],
            caption="Every pull request merged between tags sprint-1 and sprint-2, grouped by the row of the "
            "README's status tables that lists it. Merge dates are in UTC.",
            source=[PRS, src_readme],
            label="02s2:tab:prs",
            colspec="r L{0.46\\linewidth} L{0.20\\linewidth} l",
        ),
    )

    # The review check.
    put(
        "review",
        gh.table_tex(
            ["Check", "PASS", "FAIL", "BLOCKED", "Moved (D-61)"],
            review.summary,
            caption="The first Sprint 2 review check, by group of checks.",
            source=[src_check],
            label="02s2:tab:review",
            generator=GENERATOR,
            colspec="L{0.50\\linewidth} r r r r",
        ),
    )
    put(
        "failures",
        gh.table_tex(
            ["ID", "Failure at the first check", "Suggested owner", "Outcome at the re-check"],
            [[f[0], cell(f[1]), cell(f[2]), cell(review.outcomes.get(f[0], "not recorded"))] for f in review.failures],
            caption="The failures (F) and blocked items (B) of the first check, and how each ended.",
            source=[src_check],
            label="02s2:tab:failures",
            generator=GENERATOR,
            long=True,
            colspec="l L{0.36\\linewidth} L{0.18\\linewidth} L{0.30\\linewidth}",
        ),
    )
    put(
        "done-lines",
        gh.table_tex(
            ["Task", "Done-line", "Result"],
            [[cell(c) for c in row] for row in review.done_lines],
            caption="The sprint's planned tasks without points, against their done-lines, at the first check.",
            source=[src_check],
            label="02s2:tab:done-lines",
            generator=GENERATOR,
            colspec="L{0.18\\linewidth} L{0.45\\linewidth} L{0.25\\linewidth}",
        ),
    )
    put(
        "live",
        gh.table_tex(
            ["Live check or drill", "Result"],
            review.live,
            caption="The live demo checks (C3) and the drills (C4) of the first check.",
            source=[src_check],
            label="02s2:tab:live",
            generator=GENERATOR,
            colspec="L{0.70\\linewidth} l",
        ),
    )

    # The demo's running order.
    put(
        "demo",
        gh.table_tex(
            ["Time", "Who", "What they show"],
            [[cell(plain(r[0])), cell(plain(r[1])), cell(plain(r[2]))] for r in table(inputs.demo, "## Running order")],
            caption="The running order of the Sprint 2 review demo.",
            source=[src_demo],
            label="02s2:tab:demo",
            generator=GENERATOR,
            long=True,
            colspec="l L{0.20\\linewidth} L{0.58\\linewidth}",
        ),
    )

    # CI at the tag.
    def tests(job: str) -> str:
        c = ci.results.get(job, Counter())
        text = f"{gh.format_number(c['.'])} passed"
        return text + (f", {gh.format_number(c['s'])} skipped" if c["s"] else "")

    ci_rows = []
    for job, conclusion in ci.jobs.items():
        if job in ci.results:
            what = tests(job)
        elif job == "frontend":
            what = f"{gh.format_number(ci.frontend_tests)} passed in {gh.format_number(ci.frontend_files)} files"
        else:
            what = "no test count in its log"
        ci_rows.append([job, conclusion, what])
    put(
        "ci",
        gh.table_tex(
            ["Job", "Result", "Tests"],
            ci_rows,
            caption="The CI run on the commit of tag sprint-2, by job.",
            source=[CI],
            label="02s2:tab:ci",
            generator=GENERATOR,
            colspec="l l L{0.50\\linewidth}",
        ),
    )
    put(
        "gates",
        gh.table_tex(
            ["Module", "Coverage", "Statements covered", "Gate"],
            [
                [
                    g[0],
                    gh.Raw(gh.format_percent(float(g[1]), ratio=False)),
                    f"{gh.format_number(int(g[2]))} of {gh.format_number(int(g[3]))}",
                    gh.Raw(rf"{g[4]}\,\%"),
                ]
                for g in ci.gates
            ],
            caption="Backend coverage by module, against its gate, in the same CI run.",
            source=[CI],
            label="02s2:tab:gates",
            generator=GENERATOR,
            long=True,
            colspec="l r r r",
        ),
    )

    # Numbers for sentences.
    met = Counter(final[s.id].status or "not listed" for s in planned)
    req_union = sorted({r for s in planned for r in s.req}, key=_req_key)
    lab6 = sorted(plan["lab6_requirements"], key=_req_key)
    points = sum(s.points for s in planned)
    plan_points = {p["points"] for p in plan["plans"] if p["points"] is not None}
    authors = {a for p in s2_prs for a in p.authors}
    opened = Counter(p.opened_by for p in prs)
    account, opened_count = opened.most_common(1)[0]
    backend = ci.results["backend"]
    values: dict[str, object] = {
        "02s2-tag-sha": inputs.tag_sha,
        "02s2-tag-date": gh.format_date(inputs.tag_time[:10]),
        "02s2-pr-count": len(prs),
        "02s2-pr-first": f"#{prs[0].number}",
        "02s2-pr-last": f"#{prs[-1].number}",
        "02s2-first-merge": gh.format_date(prs[0].merged_at),
        "02s2-last-merge": gh.format_date(prs[-1].merged_at),
        "02s2-s2-count": len(s2_prs),
        "02s2-s2-first": f"#{s2_prs[0].number}",
        "02s2-s2-first-merge": gh.format_date(s2_prs[0].merged_at),
        "02s2-carried-count": len(carried),
        "02s2-carried-last": f"#{carried[-1].number}" if carried else "none",
        "02s2-group-count": len(groups),
        "02s2-s2-authors": len(authors),
        "02s2-opened-account": account,
        "02s2-opened-count": opened_count,
        "02s2-story-count": len(planned),
        "02s2-points": points,
        "02s2-points-agree": "the same total" if plan_points == {points} else "a different total",
        "02s2-met": met.get("met", 0),
        "02s2-not-met": len(planned) - met.get("met", 0),
        "02s2-req-count": len(req_union),
        "02s2-req-list": gh.Raw(", ".join(rf"\req{{{r}}}" for r in req_union)),
        "02s2-lab6-count": len(lab6),
        "02s2-req-agree": "the same requirements" if req_union == lab6 else "different requirements",
        "02s2-goal": plan["goal"].strip(),
        "02s2-planned-demo": plan["planned_demo"].strip(),
        "02s2-planned-drill": plan["planned_drill"].strip(),
        "02s2-planned-drill-v2": plan["planned_drill_v2"].strip(),
        "02s2-checker": review.checkers[0],
        "02s2-check-date": review.dates[0],
        "02s2-recheck-date": review.dates[-1],
        "02s2-check-commit": review.commits[0],
        "02s2-recheck-commit": review.commits[-1],
        "02s2-first-verdict": review.first_verdict,
        "02s2-final-verdict": review.final_verdict,
        "02s2-criteria-count": len(review.criteria),
        "02s2-ci-created": gh.format_datetime(ci.created),
        "02s2-ci-conclusion": ci.conclusion,
        "02s2-ci-jobs": len(ci.jobs),
        "02s2-backend-passed": backend["."],
        "02s2-backend-failed": backend["F"] + backend["E"],
        "02s2-coverage": gh.Raw(gh.format_percent(float(ci.total_coverage), 2, ratio=False)),
        "02s2-frontend-tests": ci.frontend_tests,
        "02s2-frontend-files": ci.frontend_files,
    }
    written.append(
        gh.write_values(
            out / "values.tex",
            values,
            source=[src_stories, stories.STATUS_PATH, src_check, src_demo, src_readme, PRS, CI, PLAN],
            generator=GENERATOR,
        )
    )
    return written


def _req_key(req: str) -> tuple[int, int]:
    kind, number = req.split("-")
    return ({"FR": 0, "NFR": 1, "DR": 2}[kind], int(number))


def main(argv: Sequence[str] | None = None, loader: Callable[..., Inputs] = load_inputs) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    parser.add_argument("--root", type=Path, default=stories.repo_root(), help="the repository")
    parser.add_argument("--tag", default=TAG, help="the sprint's tag")
    parser.add_argument("--previous", default=PREVIOUS, help="the previous sprint's tag")
    args = parser.parse_args(argv)
    for path in generate(args.out, loader(args.root, args.tag, args.previous)):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
