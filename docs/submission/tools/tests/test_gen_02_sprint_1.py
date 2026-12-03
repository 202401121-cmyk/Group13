from __future__ import annotations

import re
import runpy
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import TOOLS

import gen_02_sprint_1 as gen
import stories


def test_main_writes_every_file_and_matches_the_committed_ones(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    written = sorted(p.name for p in tmp_path.iterdir())
    assert "values.tex" in written
    for name in written:
        committed = (gen.DEFAULT_OUT / name).read_text(encoding="utf-8")
        assert (tmp_path / name).read_text(encoding="utf-8") == committed


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_02_sprint_1.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_02_sprint_1.py"), run_name="__main__")
    assert exit_info.value.code == 0
    assert (tmp_path / "prs.tex").is_file()


@pytest.fixture(scope="module")
def inputs() -> gen.Inputs:
    return gen.load_inputs(stories.repo_root())


def test_a_missing_table_or_pattern_is_an_error() -> None:
    with pytest.raises(ValueError, match="no table with the columns"):
        gen.find_table("no tables here", ["A"])
    with pytest.raises(ValueError, match="was not found"):
        gen.must_match(r"zzz", "abc", "thing")


def test_merges_that_are_not_pull_requests_are_left_out(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rows = [
        ["a", "p q", "2026-10-12", "Merge branch 'main'"],
        ["b", "p r", "2026-10-13", "Merge pull request #7 from x/y"],
    ]
    log = "\n".join("\t".join(row) for row in rows)
    monkeypatch.setattr(gen, "git", lambda args, root: log)
    assert [m.number for m in gen.tag_merges(tmp_path)] == [7]


def test_unknown_names_and_wrong_merges_are_errors(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not in the name map"):
        gen.display("nobody", {})
    merge = gen.Merge(1, "abc", ("p", "q"), "2026-10-12")
    with pytest.raises(ValueError, match="git has abc"):
        gen.pull_request({"mergeCommit": "def"}, merge, {}, tmp_path)


def test_work_with_no_story_keeps_its_own_group() -> None:
    assert gen.group_of(None, "x") == "none"
    assert gen.group_of("chore/ML-0-labels", "x") == "ML-0"
    assert gen.group_of("feature/FE-import", "x") == "FE-0"
    assert gen.group_of("feature/FE-4-gate", "x") == "FE-4"
    assert gen.group_of("chore/readme", None) == "none"


def test_stage_limits_need_both_names() -> None:
    source = "\n".join(["x = 1", "OTHER: int = 2", "SEARCH_TIME_LIMIT_S: int = 3"])
    with pytest.raises(ValueError, match="not found"):
        gen.stage_limits(source)


def test_other_type_expressions_are_written_as_code() -> None:
    source = "\n".join(["class A(Contract):", "    x: Literal['a', 'b']", "    y = 1", "    z: dt.date"])
    classes = gen.contract_classes("m", source)
    assert [(f[0], f[1]) for f in classes[0].fields] == [("x", "a/b"), ("z", "date")]


def test_an_american_field_name_is_drawn_unchanged() -> None:
    [american] = gen.CODE_SPELLINGS
    assert gen.drawn(american) != american
    assert gen.drawn("weight") == "weight"


def _changed(inp: gen.Inputs, **kwargs: Any) -> gen.Inputs:
    return replace(inp, **kwargs)


@pytest.mark.parametrize(
    ("field", "pattern", "new", "message"),
    [
        ("check_md", r"\*\*Summary: \d+ of", "**Summary: 999 of", "summary line"),
        ("verify_md", r"\*\*\d+ PASS, \d+ FAIL", "**999 PASS, 0 FAIL", "acceptance line"),
    ],
)
def test_a_summary_that_disagrees_with_its_table_is_an_error(
    inputs: gen.Inputs, tmp_path: Path, field: str, pattern: str, new: str, message: str
) -> None:
    text = re.sub(pattern, new, getattr(inputs, field))
    assert text != getattr(inputs, field)
    with pytest.raises(ValueError, match=message):
        gen.generate(tmp_path, _changed(inputs, **{field: text}))


def test_evidence_for_another_commit_is_an_error(inputs: gen.Inputs, tmp_path: Path) -> None:
    ci = {**inputs.ci_run, "run": {**inputs.ci_run["run"], "headSha": "0" * 40}}
    with pytest.raises(ValueError, match="not the tag's commit"):
        gen.generate(tmp_path, _changed(inputs, ci_run=ci))
    tag = gen.git(["rev-parse", "--short=7", f"{gen.TAG}^{{commit}}"], inputs.root).strip()
    check = inputs.check_md.replace(tag, "0000000")
    with pytest.raises(ValueError, match="but tag"):
        gen.generate(tmp_path, _changed(inputs, check_md=check))
