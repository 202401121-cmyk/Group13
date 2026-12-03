from __future__ import annotations

import runpy
import shutil
import sys
from pathlib import Path

import pytest
from conftest import STATUS_MD, STORIES_YAML, TOOLS

import banned_words
import gen_02_sprint_6 as gen
import stories

ROSTER = ["Ann Lee", "Ben Roy", "Yashkumar Patel", "Jenish Kavad"]
ROLES = "| Member | Role |\n|---|---|\n| Ann Lee | QA |\n| Ben Roy | ML |\n"


def _backlog(tmp_path: Path, stories_yaml: str = STORIES_YAML, status_md: str = STATUS_MD) -> stories.Backlog:
    (tmp_path / "backlog").mkdir(parents=True, exist_ok=True)
    (tmp_path / "backlog" / "stories.yaml").write_text(stories_yaml, encoding="utf-8")
    (tmp_path / "docs" / "reviews").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "reviews" / "sprint-6-check.md").write_text(status_md, encoding="utf-8")
    return stories.load(root=str(tmp_path))


def _pr(number: int, title: str, branch: str = "fix/x", authors: tuple[str, ...] = ("Ann Lee",)) -> gen.PullRequest:
    return gen.PullRequest(number, title, branch, "2026-12-01T10:00:00Z", authors)


# ------------------------------------------------------------------------------------------------ names and tables


def test_members_reads_the_roster_and_refuses_an_empty_file() -> None:
    assert gen.members(ROLES) == ["Ann Lee", "Ben Roy"]
    with pytest.raises(ValueError, match="no member table"):
        gen.members("no table here\n")


def test_display_name_maps_git_spellings_and_refuses_strangers() -> None:
    assert gen.display_name("JenishKavad", ROSTER) == "Jenish Kavad"
    assert gen.display_name("Ann Lee", ROSTER) == "Ann Lee"
    with pytest.raises(ValueError, match="not a member"):
        gen.display_name("Someone Else", ROSTER)


def test_owner_display_replaces_spellings_and_checks_each_name() -> None:
    assert gen.owner_display(None, ROSTER) == ""
    assert gen.owner_display("Yash Patel (with Ann Lee)", ROSTER) == "Yashkumar Patel (with Ann Lee)"
    with pytest.raises(ValueError, match="not a member"):
        gen.owner_display("Ann Lee, Zed Q", ROSTER)


def test_find_table_finds_the_right_table_and_stops_at_its_end() -> None:
    text = "| A | B |\n|---|---|\n| 1 | 2 |\n\n| X | Y |\n|---|---|\n| 3 | 4 |\n| 5 | 6 |\nafter\n| 7 | 8 |\n"
    assert gen.find_table(text, ["X", "Y"]) == [["3", "4"], ["5", "6"]]
    with pytest.raises(ValueError, match="no table headed"):
        gen.find_table(text, ["Q"])


def test_plain_keeps_link_words_and_drops_marks() -> None:
    assert gen.plain("**PASS**: see [run 1](a/b.txt) and `x`") == "PASS: see run 1 and x"


def test_check_facts_reads_verdict_date_and_range() -> None:
    text = (
        "- **Checked by:** Ann Lee, on 3 December 2026 (India time).\n**Verdict: Not yet.** More.\n"
        "- **Sprint 6** is #10 to #12: 3 pull requests, merged\n"
    )
    assert gen.check_facts(text) == {"verdict": "Not yet", "date": "3 December 2026", "first": "10", "last": "12",
                                     "count": "3"}  # fmt: skip
    with pytest.raises(ValueError, match="not found"):
        gen.check_facts("nothing")


# ------------------------------------------------------------------------------------------------ pull requests


def test_a_pull_request_belongs_to_its_branch_story_else_its_title_story() -> None:
    assert _pr(1, "fix: things (US-12, US-38)", "fix/US-49-x").stories == ["US-49", "US-12", "US-38"]
    assert _pr(2, "fix: things (US-12, US-12)").story == "US-12"
    assert _pr(3, "fix: no story").story is None


def test_pull_requests_sorts_and_maps_authors() -> None:
    data = {
        "pull_requests": [
            {"number": 5, "title": "b", "branch": "x", "merged_at": "t", "commit_authors": ["JenishKavad"]},
            {"number": 4, "title": "a", "branch": "y", "merged_at": "t", "commit_authors": ["Ann Lee"]},
        ]
    }
    prs = gen.pull_requests(data, ROSTER)
    assert [p.number for p in prs] == [4, 5]
    assert prs[1].authors == ("Jenish Kavad",)


def test_title_tex_drops_the_prefix_quotes_typographically_and_withholds_tool_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hashes, allow = frozenset[str](), frozenset[str]()
    assert gen.title_tex('US-37: a "share" link & more', hashes, allow) == "a “share” link \\& more"
    assert gen.title_tex("fix: thresholds --write", hashes, allow) == "fix: thresholds -{}-write"
    monkeypatch.setattr(banned_words, "check_line", lambda line, h, a: iter([("x", "y")]))
    assert gen.title_tex("anything", hashes, allow) == gen.WITHHELD


def test_prs_by_story_and_pr_list() -> None:
    prs = [_pr(1, "US-01: a"), _pr(2, "fix: b (US-01, US-03)")]
    by_story = gen.prs_by_story(prs)
    assert gen.pr_list(by_story["US-01"]) == "#1, #2"
    assert gen.pr_list(by_story["US-03"]) == "#2"
    assert gen.pr_list([]) == "none"


# ------------------------------------------------------------------------------------------------------------- CI

CI_TEXT = """\
# a comment

run 1 | CI | push | success | t
job 11 | backend | success | a | b
job 12 | secrets | success | a | b
run 2 | Merge e2e | push | success | t
job 21 | merge-e2e | success | a | b
== backend :: pytest -q -m "not live and not timing" --cov
....s...                                                                  [ 50%]
..
TOTAL   100      0   40      0   100%
== backend :: pytest -q -m "timing and not live"
..
== backend :: python -m scripts.check_coverage
app/auth             100.0%   (8 of 8 statements, gate 100%)
Coverage gates passed: 100% on core modules, 100% on app/decide/.
== backend :: python -m scripts.coverage_exclusions --check
docs/testing/coverage-exclusions.md is up to date: 7 marker(s), each with its reason.
== backend :: python -m venv "$RUNNER_TEMP/nli-venv"
..s [100%]
TOTAL          32     1     4      1    95%
Required test coverage of 90.0% reached. Total coverage: 95.12%
== backend-windows :: pytest -q -m "not live"
.......ss..s [100%]
== frontend :: npm test -- --coverage
Test Files  3 passed (3)
Tests  30 passed (30)
All files          |     100 |      100 |   99.79 |     100 |
== ml :: python -m pytest ml/tests -q --cov=ml/scripts
...s [100%]
TOTAL    40      0   10      0   100%
4 passed, 0 skipped in 1.0s
== merge-e2e :: npx playwright test -c x
6 passed (1.5m)
"""


def test_parse_ci_and_its_values() -> None:
    ci = gen.parse_ci(CI_TEXT)
    assert ci.runs == {"1": ("CI", "success"), "2": ("Merge e2e", "success")}
    assert ci.jobs[2] == ("2", "merge-e2e", "success")
    values = gen.ci_values(ci)
    assert values["02-6-be-fast-tests"] == 10
    assert values["02-6-be-fast-skipped"] == 1
    assert values["02-6-be-tests"] == 12
    assert values["02-6-be-win-skipped"] == 3
    assert values["02-6-ci-jobs"] == 2
    assert values["02-6-ci-jobs-passed"] == 2
    assert values["02-6-be-markers"] == 7
    assert values["02-6-be-gate-count"] == 1
    assert values["02-6-fe-funcs"] == r"99.79\,\%"
    assert values["02-6-ml-tests"] == 4
    assert values["02-6-e2e-passed"] == 6
    rows = gen.ci_job_rows(ci)
    assert rows[1] == ["CI", "secrets", "success", "no test counts saved"]
    assert gen.gate_rows(ci) == [[r"\src{backend/app/auth}", "8", "8", r"100.0\,\%", r"100\,\%"]]


def test_parse_ci_with_no_steps() -> None:
    assert gen.parse_ci("run 1 | CI | push | success | t\n").steps == []


def test_ci_values_refuse_counts_that_disagree() -> None:
    with pytest.raises(ValueError, match="ml progress"):
        gen.ci_values(gen.parse_ci(CI_TEXT.replace("4 passed, 0 skipped", "5 passed, 0 skipped")))
    with pytest.raises(ValueError, match="Windows"):
        gen.ci_values(gen.parse_ci(CI_TEXT.replace(".......ss..s [100%]", ".......ss.. [100%]")))


def test_ci_lookups_say_what_is_missing() -> None:
    ci = gen.parse_ci(CI_TEXT)
    with pytest.raises(ValueError, match="no step"):
        ci.step("nope", "x")
    with pytest.raises(ValueError, match="not found"):
        ci.step("merge-e2e", "npx").find("absent")


# ------------------------------------------------------------------------------------------------ story tables

SPRINT6_YAML = STORIES_YAML.replace("sprint: 1\n    tier: core\n    role: shopper\n    goal: a score", "sprint: 6\n    "
                                    "tier: core\n    role: shopper\n    goal: a score")  # fmt: skip
STATUS_ALL = """\
## 5. Story status

| ID | Story | Owner | Status | Evidence |
|---|---|---|---|---|
| US-01 | First story | Ann Lee | met | x |
| US-02 | Second story | Ben Roy | not met | x |
| US-03 | Third story | Yash Patel (with Ann Lee) | partly met (1 of 2) | x |
"""


def test_status_counts_cover_every_word(tmp_path: Path) -> None:
    text = STATUS_ALL + "| US-04 | Fourth | Ann Lee | cancelled | x |\n| US-05 | Fifth | Ann Lee | unclear | x |\n"
    extra = (
        "  - id: US-04\n    title: Fourth\n    epic: 1\n    priority: Could\n    points: 1\n    sprint: 6\n"
        "    tier: plus\n    role: r\n    goal: g\n    benefit: b\n    criteria: [c]\n"
        "  - id: US-05\n    title: Fifth\n    epic: 1\n    priority: Could\n    points: 1\n    sprint: 6\n"
        "    tier: plus\n    role: r\n    goal: g\n    benefit: b\n    criteria: [c]\n"
        "  - id: US-06\n    title: Sixth\n    epic: 1\n    priority: Could\n    points: 1\n    sprint: 6\n"
        "    tier: plus\n    role: r\n    goal: g\n    benefit: b\n    criteria: [c]\n"
    )
    backlog = _backlog(tmp_path, STORIES_YAML + extra, text)
    assert gen.status_counts(backlog) == {"met": 1, "partly": 1, "not": 1, "cancelled": 1, "other": 2}


def test_planned_other_and_not_completed_rows(tmp_path: Path) -> None:
    backlog = _backlog(tmp_path, SPRINT6_YAML, STATUS_ALL)
    by_story = gen.prs_by_story([_pr(7, "US-03: x"), _pr(8, "US-01: y")])
    planned = gen.planned_rows(backlog, by_story, ROSTER)
    assert planned == [[r"\story{US-03}", "Third story", "core", "8", "Yashkumar Patel (with Ann Lee)", "#7",
                        "partly met (1 of 2)"]]  # fmt: skip
    assert gen.other_rows(backlog, by_story) == [[r"\story{US-01}", "First story", "1", "#8", "met"]]
    rows = gen.not_completed_rows(backlog, ROSTER)
    assert [r[0] for r in rows] == [r"\story{US-02}", r"\story{US-03}"]


def test_planned_rows_without_a_status(tmp_path: Path) -> None:
    backlog = _backlog(tmp_path, SPRINT6_YAML, STATUS_MD.replace("| US-03 | Third story", "| US-09 | Other"))
    assert gen.planned_rows(backlog, {}, ROSTER)[0][-1] == "not in the release check"


def test_requirement_rows(tmp_path: Path) -> None:
    backlog = _backlog(tmp_path)
    rows = gen.requirement_rows(["FR-01", "FR-09"], backlog, gen.prs_by_story([_pr(1, "US-01: a")]))
    assert rows == [[r"\req{FR-01}", r"\story{US-01} (S1)", r"\story{US-01}"], [r"\req{FR-09}", "none", "none"]]


def test_pr_rows_group_by_story_with_no_story_last(tmp_path: Path) -> None:
    backlog = _backlog(tmp_path)
    prs = [_pr(3, "fix: no story"), _pr(2, "US-03: b"), _pr(1, "US-01: a"), _pr(4, "US-01: c")]
    rows = gen.pr_rows(prs, backlog, frozenset(), frozenset())
    assert [(r[0], r[1]) for r in rows] == [
        (r"\story{US-01}", "#1"),
        ("", "#4"),
        (r"\story{US-03}", "#2"),
        ("none", "#3"),
    ]
    assert rows[0][4] == "1 Dec 2026, 10:00"


def test_member_rows() -> None:
    rows = gen.member_rows([_pr(1, "a"), _pr(2, "b", authors=("Ben Roy",))], ["Ann Lee", "Ben Roy"])
    assert rows == [["Ann Lee", "1", "#1"], ["Ben Roy", "1", "#2"]]


CHECK_MD = """\
| Check | Result |
|---|---|
| Staging health | PASS: ok |
| Demo | FAIL: [log](a.txt) |

| Demo step | Time | What the shopper saw | Result |
|---|---|---|---|
| 1. Asked | 10 s | **it** | PASS |
| 3. Memory | | Not run | BLOCKED |

| ID | Failure | Owner |
|---|---|---|
| S6-F1 | providers | Ann Lee (Render), Ben Roy (keys) |
| S6-B1 | blocked | Ann Lee, with Ben Roy |
"""


def test_check_demo_and_failure_rows() -> None:
    assert gen.check_rows(CHECK_MD) == [["Staging health", "PASS: ok"], ["Demo", "FAIL: log"]]
    assert gen.demo_rows(CHECK_MD) == [["1. Asked", "10 s", "it", "PASS"], ["3. Memory", "not timed", "Not run",
                                                                              "BLOCKED"]]  # fmt: skip
    assert gen.failure_rows(CHECK_MD, ROSTER)[1] == ["S6-B1", "blocked", "Ann Lee, with Ben Roy"]
    with pytest.raises(ValueError, match="not a member"):
        gen.failure_rows(CHECK_MD.replace("Ben Roy (keys)", "Zed (keys)"), ROSTER)


def test_carried_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    backlog = _backlog(tmp_path, SPRINT6_YAML, STATUS_ALL)
    monkeypatch.setattr(gen, "CARRIED", (("S5-F1", "US-03"), ("S5-F7", None), ("S5-B2", None)))
    check5 = "| ID | Failure | Owner |\n|---|---|---|\n| S5-F1 | a | b |\n| S5-F7 | c | d |\n| S5-B2 | e | f |\n"
    rows = gen.carried_rows(check5, CHECK_MD, backlog, gen.prs_by_story([_pr(9, "US-03: x")]))
    assert rows == [
        ["S5-F1", r"\story{US-03}", "#9", "partly met (1 of 2)"],
        ["S5-F7", "none", "none", "Not named in the Sprint 6 release check"],
        ["S5-B2", "none", "none", "Staging health: PASS: ok"],
    ]
    with pytest.raises(ValueError, match="has no row S5-F7"):
        gen.carried_rows(check5.replace("S5-F7", "S5-F9"), CHECK_MD, backlog, {})


def test_dates_rows() -> None:
    plans = {
        "original_plan": {"version": "1.0", "date": "2026-10-14", "start": "2026-11-30", "end": "2026-12-13",
                          "review": "2026-12-12"},
        "plan_v2": {"date": "2026-11-03", "start": "2026-12-07", "end": "2026-12-13", "review": "2026-12-12"},
        "lab6": {"start": "2026-11-30", "end": "2026-12-13"},
    }  # fmt: skip
    rows = gen.dates_rows(plans, {"date": "3 December 2026"}, [_pr(1, "a"), _pr(2, "b")])
    assert rows[0] == ["Sprint plan 1.0 (14 Oct 2026)", "30 Nov 2026", "13 Dec 2026", "12 Dec 2026"]
    assert rows[3][3] == "release check, 3 December 2026"


def test_coverage_rows(tmp_path: Path) -> None:
    backlog = _backlog(tmp_path, SPRINT6_YAML, STATUS_ALL)
    rows = gen.coverage_rows(backlog, gen.prs_by_story([_pr(1, "US-01: a")]))
    assert len(rows) == len(gen.COVERAGE_ITEMS) + 2
    assert rows[-2][1] == r"Table~\ref{02-6:tab:other}"
    assert rows[-1][1] == r"Table~\ref{02-6:tab:planned}"


# ------------------------------------------------------------------------------------------------ whole document


def test_generate_refuses_plan_points_that_differ_from_the_backlog(tmp_path: Path) -> None:
    root = tmp_path / "root"
    for rel in (gen.CHECK_PATH, gen.CHECK5_PATH, gen.ROLES_PATH, gen.PRS_PATH, gen.CI_PATH, gen.SCHEMA_PATH):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(gen.ROOT / rel, root / rel)
    plans = (gen.ROOT / gen.PLANS_PATH).read_text(encoding="utf-8").replace("  points: 49", "  points: 50")
    (root / gen.PLANS_PATH).write_text(plans, encoding="utf-8")
    with pytest.raises(ValueError, match="points differ"):
        gen.generate(tmp_path / "out", stories.load(), root)


def test_main_writes_from_the_real_sources(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    assert (tmp_path / "values.tex").is_file()


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_02_sprint_6.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_02_sprint_6.py"), run_name="__main__")
    assert exit_info.value.code == 0


def test_the_committed_files_are_up_to_date(tmp_path: Path) -> None:
    written = gen.generate(tmp_path, stories.load())
    for path in written:
        committed = (gen.DEFAULT_OUT / path.name).read_text(encoding="utf-8")
        assert path.read_text(encoding="utf-8") == committed, path.name
