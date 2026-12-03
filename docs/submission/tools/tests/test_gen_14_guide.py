from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_14_guide as gen
import gen_helpers as gh
import stories


def test_parse_env_keeps_names_groups_and_notes_but_no_value() -> None:
    text = "# top\n\n# --- Backend ----\n# Where it is.\n# More.\nNAME=secret-looking\nEMPTY=\nnot a variable\nLAST=1\n"
    assert gen.parse_env(text) == [
        gen.EnvVar("NAME", "Backend", True, "Where it is. More."),
        gen.EnvVar("EMPTY", "Backend", False, ""),
        gen.EnvVar("LAST", "Backend", True, ""),
    ]


def test_env_rows_with_and_without_the_group() -> None:
    found = [gen.EnvVar("A_B", "g", True, ""), gen.EnvVar("C", "g", False, "why")]
    grouped = gen.env_rows(found, with_group=True)
    assert grouped[0][1:] == ["g", "a default", "No comment in the file."]
    assert str(grouped[0][0]) == r"\texttt{A\_\allowbreak{}B}"
    assert gen.breakable("a/b c") == r"a/\allowbreak{}b c"
    assert gen.env_rows(found, with_group=False)[1][1:] == ["empty", "why"]


def test_render_rows() -> None:
    blueprint = {
        "services": [
            {
                "name": "api",
                "rootDir": "backend",
                "plan": "free",
                "region": "here",
                "healthCheckPath": "/h",
                "envVars": [{"key": "A", "value": "1"}, {"key": "B", "sync": False}],
            },
            {"name": "other", "rootDir": "x", "plan": "free", "region": "here", "healthCheckPath": "/h"},
        ]
    }
    services, variables = gen.render_rows(blueprint)
    assert [s[-1] for s in services] == ["2", "0"]
    assert [v[2] for v in variables] == ["set in the file: 1", "entered in the dashboard (sync: false)"]


def test_migration_rows_sort_and_skip_other_files() -> None:
    rows = gen.migration_rows(["20260102000000_b.sql", "README.md", "20260101000000_a.sql"])
    assert [r[0] for r in rows] == ["1", "2"]
    assert rows[0][2:] == ["1 Jan 2026", "a"]


def test_clean_and_ci_rows() -> None:
    clean = {"steps": [{"command": "a_b", "exit_code": 0, "seconds": 3, "result": "ok"}]}
    assert gen.clean_rows(clean)[0][2:] == ["0", "3", "ok"]
    job = {
        "name": "j",
        "conclusion": "success",
        "steps": [{}, {}],
        "started_at": "2026-01-01T00:00:00Z",
        "completed_at": "2026-01-01T00:01:30Z",
    }
    record = {"runs": [{"workflow": "CI", "jobs": [job]}], "summary_lines": [{"job": "j", "line": "5 passed"}]}
    assert gen.ci_rows(record)[0][2:] == ["success", "2", "1.5"]
    assert gen.ci_line_rows(record)[0][0] == "j"
    assert gen.ci_line(record, "j", r"(\d+) passed").group(1) == "5"
    with pytest.raises(ValueError, match="no other line"):
        gen.ci_line(record, "other", "x")


def test_story_rows_say_when_there_is_no_status() -> None:
    story = stories.load()
    first = next(iter(story))
    cmap = {"stories": {first.id: "14:sec:x"}, "items": [{"item": "a", "section": "s"}]}
    assert gen.story_rows(cmap, story)[0][1] == first.title
    bare = stories.Backlog(stories=(stories.Story(**{**vars(first), "status": ""}),))
    assert gen.story_rows(cmap, bare)[0][2] == "no status in the release check"
    assert gen.coverage_rows(cmap)[0][0] == "a"


def test_code_match_stops_when_the_source_changed() -> None:
    assert gen.code_match("X = 4\n", r"^X = (\d+)", "f") == "4"
    with pytest.raises(ValueError, match="f: nothing matches"):
        gen.code_match("", "(x)", "f")


def test_every_notice_is_found_in_the_code() -> None:
    rows = gen.notice_rows(gen._read)
    assert len(rows) == len(gen.NOTICES)
    assert all(str(r[0]).strip() for r in rows)


def test_md_cell_and_md_table() -> None:
    assert str(gen.md_cell("**See** [docs](x.md): `A_B` and a\\|b")) == r"See docs: \texttt{A\_B} and a|b"
    text = "## 8. T\n\nwords\n\n| H | I |\n|---|---|\n| a | b\\|c |\n\nafter\n"
    assert gen.md_table(text, "## 8. T") == [["a", "b\\|c"]]
    assert gen.md_table("## 8. T\n| H |\n|---|\n| z |", "## 8. T") == [["z"]]
    with pytest.raises(ValueError, match="no heading"):
        gen.md_table(text, "## 9. U")
    with pytest.raises(ValueError, match="no table"):
        gen.md_table("## 8. T\n## 9. U\n| x |\n", "## 8. T")


def test_generate_matches_the_committed_files(tmp_path: Path) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    written = sorted(p.name for p in tmp_path.iterdir())
    assert "values.tex" in written and "notices.tex" in written
    for name in written:
        assert (tmp_path / name).read_text(encoding="utf-8") == (gen.DEFAULT_OUT / name).read_text(encoding="utf-8")
    values = (tmp_path / "values.tex").read_text(encoding="utf-8")
    record = json.loads(gen._read(gen.CLEAN))
    assert rf"\setval{{14-clean-steps}}{{{gh.format_number(len(record['steps']))}}}" in values


def test_generate_stops_without_requires_python(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = gen._read
    monkeypatch.setattr(gen, "_read", lambda rel: "" if rel == gen.PYPROJECT else real(rel))
    with pytest.raises(ValueError, match="no requires-python"):
        gen.generate(tmp_path, stories.load())


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_14_guide.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_14_guide.py"), run_name="__main__")
    assert exit_info.value.code == 0
