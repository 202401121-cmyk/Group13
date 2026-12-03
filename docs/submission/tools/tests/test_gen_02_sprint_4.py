"""Tests for gen_02_sprint_4.py (DOC-02, Sprint 4). Offline: a made-up repository in a temporary folder, plus one run
against this repository's working tree to prove the committed tables are up to date."""

from __future__ import annotations

import json
import runpy
import sys
from collections import Counter
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_02_sprint_4 as gen
import stories

STORIES = """\
# EPICs: 1 Finding Things · 2 Checking Things

stories:
  - id: US-01
    title: First story
    req: [FR-01]
    epic: 1
    priority: Must
    points: 5
    sprint: 4
    tier: core
    role: shopper
    goal: to "type" a request
    benefit: I can start
    criteria: [One box]
  - id: US-02
    title: Second story
    req: [FR-02, NFR-01]
    epic: 2
    priority: Should
    points: 3
    sprint: 4
    tier: core
    role: shopper
    goal: a score
    benefit: I can choose
    criteria: [Scored]
  - id: US-03
    title: Third story
    epic: 1
    priority: Could
    points: 2
    sprint: 2
    tier: core
    role: developer
    goal: a check
    benefit: it is safe
    criteria: [Checked]
  - id: US-05
    title: Fifth story
    epic: 1
    priority: Could
    points: 1
    sprint: 5
    tier: core
    role: developer
    goal: a fix
    benefit: it works
    criteria: [Fixed]
"""

STATUS = """\
# Release check

## 5. Story status

| ID | Story | Owner | Status | Evidence |
|---|---|---|---|---|
| US-01 | First story | ann | met | yes |
| US-03 | Third story | Ben Roy (with Ann Lee) | partly met (1 of 2) | some |
"""

ROLES = """\
# Team

| Member | Role |
|---|---|
| Ann Lee | Engineer |
| Ben Roy | Tester |
"""

REGISTER = """\
# Register

| D-01 | Something else | why | who | Decided | where |
| D-68 | Sprint 4 runs Sun 15 to Thu 19 Nov 2026, review Thu 19 Nov; wave 1 starts. | why | who | Decided | x |
"""

README = """\
# Project

## Project status

| Sprint | Dates (2026) | Theme | State | Review check |
| --- | --- | --- | --- | --- |
| 3 | 11 – 15 Nov | Earlier | Ended | [Check](x.md) |
| 4 | 15 – 19 Nov | Smarter | In progress | Not run yet |

## Next
"""

CHECK = """\
# Sprint 4 review check

- **Checked by:** Ben Roy (QA), task #60 (S4-21), on 20 November 2026, 16:50 to 18:20 UTC.

## 1. Summary

**Verdict: Not yet: 2 failures (1 FAIL, 1 BLOCKED).**

| Check | PASS | FAIL | BLOCKED | N/A |
|---|---|---|---|---|
| C1 Acceptance criteria | 3 | 1 | 1 | 1 |

| ID | Failure | Owner |
|---|---|---|
| S4-F1 | US-01 criterion 2: the "box" is too big. More words | Ann Lee |
| S4-B1 | No full stop here | Ben Roy |

## 2. How it was checked

| Not | this |
|---|---|
| a | b |

| Run | What it did | Database | Caps |
|---|---|---|---|
| R1 | The "live" flow | on | 1, 2 |

#not a heading
### Decisions

1. Something.

## 3. Results by check

### C1. Acceptance criteria

| stray | row |

**US-01 First story** ([c1.txt](c1.txt): 3 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 One box | PASS | `test_x` | [f](f) |
| 2 Small box | **FAIL** (S4-F1) | y | f |

**US-05 Fifth story, the half**

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 Fixed | Part: PASS. Other: **BLOCKED** (S4-B1) | z | f |
| 2 Page | N/A | z | f |

**Sprint 3's carried gap (S4-1)**

| Check | Result | Proved by | File |
|---|---|---|---|
| A ranked product | PASS | R1 | f |

### C2. Live drills

| Drill | Result | Detail | File |
|---|---|---|---|
| Every "LLM" off | PASS | fine | f |

### C3. Demo items

| Item | Result | Detail | File |
|---|---|---|---|
| Ties | PASS | fine | f |

### C4. CI

| Check | Result | Detail | File |
|---|---|---|---|
| CI on main | **FAIL** (S4-F1) | bad | f |

## 4. Failures

**S4-F1. US-01 criterion 2.**
- Found:

  | Planner | Questions | Accuracy | Weight error |
  |---|---|---|---|
  | Fixed order | 8.0 | 0.600 | 1.023 |

**S4-F2. Something else.**

## 5. Ledger
"""

NEXT_CHECK = """\
# Sprint 5 check

**What Sprint 4's failures became:**
- S4-F1 (US-01): still not met (S5-F4).
- S4-B1 (private "prefs"): closed.

## 2. Next
"""

MERGES = """\
# merges
# PR | commit | time | author

10|aaaaaaa|2026-11-15T18:47:51+05:30|ann
12|bbbbbbb|2026-11-16T10:00:00+05:30|Ann Lee;Ben Roy
13|ccccccc|2026-11-17T10:00:00+05:30|Ben Roy
14|ddddddd|2026-11-18T10:00:00+05:30|Ben Roy
15|eeeeeee|2026-11-21T00:00:32+05:30|Ann Lee
"""

PRS = {
    "pull_requests": [
        {"number": 10, "title": 'US-01: a "box"', "state": "MERGED", "mergedAt": "2026-11-15T13:17:51Z"},
        {"number": 11, "title": "Test: closed", "state": "CLOSED", "mergedAt": None},
        {"number": 12, "title": "US-03: a fix", "state": "MERGED", "mergedAt": "2026-11-16T04:30:00Z"},
        {"number": 13, "title": "S4: contracts", "state": "MERGED", "mergedAt": "2026-11-17T04:30:00Z"},
        {"number": 14, "title": "US-05: a pull-in", "state": "MERGED", "mergedAt": "2026-11-18T04:30:00Z"},
        {"number": 15, "title": "docs: the README", "state": "MERGED", "mergedAt": "2026-11-20T18:30:33Z"},
    ]
}

CI_RUN = {
    "url": "https://example.invalid/runs/99",
    "createdAt": "2026-11-20T18:30:35Z",
    "jobs": [
        {
            "name": "backend",
            "conclusion": "success",
            "startedAt": "2026-11-20T18:30:00Z",
            "completedAt": "2026-11-20T18:31:40Z",
        },
        {
            "name": "backend-windows",
            "conclusion": "success",
            "startedAt": "2026-11-20T18:30:00Z",
            "completedAt": "2026-11-20T18:30:10Z",
        },
        {
            "name": "frontend",
            "conclusion": "success",
            "startedAt": "2026-11-20T18:30:00Z",
            "completedAt": "2026-11-20T18:30:10Z",
        },
        {
            "name": "ml",
            "conclusion": "success",
            "startedAt": "2026-11-20T18:30:00Z",
            "completedAt": "2026-11-20T18:30:10Z",
        },
        {
            "name": "quality-gate",
            "conclusion": "success",
            "startedAt": "2026-11-20T18:30:00Z",
            "completedAt": "2026-11-20T18:30:10Z",
        },
        {
            "name": "secrets",
            "conclusion": "failure",
            "startedAt": "2026-11-20T18:30:00Z",
            "completedAt": "2026-11-20T18:30:10Z",
        },
    ],
}

CI_LOGS = """\
# CI excerpt
backend | t | ....... [ 50%]
backend | t | ...                                                     [100%]
backend | t | TOTAL                                 100    3    97%
backend | t | Required test coverage of 70.0% reached. Total coverage: 97.00%
backend-windows | t | ss.F.E [100%]
frontend | t |  Test Files  2 passed (2)
frontend | t |       Tests  9 passed (9)
ml | t | 7 passed, 1 skipped in 2.52s
quality-gate | t | gate.expected_survival: 0.9922 rate
quality-gate | t | 69 floors, 0 problems
"""

PLANS = """\
sprint_plan:
  name: Smarter and safer
  planned_dates: 2 to 15 November 2026
  review: Saturday 14 November 2026
  scrum_master: Ann Lee
  points: 8
  goal: A goal.
  stories:
    - {id: US-01, points: 5, owner: "Ann Lee, with Ben Roy"}
    - {id: US-02, points: 3, owner: "Ben Roy"}
  demonstration: A demo.
  drill: A drill.
plan_v2:
  planned_dates: Mon 23 to Sun 29 Nov
  review: Sat 28 Nov
  points: "8 (+1 planned pull-ins)"
lab6:
  planned_dates: 2 to 15 Nov 2026
  requirements: [FR-01, FR-02, NFR-01]
  count: 3
"""

PEOPLE = "aliases:\n  ann: Ann Lee\n"


def make_root(tmp_path: Path, **changes: str) -> Path:
    files = {
        stories.STORIES_PATH: STORIES,
        stories.STATUS_PATH: STATUS,
        gen.ROLES: ROLES,
        gen.REGISTER: REGISTER,
        gen.README: README,
        gen.CHECK: CHECK,
        gen.NEXT_CHECK: NEXT_CHECK,
        gen.MERGES: MERGES,
        gen.PRS: json.dumps(PRS),
        gen.CI_RUN: json.dumps(CI_RUN),
        gen.CI_LOGS: CI_LOGS,
        gen.PLANS: PLANS,
        gen.PEOPLE: PEOPLE,
    }
    files.update({key: value for key, value in changes.items()})
    root = tmp_path / "repo"
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return root


@pytest.fixture
def sprint(tmp_path: Path) -> gen.Sprint:
    return gen.load(make_root(tmp_path))


# ---------------------------------------------------------------- readers


def test_merges_skip_comments_and_blank_lines() -> None:
    merges = gen.parse_merges(MERGES)
    assert [m.pr for m in merges] == [10, 12, 13, 14, 15]
    assert merges[1].authors == ("Ann Lee", "Ben Roy")


def test_display_names_read_the_member_column() -> None:
    assert gen.display_names(ROLES + "text\n| |\n") == {"Ann Lee", "Ben Roy"}


def test_people_map_names_and_refuse_strangers() -> None:
    people = gen.People({"ann": "Ann Lee"}, {"Ann Lee", "Ben Roy"})
    assert people("ann") == "Ann Lee"
    assert people.owner(None) == "-"
    assert people.owner("ann") == "Ann Lee"
    assert people.owner("Ben Roy (with ann)") == "Ben Roy (with Ann Lee)"
    with pytest.raises(ValueError, match="not a member"):
        people("Zed")


def test_group_of_needs_a_prefix() -> None:
    assert gen.group_of("US-04: x") == "US-04"
    assert gen.group_of("docs: x") == "docs"
    with pytest.raises(ValueError, match="prefix"):
        gen.group_of("Merge something")


def test_text_helpers() -> None:
    assert gen.plain("**FAIL** [a](b) `c`") == "FAIL a c"
    assert gen.typographic('a "b" c') == "a “b” c"
    assert gen.first_sentence("One. Two.") == "One."
    assert gen.first_sentence("Label: rest") == "Label:"
    assert gen.first_sentence("no stop") == "no stop"


def test_section_and_tables() -> None:
    assert "| a | b |" in gen.section(CHECK, "## 2. How it was checked")
    with pytest.raises(ValueError, match="no heading"):
        gen.section(CHECK, "## 9.")
    found = gen.tables("| a | b |\n|---|---|\n| 1 | 2 |")
    assert found == [[["a", "b"], ["1", "2"]]]


def test_result_of_reads_each_word() -> None:
    assert gen.result_of("PASS") == "PASS"
    assert gen.result_of("**FAIL** (x)") == "FAIL"
    assert gen.result_of("Part: PASS. Other: **BLOCKED**") == "BLOCKED"
    assert gen.result_of("N/A") == "N/A"
    with pytest.raises(ValueError, match="no result"):
        gen.result_of("maybe")


def test_criteria_results_by_story() -> None:
    results = gen.criteria_results(CHECK)
    assert list(results) == ["US-01", "US-05", "carried"]
    assert results["US-01"] == [("1 One box", "PASS"), ("2 Small box", "FAIL")]
    assert gen.counted(results["US-05"]) == Counter({"BLOCKED": 1, "N/A": 1})


def test_summary_failures_verdict_and_checker() -> None:
    assert gen.summary_rows(CHECK) == [["C1 Acceptance criteria", "3", "1", "1", "1"]]
    assert gen.failure_rows(CHECK) == [
        ["S4-F1", "US-01 criterion 2:", "Ann Lee"],
        ["S4-B1", "No full stop here", "Ben Roy"],
    ]
    assert gen.verdict(CHECK) == "Not yet: 2 failures (1 FAIL, 1 BLOCKED)"
    assert gen.checked_by(CHECK) == ("Ben Roy", "20 Nov 2026", "16:50 to 18:20 UTC")
    with pytest.raises(ValueError, match="verdict"):
        gen.verdict("nothing")
    with pytest.raises(ValueError, match="Checked by"):
        gen.checked_by("nothing")


def test_check_rows_runs_simulator_and_carried() -> None:
    assert gen.check_rows(CHECK) == [
        ["Drills and staging", "Every “LLM” off", "PASS"],
        ["Demo items", "Ties", "PASS"],
        ["CI and scans", "CI on main", "FAIL (S4-F1)"],
    ]
    assert gen.live_runs(CHECK) == [["R1", "The “live” flow", "on", "1, 2"]]
    with pytest.raises(ValueError, match="live-run"):
        gen.live_runs("## 2. How it was checked\n\n| a | b |\n")
    assert gen.interview_sim(CHECK) == [["Fixed order", "8.0", "0.600", "1.023"]]
    assert gen.became(NEXT_CHECK) == [
        ["S4-F1", "US-01", "still not met (S5-F4)."],
        ["S4-B1", "private “prefs”", "closed."],
    ]
    assert gen.became("**What Sprint 4's failures became:**\n- S4-F2 (US-02): ends here.") == [
        ["S4-F2", "US-02", "ends here."]
    ]
    with pytest.raises(ValueError, match="unexpected line"):
        gen.became("**What Sprint 4's failures became:**\n- odd line\n")


def test_d68_readme_and_ci_logs() -> None:
    assert gen.d68(REGISTER) == ("Sun 15 to Thu 19 Nov 2026", "Thu 19 Nov")
    with pytest.raises(ValueError, match="D-68"):
        gen.d68("| D-68 | nothing about dates |")
    assert gen.readme_row(README)[1] == "15 – 19 Nov"
    with pytest.raises(ValueError, match="Sprint 4 row"):
        gen.readme_row("## Project status\n\n| 1 | x |\n")
    counts = gen.test_counts(CI_LOGS)
    assert counts["backend"]["."] == 10
    assert counts["backend-windows"] == Counter({"s": 2, ".": 2, "F": 1, "E": 1})
    with pytest.raises(ValueError, match="no line"):
        gen.log_value(CI_LOGS, "ml", "nothing")


# ---------------------------------------------------------------- the chapter's data


def test_groups_not_merged_and_rows(sprint: gen.Sprint) -> None:
    assert list(sprint.merged_by_group()) == ["US-01", "US-03", "US-05", "S4", "docs"]
    assert [p.number for p in sprint.not_merged()] == [11]
    planned = gen.planned_rows(sprint)
    assert planned[0][3:] == ["Ann Lee", "#10", "1 of 2 passed; 1 FAIL", "met"]
    assert planned[1][3:] == ["-", "none", "not checked", "-"]
    others = gen.other_story_rows(sprint)
    assert others[0][2:] == ["2", "#12", "not in this check", "partly met (1 of 2)"]
    assert others[1][2:] == ["5", "#14", "0 of 2 passed; 1 BLOCKED, 1 N/A", "-"]
    reqs = gen.requirement_rows(sprint)
    assert [str(r[1]) for r in reqs] == [r"\story{US-01}", r"\story{US-02}", r"\story{US-02}"]
    prs = gen.pr_rows(sprint)
    assert prs[1][3] == "Ann Lee, Ben Roy"
    assert prs[3][0] == "S4"
    assert gen.author_rows(sprint) == [["Ann Lee", "3"], ["Ben Roy", "3"]]
    assert gen.front_rows(sprint)[0][1] == "As a shopper, I want to “type” a request, so that I can start."
    calendar = gen.calendar_rows(sprint)
    assert calendar[-1][1] == "15 Nov 2026 to 20 Nov 2026 (merges, UTC)"


def test_unknown_group_and_missing_merge_time(sprint: gen.Sprint) -> None:
    sprint.prs[13] = gen.PullRequest(13, "FE-9: odd", "MERGED", "2026-11-17T04:30:00Z")
    with pytest.raises(ValueError, match="unplaced"):
        sprint.merged_by_group()
    with pytest.raises(ValueError, match="no merge time"):
        gen.merged_utc(gen.PullRequest(1, "x", "OPEN", None))


def test_owners_agree_and_values(sprint: gen.Sprint) -> None:
    # US-02 has no owner in the release check, so the plan and the check can't agree.
    assert gen.owners_agree(sprint) is False
    values = gen.values(sprint)
    assert values["02s4-owners-agree"] == "not the same"
    assert values["02s4-req-agree"] == "match"
    assert values["02s4-not-merged"] == "#11"
    assert values["02s4-c1-rows"] == 5
    assert values["02s4-windows-skipped"] == 2
    assert values["02s4-ci-run"] == "99"


def test_owner_mismatch_and_no_closed_pull_requests(tmp_path: Path) -> None:
    status = STATUS + "| US-02 | Second story | Ann Lee | met | yes |\n"
    prs = {"pull_requests": [p for p in PRS["pull_requests"] if p["number"] != 11]}
    plans = PLANS.replace("[FR-01, FR-02, NFR-01]", "[FR-01, FR-09]")
    s = gen.load(make_root(tmp_path, **{stories.STATUS_PATH: status, gen.PRS: json.dumps(prs), gen.PLANS: plans}))
    assert gen.owners_agree(s) is False
    values = gen.values(s)
    assert values["02s4-not-merged"] == "none"
    assert values["02s4-req-agree"] == "do not match"
    assert [str(r[1]) for r in gen.requirement_rows(s)] == [r"\story{US-01}", "none"]
    plans_ok = PLANS.replace('owner: "Ben Roy"', 'owner: "Ann Lee"')
    s2 = gen.load(make_root(tmp_path / "b", **{stories.STATUS_PATH: status, gen.PLANS: plans_ok}))
    assert gen.owners_agree(s2) is True


def test_ci_rows(sprint: gen.Sprint) -> None:
    rows = {r[0]: r for r in gen.ci_job_rows(sprint)}
    assert rows["backend"][2:] == ["100", "pytest: 10 passed; line coverage 97.00%"]
    assert rows["backend-windows"][3] == "pytest: 2 passed, 2 skipped, 2 failed"
    assert rows["frontend"][3] == "Vitest: 9 of 9 tests passed in 2 files; no coverage step"
    assert rows["ml"][3] == "pytest: 7 passed, 1 skipped"
    assert rows["quality-gate"][3] == "expected survival 0.9922; 69 floors, 0 problems"
    assert rows["secrets"][1:] == ["failure", "10", "secret scan"]


def test_generate_and_main(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_root(tmp_path)
    assert gen.main(["--root", str(root)]) == 0
    assert "wrote" in capsys.readouterr().out
    out = root / gen.DOC / "generated"
    assert (out / "values.tex").is_file()
    assert r"\label{02s4:tab:prs}" in (out / "pull-requests.tex").read_text(encoding="utf-8")


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = make_root(tmp_path)
    monkeypatch.setattr(sys, "argv", ["gen_02_sprint_4.py", "--root", str(root), "--out", str(tmp_path / "o")])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_02_sprint_4.py"), run_name="__main__")
    assert exit_info.value.code == 0
    assert (tmp_path / "o" / "carried.tex").is_file()


def test_the_committed_tables_are_up_to_date(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    committed = stories.repo_root() / gen.DOC / "generated"
    for path in sorted(tmp_path.glob("*.tex")):
        assert path.read_text(encoding="utf-8") == (committed / path.name).read_text(encoding="utf-8"), path.name
