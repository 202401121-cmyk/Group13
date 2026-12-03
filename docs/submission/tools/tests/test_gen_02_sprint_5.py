from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_02_sprint_5 as gen
import stories

ROOT = stories.repo_root()


def _pr(number: int, title: str, branch: str, authors: tuple[str, ...] = ("Ann Lee",)) -> gen.PullRequest:
    return gen.PullRequest(number, title, branch, "2026-11-21T05:41:33Z", authors)


# --------------------------------------------------------------------------------------------- small helpers


def test_display_names_map_git_spellings_and_keep_the_rest() -> None:
    assert gen.display_name("paljalodara") == "Pal Jalodara"
    assert gen.display_name("Om Pandya") == "Om Pandya"


def test_plain_drops_markdown_marks_and_keeps_link_words() -> None:
    assert gen.plain("**FAIL** (`x`) [file.txt](a/b.txt)") == "FAIL (x) file.txt"


def test_tables_are_read_with_escaped_pipes_and_without_the_rule_row() -> None:
    text = "intro\n\n| A | B |\n|---|:-:|\n| 1 | x \\| y |\n\nmiddle\n| C |\n|---|\n| 2 |"
    assert gen.tables_in(text) == [[["A", "B"], ["1", "x | y"]], [["C"], ["2"]]]


def test_a_section_ends_at_the_next_heading_of_its_level_or_at_the_end() -> None:
    text = "# T\n## 1. One\nbody\n### sub\nmore\n## 2. Two\nlast\n"
    assert gen.section(text, "## 1. One") == "body\n### sub\nmore\n"
    assert gen.section(text, "## 2. Two") == "last\n"
    assert gen.result_word("**BLOCKED** (S5-B1)") == "BLOCKED"


def test_the_schema_version_is_read_or_its_absence_raises() -> None:
    assert gen.schema_version('x = 1\nSCHEMA_VERSION = "1.11.0"\n') == "1.11.0"
    with pytest.raises(ValueError, match="no SCHEMA_VERSION"):
        gen.schema_version("nothing here")


# --------------------------------------------------------------------------------------------- pull requests


def test_a_pull_requests_story_comes_from_its_branch_then_its_title() -> None:
    assert _pr(1, "fix: x", "fix/US-52-save").story == "US-52"
    assert _pr(2, "US-07: y", "feature/other").story == "US-07"
    assert _pr(3, "S5: contracts", "chore/sprint-5").group == "Sprint 5 contracts and review"
    assert _pr(4, "fix: tests", "fix/tests").group == "Test fix"
    assert _pr(5, "US-07: y", "feature/US-07-y").group == "US-07"


def _fake_git(log: str, authors: str) -> gen.Git:
    def git(*args: str) -> str:
        return log if "--merges" in args else authors

    return git


def test_merges_read_each_pull_requests_branch_and_authors() -> None:
    log = "abc123\tMerge pull request #7 from team/feature/US-07-y\n"
    out = gen.merges(_fake_git(log, "paljalodara\nOm Pandya\npaljalodara\n"))
    assert out == {7: ("abc123", "feature/US-07-y", ("Pal Jalodara", "Om Pandya"))}


def test_a_merge_that_is_not_a_pull_requests_raises() -> None:
    with pytest.raises(ValueError, match="not a pull request's"):
        gen.merges(_fake_git("abc123\tMerge branch 'main'\n", ""))


def test_the_saved_list_must_agree_with_git() -> None:
    merged: gen.Merges = {7: ("abc", "feature/US-07-y", ("Ann Lee",))}
    row = {"number": 7, "title": "US-07: y", "mergedAt": "2026-11-21T05:41:33Z", "headRefName": "feature/US-07-y"}
    prs = gen.pull_requests({"pull_requests": [{**row, "mergeCommit": "abc"}]}, merged)
    assert prs == [gen.PullRequest(7, "US-07: y", "feature/US-07-y", "2026-11-21T05:41:33Z", ("Ann Lee",))]
    with pytest.raises(ValueError, match="list different pull requests"):
        gen.pull_requests({"pull_requests": []}, merged)
    with pytest.raises(ValueError, match="differs from git's"):
        gen.pull_requests({"pull_requests": [{**row, "mergeCommit": "zzz"}]}, merged)


def test_pull_requests_are_grouped_stories_first_and_named_once() -> None:
    prs = [
        _pr(3, "S5: review", "chore/sprint-5-check"),
        _pr(2, "US-10: b", "feature/US-10-b"),
        _pr(1, "US-9: a", "feature/US-9-a"),
        _pr(4, "US-9: c", "feature/US-9-c", ("Ann Lee", "Ben Roy")),
    ]
    rows = gen.pr_rows(prs)
    assert [r[1] for r in rows] == ["#1", "#4", "#2", "#3"]
    assert [str(r[0]) for r in rows] == [r"\story{US-9}", "", r"\story{US-10}", "Sprint 5 contracts and review"]
    assert rows[1][3] == "Ann Lee, Ben Roy"
    assert rows[0][4] == "21 Nov 2026"


# --------------------------------------------------------------------------------------------- the review check

CHECK_MD = """\
# Check

- **Checked by:** A Tester (QA), on 2 November 2026, 10:00 to 11:00 UTC.
- **Commit:** `main` at **`abc1234`** (merge).

## 1. Summary

**Verdict: Not yet: 1 failure.**

| Check | PASS | FAIL |
|---|---|---|
| C1 | 2 | 1 |

| ID | Failure | Owner |
|---|---|---|
| S5-F1 | **US-01** broke | Ann Lee |
| S5-B1 | blocked | Ben Roy |

- S4-F1 (US-01): still not met (S5-F1).

## 3. Results

### C1. Acceptance criteria

**US-01 First story** ([f.txt](f.txt): 3 cases pass)

| Story and criterion | Result | Proved by |
|---|---|---|
| 1 One box | PASS | t |
| 2 It works | **FAIL** (S5-F1) | t |

**D-81's carried items**

| Item | Result | Proved by |
|---|---|---|
| US-03 criterion 2: scored | **FAIL** (S5-F2) | t |
| The INP check (S4-F5) | PASS | t |

### C2. Live drills and staging

| Drill | Result |
|---|---|
| Off | PASS |

### C3. Demo items

| Item | Result |
|---|---|
| Demo | PASS |

### C4. CI, regression and scans

| Check | Result | Detail |
|---|---|---|
| Suite | PASS | 9 cases: 8 passed, 1 failed, 0 skipped |

## 8. Coverage

| | Lines | Branches |
|---|---|---|
| `app` | 90% | 80% |
"""


def test_the_check_is_read_into_its_parts() -> None:
    check = gen.parse_check(CHECK_MD)
    assert check.verdict == "Not yet: 1 failure."
    assert check.checked_on == "2 November 2026, 10:00 to 11:00 UTC"
    assert check.commit == "abc1234"
    assert check.backend == (9, 8, 1, 0)
    assert check.failures[1][0] == "S5-F1"
    assert check.became == ["S4-F1 (US-01): still not met (S5-F1)."]
    assert check.per_story == {"US-01": {"PASS": 1, "FAIL": 1}}
    assert check.drills[1] == ["Off", "PASS"]
    assert check.coverage[1][0] == "`app`"
    assert gen.check_cell("US-01", check) == "2 criteria: 1 PASS, 1 FAIL"
    assert gen.check_cell("US-03", check) == "criterion 2: FAIL (carried from Sprint 4)"
    assert gen.check_cell("US-02", check) == "not in the Sprint 5 check"


def test_a_check_without_its_verdict_raises() -> None:
    with pytest.raises(ValueError, match="verdict, date, commit or backend count"):
        gen.parse_check(CHECK_MD.replace("**Verdict:", "Verdict:"))


def test_check_tables_write_the_checks_own_words(tmp_path: Path) -> None:
    paths = gen.check_tables(tmp_path, gen.parse_check(CHECK_MD))
    assert [p.name for p in paths] == ["summary.tex", "failures.tex", "checks.tex", "became.tex", "check-coverage.tex"]
    assert r"S5-F1 & US-01 broke & Ann Lee \\" in (tmp_path / "failures.tex").read_text(encoding="utf-8")
    assert r"C4 CI and scans & Suite & PASS \\" in (tmp_path / "checks.tex").read_text(encoding="utf-8")


# --------------------------------------------------------------------------------------------- CI


def _ci_text(conclusion: str = "success") -> str:
    runs = [
        {"databaseId": 1, "workflowName": "CI", "conclusion": "success"},
        {"databaseId": 2, "workflowName": "Merge e2e", "conclusion": conclusion},
    ]
    return "\n".join(
        [
            "# header",
            "## runs",
            json.dumps(runs),
            "## job Merge e2e / merge-e2e / 10 / success",
            "##[group]Run npx playwright test -c x",
            "1 passed (1s)",
            "## job CI / backend / 11 / success",
            '##[group]Run pytest -q -m "not live" --cov --cov-report=term-missing',
            "..s.F [ 50%]",
            "..xE [100%]",
            "TOTAL   200   10   95%",
            "Required test coverage of 70.0% reached. Total coverage: 95.00%",
            "##[group]Run python -m venv x",
            ".. [100%]",
            "Required test coverage of 90.0% reached. Total coverage: 99.50%",
            "## job CI / backend-windows / 12 / success",
            '##[group]Run pytest -q -m "not live"',
            ".s [100%]",
            "## job CI / frontend / 13 / success",
            "##[group]Run npm test --if-present",
            "Test Files  4 passed (4)",
            "Tests  40 passed (40)",
            "## job CI / ml / 14 / success",
            "##[group]Run python -m pytest ml/tests -q",
            "7 passed, 1 skipped in 1s",
            "## job CI / quality-gate / 15 / success",
            "##[group]Run started=$(date +%s)",
            "gate.expected_survival: 0.99 rate",
            "gate.claims_kept: 12 claims",
            "The gate took 1 s.",
            "##[group]Run python -m evals.thresholds --check",
            "8 floors, 0 problems",
        ]
    )


def test_ci_numbers_are_read_from_the_saved_runs() -> None:
    ci = gen.ci_numbers(_ci_text())
    assert (ci.run_id, ci.e2e_run_id, ci.jobs, ci.all_success) == (1, 2, 6, True)
    assert ci.backend == {"passed": 5, "skipped": 1, "failed": 1, "errors": 1, "xfailed": 1}
    assert (ci.backend_cov, ci.backend_gate, ci.backend_stmts, ci.backend_missed) == (95.0, 70.0, 200, 10)
    assert (ci.nli["passed"], ci.nli_cov, ci.nli_gate) == (2, 99.5, 90.0)
    assert ci.windows["skipped"] == 1
    assert (ci.frontend_files, ci.frontend_tests, ci.ml_passed, ci.ml_skipped, ci.e2e_passed) == (4, 40, 7, 1, 1)
    assert (ci.survival, ci.claims_kept, ci.floors, ci.floor_problems) == ("0.99", "12", 8, 0)
    assert not gen.ci_numbers(_ci_text("failure")).all_success
    rows = gen.ci_rows(ci)
    assert rows[0][1] == "5 passed, 1 skipped, 1 failed"
    assert "190 of 200" in str(rows[0][2])


def test_a_missing_step_or_line_raises() -> None:
    _, jobs = gen.parse_ci(_ci_text())
    with pytest.raises(KeyError, match="no step starting"):
        jobs[0].step("nothing")
    with pytest.raises(ValueError, match="no line matching"):
        gen.number_in(["a", "b"], r"(\d+) passed")


# --------------------------------------------------------------------------------------------- the plans


def test_a_decisions_cells_are_read_or_its_absence_raises() -> None:
    register = "| ID | Decision | Why | Who |\n|---|---|---|---|\n| D-84 | Runs **Sat**. | Pace. | Om · 21 Nov |\n"
    assert gen.register_row(register, "D-84") == "Runs **Sat**."
    assert gen.register_row(register, "D-84", 3) == "Om · 21 Nov"
    with pytest.raises(ValueError, match="D-99 is not in"):
        gen.register_row(register, "D-99")


def test_requirements_match_only_the_same_set(tmp_path: Path) -> None:
    backlog = stories.load(None, str(ROOT))
    planned = [s for s in backlog if s.id in ("US-06", "US-38")]
    assert gen.requirements_match("FR-06, FR-11", planned)
    assert not gen.requirements_match("FR-06", planned)


def test_added_files_are_counted_by_folder_without_tests() -> None:
    text = "A\tbackend/app/memory/a.py\nA\tbackend/app/memory/b.py\nA\tbackend/app/x.py\nA\tbackend/tests/t.py\n"
    rows = gen.added_rows(text)
    assert [(str(a), b) for a, b in rows] == [(r"\src{backend/app/}", "1"), (r"\src{backend/app/memory/}", "2")]


# --------------------------------------------------------------------------------------------- the whole run


def test_main_writes_every_file_from_the_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    values = (tmp_path / "values.tex").read_text(encoding="utf-8")
    assert r"\setval{02-5-pr-first}{\#155}" in values
    assert r"\setval{02-5-lab6-match}{the same as}" in values


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_02_sprint_5.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_02_sprint_5.py"), run_name="__main__")
    assert exit_info.value.code == 0


def test_the_committed_files_are_up_to_date(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    for path in sorted(tmp_path.glob("*.tex")):
        assert path.read_text(encoding="utf-8") == (gen.DEFAULT_OUT / path.name).read_text(encoding="utf-8")


def test_a_story_plan_v2_only_starts_is_marked_so(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    status = (tmp_path / "status.tex").read_text(encoding="utf-8")
    assert r"\story{US-50} & Plan v2 (start only) &" in status
    assert r"\story{US-52} & neither plan &" in status
