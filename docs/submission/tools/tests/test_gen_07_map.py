"""Tests of DOC-07's map and its checks, on a made-up repository, and of the committed map."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import TOOLS

import gen_07_map as gmap
import stories

BACKLOG = """\
# EPICs: 1 Finding Things · 2 Checking Things

stories:
  - {id: US-01, title: First, epic: 1, priority: Must, points: 5, sprint: 1, tier: core, role: shopper,
     goal: to type, benefit: I can start, criteria: [At most 10 words, It works]}
  - {id: US-02, title: Second, epic: 2, priority: Could, points: 3, sprint: 2, tier: plus, role: developer,
     goal: a check, benefit: it is safe, criteria: [Checked]}
"""

STATUS = """\
## 5. Story status

| ID | Story | Owner | Status | Evidence |
|---|---|---|---|---|
| US-01 | First | Ann Lee | partly met (1 of 2) | Check: 1 of 2 |
| US-02 | Second | Ben Roy | cancelled | Not built |
"""

CI_RUNS: dict[str, Any] = {
    "runs": [
        {
            "databaseId": 46985233791,
            "createdAt": "2026-12-02T22:27:00Z",
            "headSha": "8cb6d2549e",
            "conclusion": "success",
            "jobs": [{"conclusion": "success"}, {"conclusion": "success"}],
            "summary_lines": [{"line": "Test Files  3 passed (3)"}, {"line": "Tests  30 passed (30)"}],
        },
        {
            "databaseId": 46985233743,
            "createdAt": "2026-12-02T22:27:00Z",
            "headSha": "8cb6d2549e",
            "conclusion": "success",
            "jobs": [],
            "summary_lines": [{"line": "40 passed, 1 skipped in 3s"}, {"line": "6 passed (1m)"}],
        },
    ]
}


def entry(n: int, result: str, **changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "n": n,
        "technique": "EP",
        "input": "A request.",
        "expected": "It is read.",
        "result": result,
        "actual": "The tests passed.",
        "record": ["docs/record.md"],
        "evidence": [{"test": "backend/tests/test_a.py::test_one"}],
    }
    base.update(changes)
    return base


def good_map() -> dict[str, Any]:
    return {
        "US-01": [
            entry(
                1,
                "pass",
                input="A request of 10 words.",
                record=["docs/record.md", gmap.CI_PATH],
                evidence=[{"ci": "46985233791"}],
            ),
            entry(2, "fail", evidence=[{"test": "frontend/a.test.ts::keeps it short"}, {"eval": "docs/record.md"}]),
        ],
        "US-02": [entry(1, "cancelled", evidence=[{"doc": "docs/record.md"}, {"pr": 7}], note="Why.")],
    }


def make_root(root: Path, the_map: dict[str, Any] | None = None) -> Path:
    """A made-up repository holding a backlog, a status table, two test files, a record, the CI record and a map."""
    files = {
        stories.STORIES_PATH: BACKLOG,
        stories.STATUS_PATH: STATUS,
        "backend/tests/test_a.py": "LIMIT = 1_000\n\nasync def test_one():\n    pass\n",
        "frontend/a.test.ts": "it('keeps it short', () => {});\n",
        "docs/record.md": "Recorded: 1 of 2 passed, 3.50 s.\n",
        gmap.CI_PATH: json.dumps(CI_RUNS),
        gmap.MAP_PATH: yaml.safe_dump(the_map or good_map(), sort_keys=False),
    }
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return root


def problems(root: Path, the_map: dict[str, Any], *, complete: bool = True) -> list[str]:
    return gmap.validate(gmap.parse(the_map), stories.load(root=str(root)), root, complete=complete)


def test_numbers_leave_out_ids_and_paths() -> None:
    text = "US-01 and #137 in sprint 4: 1,000 rows, 66990.0 rupees, 0.50 of docs/a1.md on 8cb6d25"
    assert gmap.numbers_in(text) == {"1000", "66990", "0.50"}


def test_numbers_of_a_file_and_of_a_missing_file(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    assert "1000" in gmap._file_numbers(str(root / "backend/tests/test_a.py"))
    assert gmap._file_numbers(str(root / "nothing.txt")) == frozenset()


def test_evidence_path_and_name() -> None:
    test = gmap.Evidence("test", "a.py::test_x")
    assert (test.path, test.name) == ("a.py", "test_x")
    assert gmap.Evidence("eval", "e.json").path == "e.json"
    assert gmap.Evidence("ci", "1").path is None
    assert gmap.Evidence("ci", "1").name is None
    assert gmap.Evidence("test", "a.py").name is None


@pytest.mark.parametrize(
    "data",
    [[], {"US-01": "no"}, {"US-01": [entry(1, "pass", evidence=["bare"])]}],
)
def test_a_wrongly_shaped_map_is_refused(data: Any) -> None:
    with pytest.raises(ValueError):
        gmap.parse(data)


def test_a_value_yaml_would_cut_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "map.yaml"
    p.write_text('US-01:\n  - n: 1\n    actual: Came with #169.\n    note: "Quoted #1."\n', encoding="utf-8")
    assert gmap.cut_lines(p.read_text(encoding="utf-8")) == [3]
    with pytest.raises(ValueError, match="line"):
        gmap.load([p])


def test_a_good_map_has_no_problem(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    assert problems(root, good_map()) == []
    assert gmap.load([root / gmap.MAP_PATH])[0].key == "US-01 criterion 1"


def test_without_a_ci_record_there_are_no_runs(tmp_path: Path) -> None:
    assert gmap.ci_runs(tmp_path) == {}


@pytest.mark.parametrize(
    ("kind", "value", "found"),
    [
        ("film", "x", "unknown evidence kind"),
        ("ci", "1", "not in"),
        ("pr", "seven", "not a number"),
        ("doc", "docs/none.md", "does not exist"),
        ("test", "backend/tests/test_a.py", "no '::name'"),
        ("test", "backend/tests/test_a.py::test_two", "has no test"),
        ("test", "backend/tests/test_a.py::TestX::test_one", None),
        ("test", "frontend/a.test.ts::another title", "has no test"),
        ("test", "frontend/a.test.ts::keeps it short", None),
    ],
)
def test_each_kind_of_evidence_is_checked(tmp_path: Path, kind: str, value: str, found: str | None) -> None:
    root = make_root(tmp_path)
    miss = gmap.check_evidence(gmap.Evidence(kind, value), root, gmap.ci_runs(root))
    if found is None:
        assert miss is None
    else:
        assert miss is not None and found in miss


@pytest.mark.parametrize(
    ("status", "want"),
    [
        (None, None),
        ("partly met (1 of 2)", 1),
        ("partly met (1 of 3)", None),
        ("met (on its pull request only, not re-checked)", 2),
        ("not met", 0),
        ("cancelled", 0),
        ("unsure", None),
    ],
)
def test_passes_expected_from_a_status(status: str | None, want: int | None) -> None:
    assert gmap.expected_passes(status, 2) == want


def test_every_problem_is_listed(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    bad = {
        "US-01": [
            entry(
                1,
                "maybe",
                technique="XX",
                input="A request of 999 words.",
                actual="It took 77 s.",
                evidence=[{"test": "backend/tests/test_a.py::test_gone"}],
                record=["docs/none.md", gmap.CI_PATH],
            ),
            entry(2, "fail", expected="", record=[], evidence=[]),
            entry(4, "fail"),
        ],
        "US-02": [entry(1, "pass")],
        "US-99": [entry(1, "pass")],
    }
    text = "\n".join(problems(root, bad))
    for part in (
        "US-99 is not a story",
        "are numbered [1, 2, 4], not [1, 2]",
        "unknown technique 'XX'",
        "unknown result 'maybe'",
        "no evidence",
        "no record",
        "no CI run is in the evidence",
        "record docs/none.md does not exist",
        "has no test 'test_gone'",
        "the number 77 in 'actual'",
        "the number 999 in 'input'",
        "US-01: 0 criteria pass",
        "a cancelled story's criteria are all 'cancelled'",
    ):
        assert part in text, part


def test_an_empty_field_is_a_problem(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    the_map = good_map()
    the_map["US-01"][0]["expected"] = ""
    assert "US-01 criterion 1: 'expected' is empty" in problems(root, the_map)


def test_a_missing_story_counts_only_for_a_complete_map(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    part = {"US-02": good_map()["US-02"]}
    assert problems(root, part) == ["US-01 has no entries"]
    assert problems(root, part, complete=False) == []


def test_a_status_not_understood_is_a_problem(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    (root / stories.STATUS_PATH).write_text(STATUS.replace("cancelled |", "unsure |"), encoding="utf-8")
    assert any("is not understood" in p for p in problems(root, good_map()))


def test_main_reports_the_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_root(tmp_path)
    backlog = stories.load(root=str(root))
    monkeypatch.setattr(stories, "repo_root", lambda: root)
    monkeypatch.setattr(stories, "load", lambda: backlog)
    assert gmap.main([]) == 0
    assert "0 problem(s)" in capsys.readouterr().out
    (root / "docs" / "record.md").unlink()
    assert gmap.main([str(root / gmap.MAP_PATH)]) == 1


def test_the_committed_map_has_no_problem_when_run_as_a_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(stories.repo_root())
    monkeypatch.setattr(sys, "argv", ["gen_07_map.py"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_07_map.py"), run_name="__main__")
    assert exit_info.value.code == 0
