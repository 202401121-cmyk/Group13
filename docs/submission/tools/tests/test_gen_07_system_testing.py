"""Tests of DOC-07's generator, on a made-up repository, and of the committed generated files."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest
import yaml
from conftest import TOOLS
from test_gen_07_map import CI_RUNS, good_map, make_root

import gen_07_map as gmap
import gen_07_system_testing as gen
import stories

BOUNDS = {
    "tables": [
        {
            "id": "limit",
            "title": "The limit",
            "technique": "BVA",
            "stories": ["US-01"],
            "intro": "At most 1000.",
            "code": ["backend/tests/test_a.py"],
            "columns": ["Case", "Result"],
            "rows": [{"cells": ["At 1000", "Kept"], "test": "backend/tests/test_a.py::test_one"}],
        }
    ]
}


def _root(tmp_path: Path) -> Path:
    root = make_root(tmp_path / "repo")
    p = root / gen.BOUNDS_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(BOUNDS), encoding="utf-8")
    return root


def _cases(root: Path) -> tuple[stories.Backlog, list[gen.Case]]:
    backlog = stories.load(root=str(root))
    return backlog, gen.cases(backlog, gmap.load([root / gmap.MAP_PATH]))


@pytest.mark.parametrize(
    ("status", "want"),
    [("met (on its pull request only)", "met"), ("partly met (1 of 2)", "partly met"), ("not met", "not met")],
)
def test_verdicts(status: str, want: str) -> None:
    assert gen.verdict(status) == want


def test_an_unknown_verdict_is_refused() -> None:
    with pytest.raises(ValueError):
        gen.verdict(None)
    assert gen.on_pr_only("met (on its pull request only, not re-checked)")
    assert not gen.on_pr_only(None)


@pytest.mark.parametrize(
    ("kind", "value", "want"),
    [
        ("test", "a/t.py::TestX::test_y", r"\src{a/t.py}: TestX::\code{test\_y}"),
        ("test", "a/t.test.ts::50% shown", r"\src{a/t.test.ts}: ``50\% shown''"),
        ("eval", "e.json", r"\src{e.json}"),
        ("doc", "d.md", r"\src{d.md}"),
        ("ci", "12", "CI run 12"),
        ("pr", "7", r"PR \#7"),
    ],
)
def test_evidence_is_written_by_kind(kind: str, value: str, want: str) -> None:
    assert gen.evidence_tex(gmap.Evidence(kind, value)) == want


def test_cases_rows_and_summaries(tmp_path: Path) -> None:
    backlog, all_cases = _cases(_root(tmp_path))
    assert [c.tc for c in all_cases] == ["TC-001", "TC-002", "TC-003"]
    assert "Note:" not in str(gen.case_row(all_cases[0])[3])
    assert "Note:" in str(gen.case_row(all_cases[2])[3])
    assert gen.tc_range(all_cases[:2]) == "TC-001 to TC-002"
    assert gen.tc_range(all_cases[2:]) == "TC-003"
    assert gen.acceptance_rows(backlog, all_cases)[0][2] == "1 of 2"
    assert gen.story_summary(backlog)[-1][2:] == ["2", "0", "0", "1", "0", "1"]
    assert gen.criteria_summary(backlog, all_cases)[-1][2:] == ["3", "1", "1", "0", "0", "1"]
    assert [gen.evidence_kind(c) for c in all_cases] == ["ci", "review", "review"]
    assert [row[0] for row in gen.not_passed_rows(all_cases)] == [r"\tc{TC-002}", r"\tc{TC-003}"]
    assert len(gen.coverage_rows(backlog, all_cases)) == 2
    assert "EPIC 1: Finding" in gen.epic_file(1, "Finding", all_cases)


def test_evidence_kinds_of_the_other_records(tmp_path: Path) -> None:
    _, all_cases = _cases(_root(tmp_path))
    base = all_cases[0].entry
    e2e = gmap.Entry(**{**base.__dict__, "evidence": (gmap.Evidence("ci", gen.E2E_RUN),)})
    result = gmap.Entry(**{**base.__dict__, "record": ("backend/evals/results/x.json",)})
    first = all_cases[0]
    assert gen.evidence_kind(gen.Case(first.tc, first.story, first.criterion, e2e)) == "e2e"
    assert gen.evidence_kind(gen.Case(first.tc, first.story, first.criterion, result)) == "eval"


def test_boundary_tables_are_checked(tmp_path: Path) -> None:
    root = _root(tmp_path)
    backlog = stories.load(root=str(root))
    good = gen.load_bounds(root / gen.BOUNDS_PATH)
    assert gen.check_bounds(good, backlog, root) == []
    bad = gen.BoundTable(
        id="bad",
        title="Bad",
        technique="XX",
        stories=("US-99",),
        intro="",
        code=("none.py",),
        columns=("One",),
        rows=(
            (("a", "b"), "backend/tests/test_a.py::test_gone"),
            (("55555",), "backend/tests/test_a.py::test_one"),
        ),
    )
    text = "\n".join(gen.check_bounds([bad], backlog, root))
    for part in (
        "unknown technique",
        "US-99 is not a story",
        "none.py does not exist",
        "2 cells, not 1",
        "test_gone",
        "55555",
    ):
        assert part in text, part


def test_ci_values_need_every_count_line(tmp_path: Path) -> None:
    root = _root(tmp_path)
    values = gen.ci_values(root)
    assert (values["07-frontend-tests"], values["07-ml-tests"], values["07-e2e-tests"]) == (30, 40, 6)
    runs = json.loads(json.dumps(CI_RUNS))
    runs["runs"][1]["summary_lines"] = []
    (root / gmap.CI_PATH).write_text(json.dumps(runs), encoding="utf-8")
    with pytest.raises(ValueError, match="no line matches"):
        gen.ci_values(root)


def test_generate_writes_every_file(tmp_path: Path) -> None:
    root = _root(tmp_path)
    out = tmp_path / "out"
    written = gen.generate(out, root, stories.load(root=str(root)))
    names = {p.name for p in written}
    assert {"tc-epic-1.tex", "tc-epic-2.tex", "bounds-limit.tex", "acceptance.tex", "values.tex"} <= names
    assert r"\setval{07-criteria}{3}" in (out / "values.tex").read_text(encoding="utf-8")
    assert r"\label{07:tab:bounds-limit}" in (out / "bounds-limit.tex").read_text(encoding="utf-8")


def test_nothing_is_written_while_the_map_has_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    the_map = good_map()
    del the_map["US-02"]
    (root / gmap.MAP_PATH).write_text(yaml.safe_dump(the_map), encoding="utf-8")
    backlog = stories.load(root=str(root))
    with pytest.raises(gen.MapError):
        gen.generate(tmp_path / "out", root, backlog)
    monkeypatch.setattr(stories, "repo_root", lambda: root)
    monkeypatch.setattr(stories, "load", lambda: backlog)
    assert gen.main(["--out", str(tmp_path / "out")]) == 1
    assert "US-02 has no entries" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_the_committed_generated_files_are_up_to_date_when_run_as_a_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(stories.repo_root())
    monkeypatch.setattr(sys, "argv", ["gen_07_system_testing.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_07_system_testing.py"), run_name="__main__")
    assert exit_info.value.code == 0
    committed = sorted(p.name for p in gen.DEFAULT_OUT.glob("*.tex"))
    assert committed == sorted(p.name for p in tmp_path.glob("*.tex"))
    for name in committed:
        assert (tmp_path / name).read_text(encoding="utf-8") == (gen.DEFAULT_OUT / name).read_text(encoding="utf-8")
