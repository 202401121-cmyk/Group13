from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_02_sprint_3 as gen
import gen_helpers as gh
import stories

CHECK_MD = """\
# A made-up review check

- **Checked by:** Ann Lee (QA), task #1, on 2 March 2026, 09:00 to 10:00 UTC.
- **Commit:** `main` at **`abc1234`** (Merge pull request #9). CI run 123 passed
  all jobs.

## 1. Summary

**Verdict: Not yet: 1 failure.**

| Check | PASS | FAIL | BLOCKED | Not met yet, as it stands |
|---|---|---|---|---|
| C1 [Criteria](x.md) | 2 | 1 | 0 | 1 |
| **Total** | **2** | **1** | **0** | **1** |

| ID | Failure | Suggested owner |
|---|---|---|
| F1 | `It` broke | Ann |

### C1. Acceptance criteria

| Stray | table before any story |
|---|---|

**US-01 First story** ([c1.txt](c1.txt): 1,204 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 One | PASS | Tests | f |
| 2 Two | **FAIL** (F1) | Live | f |
| 3 Three | Not met yet, as it stands | Later | f |

**US-03 Third story** (3 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 One | PASS for the page part | Tests | f |

### C2. Other

### C3. CI

| Check | Result | Detail | File |
|---|---|---|---|
| CI | PASS | all `green` | f |
"""


def test_names_cells_and_tables() -> None:
    assert gen.display_name("paljalodara") == "Pal Jalodara"
    assert gen.display_name("Om Pandya") == "Om Pandya"
    assert gen.plain(" **Bold** [link](u) `code` ") == "Bold link code"
    assert gen.split_row(r"| a | b \| c |") == ["a", "b | c"]
    assert gen.table_after(CHECK_MD, "### C3.") == [["CI", "PASS", "all `green`", "f"]]
    assert gen.table_after(CHECK_MD, "| ID | Failure |") == [["F1", "`It` broke", "Ann"]]
    with pytest.raises(ValueError, match="no line starting"):
        gen.table_after(CHECK_MD, "### C9.")


def test_table_after_needs_rows() -> None:
    with pytest.raises(ValueError, match="no table after"):
        gen.table_after("# T\n\n| a |\n|---|\n\ntext\n", "# T")


def test_results_and_criteria() -> None:
    checks = gen.parse_criteria(CHECK_MD)
    assert list(checks) == ["US-01", "US-03"]
    first = checks["US-01"]
    assert (first.title, first.cases) == ("First story", 1204)
    assert first.summary() == "PASS 1 of 3; FAIL 1; not met yet 1"
    assert checks["US-03"].summary() == "PASS 1 of 1"
    with pytest.raises(ValueError, match="unknown result"):
        gen.result_kind("BLOCKED")


def test_summary() -> None:
    summary = gen.parse_summary(CHECK_MD)
    assert summary.verdict == "Not yet: 1 failure"
    assert (summary.checked_by, summary.date, summary.commit, summary.ci_run) == (
        "Ann Lee",
        "2 Mar 2026",
        "abc1234",
        "123",
    )
    assert summary.rows[-1][0] == "**Total**"
    assert summary.failures == [["F1", "`It` broke", "Ann"]]
    with pytest.raises(ValueError, match="not where it was"):
        gen.parse_summary("nothing here")


MERGES = (
    "# a comment\n"
    "\n"
    "sha\t2026-01-01T00:00:00+05:30\t1\tMerge pull request #1\tpaljalodara:2;Om Pandya:1\n"
    "sha\t2026-01-01T00:00:00+05:30\t2\tMerge pull request #2\tAnn Lee:1\n"
)


def _pr(number: int, title: str, branch: str) -> dict[str, object]:
    return {"number": number, "title": title, "headRefName": branch, "mergedAt": "2026-01-02T03:04:05Z"}


def test_pull_requests_and_their_groups() -> None:
    prs = gen.load_prs([_pr(2, "S3: x", "chore/x"), _pr(1, "US-01: y", "feature/US-01-y")], MERGES)
    assert [p.number for p in prs] == [1, 2]
    assert prs[0].authors == ("Pal Jalodara", "Om Pandya")
    assert [p.group for p in prs] == ["US-01", "S3"]
    assert gen.PullRequest(3, "fix: z", "fix/z", "", ()).group == "other"
    with pytest.raises(ValueError, match="no merge for pull request #3"):
        gen.load_prs([_pr(3, "x", "y")], MERGES)
    with pytest.raises(ValueError, match="list different pull requests"):
        gen.load_prs([_pr(1, "x", "y")], MERGES)


CI_TXT = """\
# header
job\tbackend\tsuccess\ta\tb
job\tfront\tsuccess\ta\tb
job\tml\tsuccess\ta\tb
job\tsecrets\tsuccess\ta\tb
## log backend
2026-01-01T00:00:00Z ...s [ 50%]
# a comment inside a log
2026-01-01T00:00:01Z .. [100%]
Required test coverage of 70.0% reached. Total coverage: 97.50%
## log front
      Tests  12 passed (12)
## log ml
2026-01-01T00:00:00Z .... [ 10%]
7 passed in 1.0s
"""


def test_ci_jobs() -> None:
    jobs = {j.name: j for j in gen.parse_ci(CI_TXT)}
    assert jobs["backend"] == gen.CiJob("backend", "success", 5, 1, "97.50")
    assert jobs["front"] == gen.CiJob("front", "success", 12, 0, None)
    assert jobs["ml"] == gen.CiJob("ml", "success", 7, 0, None)
    assert jobs["secrets"] == gen.CiJob("secrets", "success")
    rows = gen.ci_rows([jobs["backend"], jobs["secrets"]])
    assert rows[0][2:] == ["5 passed, 1 skipped", gh.Raw(r"97.50\,\%")]
    assert "notmeasured" in str(rows[1][2]) and "notmeasured" in str(rows[1][3])


def test_d68_range() -> None:
    assert gen.d68_range("| D-68 | ... Sprint 3 ran 11 to 15 Nov. |") == "11 to 15 Nov"
    with pytest.raises(ValueError, match="D-68"):
        gen.d68_range("nothing")


def _story(sid: str, status: str | None) -> stories.Story:
    return stories.Story(sid, f"Title {sid}", (), 1, "Must", 3, 3, "core", "r", "g", "b", ("c",), status=status)


PLAN = {
    "sprint_plan_v1": {"stories": [{"id": "US-01", "owner": "Ann"}, {"id": "US-02", "owner": "Ben"}]},
    "plan_v2": {"pull_ins": [{"id": "US-07", "owner": "Manu"}]},
}


def _backlog() -> stories.Backlog:
    ids = ["US-01", "US-02", "US-07", "US-38", "US-46", "US-12"]
    return stories.Backlog(tuple(_story(i, None if i == "US-02" else "met") for i in ids))


def test_story_rows_handle_missing_checks_prs_and_status() -> None:
    checks = {"US-01": gen.StoryCheck("US-01", "t", 1, ["PASS"])}
    prs = [gen.PullRequest(5, "US-01: a", "feature/US-01-a", "2026-01-02", ("Ann",))]
    rows = gen.story_rows(_backlog(), PLAN, checks, prs)
    assert rows[0][3:] == ["Ann", "#5", "PASS 1 of 1", "met"]
    assert rows[1][4:] == ["none", "not checked", "no status"]
    assert [r[3] for r in rows[2:]] == ["Manu", "Harshkumar Kodavala (D-64)", "not named in the plans"]
    assert rows[2][1] == "Title US-07 (pull-in from Plan v2)"


def test_pr_rows_group_and_skip_empty_groups() -> None:
    prs = [
        gen.PullRequest(5, "US-01: a", "feature/US-01-a", "2026-01-02T00:00:00Z", ("Ann",)),
        gen.PullRequest(6, "US-12: b", "fix/US-12-b", "2026-01-03T00:00:00Z", ("Ben", "Ann")),
        gen.PullRequest(7, "fix: c", "fix/c", "2026-01-04T00:00:00Z", ("Om",)),
    ]
    rows = gen.pr_rows(prs, _backlog(), PLAN)
    labels = [str(r[0]) for r in rows if "multicolumn" in str(r[0])]
    assert len(labels) == 3
    assert "US-01 Title US-01" in labels[0] and "US-12 Title US-12" in labels[1] and "Fixes" in labels[2]
    assert ["#6", "US-12: b", "Ben, Ann", "3 Jan 2026"] in rows


def test_main_writes_from_the_real_sources(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    values = (tmp_path / "values.tex").read_text(encoding="utf-8")
    assert r"\setval{02s3-pr-count}{33}" in values


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_02_sprint_3.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_02_sprint_3.py"), run_name="__main__")
    assert exit_info.value.code == 0


def test_the_committed_files_are_up_to_date(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    for path in sorted(tmp_path.iterdir()):
        assert path.read_text(encoding="utf-8") == (gen.DEFAULT_OUT / path.name).read_text(encoding="utf-8")
