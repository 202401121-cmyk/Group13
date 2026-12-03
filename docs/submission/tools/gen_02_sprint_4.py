"""The Sprint 4 chapter's generator (DOC-02, Sprint 4): every table and number the chapter prints.

It reads only files in the repository:

- backlog/stories.yaml and the release check's status table, through stories.py (planned stories, points, final status);
- docs/reviews/sprint-4-check.md (the Sprint 4 review check: verdict, results by criterion, failures, live runs);
- docs/reviews/sprint-5-check.md (what Sprint 4's failures became);
- docs/submission/common/sources/decision-register.md (D-68, the decided Sprint 4 calendar) and team-roles.md (names);
- README.md (the project status table's Sprint 4 row);
- the chapter's own evidence in docs/submission/02-sprint-4/source/: the merge commits between the tags sprint-3 and
  sprint-4, the pull requests' titles (gh pr list), CI run 44793430455 at the tag (gh run view), the planning documents'
  Sprint 4 sections (plans.yaml) and the name map (people.yaml).

It writes docs/submission/02-sprint-4/generated/*.tex.

Run: python docs/submission/tools/gen_02_sprint_4.py [--out DIR] [--root DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

GENERATOR = "gen_02_sprint_4.py"
SPRINT = 4
DOC = "docs/submission/02-sprint-4"
MERGES = f"{DOC}/source/merges-sprint-3..sprint-4.txt"
PRS = f"{DOC}/source/pull-requests-114-154.json"
CI_RUN = f"{DOC}/source/ci-run-44793430455.json"
CI_LOGS = f"{DOC}/source/ci-run-44793430455-logs.txt"
PLANS = f"{DOC}/source/plans.yaml"
PEOPLE = f"{DOC}/source/people.yaml"
CHECK = "docs/reviews/sprint-4-check.md"
NEXT_CHECK = "docs/reviews/sprint-5-check.md"
README = "README.md"
REGISTER = "docs/submission/common/sources/decision-register.md"
ROLES = "docs/submission/common/sources/team-roles.md"

TASK_ORDER = ("S4", "ML-1", "FE-0", "FE-4", "CI", "DEP-1", "docs")
_GROUP_RE = re.compile(r"^(US-\d+|S\d+|ML-\d+|FE-\d+|DEP-\d+|CI|docs)\b")
_PROGRESS_RE = re.compile(r"^[.sFExX]+(\s+\[\s*\d+%\])?\s*$")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_SENTENCE_RE = re.compile(r"^(.+?[.:])(?:\s|$)")


# ---------------------------------------------------------------- small readers


@dataclass(frozen=True)
class Merge:
    pr: int
    commit: str
    at: datetime
    authors: tuple[str, ...]


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    state: str
    merged_at: str | None


def read_text(root: Path, rel: str) -> str:
    return (root / rel).read_text(encoding="utf-8")


def parse_merges(text: str) -> list[Merge]:
    """The merge list: `PR | commit | time | author;author`, # lines are comments."""
    out: list[Merge] = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        pr, commit, at, authors = (part.strip() for part in line.split("|"))
        out.append(Merge(int(pr), commit, datetime.fromisoformat(at), tuple(a for a in authors.split(";") if a)))
    return out


def parse_prs(data: Mapping[str, Any]) -> dict[int, PullRequest]:
    return {
        int(p["number"]): PullRequest(int(p["number"]), str(p["title"]), str(p["state"]), p.get("mergedAt"))
        for p in data["pull_requests"]
    }


def display_names(roles_text: str) -> set[str]:
    """Member names from the first column of team-roles.md's table."""
    names: set[str] = set()
    for line in roles_text.splitlines():
        cells = split_row(line) if line.startswith("|") else []
        if cells and cells[0] not in ("Member", "") and not set(cells[0]) <= {"-", ":"}:
            names.add(cells[0])
    return names


class People:
    """Maps a git or release-check name to the member's display name, and refuses a name team-roles.md lacks."""

    def __init__(self, aliases: Mapping[str, str], known: set[str]) -> None:
        self.aliases = dict(aliases)
        self.known = known

    def __call__(self, name: str) -> str:
        shown = self.aliases.get(name, name)
        if shown not in self.known:
            raise ValueError(f"{name!r} is not a member in {ROLES}")
        return shown

    def owner(self, text: str | None) -> str:
        """A release-check owner such as "Om Pandya (with Rushiraj Navar)", each name mapped."""
        if not text:
            return "-"
        lead, _, rest = text.partition(" (with ")
        if not rest:
            return self(lead)
        return f"{self(lead)} (with {self(rest.removesuffix(')'))})"


def group_of(title: str) -> str:
    """The story or task a pull request belongs to, from its title's prefix (US-04:, S4:, FE-4:, docs: ...)."""
    m = _GROUP_RE.match(title)
    if m is None:
        raise ValueError(f"no story or task prefix in the title {title!r}")
    return m.group(1)


def plain(cell: str) -> str:
    """Markdown cell text as plain text: links keep their words, bold and code marks go."""
    text = _LINK_RE.sub(r"\1", cell)
    return text.replace("**", "").replace("`", "").strip()


def typographic(text: str) -> str:
    """Straight double quotes become opening and closing quotes, so LaTeX prints them the right way round."""
    out: list[str] = []
    opening = True
    for ch in text:
        if ch == '"':
            out.append("“" if opening else "”")
            opening = not opening
        else:
            out.append(ch)
    return "".join(out)


def first_sentence(text: str) -> str:
    m = _SENTENCE_RE.match(text)
    return m.group(1) if m else text


# ---------------------------------------------------------------- Markdown sections and tables


def split_row(line: str) -> list[str]:
    inner = line.strip().removeprefix("|").removesuffix("|")
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", inner)]


def section(text: str, heading: str) -> str:
    """The text under the first line starting with `heading`, up to the next heading of the same level or higher."""
    lines = text.splitlines()
    level = len(heading) - len(heading.lstrip("#"))
    for i, line in enumerate(lines):
        if line.startswith(heading):
            body: list[str] = []
            for nxt in lines[i + 1 :]:
                hashes = len(nxt) - len(nxt.lstrip("#"))
                if 0 < hashes <= level and nxt[hashes : hashes + 1] == " ":
                    break
                body.append(nxt)
            return "\n".join(body)
    raise ValueError(f"no heading {heading!r}")


def tables(text: str) -> list[list[list[str]]]:
    """Every Markdown table in `text`, each as rows of cells, header first, the --- row left out."""
    found: list[list[list[str]]] = []
    current: list[list[str]] = []
    for line in [*text.splitlines(), ""]:
        stripped = line.strip()
        if stripped.startswith("|"):
            cells = split_row(stripped)
            if not all(set(c) <= {"-", ":"} and c for c in cells):
                current.append(cells)
        elif current:
            found.append(current)
            current = []
    return found


# ---------------------------------------------------------------- the review check


def result_of(cell: str) -> str:
    """PASS, FAIL, BLOCKED or N/A from a result cell. A split cell with a BLOCKED half counts as BLOCKED."""
    text = plain(cell)
    for word in ("BLOCKED", "FAIL", "N/A", "PASS"):
        if word in text:
            return word
    raise ValueError(f"no result in {cell!r}")


def criteria_results(check: str) -> dict[str, list[tuple[str, str]]]:
    """Section C1: for each story (or Sprint 3's carried gap), each row's criterion and its result, in order."""
    body = section(check, "### C1.")
    out: dict[str, list[tuple[str, str]]] = {}
    key: str | None = None
    for line in body.splitlines():
        if line.startswith("**"):
            m = re.match(r"\*\*(US-\d+)\b", line)
            key = m.group(1) if m else "carried"
            out[key] = []
        elif line.startswith("|") and key is not None:
            cells = split_row(line)
            if cells[0] in ("Story and criterion", "Check") or set(cells[0]) <= {"-", ":"}:
                continue
            out[key].append((plain(cells[0]), result_of(cells[1])))
    return out


def counted(rows: Iterable[tuple[str, str]]) -> Counter[str]:
    return Counter(result for _, result in rows)


def summary_rows(check: str) -> list[list[str]]:
    """Section 1's first table: check, PASS, FAIL, BLOCKED, N/A."""
    return [[plain(c) for c in row] for row in tables(section(check, "## 1. Summary"))[0][1:]]


def failure_rows(check: str) -> list[list[str]]:
    """Section 1's second table: ID, the failure's first sentence, owner."""
    rows = tables(section(check, "## 1. Summary"))[1][1:]
    return [[plain(r[0]), typographic(first_sentence(plain(r[1]))), plain(r[2])] for r in rows]


def verdict(check: str) -> str:
    m = re.search(r"\*\*Verdict: (.+?)\.?\*\*", check)
    if m is None:
        raise ValueError("no verdict line")
    return m.group(1)


def checked_by(check: str) -> tuple[str, str, str]:
    """The checker, the day and the hours, from the "Checked by" line."""
    m = re.search(r"\*\*Checked by:\*\* (.+?) \(.*?\), on (\d{1,2} \w+ \d{4}), (.+? UTC)", check)
    if m is None:
        raise ValueError("no 'Checked by' line")
    day = datetime.strptime(m.group(2), "%d %B %Y").date()
    return m.group(1), gh.format_date(day), m.group(3)


def check_rows(check: str) -> list[list[str]]:
    """C2, C3 and C4: the group, the check, its result."""
    out: list[list[str]] = []
    for heading, group in (("### C2.", "Drills and staging"), ("### C3.", "Demo items"), ("### C4.", "CI and scans")):
        for row in tables(section(check, heading))[0][1:]:
            out.append([group, typographic(plain(row[0])), plain(row[1])])
    return out


def live_runs(check: str) -> list[list[str]]:
    """Section 2's table of the live runs R1 to R3."""
    for table in tables(section(check, "## 2. How it was checked")):
        if table[0][0] == "Run":
            return [[typographic(plain(c)) for c in row] for row in table[1:]]
    raise ValueError("no live-run table in section 2")


def interview_sim(check: str) -> list[list[str]]:
    """S4-F1's table in section 4: planner, questions, accuracy, weight error."""
    body = section(check, "## 4. Failures")
    start = body.index("**S4-F1.")
    end = body.index("**S4-F2.")
    return [[plain(c) for c in row] for row in tables(body[start:end])[0][1:]]


def became(next_check: str) -> list[list[str]]:
    """The bullets under "What Sprint 4's failures became" in the Sprint 5 check: ID, story, what it became."""
    start = next_check.index("**What Sprint 4's failures became:**")
    out: list[list[str]] = []
    for line in next_check[start:].splitlines()[1:]:
        if not line.startswith("- "):
            break
        m = re.match(r"- (S4-[FB]\d+) \(([^)]*)\): (.+)$", line)
        if m is None:
            raise ValueError(f"unexpected line {line!r}")
        out.append([m.group(1), typographic(m.group(2)), typographic(plain(m.group(3)))])
    return out


# ---------------------------------------------------------------- other repository sources


def d68(register: str) -> tuple[str, str]:
    """D-68's decided Sprint 4 dates and review day."""
    for line in register.splitlines():
        if line.startswith("| D-68 |"):
            m = re.search(r"Sprint 4 runs (.+?), review (.+?);", line)
            if m:
                return m.group(1), m.group(2)
    raise ValueError("no D-68 row with Sprint 4's dates")


def readme_row(readme: str) -> list[str]:
    """The project status table's Sprint 4 row: dates, theme, state, review check."""
    for table in tables(section(readme, "## Project status")):
        for row in table:
            if row[0] == str(SPRINT):
                return [plain(c) for c in row]
    raise ValueError("no Sprint 4 row in README's project status")


def test_counts(log_text: str) -> dict[str, Counter[str]]:
    """pytest's progress characters per job (. passed, s skipped, F failed, E error)."""
    out: dict[str, Counter[str]] = {}
    for line in log_text.splitlines():
        if line.startswith("#"):
            continue
        job, _, text = line.split(" | ", 2)
        if _PROGRESS_RE.match(text):
            out.setdefault(job, Counter()).update(re.sub(r"\s+\[.*", "", text).strip())
    return out


def log_value(log_text: str, job: str, pattern: str) -> re.Match[str]:
    for line in log_text.splitlines():
        if line.startswith(f"{job} | "):
            m = re.search(pattern, line.split(" | ", 2)[2])
            if m:
                return m
    raise ValueError(f"{job}: no line matching {pattern!r}")


# ---------------------------------------------------------------- the chapter's data


@dataclass
class Sprint:
    backlog: stories.Backlog
    merges: list[Merge]
    prs: dict[int, PullRequest]
    people: People
    plans: dict[str, Any]
    check: str
    next_check: str
    register: str
    readme: str
    ci_run: dict[str, Any]
    ci_logs: str

    @property
    def planned(self) -> list[stories.Story]:
        return [s for s in self.backlog if s.sprint == SPRINT]

    def merged_by_group(self) -> dict[str, list[Merge]]:
        """Merged pull requests grouped by story or task: planned stories in backlog order, other stories by number,
        then tasks."""
        groups: dict[str, list[Merge]] = {}
        for merge in self.merges:
            groups.setdefault(group_of(self.prs[merge.pr].title), []).append(merge)
        planned = [s.id for s in self.planned if s.id in groups]
        others = sorted((g for g in groups if g.startswith("US-") and g not in planned), key=lambda g: int(g[3:]))
        tasks = [g for g in TASK_ORDER if g in groups]
        unknown = set(groups) - set(planned) - set(others) - set(tasks)
        if unknown:
            raise ValueError(f"pull requests in an unplaced group: {sorted(unknown)}")
        return {g: groups[g] for g in [*planned, *others, *tasks]}

    def not_merged(self) -> list[PullRequest]:
        merged = {m.pr for m in self.merges}
        first, last = min(merged), max(merged)
        return [p for n, p in sorted(self.prs.items()) if first <= n <= last and n not in merged]


def load(root: Path) -> Sprint:
    roles = read_text(root, ROLES)
    aliases = gh.read_data(root / PEOPLE)["aliases"]
    data = json.loads(read_text(root, PRS))
    return Sprint(
        backlog=stories.load(root=str(root)),
        merges=parse_merges(read_text(root, MERGES)),
        prs=parse_prs(data),
        people=People(aliases, display_names(roles)),
        plans=gh.read_data(root / PLANS),
        check=read_text(root, CHECK),
        next_check=read_text(root, NEXT_CHECK),
        register=read_text(root, REGISTER),
        readme=read_text(root, README),
        ci_run=json.loads(read_text(root, CI_RUN)),
        ci_logs=read_text(root, CI_LOGS),
    )


def merged_utc(pr: PullRequest) -> datetime:
    if pr.merged_at is None:
        raise ValueError(f"#{pr.number} has no merge time")
    return datetime.fromisoformat(pr.merged_at.replace("Z", "+00:00"))


def pr_list(merges: Sequence[Merge]) -> str:
    return ", ".join(f"#{m.pr}" for m in merges)


def owners_agree(s: Sprint) -> bool:
    """Whether the sprint plan's lead owner of each planned story is the owner the release check names."""
    planned = {str(row["id"]): str(row["owner"]).split(", with ")[0] for row in s.plans["sprint_plan"]["stories"]}
    for story in s.planned:
        if story.lead_owner is None or s.people(planned[story.id]) != s.people(story.lead_owner):
            return False
    return True


def story_result(rows: Sequence[tuple[str, str]]) -> str:
    """ "5 of 5 passed" or "4 of 5 passed; 1 FAIL", from one story's C1 rows."""
    counts = counted(rows)
    text = f"{counts['PASS']} of {len(rows)} passed"
    rest = [f"{counts[w]} {w}" for w in ("FAIL", "BLOCKED", "N/A") if counts[w]]
    return text + ("; " + ", ".join(rest) if rest else "")


# ---------------------------------------------------------------- tables


def calendar_rows(s: Sprint) -> list[list[object]]:
    plan, v2, lab6 = s.plans["sprint_plan"], s.plans["plan_v2"], s.plans["lab6"]
    dates, review = d68(s.register)
    readme = readme_row(s.readme)
    first, last = merged_utc(s.prs[s.merges[0].pr]), merged_utc(s.prs[s.merges[-1].pr])
    _, check_day, _ = checked_by(s.check)
    return [
        ["Sprint Plan v1.0 (14 Oct 2026)", plan["planned_dates"], plan["review"], f"{plan['points']} points"],
        ["Lab 6 requirements by sprint", lab6["planned_dates"], "-", f"{lab6['count']} requirements"],
        ["Plan v2 (team notes, proposed 3 Nov 2026)", v2["planned_dates"], v2["review"], str(v2["points"])],
        [decision_cell("D-68"), dates, review, "decided calendar"],
        ["README.md project status", readme[1], "-", readme[3]],
        [
            "What happened (git and the review check)",
            f"{gh.format_date(first.date())} to {gh.format_date(last.date())} (merges, UTC)",
            f"review check {check_day}",
            f"{len(s.merges)} pull requests merged",
        ],
    ]


def decision_cell(decision: str) -> gh.Raw:
    return gh.Raw(rf"Decision \decision{{{decision}}} (register)")


def planned_rows(s: Sprint) -> list[list[object]]:
    groups = s.merged_by_group()
    results = criteria_results(s.check)
    rows: list[list[object]] = []
    for story in s.planned:
        merged = groups.get(story.id, [])
        rows.append(
            [
                gh.Raw(rf"\story{{{story.id}}}"),
                story.title,
                gh.format_number(story.points),
                s.people.owner(story.owner),
                pr_list(merged) or "none",
                story_result(results[story.id]) if story.id in results else "not checked",
                story.status or "-",
            ]
        )
    return rows


def front_rows(s: Sprint) -> list[list[object]]:
    return [[gh.Raw(rf"\story{{{st.id}}}"), typographic(st.front)] for st in s.planned]


def requirement_rows(s: Sprint) -> list[list[object]]:
    linked: dict[str, list[str]] = {}
    for st in s.planned:
        for req in st.req:
            linked.setdefault(req, []).append(st.id)
    rows: list[list[object]] = []
    for req in s.plans["lab6"]["requirements"]:
        ids = linked.get(req, [])
        rows.append([gh.Raw(rf"\req{{{req}}}"), gh.Raw(", ".join(rf"\story{{{i}}}" for i in ids)) if ids else "none"])
    return rows


def other_story_rows(s: Sprint) -> list[list[object]]:
    planned = {st.id for st in s.planned}
    results = criteria_results(s.check)
    rows: list[list[object]] = []
    for group, merged in s.merged_by_group().items():
        if not group.startswith("US-") or group in planned:
            continue
        story = s.backlog.get(group)
        rows.append(
            [
                gh.Raw(rf"\story{{{story.id}}}"),
                story.title,
                gh.format_number(story.sprint),
                pr_list(merged),
                story_result(results[story.id]) if story.id in results else "not in this check",
                story.status or "-",
            ]
        )
    return rows


def pr_rows(s: Sprint) -> list[list[object]]:
    rows: list[list[object]] = []
    for group, merged in s.merged_by_group().items():
        for merge in merged:
            pr = s.prs[merge.pr]
            label: object = gh.Raw(rf"\story{{{group}}}") if group.startswith("US-") else group
            rows.append(
                [
                    label,
                    f"#{pr.number}",
                    typographic(pr.title),
                    ", ".join(s.people(a) for a in merge.authors),
                    gh.format_date(merged_utc(pr).date()),
                ]
            )
    return rows


def author_rows(s: Sprint) -> list[list[object]]:
    counts: Counter[str] = Counter()
    for merge in s.merges:
        for author in merge.authors:
            counts[s.people(author)] += 1
    return [[name, gh.format_number(n)] for name, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def ci_job_rows(s: Sprint) -> list[list[object]]:
    counts = test_counts(s.ci_logs)
    rows: list[list[object]] = []
    for job in sorted(s.ci_run["jobs"], key=lambda j: str(j["name"])):
        name = str(job["name"])
        took = datetime.fromisoformat(job["completedAt"].replace("Z", "+00:00")) - datetime.fromisoformat(
            job["startedAt"].replace("Z", "+00:00")
        )
        rows.append(
            [name, str(job["conclusion"]), gh.format_number(int(took.total_seconds())), ci_detail(s, name, counts)]
        )
    return rows


def ci_detail(s: Sprint, job: str, counts: Mapping[str, Counter[str]]) -> str:
    if job in counts:
        c = counts[job]
        text = f"pytest: {gh.format_number(c['.'])} passed"
        if c["s"]:
            text += f", {gh.format_number(c['s'])} skipped"
        if c["F"] or c["E"]:
            text += f", {gh.format_number(c['F'] + c['E'])} failed"
        if job == "backend":
            cov = log_value(s.ci_logs, "backend", r"Total coverage: ([\d.]+)%").group(1)
            text += f"; line coverage {cov}%"
        return text
    if job == "frontend":
        m = log_value(s.ci_logs, "frontend", r"Tests\s+(\d+) passed \((\d+)\)")
        files = log_value(s.ci_logs, "frontend", r"Test Files\s+(\d+) passed").group(1)
        return f"Vitest: {m.group(1)} of {m.group(2)} tests passed in {files} files; no coverage step"
    if job == "ml":
        m = log_value(s.ci_logs, "ml", r"(\d+) passed, (\d+) skipped")
        return f"pytest: {m.group(1)} passed, {m.group(2)} skipped"
    if job == "quality-gate":
        surv = log_value(s.ci_logs, "quality-gate", r"gate.expected_survival: ([\d.]+)").group(1)
        floors = log_value(s.ci_logs, "quality-gate", r"(\d+) floors, (\d+) problems")
        return f"expected survival {surv}; {floors.group(1)} floors, {floors.group(2)} problems"
    return "secret scan"


# ---------------------------------------------------------------- values


def values(s: Sprint) -> dict[str, object]:
    results = criteria_results(s.check)
    c1 = Counter[str]()
    for rows in results.values():
        c1.update(counted(rows))
    checker, check_day, check_hours = checked_by(s.check)
    counts = test_counts(s.ci_logs)
    planned = s.planned
    first, last = merged_utc(s.prs[s.merges[0].pr]), merged_utc(s.prs[s.merges[-1].pr])
    groups = s.merged_by_group()
    planned_ids = {st.id for st in planned}
    other_stories = [g for g in groups if g.startswith("US-") and g not in planned_ids]
    tasks = [g for g in groups if not g.startswith("US-")]
    linked = sorted({r for st in planned for r in st.req})
    lab6 = sorted(s.plans["lab6"]["requirements"])
    closed = s.not_merged()
    authors = {s.people(a) for m in s.merges for a in m.authors}
    cov = log_value(s.ci_logs, "backend", r"Total coverage: ([\d.]+)%").group(1)
    total = log_value(s.ci_logs, "backend", r"TOTAL\s+(\d+)\s+(\d+)\s+(\d+)%")
    gate = log_value(s.ci_logs, "quality-gate", r"gate.expected_survival: ([\d.]+)").group(1)
    frontend = log_value(s.ci_logs, "frontend", r"Tests\s+(\d+) passed")
    ml = log_value(s.ci_logs, "ml", r"(\d+) passed, (\d+) skipped")
    jobs = s.ci_run["jobs"]
    dates, review = d68(s.register)
    return {
        "02s4-planned-count": len(planned),
        "02s4-planned-points": sum(st.points for st in planned),
        "02s4-plan-points": int(s.plans["sprint_plan"]["points"]),
        "02s4-plan-dates": s.plans["sprint_plan"]["planned_dates"],
        "02s4-plan-review": s.plans["sprint_plan"]["review"],
        "02s4-v2-dates": s.plans["plan_v2"]["planned_dates"],
        "02s4-d68-dates": dates,
        "02s4-d68-review": review,
        "02s4-goal": s.plans["sprint_plan"]["goal"],
        "02s4-demo": s.plans["sprint_plan"]["demonstration"],
        "02s4-drill": s.plans["sprint_plan"]["drill"],
        "02s4-plan-name": s.plans["sprint_plan"]["name"],
        "02s4-scrum-master": s.people(s.plans["sprint_plan"]["scrum_master"]),
        "02s4-lab6-count": int(s.plans["lab6"]["count"]),
        "02s4-req-agree": "match" if linked == lab6 else "do not match",
        "02s4-owners-agree": "the same" if owners_agree(s) else "not the same",
        "02s4-plan-story-points": sum(int(row["points"]) for row in s.plans["sprint_plan"]["stories"]),
        "02s4-pr-count": len(s.merges),
        "02s4-pr-first": f"#{s.merges[0].pr}",
        "02s4-pr-last": f"#{s.merges[-1].pr}",
        "02s4-first-merge": gh.format_datetime(first),
        "02s4-last-merge": gh.format_datetime(last),
        "02s4-not-merged": ", ".join(f"#{p.number}" for p in closed) or "none",
        "02s4-not-merged-count": len(closed),
        "02s4-author-count": len(authors),
        "02s4-group-count": len(groups),
        "02s4-other-story-count": len(other_stories),
        "02s4-task-count": len(tasks),
        "02s4-tag-commit": s.merges[-1].commit,
        "02s4-review-commit": s.merges[-2].commit,
        "02s4-checker": s.people(checker),
        "02s4-check-day": check_day,
        "02s4-check-hours": check_hours,
        "02s4-verdict": verdict(s.check),
        "02s4-c1-rows": sum(c1.values()),
        "02s4-c1-pass": c1["PASS"],
        "02s4-c1-fail": c1["FAIL"],
        "02s4-c1-blocked": c1["BLOCKED"],
        "02s4-c1-na": c1["N/A"],
        "02s4-failure-count": len(failure_rows(s.check)),
        "02s4-ci-run": str(s.ci_run["url"]).rsplit("/", 1)[-1],
        "02s4-ci-jobs": len(jobs),
        "02s4-ci-success": sum(1 for j in jobs if j["conclusion"] == "success"),
        "02s4-ci-day": gh.format_datetime(s.ci_run["createdAt"]),
        "02s4-backend-passed": counts["backend"]["."],
        "02s4-windows-passed": counts["backend-windows"]["."],
        "02s4-windows-skipped": counts["backend-windows"]["s"],
        "02s4-backend-coverage": gh.Raw(gh.format_percent(float(cov), 2, ratio=False)),
        "02s4-backend-statements": int(total.group(1)),
        "02s4-backend-missed": int(total.group(2)),
        "02s4-frontend-tests": int(frontend.group(1)),
        "02s4-ml-passed": int(ml.group(1)),
        "02s4-ml-skipped": int(ml.group(2)),
        "02s4-gate-survival": gate,
    }


# ---------------------------------------------------------------- writing


def generate(out: Path, s: Sprint) -> list[Path]:
    w = GENERATOR
    written = [
        gh.write_values(
            out / "values.tex", values(s), source=[MERGES, PRS, PLANS, CHECK, CI_LOGS, REGISTER], generator=w
        ),
        gh.write_table(
            out / "calendar.tex",
            ["Source", "Dates", "Review", "Size"],
            calendar_rows(s),
            caption="Sprint 4's dates in each plan, and what happened.",
            source=[PLANS, REGISTER, README, MERGES, CHECK],
            label="02s4:tab:calendar",
            generator=w,
            colspec=r"L{0.27\linewidth} L{0.24\linewidth} L{0.2\linewidth} L{0.16\linewidth}",
        ),
        gh.write_table(
            out / "requirements.tex",
            ["Requirement", "Linked from Sprint 4 stories"],
            requirement_rows(s),
            caption="The Lab 6 requirements planned for Sprint 4, and the planned stories that link them.",
            source=[PLANS, stories.STORIES_PATH],
            label="02s4:tab:requirements",
            generator=w,
            colspec="l l",
        ),
        gh.write_table(
            out / "planned-stories.tex",
            ["Story", "Title", "Pts", "Owner", "Pull requests", "Sprint 4 check", "Final status"],
            planned_rows(s),
            caption="The stories planned for Sprint 4: what merged, the Sprint 4 check's results and the final status.",
            source=[stories.STORIES_PATH, MERGES, CHECK, stories.STATUS_PATH],
            label="02s4:tab:planned",
            generator=w,
            colspec=r"l L{0.2\linewidth} r L{0.12\linewidth} L{0.12\linewidth} L{0.13\linewidth} L{0.11\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "fronts.tex",
            ["Story", "The story, word for word"],
            front_rows(s),
            caption="The planned stories' text.",
            source=stories.STORIES_PATH,
            label="02s4:tab:fronts",
            generator=w,
            colspec=r"l L{0.8\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "other-stories.tex",
            ["Story", "Title", "Sprint", "Pull requests", "Sprint 4 check", "Final status"],
            other_story_rows(s),
            caption="Stories planned for other sprints that had pull requests merged in Sprint 4.",
            source=[stories.STORIES_PATH, MERGES, PRS, CHECK, stories.STATUS_PATH],
            label="02s4:tab:other",
            generator=w,
            colspec=r"l L{0.25\linewidth} r L{0.16\linewidth} L{0.16\linewidth} L{0.13\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "pull-requests.tex",
            ["Story or task", "PR", "Title", "Author", "Merged"],
            pr_rows(s),
            caption="Every pull request merged in Sprint 4, grouped by story or task. Merge dates are UTC.",
            source=[MERGES, PRS],
            label="02s4:tab:prs",
            generator=w,
            colspec=r"l l L{0.45\linewidth} L{0.13\linewidth} l",
            long=True,
        ),
        gh.write_table(
            out / "authors.tex",
            ["Author", "Pull requests"],
            author_rows(s),
            caption="Sprint 4's merged pull requests by the author of their commits.",
            source=[MERGES, PEOPLE, ROLES],
            label="02s4:tab:authors",
            generator=w,
            colspec="l r",
        ),
        gh.write_table(
            out / "review-summary.tex",
            ["Check", "PASS", "FAIL", "BLOCKED", "N/A"],
            summary_rows(s.check),
            caption="The Sprint 4 review check's summary.",
            source=CHECK,
            label="02s4:tab:review",
            generator=w,
            colspec=r"L{0.46\linewidth} r L{0.17\linewidth} r r",
        ),
        gh.write_table(
            out / "failures.tex",
            ["ID", "Failure", "Owner named by the check"],
            failure_rows(s.check),
            caption="The failures the Sprint 4 review check found.",
            source=CHECK,
            label="02s4:tab:failures",
            generator=w,
            colspec=r"l L{0.55\linewidth} L{0.3\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "checks.tex",
            ["Group", "Check", "Result"],
            check_rows(s.check),
            caption="The drills, demo items and CI checks of the Sprint 4 review check.",
            source=CHECK,
            label="02s4:tab:checks",
            generator=w,
            colspec=r"L{0.17\linewidth} L{0.55\linewidth} L{0.18\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "live-runs.tex",
            ["Run", "What it did", "Database", "Caps (LLM, Serper, Reddit archive, Jina, Firecrawl)"],
            live_runs(s.check),
            caption="The review check's three live runs.",
            source=CHECK,
            label="02s4:tab:runs",
            generator=w,
            colspec=r"l L{0.5\linewidth} l L{0.2\linewidth}",
        ),
        gh.write_table(
            out / "interview-sim.tex",
            ["Planner", "Questions", "Accuracy", "Weight error"],
            interview_sim(s.check),
            caption="The interview simulator's numbers behind failure S4-F1.",
            source=CHECK,
            label="02s4:tab:sim",
            generator=w,
            colspec="l r r r",
        ),
        gh.write_table(
            out / "carried.tex",
            ["ID", "Story", "What it became, by the Sprint 5 check"],
            became(s.next_check),
            caption="What Sprint 4's failures became.",
            source=NEXT_CHECK,
            label="02s4:tab:carried",
            generator=w,
            colspec=r"l l L{0.62\linewidth}",
        ),
        gh.write_table(
            out / "ci-jobs.tex",
            ["Job", "Result", "Seconds", "What it measured"],
            ci_job_rows(s),
            caption="CI run 44793430455 on the tag's commit: each job.",
            source=[CI_RUN, CI_LOGS],
            label="02s4:tab:ci",
            generator=w,
            colspec=r"l l r L{0.55\linewidth}",
        ),
    ]
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=stories.repo_root(), help="the repository's top folder")
    parser.add_argument("--out", type=Path, default=None, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    out = args.out if args.out is not None else args.root / DOC / "generated"
    for path in generate(out, load(args.root)):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
