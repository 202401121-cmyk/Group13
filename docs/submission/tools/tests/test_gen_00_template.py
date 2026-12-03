from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from conftest import STATUS_MD, STORIES_YAML, TOOLS

import gen_00_template as gen
import stories


def _backlog(tmp_path: Path) -> stories.Backlog:
    (tmp_path / "backlog").mkdir()
    (tmp_path / "backlog" / "stories.yaml").write_text(STORIES_YAML.replace("epic: 2", "epic: 4"), encoding="utf-8")
    (tmp_path / "docs" / "reviews").mkdir(parents=True)
    (tmp_path / "docs" / "reviews" / "sprint-6-check.md").write_text(STATUS_MD, encoding="utf-8")
    return stories.load(root=str(tmp_path))


def test_epic_rows_count_stories_points_and_met(tmp_path: Path) -> None:
    rows = gen.epic_rows(_backlog(tmp_path))
    # EPIC 4 has no name in the header (the header names 1 to 3), and its one story has no status.
    assert rows == [["1", "Finding Things", "2", "13", "1"], ["4", "", "1", "3", "0"]]


def test_generate_writes_the_table_and_the_values(tmp_path: Path) -> None:
    out = tmp_path / "generated"
    table, values = gen.generate(out, _backlog(tmp_path))
    text = table.read_text(encoding="utf-8")
    assert r"\label{00:tab:stories-by-epic}" in text
    assert r"Sources: \src{backlog/stories.yaml}, \src{docs/reviews/sprint-6-check.md}." in text
    assert r"1 & Finding Things & 2 & 13 & 1 \\" in text
    vals = values.read_text(encoding="utf-8")
    assert r"\setval{00-story-count}{3}" in vals
    assert r"\setval{00-points}{16}" in vals
    assert r"\setval{00-epic-count}{3}" in vals
    assert r"\setval{00-met-count}{1}" in vals


def test_main_writes_from_the_real_backlog(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    assert (tmp_path / "stories-by-epic.tex").is_file()


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_00_template.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_00_template.py"), run_name="__main__")
    assert exit_info.value.code == 0
    assert (tmp_path / "values.tex").is_file()


def test_the_committed_template_tables_are_up_to_date(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    for name in ("stories-by-epic.tex", "values.tex"):
        committed = (gen.DEFAULT_OUT / name).read_text(encoding="utf-8")
        assert (tmp_path / name).read_text(encoding="utf-8") == committed
