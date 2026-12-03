"""DOC-10's generator: a full run on this repository's own files, and the script entry point."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_10_nfr as gen
import stories


def test_the_committed_files_are_up_to_date(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    committed = TOOLS.parent / "10-nfr-testing" / "generated"
    assert sorted(p.name for p in tmp_path.glob("*.tex")) == sorted(p.name for p in committed.glob("*.tex"))
    for path in tmp_path.glob("*.tex"):
        assert path.read_text(encoding="utf-8") == (committed / path.name).read_text(encoding="utf-8")


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_10_nfr.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_10_nfr.py"), run_name="__main__")
    assert exit_info.value.code == 0
    assert (tmp_path / "values.tex").is_file()


def test_a_fact_is_converted_by_its_kind_or_refused() -> None:
    assert gen._convert(gen.Fact("a", "p", "x", kind="int"), "1,234") == 1234
    assert gen._convert(gen.Fact("a", "p", "x", kind="num"), "1.5") == 1.5
    assert gen._convert(gen.Fact("a", "p", "x", kind="text"), "word") == "word"
    assert "2026" in str(gen._convert(gen.Fact("a", "p", "x", kind="date"), "3 December 2026"))
    with pytest.raises(ValueError, match="unknown kind"):
        gen._convert(gen.Fact("a", "p", "x", kind="odd"), "1")


def test_a_fact_whose_source_changed_stops_the_build(tmp_path: Path) -> None:
    (tmp_path / "s.txt").write_text("nothing here", encoding="utf-8")
    with pytest.raises(ValueError, match="no match"):
        gen.extract(gen.Fact("a", "s.txt", r"(\d+)", kind="int"), tmp_path, {})


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (None, "one verdict for each"),
        ({"verdict": "maybe"}, "is not one of"),
        ({"group": "nowhere"}, "unknown group"),
        ({"basis": "it took 5 s"}, "holds a digit"),
    ],
)
def test_verdicts_are_checked(monkeypatch: pytest.MonkeyPatch, entry: dict[str, str] | None, message: str) -> None:
    good = {"verdict": gen.VERDICTS_ALLOWED[0], "group": next(iter(gen.GROUPS)), "basis": "see NFR-01"}
    data = {"nfrs": {} if entry is None else {"NFR-01": {**good, **entry}}}
    monkeypatch.setattr(gen, "read", lambda root, path: data)
    with pytest.raises(ValueError, match=message):
        gen.load_verdicts(Path("."), ["NFR-01"])


def test_coverage_rows_refuse_a_log_without_totals(tmp_path: Path) -> None:
    for name in (gen.CI_LOG, gen.VITEST):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("empty", encoding="utf-8")
    with pytest.raises(ValueError, match="no longer gives"):
        gen.coverage_rows(tmp_path)


def test_markdown_tables() -> None:
    assert gen._md_table("| A |\n|---|\n| 1 |\n\nafter", "| A |") == [["1"]]
    assert gen._md_table("| A |\n|---|\n| 1 |", "| A |") == [["1"]]
    with pytest.raises(ValueError, match="no table"):
        gen._md_table("text", "| A |")


def test_the_mutation_report_needs_its_run_time_line() -> None:
    with pytest.raises(ValueError, match="no run time line"):
        gen.mutation_values("nothing")


def test_story_links_that_disagree_stop_the_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, "link_mismatches", lambda nfrs, links: ["NFR-01"])
    with pytest.raises(ValueError, match="link different stories"):
        gen.generate(tmp_path, stories.repo_root(), stories.load())
