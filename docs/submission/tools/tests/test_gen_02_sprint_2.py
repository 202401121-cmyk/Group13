"""Tests for gen_02_sprint_2.py, the Sprint 2 chapter's generator. Every test is offline: a small git repository in a
temporary folder stands in for the real one, except the last test, which checks the committed files against the real
repository's tags."""

from __future__ import annotations

import json
import runpy
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import TOOLS, git

import gen_02_sprint_2 as gen
import gen_helpers as gh
import stories

BACKLOG = """\
# EPICs: 1 Finding · 2 Checking

stories:
  - id: US-08
    title: Understand rough answers like "medium"
    req: [FR-08]
    epic: 1
    priority: Must
    points: 3
    sprint: 2
    tier: core
    role: shopper
    goal: to answer roughly
    benefit: I can go fast
    criteria: [One]
  - id: US-12
    title: Research sources
    req: [NFR-02, FR-11, DR-05]
    epic: 2
    priority: Must
    points: 8
    sprint: 2
    tier: core
    role: shopper
    goal: research
    benefit: answers
    criteria: [Two]
  - id: US-99
    title: Not this sprint
    req: [FR-01]
    epic: 1
    priority: Must
    points: 1
    sprint: 3
    tier: core
    role: shopper
    goal: later
    benefit: later
    criteria: [Three]
"""

FINAL = """\
# Release check

## 5. Story status

| ID | Story | Owner | Status | Evidence |
|---|---|---|---|---|
| US-12 | Research sources | Ann Lee | met | yes |
| US-99 | Not this sprint | Ann Lee | met | yes |
"""

CHECK = """\
# Sprint 2 review check

- **Checked by:** Ann Lee (QA), task #31, on 10 November 2026, 08:49 to 09:45 UTC.
- **Commit:** `main` at **`aaaaaaa`** (Merge pull request #2).

## 1. Summary

**Verdict: Not yet: 2 failures (1 FAIL, 1 BLOCKED).**

| Check | PASS | FAIL | BLOCKED | Moved (D-61) |
|---|---|---|---|---|
| C1 Criteria | 2 | 1 | 1 | 0 |

| ID | Failure | Suggested owner |
|---|---|---|
| F-1 | Too slow (US-12) | Ann |
| B-1 | Not built | Ben |
| F-9 | Never settled | Cy |

## 3. Results by check

### C1. Acceptance criteria and done-lines

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| **US-08** It maps -- words | PASS | a test | [f](x.txt) |
| US-12 Fast | **FAIL** (F-1) | timing | f |
| US-12 Built | **BLOCKED** (B-1) | none | f |
| US-12 Counted | **FAIL** (F-2) | none | f |

| Task | Done-line | Result | Proved by |
|---|---|---|---|
| #27 | Progress moves | PASS | `x` |

### C3. The demo, live

| Check | Result | Evidence | File |
|---|---|---|---|
| A search | PASS | it ran | f |

### C4. Drills

| Drill | Command | Result | File |
|---|---|---|---|
| (a) Rate limit | `cli` | **FAIL** (F-1). It moved on | f |
#not a heading
## 9. Re-check, 10 Nov 2026

- **Checked by:** Ann Lee (QA), task #31, on 11 November 2026, 17:25 to 17:44 UTC.
- **Commit:** `main` at **`bbbbbbb`** (Merge pull request #3).

### Verdict

**Sprint 2 verified (accepted by the Product Owner, 10 Nov: F-1).**

| Item | Result |
|---|---|
| F-2 Counting | PASS |
| B-1 Building | Moved (D-61) |
| Backend CI | PASS |

### Accepted by the Product Owner, 10 Nov

| Item | First-run result | Reason | Evidence |
|---|---|---|---|
| F-1 Too slow | FAIL | Accepted as it stands | f |
| Note | - | - | - |
"""

DEMO = """\
# Run sheet

## Running order

| Time | Who | What they show | What the audience should see |
|---|---|---|---|
| 0:00 | Ann | **Start**: `cli --claims` | it works |
"""

README = """\
# ShopSense

## Sprint 1 status

| Story or task | Owner | Status | Pull requests | Docs |
|---|---|---|---|---|
| Sprint 1 close-out | Ann | Merged | #1 to #2 | |

## Sprint 2 status

| Story or task | Owner | Status | Pull requests | Docs |
|---|---|---|---|---|
| US-08 Rough answers | Ann | Merged | #3; `fix/US-08-last` | |
| US-12 Research | Ben | Merged | #5 | |
"""

CI = """\
# A comment
no tab here
run\tconclusion success
run\tcreated 2026-11-11T05:43:07Z
job\tfrontend success
job\tbackend-windows success
job\tsecrets success
job\tbackend success
frontend\tTest Files  2 passed (2)
frontend\tTests  9 passed (9)
backend\t.... [ 50%]
backend\t..F.
backend-windows\t..ss [100%]
backend\tTOTAL    10   1   90%
backend\tRequired test coverage of 70.0% reached. Total coverage: 90.00%
backend\tapp/decide           100.0%   (1123 of 1123 statements, gate 80%)
backend\tCoverage gates passed: 70% on core modules, 80% on app/decide/.
"""

PLAN: dict[str, Any] = {
    "plans": [
        {"name": "Plan A", "start": "2026-10-05", "end": "2026-10-18", "review": "2026-10-17", "points": 11},
        {"name": "Spec", "start": "2026-10-05", "end": "2026-10-18", "review": None, "points": None},
    ],
    "goal": "A goal. ",
    "planned_demo": "A demo.",
    "planned_drill": "A drill.",
    "planned_drill_v2": "Another drill (#31).",
    "lab6_requirements": ["FR-08", "FR-11", "DR-05", "NFR-02"],
    "owners": {"US-08": "Ann Lee"},
}


def _pr(number: int, merged: str, *, title: str | None = "A title", branch: str | None = "feature/x") -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "branch": branch,
        "opened_by": "Ann Lee",
        "merged_at": merged,
        "merge_commit": "abcdef0",
        "commit_authors": ["Ann Lee", "Ben Roy"],
        "commits": 1,
    }


PRS = {
    "description": "test",
    "pull_requests": [
        _pr(5, "2026-11-09T10:00:00Z", branch="feature/US-12"),
        _pr(1, "2026-11-04T10:00:00Z", title=None),
        _pr(2, "2026-11-04T11:00:00Z"),
        _pr(3, "2026-11-07T10:00:00Z", title='US-08: "rough" answers'),
        _pr(4, "2026-11-08T10:00:00Z", branch="fix/US-08-last"),
        _pr(6, "2026-11-11T10:00:00Z", branch=None),
    ],
}


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with tags s1 and s2, and merges of pull requests #1 to #6 between them."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    _write(root, "start.txt", "start\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")
    git(root, "tag", "s1")
    files = {
        stories.STORIES_PATH: BACKLOG,
        gen.CHECK: CHECK,
        gen.DEMO: DEMO,
        gen.README: README,
    }
    for n in range(1, 7):
        git(root, "checkout", "-q", "-b", f"b{n}")
        if n == 1:
            for rel, text in files.items():
                _write(root, rel, text)
        else:
            _write(root, f"f{n}.txt", f"{n}\n")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", f"work {n}")
        git(root, "checkout", "-q", "main")
        git(root, "merge", "-q", "--no-ff", f"b{n}", "-m", f"Merge pull request #{n} from x/b{n}")
    git(root, "tag", "s2")
    # The working tree: the final status and the chapter's saved evidence (never committed in the test).
    _write(root, stories.STATUS_PATH, FINAL)
    _write(root, gen.PRS, json.dumps(PRS))
    _write(root, gen.CI, CI)
    _write(root, gen.PLAN, yaml.safe_dump(PLAN))
    return root


def _inputs(repo: Path) -> gen.Inputs:
    stories.load.cache_clear()
    return gen.load_inputs(repo, "s2", "s1")


def test_load_inputs_reads_the_tag_and_the_working_tree(repo: Path) -> None:
    inputs = _inputs(repo)
    assert inputs.merged == [1, 2, 3, 4, 5, 6]
    assert len(inputs.tag_sha) >= 7
    assert inputs.tag == "s2"
    assert "## Running order" in inputs.demo
    assert inputs.final.get("US-12").status == "met"


def test_generate_writes_every_file(repo: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    paths = gen.generate(out, _inputs(repo))
    assert {p.name for p in paths} == {
        "plan.tex", "stories.tex", "status.tex", "fronts.tex", "prs.tex", "review.tex", "failures.tex",
        "done-lines.tex", "live.tex", "demo.tex", "ci.tex", "gates.tex", "values.tex",
    }  # fmt: skip
    read: Callable[[str], str] = lambda name: (out / name).read_text(encoding="utf-8")  # noqa: E731
    status = read("status.tex")
    assert r"\story{US-08} & \#3, \#4 & 1 PASS & 1 PASS & not listed \\" in status
    assert (
        r"\story{US-12} & \#5 & 1 FAIL (F-1, F-2), 1 BLOCKED (B-1) & 1 PASS, 1 accepted (F-1), 1 moved (B-1) & met"
        in status.replace("1 FAIL (F-1, F-2)", "1 FAIL (F-1, F-2)")
    ) is False  # F-1 and F-2 are two failures
    assert r"2 FAIL (F-1, F-2), 1 BLOCKED (B-1) & 1 PASS, 1 accepted (F-1), 1 moved (B-1) & met" in status
    stories_tex = read("stories.tex")
    assert r"Understand rough answers like ``medium''" in stories_tex
    assert r"\req{NFR-02}, \req{FR-11}, \req{DR-05}" in stories_tex
    assert "& not named \\\\" in stories_tex
    assert r"\emph{As a shopper, I want to answer roughly, so that I can go fast.}" in read("fronts.tex")
    prs = read("prs.tex")
    assert r"\textbf{Sprint 1 close-out (README, Sprint 1 table)}" in prs
    assert r"\textbf{US-08 Rough answers (README, Sprint 2 table)}" in prs
    assert r"\textbf{Not in the README's status tables}" in prs
    assert r"(title withheld: names a tool)" in prs
    assert r"US-08: ``rough'' answers" in prs
    assert r"\addlinespace" in prs
    plan = read("plan.tex")
    assert r"Spec & 5 Oct 2026 to 18 Oct 2026 & not given & not given \\" in plan
    assert r"7 Nov 2026 to 11 Nov 2026 & review check 10 Nov 2026 & Table~\ref{02s2:tab:status}" in plan
    failures = read("failures.tex")
    assert "Accepted by the Product Owner; reason: accepted as it stands" in failures
    assert r"F-9 & Never settled & Cy & not recorded \\" in failures
    assert r"It maps" not in read("done-lines.tex")
    assert r"(a) Rate limit & FAIL (F-1) \\" in read("live.tex")
    assert r"\textbf{Start}" not in read("demo.tex")
    assert r"Start: cli -{}-claims" in read("demo.tex")
    ci = read("ci.tex")
    assert r"frontend & success & 9 passed in 2 files \\" in ci
    assert r"backend-windows & success & 2 passed, 2 skipped \\" in ci
    assert r"secrets & success & no test count in its log \\" in ci
    assert r"backend & success & 7 passed \\" in ci
    assert r"app/decide & 100.0\,\% & 1,123 of 1,123 & 80\,\% \\" in read("gates.tex")
    values = read("values.tex")
    for line in (
        r"\setval{02s2-pr-count}{6}",
        r"\setval{02s2-s2-first}{\#3}",
        r"\setval{02s2-carried-count}{2}",
        r"\setval{02s2-carried-last}{\#2}",
        r"\setval{02s2-points}{11}",
        r"\setval{02s2-points-agree}{the same total}",
        r"\setval{02s2-req-agree}{the same requirements}",
        r"\setval{02s2-met}{1}",
        r"\setval{02s2-not-met}{1}",
        r"\setval{02s2-goal}{A goal.}",
        r"\setval{02s2-check-date}{10 Nov 2026}",
        r"\setval{02s2-recheck-date}{11 Nov 2026}",
        r"\setval{02s2-recheck-commit}{bbbbbbb}",
        r"\setval{02s2-final-verdict}{Sprint 2 verified (accepted by the Product Owner, 10 Nov: F-1)}",
        r"\setval{02s2-backend-failed}{1}",
        r"\setval{02s2-coverage}{90.00\,\%}",
        r"\setval{02s2-s2-authors}{2}",
    ):
        assert line in values


def test_generate_reports_plans_that_differ(repo: Path, tmp_path: Path) -> None:
    inputs = _inputs(repo)
    plan = {**inputs.plan, "lab6_requirements": ["FR-08"]}
    plan["plans"] = [{**inputs.plan["plans"][0], "points": 99}]
    prs = {"pull_requests": [p for p in inputs.prs["pull_requests"] if p["number"] >= 3]}
    changed = gen.Inputs(**{**inputs.__dict__, "plan": plan, "prs": prs, "merged": [3, 4, 5, 6]})
    gen.generate(tmp_path, changed)
    values = (tmp_path / "values.tex").read_text(encoding="utf-8")
    assert r"\setval{02s2-points-agree}{a different total}" in values
    assert r"\setval{02s2-req-agree}{different requirements}" in values
    assert r"\setval{02s2-carried-last}{none}" in values


def test_generate_refuses_a_pr_list_that_git_does_not_match(repo: Path, tmp_path: Path) -> None:
    inputs = _inputs(repo)
    wrong = gen.Inputs(**{**inputs.__dict__, "merged": [1, 2]})
    with pytest.raises(ValueError, match="but git has the merges"):
        gen.generate(tmp_path, wrong)


def test_main_and_the_script_entry(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stories.load.cache_clear()
    out = tmp_path / "a"
    assert gen.main(["--out", str(out), "--root", str(repo), "--tag", "s2", "--previous", "s1"]) == 0
    assert (out / "values.tex").is_file()
    stories.load.cache_clear()
    out2 = tmp_path / "b"
    argv = ["gen_02_sprint_2.py", "--out", str(out2), "--root", str(repo), "--tag", "s2", "--previous", "s1"]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_02_sprint_2.py"), run_name="__main__")
    assert exit_info.value.code == 0
    assert (out2 / "prs.tex").is_file()


def test_section_and_tables() -> None:
    text = "# A\n## B\n| x | y |\n|---|---|\n| 1 | 2 \\| 3 |\n### C\ntext\n## D\n| z |\n"
    assert gen.table(text, "## B") == [["1", "2 | 3"]]
    assert "text" in gen.section(text, "## B")
    assert "| z |" not in gen.section(text, "## B")
    assert gen.tables(text)[-1] == [["z"]]
    with pytest.raises(ValueError, match="no heading"):
        gen.section(text, "## E")


def test_plain_and_cell() -> None:
    assert gen.plain(" **Bold** `code` [link](x.md) ") == "Bold code link"
    assert gen.cell(gh.Raw(r"\x")) == r"\x"
    assert gen.cell('a -- "b" & c') == r"a -{}- ``b'' \& c"


def test_status_and_outcomes() -> None:
    assert gen.status_of("**FAIL** (F-1)") == ("FAIL", "F-1")
    assert gen.status_of("PASS: fine") == ("PASS", None)
    with pytest.raises(ValueError, match="no result"):
        gen.status_of("maybe")
    assert gen.outcome_kind("PASS (section 8)") == "PASS"
    assert gen.outcome_kind("Accepted by the Product Owner; reason: x") == "accepted"
    assert gen.outcome_kind("Moved (D-61)") == "moved"
    with pytest.raises(ValueError, match="unknown outcome"):
        gen.outcome_kind("Lost")
    with pytest.raises(ValueError, match="unknown status"):
        gen.tally([("MAYBE", None)])
    crit = [gen.Criterion("US-01", "FAIL", "F-7")]
    with pytest.raises(ValueError, match="has no outcome"):
        gen.after_recheck(crit, {})
    assert gen.after_recheck([gen.Criterion("US-01", "BLOCKED", None)], {"": "PASS"}) == [("PASS", None)]


def test_parse_review_refuses_a_check_without_its_lines() -> None:
    with pytest.raises(ValueError, match="lacks its checker"):
        gen.parse_review(CHECK.replace("**Checked by:**", "Checked:"))
    bad = CHECK.replace("| US-12 Fast |", "| Something |")
    with pytest.raises(ValueError, match="without a story"):
        gen.parse_review(bad)


def test_pr_refs_and_lists() -> None:
    assert gen.pr_refs("#33 to #35, #40; `fix/a-b`, `plain`") == ({33, 34, 35, 40}, {"fix/a-b"})
    assert gen.pr_list([]) == "none"
    assert gen.pr_list([1, 2]) == "#1, #2"


def test_parse_ci_refuses_a_record_without_its_parts() -> None:
    with pytest.raises(ValueError, match="lacks its jobs"):
        gen.parse_ci("run\tconclusion success\n")


def test_grouped_longtable_refuses_a_short_row() -> None:
    with pytest.raises(ValueError, match="has 1 cells, not 2"):
        gen.grouped_longtable(["A", "B"], [("G", [["x"]])], caption="c", source=["s"], label="02s2:tab:x", colspec="ll")


def test_the_committed_chapter_files_are_up_to_date(tmp_path: Path) -> None:
    stories.load.cache_clear()
    gen.main(["--out", str(tmp_path)])
    for path in sorted(gen.DEFAULT_OUT.glob("*.tex")):
        assert (tmp_path / path.name).read_text(encoding="utf-8") == path.read_text(encoding="utf-8"), path.name
