"""DOC-06's generator: its parsers on made-up input, its refusals, and a full run on this repository's own files."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_06_unit_testing as gen


def test_need_refuses_a_false_condition() -> None:
    gen.need(True, "fine")
    with pytest.raises(gen.SourceError, match="broken"):
        gen.need(False, "broken")


def test_parse_collect_reads_file_counts() -> None:
    assert gen.parse_collect("tests/a.py: 3\ntests/b.py: 1\n\nnoise\n") == {"tests/a.py": 3, "tests/b.py": 1}
    with pytest.raises(gen.SourceError):
        gen.parse_collect("nothing here")


def test_ci_sections_and_their_headers() -> None:
    sections = gen.ci_sections("before\n=== job | one: 1\nalpha\n=== job | two\nbeta\n")
    assert gen.section(sections, "job | one") == ["alpha"]
    assert gen.header(sections, "job | one") == "job | one: 1"
    with pytest.raises(gen.SourceError):
        gen.section(sections, "job |")
    with pytest.raises(gen.SourceError):
        gen.header(sections, "missing")


def test_progress_counts_pytest_marks() -> None:
    marks = gen.progress(["..s [ 50%]", "..", "words.", "F"])
    assert (marks["."], marks["s"], marks["F"]) == (4, 1, 1)


def test_coverage_reports() -> None:
    lines = ["Name Stmts", "memory.py   38   15   4   1   57%   18", "TOTAL   325   15   44   1   95%"]
    assert gen.coverage_total(lines) == (325, 15, 44, 1)
    assert gen.coverage_rows(lines) == {"memory.py": (38, 15, 4, 1, "57%")}
    with pytest.raises(gen.SourceError):
        gen.coverage_total(["nothing"])
    with pytest.raises(gen.SourceError):
        gen.coverage_rows(["nothing"])


def test_gate_rows() -> None:
    line = "app/llm   100.0%   (10 of 10 statements, gate 100%)"
    assert gen.gate_rows([line, "other"]) == {"app/llm": (10, 10, 100)}
    with pytest.raises(gen.SourceError):
        gen.gate_rows(["other"])


def test_installed_packages() -> None:
    assert gen.installed(["x", "Successfully installed pytest-9.2.0 pytest-cov-7.1.0"]) == {
        "pytest": "9.2.0",
        "pytest-cov": "7.1.0",
    }
    with pytest.raises(gen.SourceError):
        gen.installed(["x"])


VITEST = [
    " ✓ src/a.test.ts (2 tests) 5ms",
    " Test Files  1 passed (1)",
    "      Tests  2 passed (2)",
    "All files |     100 |      100 |     100 |     100 |",
    " src/lib  |     100 |      100 |     100 |     100 |",
]


def test_parse_vitest() -> None:
    run = gen.parse_vitest(VITEST)
    assert (run.files, run.file_total, run.test_total) == ({"src/a.test.ts": 2}, 1, 2)
    assert run.coverage[1] == ("src/lib", 1, ["100", "100", "100", "100"])
    with pytest.raises(gen.SourceError):
        gen.parse_vitest(VITEST[:2])
    with pytest.raises(gen.SourceError):
        gen.parse_vitest(VITEST[:3])


def test_resolve_folder() -> None:
    folders = ["src/components/results", "src/lib/results"]
    assert gen.resolve_folder("src/lib", folders) == "src/lib"
    assert gen.resolve_folder("...ib/results", folders) == "src/lib/results"
    with pytest.raises(gen.SourceError):
        gen.resolve_folder(".../results", folders)


def test_playwright_list() -> None:
    text = "  [chromium] › a.spec.ts:1:1 › one\n  [chromium] › merge/b.spec.ts:2:1 › two\nTotal: 2 tests in 2 files\n"
    assert gen.playwright_list(text) == (2, 2)
    assert gen.playwright_list(text, ("merge/",)) == (1, 1)
    with pytest.raises(gen.SourceError):
        gen.playwright_list("no total")


def test_exclusions_areas_and_modules() -> None:
    rows = gen.parse_exclusions("| `backend/app/a.py` | 3 | the line | a \\| b |\n")
    assert rows == [gen.Exclusion("backend/app/a.py", 3, "the line", "a | b")]
    with pytest.raises(gen.SourceError):
        gen.parse_exclusions("| none |")
    assert [gen.area(p) for p in ("backend/x", "frontend/x", "ml/x")] == ["Backend", "Frontend", "ML"]
    with pytest.raises(gen.SourceError):
        gen.area("docs/x")
    assert gen.backend_module("app/llm/client.py") == "app/llm"
    assert gen.backend_module("evals/gate.py") == "evals"


def test_core_modules_and_settings() -> None:
    assert gen.core_modules('CORE_MODULES = (\n    "app/llm",\n    "app/db",\n)') == ["app/llm", "app/db"]
    with pytest.raises(gen.SourceError):
        gen.core_modules("nothing")
    assert gen.setting(r"GATE = (\d+)", "GATE = 100", "gate") == "100"
    with pytest.raises(gen.SourceError):
        gen.setting(r"GATE = (\d+)", "none", "gate")


def test_excerpts_are_found_by_their_anchor_texts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a.py").write_text("# head\ndef f():\n    return 1\n# tail\n", encoding="utf-8")
    monkeypatch.setattr(gen, "ROOT", tmp_path)
    assert gen.excerpt_lines(gen.Excerpt("x", "a.py", "def f", "return 1", "c")) == (2, ["def f():", "    return 1"])
    assert gen.excerpt_lines(gen.Excerpt("x", "a.py", "", "", "c"))[0] == 1
    assert gen.excerpt_lines(gen.Excerpt("x", "a.py", "def f", "", "c", back=1))[0] == 1
    one = gen.listing_tex(gen.Excerpt("x", "a.py", "# tail", "# tail", "A & B"))
    assert "line 4." in one and r"A \& B" in one and "language=" not in one
    two = gen.listing_tex(gen.Excerpt("x", "a.py", "def f", "return 1", "c", "Python"))
    assert "language=Python" in two and "lines 2 to 3." in two
    with pytest.raises(gen.SourceError):
        gen.excerpt_lines(gen.Excerpt("x", "a.py", "absent", "", "c"))
    with pytest.raises(gen.SourceError):
        gen.excerpt_lines(gen.Excerpt("x", "a.py", "def f", "# head", "c"))


def test_run_blocks_come_from_markdown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "r.md").write_text("## Run\n\n```bash\npytest\n```\n", encoding="utf-8")
    monkeypatch.setattr(gen, "ROOT", tmp_path)
    assert gen.code_block("r.md", "## Run") == ["pytest"]
    assert "pytest\n\\end{lstlisting}" in gen.run_block_tex("n", "r.md", "## Run", "Commands.")
    with pytest.raises(gen.SourceError):
        gen.code_block("r.md", "## Missing")


def test_percentages() -> None:
    assert gen.pct(1, 2).startswith("50")
    assert gen.pct(0, 0) == "n/a"


def test_the_committed_files_are_up_to_date(tmp_path: Path) -> None:
    written = gen.generate(tmp_path)
    assert sorted(p.name for p in written) == sorted(p.name for p in gen.DEFAULT_OUT.glob("*.tex"))
    for path in written:
        assert path.read_text(encoding="utf-8") == (gen.DEFAULT_OUT / path.name).read_text(encoding="utf-8")


def test_main_and_the_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gen.main(["--out", str(tmp_path / "a")]) == 0
    assert "wrote" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["gen_06_unit_testing.py", "--out", str(tmp_path / "b")])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_06_unit_testing.py"), run_name="__main__")
    assert exit_info.value.code == 0
    assert (tmp_path / "b" / "values.tex").is_file()
