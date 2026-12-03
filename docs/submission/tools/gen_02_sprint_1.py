"""The Sprint 1 chapter's generator (DOC-02, Sprint 1).

It writes every table and number of docs/submission/02-sprint-1/body.tex into docs/submission/02-sprint-1/generated/,
from these sources (nothing is typed by hand):

- git: the pull-request merges up to tag sprint-1, their commit authors, the tag and the first commit;
- docs/submission/02-sprint-1/source/pull-requests.json: titles, who opened each pull request, merge times (gh);
- docs/submission/02-sprint-1/source/ci-run-41858907269.json and ci-log-lines.txt: the CI run on the tag (gh);
- docs/submission/02-sprint-1/source/facts.yaml: the sprint plan, the re-plan, the Lab 6 list and name spellings;
- backlog/stories.yaml at tag sprint-1 (planned stories) and docs/reviews/sprint-6-check.md (final status);
- docs/sprint-1-kickoff.md and backend/app at tag sprint-1 (the plan in the repository, stage time limits);
- docs/reviews/sprint-1-check.md, sprint-1-verification.md and sprint-1-demo.md (the review);
- README.md (the project status table).

Run: python docs/submission/tools/gen_02_sprint_1.py [--out DIR]
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import gen_helpers as gh
import stories
from gen_helpers import Raw

GENERATOR = "gen_02_sprint_1.py"
TAG = "sprint-1"
DOC = "docs/submission/02-sprint-1"
DEFAULT_OUT = stories.repo_root() / DOC / "generated"
P = "02s1"  # the prefix of every label and value name in this chapter

PRS_JSON = f"{DOC}/source/pull-requests.json"
CI_JSON = f"{DOC}/source/ci-run-41858907269.json"
CI_LINES = f"{DOC}/source/ci-log-lines.txt"
FACTS = f"{DOC}/source/facts.yaml"
CHECK_MD = "docs/reviews/sprint-1-check.md"
VERIFY_MD = "docs/reviews/sprint-1-verification.md"
DEMO_MD = "docs/reviews/sprint-1-demo.md"
KICKOFF_MD = "docs/sprint-1-kickoff.md"
README_MD = "README.md"
COMMON_PY = "backend/app/contracts/common.py"
GIT_SRC = f"git log {TAG}"

WITHHELD = "(title withheld: names a tool)"
NAMES_COMMIT = f"% names-commit: {TAG}\n"
# A contract field spelt the American way, and the Mermaid text that draws it (see drawn()).
CODE_SPELLINGS = {"normalized": "normali#122;ed"}  # codespell:ignore
STAGE_FOLDERS = {"match": "entities"}  # every other stage's folder has the stage's own name
GROUP_NAMES = {
    "ML-0": "ML-0: labelling tools and the matching evaluation (no story)",
    "FE-0": "FE-0: the frontend import (no story)",
    "FE-4": "FE-4: the frontend quality gate (no story)",
    "none": "No story: repository, CI and documentation",
}
_PR_SUBJECT = re.compile(r"^Merge pull request #(\d+) from ")
_STORY_IN_BRANCH = re.compile(r"(US-\d+)")
_STORY_TITLE = re.compile(r"^(US-\d+): ")
_CRED_URL = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@[^\s\"']+")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")


# --- reading -------------------------------------------------------------------------------------------------


def git(args: Sequence[str], root: Path) -> str:
    """Runs git in the repository and returns its output (UTF-8)."""
    out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    return out.stdout.decode("utf-8")


def read(path: str, root: Path) -> str:
    return (root / path).read_text(encoding="utf-8")


def clean_md(text: str) -> str:
    """Markdown cell text as plain text: no bold, no code marks, links reduced to their words."""
    return _LINK.sub(r"\1", text).replace("**", "").replace("`", "").strip()


def redact_credentials(text: str) -> str:
    """A database address with a user name and password in it is left out of the chapter."""
    return _CRED_URL.sub("(a database address, left out)", text)


def md_tables(text: str) -> list[list[dict[str, str]]]:
    """Every Markdown table in the text, each a list of rows keyed by the header cells."""
    found: list[list[dict[str, str]]] = []
    header: list[str] | None = None
    rows: list[dict[str, str]] = []
    for line in [*text.splitlines(), ""]:
        if line.startswith("|"):
            cells = stories._split_row(line)
            if header is None:
                header = cells
            elif not all(set(c) <= {"-", ":"} for c in cells):
                rows.append(dict(zip(header, cells, strict=True)))
            continue
        if header is not None:
            found.append(rows)
        header, rows = None, []
    return found


def find_table(text: str, headers: Sequence[str]) -> list[dict[str, str]]:
    """The first table whose header row is exactly `headers`. Raises ValueError when there is none."""
    for table in md_tables(text):
        if table and list(table[0]) == list(headers):
            return table
    raise ValueError(f"no table with the columns {list(headers)}")


def must_match(pattern: str, text: str, what: str) -> re.Match[str]:
    m = re.search(pattern, text, re.MULTILINE)
    if m is None:
        raise ValueError(f"{what}: the pattern {pattern!r} was not found")
    return m


def long_date(text: str) -> str:
    """'4 November 2026' as the repository writes dates: 4 Nov 2026."""
    return gh.format_date(datetime.strptime(text, "%d %B %Y").date())


# --- git and pull requests -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Merge:
    number: int
    sha: str
    parents: tuple[str, ...]
    date: str


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    opened_by: str
    merged_at: str
    branch: str | None
    group: str
    authors: tuple[str, ...]


def tag_merges(root: Path, tag: str = TAG) -> list[Merge]:
    """The pull-request merges on main up to the tag, oldest first."""
    out = git(["log", "--merges", "--first-parent", "--reverse", "--format=%H%x09%P%x09%aI%x09%s", tag], root)
    merges: list[Merge] = []
    for line in out.splitlines():
        sha, parents, date, subject = line.split("\t", 3)
        m = _PR_SUBJECT.match(subject)
        if m:
            merges.append(Merge(int(m.group(1)), sha, tuple(parents.split()), date))
    return merges


def merge_of(sha: str, number: int, root: Path) -> Merge:
    """A merge commit read by its hash (for pull requests merged after the tag)."""
    out = git(["log", "-1", "--format=%P%x09%aI", sha], root).strip()
    parents, date = out.split("\t")
    return Merge(number, sha, tuple(parents.split()), date)


def display(name: str, names: dict[str, str]) -> str:
    """A git or GitHub name as the team writes it. Raises ValueError for a name the facts file does not map."""
    if name not in names:
        raise ValueError(f"{name!r} is not in the name map of {FACTS}")
    return names[name]


def commit_authors(merge: Merge, names: dict[str, str], root: Path) -> tuple[str, ...]:
    """The members whose commits a pull request merged, in the order they first committed."""
    out = git(["log", "--no-merges", "--reverse", "--format=%aN", f"{merge.parents[0]}..{merge.parents[1]}"], root)
    return tuple(dict.fromkeys(display(n, names) for n in out.splitlines() if n))


def group_of(branch: str | None, title: str | None) -> str:
    """The story (or the no-story work prefix of D-04) a pull request belongs to: the story in its branch name, else
    a "US-xx: " prefix on its title (D-04's commit prefix), else the work prefix in its branch name."""
    if branch is None:
        return "none"
    m = _STORY_IN_BRANCH.search(branch) or _STORY_TITLE.match(title or "")
    if m:
        return m.group(1)
    if "ML-0" in branch:
        return "ML-0"
    if "FE-import" in branch:
        return "FE-0"
    if "FE-4" in branch:
        return "FE-4"
    return "none"


def pull_request(raw: dict[str, Any], merge: Merge, names: dict[str, str], root: Path) -> PullRequest:
    if raw["mergeCommit"] != merge.sha:
        raise ValueError(f"PR #{merge.number}: {PRS_JSON} names merge {raw['mergeCommit']}, git has {merge.sha}")
    return PullRequest(
        number=merge.number,
        title=WITHHELD if raw.get("titleWithheld") else str(raw["title"]),
        opened_by=display(str(raw["author"]), names),
        merged_at=str(raw["mergedAt"]),
        branch=raw.get("headRefName"),
        group=group_of(raw.get("headRefName"), raw.get("title")),
        authors=commit_authors(merge, names, root),
    )


def group_order(groups: Iterable[str], planned: Sequence[str]) -> list[str]:
    """Planned stories in backlog order, then other stories by number, then ML-0, FE-0, FE-4 and no story."""
    present = set(groups)
    others = sorted((g for g in present if g.startswith("US-") and g not in planned), key=lambda g: int(g[3:]))
    tail = [g for g in GROUP_NAMES if g in present]
    return [g for g in planned if g in present] + others + tail


def group_label(group: str, backlog: stories.Backlog) -> object:
    if group in GROUP_NAMES:
        return GROUP_NAMES[group]
    return Raw(rf"\story{{{group}}} {gh.latex_escape(backlog.get(group).title)}")


# --- tables ----------------------------------------------------------------------------------------------------


def pr_rows(prs: Sequence[PullRequest], backlog: stories.Backlog, planned: Sequence[str]) -> list[list[object]]:
    """One row per pull request, grouped; the group's name only on its first row."""
    rows: list[list[object]] = []
    for group in group_order((p.group for p in prs), planned):
        for i, pr in enumerate(p for p in prs if p.group == group):
            rows.append(
                [
                    group_label(group, backlog) if i == 0 else "",
                    f"#{pr.number}",
                    pr.title,
                    pr.opened_by,
                    ", ".join(pr.authors),
                    gh.format_date(pr.merged_at),
                ]
            )
    return rows


def result_states(result: str) -> tuple[str, str]:
    """A review row's result at first and after the re-check: 'PARTIAL, then PASS on re-check' gives both."""
    text = clean_md(result)
    if ", then " in text:
        first, after = text.split(", then ", 1)
        return first, after.removesuffix(" on re-check")
    return text, text


def review_rows(table: Sequence[dict[str, str]], key: str) -> list[list[object]]:
    return [
        [clean_md(r[key]), clean_md(r["Row"]), *result_states(r["Result"]), clean_md(r["Owner"]) or "-"] for r in table
    ]


def acceptance_counts(table: Sequence[dict[str, str]]) -> dict[str, dict[str, list[str]]]:
    """Per story, the criterion numbers under each result of the verification's acceptance table."""
    out: dict[str, dict[str, list[str]]] = {}
    for row in table:
        m = must_match(r"^(US-\d+)\.(\d+)\b", row["Criterion"], "acceptance criterion")
        result = clean_md(row["Result"])
        out.setdefault(m.group(1), {}).setdefault(result, []).append(f"{m.group(1)}.{m.group(2)}")
    return out


def stage_limits(common_py: str) -> tuple[dict[str, float], float]:
    """STAGE_TIME_LIMITS_S and SEARCH_TIME_LIMIT_S from backend/app/contracts/common.py."""
    limits: dict[str, float] = {}
    search: float | None = None
    for node in ast.parse(common_py).body:
        if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name) or node.value is None:
            continue
        if node.target.id == "STAGE_TIME_LIMITS_S" and isinstance(node.value, ast.Dict):
            for k, v in zip(node.value.keys, node.value.values, strict=True):
                limits[ast.unparse(cast(ast.expr, k)).split(".")[-1].lower()] = ast.literal_eval(v)
        elif node.target.id == "SEARCH_TIME_LIMIT_S":
            search = ast.literal_eval(node.value)
    if not limits or search is None:
        raise ValueError("STAGE_TIME_LIMITS_S or SEARCH_TIME_LIMIT_S not found")
    return limits, search


def stage_kind(stage_py: str) -> str:
    """'stub' when the stage module's first line says it is a stub, else 'real'."""
    return "stub" if " stub (" in stage_py.splitlines()[0] else "real"


def ci_numbers(lines_text: str) -> dict[str, str]:
    """The counts the CI logs printed, from the saved log lines."""
    t = lines_text
    total = must_match(r"^backend\tTests[^\t]*\t\S+ TOTAL\s+(\d+)\s+(\d+)\s+\d+%", t, "coverage total")
    cov = must_match(r"Required test coverage of ([\d.]+)% reached\. Total coverage: ([\d.]+)%", t, "coverage")
    files = must_match(r"Test Files\s+(\d+) passed \((\d+)\)", t, "frontend test files")
    tests = must_match(r"^frontend\t[^\t]*\t\S+\s+Tests\s+(\d+) passed \((\d+)\)", t, "frontend tests")
    return {
        "backend-mypy-files": must_match(r"^backend\tTypes\t\S+ Success: no issues found in (\d+)", t, "mypy").group(1),
        "backend-statements": total.group(1),
        "backend-missed": total.group(2),
        "backend-gate": cov.group(1),
        "backend-coverage": cov.group(2),
        "schemas": must_match(r"^backend\t[^\t]*\t\S+ wrote (\d+) schemas and (\d+) examples", t, "export").group(1),
        "examples": must_match(r"wrote \d+ schemas and (\d+) examples", t, "export").group(1),
        "frontend-files": files.group(1),
        "frontend-tests": tests.group(1),
        "ml-tests": must_match(r"^ml\tTests\t\S+ (\d+) passed in", t, "ml tests").group(1),
        "ml-mypy-files": must_match(r"^ml\tTypes\t\S+ Success: no issues found in (\d+)", t, "ml mypy").group(1),
    }


# Set-up and clean-up steps, left out of the CI table (the frontend's "Run if" step only checks package.json exists).
SKIP_STEP = (
    "Set up job",
    "Post ",
    "Complete job",
    "Run actions/",
    "Initialize containers",
    "Stop containers",
    "Run if ",
)


def ci_job_rows(run: dict[str, Any]) -> list[list[object]]:
    rows: list[list[object]] = []
    for job in run["jobs"]:
        steps = [s["name"] for s in job["steps"] if not s["name"].startswith(SKIP_STEP)]
        rows.append([job["name"], "; ".join(steps), job["conclusion"]])
    return rows


# --- class diagrams of the contracts ---------------------------------------------------------------------------

# Each contract diagram: its file name, a title comment, and the modules of backend/app/contracts/ it shows. From
# common.py only the named classes are shown (it also holds the base class and enums).
CONTRACT_DIAGRAMS: dict[str, tuple[str, list[str]]] = {
    "contracts-intake": ("Intake", ["intake", "common:Money"]),
    "contracts-criteria": ("Criteria and the rubric", ["criteria", "rubric"]),
    "contracts-interview": ("The interview", ["interview"]),
    "contracts-pipeline": ("The search request and result", ["pipeline", "common:StageReport"]),
    "contracts-research": ("Research", ["research"]),
    "contracts-claims": ("Extraction", ["claims"]),
    "contracts-entities": ("Matching", ["entities"]),
    "contracts-verify": ("Verification", ["verify"]),
    "contracts-enrich-explain": ("Enrichment and explanations", ["enrich", "explain"]),
    "contracts-decide": ("Deciding", ["decide"]),
    "contracts-commerce": ("Prices", ["commerce"]),
}


@dataclass(frozen=True)
class ContractClass:
    module: str
    name: str
    fields: tuple[tuple[str, str, tuple[str, ...]], ...]  # (field, type as shown, class names the type mentions)


def type_text(node: ast.expr) -> str:
    """A field's type in a form Mermaid prints: list~Claim~, a | b, Literal values joined by /."""
    if isinstance(node, ast.Subscript):
        base = type_text(node.value)
        args = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        if base == "Literal":
            return "/".join(str(cast(ast.Constant, a).value) for a in args)
        return f"{base}~{' to '.join(type_text(a) for a in args)}~"
    if isinstance(node, ast.BinOp):
        return f"{type_text(node.left)} | {type_text(node.right)}"
    if isinstance(node, ast.Attribute):
        return node.attr
    return ast.unparse(node)


def contract_classes(module: str, source: str, only: Sequence[str] = ()) -> list[ContractClass]:
    """The Contract classes of one contracts module, with their annotated fields, in file order."""
    out: list[ContractClass] = []
    for node in ast.parse(source).body:
        if not isinstance(node, ast.ClassDef) or "Contract" not in [ast.unparse(b) for b in node.bases]:
            continue
        if only and node.name not in only:
            continue
        fields = tuple(
            (
                f.target.id,
                type_text(f.annotation),
                tuple(n.id for n in ast.walk(f.annotation) if isinstance(n, ast.Name)),
            )
            for f in node.body
            if isinstance(f, ast.AnnAssign) and isinstance(f.target, ast.Name)
        )
        out.append(ContractClass(module, node.name, fields))
    return out


def drawn(name: str) -> str:
    """A field name as Mermaid text. A code name with American spelling is written with a Mermaid character code, so
    the picture shows it unchanged and the spelling check does not flag it. The body names it in a code
    macro, so the name check still covers it."""
    return CODE_SPELLINGS.get(name, name)


def contract_mmd(title: str, classes: Sequence[ContractClass]) -> str:
    """A Mermaid class diagram: one namespace per module, every field, and an arrow for each field whose type is
    another class in the same diagram."""
    names = sorted(({c.name for c in classes} | {f[0] for c in classes for f in c.fields}) - set(CODE_SPELLINGS))
    lines = [
        f"%% {title}: the contracts in backend/app/contracts/ at tag {TAG}, written by {GENERATOR}.",
        f"%% names-commit: {TAG}",
        *(f"%% names: {' '.join(names[i : i + 12])}" for i in range(0, len(names), 12)),
        "classDiagram",
        "  direction TB",
    ]
    for module in dict.fromkeys(c.module for c in classes):
        lines.append(f"  namespace {module} {{")
        for c in (c for c in classes if c.module == module):
            lines.append(f"    class {c.name} {{")
            lines += [f"      +{drawn(f[0])}: {f[1]}" for f in c.fields]
            lines.append("    }")
        lines.append("  }")
    known = {c.name for c in classes}
    for c in classes:
        for field, _, refs in c.fields:
            for ref in dict.fromkeys(r for r in refs if r in known and r != c.name):
                lines.append(f"  {c.name} --> {ref} : {field}")
    return "\n".join(lines) + "\n"


def contract_diagrams(contract_files: dict[str, str]) -> dict[str, str]:
    """Each contract diagram's Mermaid text, by file name."""
    out: dict[str, str] = {}
    for name, (title, modules) in CONTRACT_DIAGRAMS.items():
        classes: list[ContractClass] = []
        for entry in modules:
            module, _, only = entry.partition(":")
            classes += contract_classes(module, contract_files[module], [only] if only else [])
        out[name] = contract_mmd(title, classes)
    return out


CONTRACT_MODULES = sorted({e.partition(":")[0] for _, mods in CONTRACT_DIAGRAMS.values() for e in mods})


# --- the chapter -----------------------------------------------------------------------------------------------


@dataclass
class Inputs:
    """Everything the generator reads, so tests can pass their own."""

    root: Path
    facts: dict[str, Any]
    prs_json: dict[str, Any]
    ci_run: dict[str, Any]
    ci_lines: str
    check_md: str
    verify_md: str
    demo_md: str
    kickoff_md: str
    readme_md: str
    common_py: str
    stage_files: dict[str, str]
    contract_files: dict[str, str]
    planned: stories.Backlog
    final: stories.Backlog


def load_inputs(root: Path) -> Inputs:
    def show(path: str) -> str:
        return git(["show", f"{TAG}:{path}"], root)

    stage_names = ["intake", "criteria", "interview", "research", "extract", "match"]
    stage_names += ["verify", "enrich", "decide", "explain", "commerce"]
    return Inputs(
        root=root,
        facts=gh.read_data(root / FACTS),
        prs_json=gh.read_data(root / PRS_JSON),
        ci_run=gh.read_data(root / CI_JSON),
        ci_lines=read(CI_LINES, root),
        check_md=read(CHECK_MD, root),
        verify_md=read(VERIFY_MD, root),
        demo_md=read(DEMO_MD, root),
        kickoff_md=show(KICKOFF_MD),
        readme_md=read(README_MD, root),
        common_py=show(COMMON_PY),
        stage_files={s: show(f"backend/app/{STAGE_FOLDERS.get(s, s)}/stage.py") for s in stage_names},
        contract_files={m: show(f"backend/app/contracts/{m}.py") for m in CONTRACT_MODULES},
        planned=stories.load(TAG, str(root)),
        final=stories.load(None, str(root)),
    )


def generate(out: Path, inp: Inputs) -> list[Path]:
    root = inp.root
    names: dict[str, str] = inp.facts["names"]["map"]
    plan = inp.facts["sprint_plan"]
    planned = [s for s in inp.planned if s.sprint == 1]
    planned_ids = [s.id for s in planned]
    by_number = {int(p["number"]): p for p in inp.prs_json["pullRequests"]}
    merges = tag_merges(root)
    prs = [pull_request(by_number[m.number], m, names, root) for m in merges]
    merged_numbers = {m.number for m in merges}
    tag_date = git(["for-each-ref", f"refs/tags/{TAG}", "--format=%(taggerdate:iso-strict)"], root).strip()
    tag_commit = git(["rev-parse", "--short=7", f"{TAG}^{{commit}}"], root).strip()
    first_commit = git(["log", "--reverse", "--format=%aI", TAG], root).splitlines()[0]
    commit_names = [display(n, names) for n in git(["log", "--no-merges", "--format=%aN", TAG], root).splitlines()]
    after = [
        p
        for n, p in sorted(by_number.items())
        if p["state"] == "MERGED" and n not in merged_numbers and p["mergedAt"] > prs[-1].merged_at
    ]
    after_prs = [pull_request(p, merge_of(p["mergeCommit"], int(p["number"]), root), names, root) for p in after]
    closed = [n for n, p in sorted(by_number.items()) if p["state"] == "CLOSED"]
    sources_prs = [PRS_JSON, GIT_SRC, FACTS]
    written: list[Path] = []

    def table(name: str, headers: Sequence[str], rows: Sequence[Sequence[object]], **kw: Any) -> None:
        text = gh.table_tex(headers, rows, label=f"{P}:tab:{name}", generator=GENERATOR, **kw)
        written.append(gh.write_text(out / f"{name}.tex", NAMES_COMMIT + text))

    # Plan: the kickoff file at the tag, the sprint plan, the re-plan and the README.
    kick = must_match(
        r"^Sprint 1: (.+?) · (\d+) points · Scrum Master: (.+?) · Product Owner: (.+)$", inp.kickoff_md, "kickoff"
    )
    kick_review = must_match(r"^## Review on (.+?): ", inp.kickoff_md, "kickoff review").group(1)
    status_rows = find_table(inp.readme_md, ["Sprint", "Dates (2026)", "Theme", "State", "Review check"])
    readme = next(r for r in status_rows if r["Sprint"] == "1")
    v2 = inp.facts["plan_v2"]
    lab6 = inp.facts["lab6"]
    table(
        "dates",
        ["Source", "Sprint 1 dates", "Review"],
        [
            [Raw(rf"Sprint 1 kickoff (\src{{{KICKOFF_MD}}}, tag {TAG})"), kick.group(1), kick_review],
            [plan["from"], plan["planned_dates"], plan["review"]],
            [lab6["from"], lab6["planned_dates"], "-"],
            [v2["from"], v2["dates"], f"{v2['review']} (close-out {v2['close_out']})"],
            [
                Raw(rf"Project status table (\src{{{README_MD}}}, tag sprint-6)"),
                readme["Dates (2026)"],
                f"state: {readme['State']}",
            ],
            [
                "Git: first commit, first and last pull-request merge, and the tag",
                f"{gh.format_date(first_commit)}; {gh.format_date(prs[0].merged_at)} to "
                f"{gh.format_date(prs[-1].merged_at)}",
                f"tag made {gh.format_date(tag_date)}",
            ],
        ],
        caption="Sprint 1's dates in each source. They disagree because the sprint ran on past its planned end.",
        source=[KICKOFF_MD, FACTS, README_MD, GIT_SRC],
        colspec=r"L{0.42\linewidth} L{0.27\linewidth} L{0.21\linewidth}",
    )

    # Planned stories and tasks.
    table(
        "stories",
        ["Story", "Title", "Points", "Owner in the sprint plan", "Owner in the release check"],
        [
            [
                Raw(rf"\story{{{s.id}}}"),
                s.title,
                gh.format_number(s.points),
                plan["owners"][s.id],
                inp.final.get(s.id).owner,
            ]
            for s in planned
        ],
        caption="The stories planned for Sprint 1 (backlog at tag sprint-1), with their points and owners.",
        source=[stories.STORIES_PATH, FACTS, stories.STATUS_PATH],
        colspec=r"l L{0.3\linewidth} r L{0.22\linewidth} L{0.16\linewidth}",
    )
    fronts = "".join(rf"  \item[\story{{{s.id}}}] {gh.latex_escape(s.front)}" + "\n" for s in planned)
    written.append(
        gh.write_text(
            out / "story-texts.tex",
            NAMES_COMMIT
            + gh._header_comment(GENERATOR, stories.STORIES_PATH)
            + "\\begin{description}\n"
            + fronts
            + "\\end{description}\n",
        )
    )
    table(
        "tasks",
        ["Task", "Title", "Story", "Owner"],
        [
            [t["id"], t["title"], Raw(rf"\story{{{t['story']}}}") if t["story"] else "-", t["owner"]]
            for t in plan["tasks"]
        ],
        caption="The tasks the sprint plan gave Sprint 1.",
        source=FACTS,
        colspec=r"l L{0.45\linewidth} l L{0.25\linewidth}",
    )
    reqs = sorted({r for s in planned for r in s.req} | set(lab6["requirements"]))
    table(
        "requirements",
        ["Requirement", "In the Lab 6 list for Sprint 1", "Linked from the Sprint 1 stories"],
        [
            [
                Raw(rf"\req{{{r}}}"),
                "yes" if r in lab6["requirements"] else "no",
                Raw(", ".join(rf"\story{{{s.id}}}" for s in planned if r in s.req))
                if any(r in s.req for s in planned)
                else "-",
            ]
            for r in reqs
        ],
        caption="The requirements Sprint 1 worked on: the Lab 6 list and the stories' links (backlog at tag sprint-1).",
        source=[FACTS, stories.STORIES_PATH],
        colspec=r"l l l",
    )

    # Work merged.
    table(
        "prs",
        ["Story or work", "PR", "Title on GitHub", "Opened by", "Commit authors", "Merged"],
        pr_rows(prs, inp.planned, planned_ids),
        caption="Every pull request merged up to tag sprint-1, grouped by story or kind of work.",
        source=sources_prs,
        colspec=r"L{0.17\linewidth} l L{0.25\linewidth} L{0.1\linewidth} L{0.17\linewidth} l",
        long=True,
    )
    table(
        "prs-after",
        ["Story or work", "PR", "Title on GitHub", "Opened by", "Commit authors", "Merged"],
        pr_rows(after_prs, inp.planned, planned_ids),
        caption="The review's fix pull requests, merged on the day of the review check, after the tag's commit.",
        source=sources_prs,
        colspec=r"L{0.17\linewidth} l L{0.25\linewidth} L{0.1\linewidth} L{0.17\linewidth} l",
    )
    per_story = {s.id: sum(1 for p in prs if p.group == s.id) for s in planned}

    # The stages at the tag.
    limits, search_limit = stage_limits(inp.common_py)
    table(
        "stages",
        ["Stage", "Folder", "At the tag", "Time limit (s)"],
        [
            [
                s,
                Raw(rf"\code{{backend/app/{STAGE_FOLDERS.get(s, s)}/}}"),
                stage_kind(inp.stage_files[s]),
                gh.format_number(limits[s]),
            ]
            for s in inp.stage_files
        ],
        caption="The eleven stages at tag sprint-1: which were real and which were stubs, and each one's time limit "
        "(code at tag sprint-1).",
        source=[COMMON_PY, "backend/app/*/stage.py"],
        colspec=r"l l l r",
    )

    # The review check.
    exit_rows = find_table(inp.check_md, ["#", "Row", "How checked", "Evidence", "Result", "Owner", "One-line fix"])
    task_rows = find_table(inp.check_md, ["Task", "Row", "How checked", "Evidence", "Result", "Owner", "One-line fix"])
    all_rows = review_rows(exit_rows, "#") + review_rows(task_rows, "Task")
    first_pass = sum(1 for r in all_rows if str(r[2]).startswith("PASS"))
    final_pass = sum(1 for r in all_rows if str(r[3]).startswith("PASS"))
    summary = must_match(
        r"\*\*Summary: (\d+) of (\d+) rows pass after the re-check\*\* \((\d+) at first\)", inp.check_md, "summary"
    )
    if (int(summary.group(1)), int(summary.group(2)), int(summary.group(3))) != (final_pass, len(all_rows), first_pass):
        raise ValueError(f"{CHECK_MD}: the summary line does not match its tables")
    checked = must_match(
        r"Checked by (.+?) \((.+?)\) on (\d{1,2} \w+ \d{4}), against `main` at \*\*`([0-9a-f]+)`\*\*",
        inp.check_md,
        "check",
    )
    if checked.group(4) != tag_commit:
        raise ValueError(f"{CHECK_MD} checked {checked.group(4)}, but tag {TAG} is {tag_commit}")
    review_cols = r"l L{0.47\linewidth} L{0.1\linewidth} L{0.1\linewidth} L{0.16\linewidth}"
    table(
        "exit",
        ["#", "Exit criterion", "First result", "After re-check", "Fix owner"],
        review_rows(exit_rows, "#"),
        caption="The nine Sprint 1 exit criteria in the review check.",
        source=CHECK_MD,
        colspec=review_cols,
    )
    table(
        "done-lines",
        ["Task", "Done when", "First result", "After re-check", "Fix owner"],
        review_rows(task_rows, "Task"),
        caption="The task done-lines in the review check.",
        source=CHECK_MD,
        colspec=r"L{0.11\linewidth} L{0.37\linewidth} L{0.1\linewidth} L{0.1\linewidth} L{0.14\linewidth}",
        long=True,
    )
    drills = find_table(inp.check_md, ["Drill", "Command", "Time", "Outcome"])
    table(
        "drills",
        ["Drill", "Time", "Outcome"],
        [[clean_md(d["Drill"]), clean_md(d["Time"]), clean_md(d["Outcome"])] for d in drills],
        caption="The drills the review check ran.",
        source=CHECK_MD,
        colspec=r"L{0.3\linewidth} L{0.17\linewidth} L{0.43\linewidth}",
    )
    recheck = find_table(inp.check_md, ["Row", "Check", "Result"])
    still_open = find_table(inp.check_md, ["Row", "Waiting on"])
    table(
        "still-open",
        ["Row", "Waiting on"],
        [[clean_md(r["Row"]), clean_md(r["Waiting on"])] for r in still_open],
        caption="The rows still open after the re-check: what was carried forward.",
        source=CHECK_MD,
        colspec=r"L{0.2\linewidth} L{0.7\linewidth}",
    )
    recheck_all = next(r for r in recheck if clean_md(r["Row"]) == "All")
    recheck_tests = must_match(
        r"([\d,]+) tests passed with the database tests \(coverage ([\d.]+)%\)", recheck_all["Result"], "re-check"
    )
    recheck_fe = must_match(r"(\d+) tests passed", recheck_all["Result"].split("frontend", 1)[1], "re-check frontend")

    # The demo run sheet.
    demo = find_table(inp.demo_md, ["Time", "Who", "What they show", "What the audience should see"])
    table(
        "demo",
        ["Time", "Who", "What they show"],
        [[clean_md(r["Time"]), clean_md(r["Who"]), redact_credentials(clean_md(r["What they show"]))] for r in demo],
        caption="The demo run sheet for the Sprint 1 review.",
        source=DEMO_MD,
        colspec=r"l L{0.17\linewidth} L{0.6\linewidth}",
    )

    # The verification.
    parts = find_table(inp.verify_md, ["Part", "PASS", "FAIL", "BLOCKED", "N/A"])
    table(
        "verification-parts",
        ["Part", "PASS", "FAIL", "BLOCKED", "N/A"],
        [
            [clean_md(r["Part"]), clean_md(r["PASS"]), clean_md(r["FAIL"]), clean_md(r["BLOCKED"]), clean_md(r["N/A"])]
            for r in parts
        ],
        caption="The Sprint 1 verification's checks, by part.",
        source=VERIFY_MD,
        colspec=r"L{0.5\linewidth} r r r r",
    )
    total = next(r for r in parts if clean_md(r["Part"]) == "Total")
    accept = find_table(inp.verify_md, ["Criterion", "Result", "Proved by"])
    counts = acceptance_counts(accept)
    accept_line = must_match(r"\*\*(\d+) PASS, (\d+) FAIL, (\d+) BLOCKED\.\*\*", inp.verify_md, "acceptance line")
    sums = [sum(len(c.get(k, [])) for c in counts.values()) for k in ("PASS", "FAIL", "BLOCKED")]
    if sums != [int(accept_line.group(i)) for i in (1, 2, 3)]:
        raise ValueError(f"{VERIFY_MD}: the acceptance line does not match its table")
    table(
        "story-status",
        ["Story", "Criteria", "PASS", "Not passed", "PRs", "Final status", "Release check's evidence"],
        [
            [
                Raw(rf"\story{{{s.id}}}"),
                gh.format_number(len(s.criteria)),
                gh.format_number(len(counts[s.id].get("PASS", []))),
                "; ".join(f"{c} {k}" for k in ("FAIL", "BLOCKED") for c in counts[s.id].get(k, [])) or "-",
                gh.format_number(per_story[s.id]),
                inp.final.get(s.id).status,
                inp.final.get(s.id).evidence,
            ]
            for s in planned
        ],
        caption="Each Sprint 1 story: its acceptance criteria in the Sprint 1 verification, its pull requests up to "
        "the tag, and its final status in the Sprint 6 release check.",
        source=[VERIFY_MD, PRS_JSON, stories.STATUS_PATH],
        colspec=r"l r r L{0.12\linewidth} r L{0.1\linewidth} L{0.36\linewidth}",
        long=True,
    )
    failures = find_table(inp.verify_md, ["ID", "Failure", "Suggested owner"])
    table(
        "failures",
        ["ID", "Failure", "Suggested owner"],
        [[clean_md(r["ID"]), clean_md(r["Failure"]), clean_md(r["Suggested owner"])] for r in failures],
        caption="The 18 failures the Sprint 1 verification found, carried into the next sprint's fixes.",
        source=VERIFY_MD,
        colspec=r"l L{0.62\linewidth} L{0.2\linewidth}",
        long=True,
    )
    vcommit = must_match(
        r"\*\*Commit tested:\*\* `([0-9a-f]{40})` \(`main`, Merge pull request #(\d+)\)",
        inp.verify_md,
        "verified commit",
    )
    vdate = must_match(r"\*\*Date:\*\* (\d{1,2} \w+ \d{4}),", inp.verify_md, "verification date")
    verdict = must_match(r"\*\*Verdict: (.+?)\.\*\*", inp.verify_md, "verdict")
    a1 = must_match(r"\| A1 \|[^\n]*?([\d,]+) passed, coverage ([\d.]+)%", inp.verify_md, "A1")

    # CI on the tag.
    run = inp.ci_run["run"]
    if run["headSha"][:7] != tag_commit:
        raise ValueError(f"{CI_JSON} is for {run['headSha'][:7]}, not the tag's commit {tag_commit}")
    table(
        "ci",
        ["Job", "Steps", "Result"],
        ci_job_rows(run),
        caption=f"The CI run on the tag's commit (run {run['databaseId']}).",
        source=CI_JSON,
        colspec=r"l L{0.65\linewidth} l",
    )
    ci = ci_numbers(inp.ci_lines)

    # Coverage of this chapter.
    sec = {
        "goal": "02s1:sec:goal",
        "planned": "02s1:sec:planned",
        "work": "02s1:sec:work",
        "architecture": "02s1:sec:architecture",
        "sequence": "02s1:sec:sequence",
        "classes": "02s1:sec:classes",
        "review": "02s1:sec:review",
        "retro": "02s1:sec:retro",
        "numbers": "02s1:sec:numbers",
    }
    items: list[list[object]] = [
        ["Sprint goal, dates and demo", Raw(rf"\ref{{{sec['goal']}}}")],
        [
            "Planned stories against what merged, with each story's status",
            Raw(rf"\ref{{{sec['planned']}}}, \ref{{{sec['review']}}}"),
        ],
        ["Every pull request in the sprint, grouped by story", Raw(rf"\ref{{{sec['work']}}}")],
        ["The architecture at the tag", Raw(rf"\ref{{{sec['architecture']}}}")],
        ["Sequence diagram", Raw(rf"\ref{{{sec['sequence']}}}")],
        ["Class diagram", Raw(rf"\ref{{{sec['classes']}}}")],
        ["Review: verdict, checks, drills, failures, carried forward", Raw(rf"\ref{{{sec['review']}}}")],
        ["Retrospective", Raw(rf"\ref{{{sec['retro']}}}")],
        ["Numbers at the sprint's end", Raw(rf"\ref{{{sec['numbers']}}}")],
    ]
    items += [
        [
            Raw(rf"\story{{{s.id}}} {gh.latex_escape(s.title)}"),
            Raw(rf"\ref{{{sec['planned']}}}, \ref{{{sec['work']}}}, \ref{{{sec['review']}}}"),
        ]
        for s in planned
    ]
    items += [[Raw(rf"\req{{{r}}}"), Raw(rf"\ref{{{sec['planned']}}}")] for r in lab6["requirements"]]
    table(
        "coverage",
        ["Item", "Section"],
        items,
        caption="Coverage of this chapter: each item in scope (stories and requirements of Sprint 1) and the section "
        "that covers it.",
        source=[stories.STORIES_PATH, FACTS],
        colspec=r"L{0.6\linewidth} l",
        long=True,
    )

    values: dict[str, object] = {
        f"{P}-tag-commit": tag_commit,
        f"{P}-tag-date": gh.format_date(tag_date),
        f"{P}-first-commit": gh.format_date(first_commit),
        f"{P}-first-merge": gh.format_date(prs[0].merged_at),
        f"{P}-last-merge": gh.format_date(prs[-1].merged_at),
        f"{P}-kick-dates": kick.group(1),
        f"{P}-kick-review": kick_review,
        f"{P}-kick-points": int(kick.group(2)),
        f"{P}-scrum-master": kick.group(3),
        f"{P}-product-owner": kick.group(4),
        f"{P}-plan-goal": plan["goal"],
        f"{P}-plan-demo": plan["review_plan"][0],
        f"{P}-plan-drill": plan["review_plan"][1],
        f"{P}-v2-review": v2["review"],
        f"{P}-readme-dates": readme["Dates (2026)"],
        f"{P}-pr-count": len(prs),
        f"{P}-pr-first": f"#{prs[0].number}",
        f"{P}-pr-last": f"#{prs[-1].number}",
        f"{P}-pr-opened-by": ", ".join(sorted({p.opened_by for p in prs})),
        f"{P}-pr-closed": ", ".join(f"#{n}" for n in closed) or "none",
        f"{P}-after-count": len(after_prs),
        f"{P}-after-first": f"#{after_prs[0].number}",
        f"{P}-after-last": f"#{after_prs[-1].number}",
        f"{P}-commit-count": len(commit_names),
        f"{P}-member-count": len(set(commit_names)),
        f"{P}-story-count": len(planned),
        f"{P}-points": sum(s.points for s in planned),
        f"{P}-early-stories": ", ".join(
            g for g in group_order((p.group for p in prs), planned_ids) if g.startswith("US-") and g not in planned_ids
        ),
        f"{P}-req-count": len(lab6["requirements"]),
        f"{P}-stage-count": len(inp.stage_files),
        f"{P}-stub-count": sum(1 for s in inp.stage_files.values() if stage_kind(s) == "stub"),
        f"{P}-search-limit": search_limit,
        f"{P}-checker": checked.group(1),
        f"{P}-checker-role": checked.group(2),
        f"{P}-check-date": long_date(checked.group(3)),
        f"{P}-rows": len(all_rows),
        f"{P}-rows-first": first_pass,
        f"{P}-rows-final": final_pass,
        f"{P}-rows-open": len(still_open),
        f"{P}-recheck-tests": recheck_tests.group(1),
        f"{P}-recheck-coverage": Raw(recheck_tests.group(2) + r"\,\%"),
        f"{P}-recheck-fe-tests": int(recheck_fe.group(1)),
        f"{P}-drill-count": len(drills),
        f"{P}-v-commit": vcommit.group(1)[:7],
        f"{P}-v-pr": f"#{vcommit.group(2)}",
        f"{P}-v-date": long_date(vdate.group(1)),
        f"{P}-v-verdict": verdict.group(1),
        f"{P}-v-pass": int(clean_md(total["PASS"])),
        f"{P}-v-fail": int(clean_md(total["FAIL"])),
        f"{P}-v-blocked": int(clean_md(total["BLOCKED"])),
        f"{P}-v-na": int(clean_md(total["N/A"])),
        f"{P}-v-failures": len(failures),
        f"{P}-v-criteria": len(accept),
        f"{P}-v-crit-pass": sums[0],
        f"{P}-v-crit-fail": sums[1],
        f"{P}-v-crit-blocked": sums[2],
        f"{P}-v-a1-tests": a1.group(1),
        f"{P}-v-a1-coverage": Raw(a1.group(2) + r"\,\%"),
        f"{P}-ci-run": str(run["databaseId"]),
        f"{P}-ci-jobs": len(run["jobs"]),
        f"{P}-ci-passed": sum(1 for j in run["jobs"] if j["conclusion"] == "success"),
        f"{P}-ci-date": gh.format_date(run["createdAt"]),
        f"{P}-ci-backend-coverage": Raw(ci["backend-coverage"] + r"\,\%"),
        f"{P}-ci-backend-gate": Raw(ci["backend-gate"] + r"\,\%"),
        f"{P}-ci-backend-statements": int(ci["backend-statements"]),
        f"{P}-ci-backend-missed": int(ci["backend-missed"]),
        f"{P}-ci-backend-mypy": int(ci["backend-mypy-files"]),
        f"{P}-ci-schemas": int(ci["schemas"]),
        f"{P}-ci-examples": int(ci["examples"]),
        f"{P}-ci-fe-tests": int(ci["frontend-tests"]),
        f"{P}-ci-fe-files": int(ci["frontend-files"]),
        f"{P}-ci-ml-tests": int(ci["ml-tests"]),
        f"{P}-ci-ml-mypy": int(ci["ml-mypy-files"]),
        f"{P}-status-item": inp.facts["status_notes"]["item"],
        f"{P}-status-state": inp.facts["status_notes"]["state"],
        f"{P}-status-date": inp.facts["status_notes"]["date"],
        f"{P}-exit-count": len(exit_rows),
        f"{P}-real-count": sum(1 for s in inp.stage_files.values() if stage_kind(s) == "real"),
        f"{P}-rows-fixed": sum(1 for r in all_rows if r[2] != r[3] and str(r[3]).startswith("PASS")),
        f"{P}-withheld-count": sum(1 for p in prs if p.title == WITHHELD),
        f"{P}-early-count": len(
            [g for g in dict.fromkeys(p.group for p in prs) if g.startswith("US-") and g not in planned_ids]
        ),
    }
    written.append(
        gh.write_text(
            out / "values.tex",
            gh.values_tex(
                values,
                source=[GIT_SRC, PRS_JSON, CI_JSON, CI_LINES, FACTS, CHECK_MD, VERIFY_MD, KICKOFF_MD, README_MD],
                generator=GENERATOR,
            ),
        )
    )
    for name, text in contract_diagrams(inp.contract_files).items():
        written.append(gh.write_text(out / f"{name}.mmd", text))
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, load_inputs(stories.repo_root())):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
