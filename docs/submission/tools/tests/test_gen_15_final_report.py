"""Tests of DOC-15's generator."""

from __future__ import annotations

import runpy
import shutil
from collections.abc import Sequence
from pathlib import Path

import pytest

import gen_15_final_report as gen


def put(root: Path, path: str, text: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def fake_git(args: Sequence[str]) -> str:
    if "--merges" in args:
        if args[-1] == "sprint-1":
            return "a|2026-10-13T02:00:00+05:30|Merge pull request #1 from x\nb|2026-10-14T02:00:00+05:30|Merge main\n"
        return "c|2026-12-03T03:57:55+05:30|Merge pull request #214 from y\n"
    assert args[-1] == "c^1..c^2"
    return "Palak Patel\nPalak Patel\n"


def test_collect_merges_keeps_pull_requests_in_utc() -> None:
    merges = gen.collect_merges(fake_git)
    assert merges["1"] == [{"pr": 1, "merged": "2026-10-12T20:30:00Z"}]
    assert merges["6"] == [{"pr": 214, "merged": "2026-12-02T22:27:55Z", "authors": ["Palak Patel"]}]


def test_git_runs_in_the_repository() -> None:
    assert gen.git(["rev-parse", "--is-inside-work-tree"]).strip() == "true"


def test_collect_pages_reads_each_build_log(tmp_path: Path) -> None:
    for doc in gen.DOCUMENTS[1:]:
        put(tmp_path, f"{gen.SUB}/{doc}/build/main.log", "Output written on main.xdv (7 pages, 1 bytes).\n")
    assert set(gen.collect_pages(tmp_path).values()) == {7}
    put(tmp_path, f"{gen.SUB}/14-guide/build/main.log", "nothing\n")
    with pytest.raises(ValueError, match="14-guide"):
        gen.collect_pages(tmp_path)


def test_md_rows_stops_after_the_table() -> None:
    text = "## T\n\n| A |\n|---|\n| 1 |\n\n| 2 |\n"
    assert gen.md_rows(text, "## T") == [["1"]]
    assert gen.md_rows("## T\n| A |\n|---|\n| 3 |", "## T") == [["3"]]


def test_a_document_without_a_title_page_is_refused(tmp_path: Path) -> None:
    put(tmp_path, f"{gen.SUB}/05-design/main.tex", "no title\n")
    with pytest.raises(ValueError, match="05-design"):
        gen.title_and_author(tmp_path, "05-design")


def test_glossary_parsing_errors() -> None:
    with pytest.raises(ValueError, match="unbalanced"):
        gen.braced("{a{b}", 0)
    with pytest.raises(ValueError, match="no description"):
        gen.entries("\\newglossaryentry{k}{name={n}}\n")


def test_the_combined_glossary_prints_each_term_once(tmp_path: Path) -> None:
    put(tmp_path, gen.GLOSSARY, "\\newacronym{api}{API}{application programming interface}\n")
    put(
        tmp_path,
        f"{gen.SUB}/01-requirements/glossary-additions.tex",
        "\\newacronym{01-utc}{UTC}{Coordinated Universal Time}\n"
        "\\newglossaryentry{01-f1}{name={F1 score},description={One number.}}\n",
    )
    put(
        tmp_path,
        f"{gen.SUB}/13-ml/glossary-additions.tex",
        "\\newacronym{13-utc}{UTC}{Coordinated Universal Time}\n"
        "\\newacronym{13-api}{API}{application programming interface}\n"
        "\\newglossaryentry{13-f1}{name=F1,description={Another wording}}\n",
    )
    latex, repeated = gen.combined_glossary(tmp_path)
    assert "\\newacronym{01-utc}{UTC}" in latex
    assert "\\newacronym[type=ssrepeat]{13-utc}" in latex
    assert "\\newglossaryentry{13-f1}{type=ssrepeat,name={F1}" in latex
    assert "\\glsadd{api}\\glsadd{01-f1}\\glsadd{01-utc}" in latex
    assert [(t, differ) for t, _, differ in repeated] == [("api", False), ("f1", True), ("utc", False)]


def copy_sources(root: Path) -> None:
    """The files the generator reads, copied from this repository."""
    wanted = ["backlog/stories.yaml", gen.CHECK, gen.ROLES, gen.REGISTER, gen.GLOSSARY, gen.ZIP_BUILD]
    wanted += [gen.MERGES, gen.PAGES]
    for doc in gen.DOCUMENTS:
        folder = gen.ROOT / gen.SUB / doc
        found = [*folder.glob("*.tex")]
        if doc != gen.DOCUMENTS[0]:
            found += folder.glob("generated/*values*.tex")
        wanted += [p.relative_to(gen.ROOT).as_posix() for p in found]
    for path in wanted:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(gen.ROOT / path, root / path)


def test_a_run_writes_what_is_committed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    copy_sources(tmp_path)
    monkeypatch.setattr("sys.argv", ["gen"])
    assert gen.main(root=tmp_path) == 0
    written = [*sorted((tmp_path / gen.DOC).rglob("generated/*.tex")), tmp_path / gen.DOC / "diagrams/timeline.mmd"]
    assert len(written) == 11
    for path in written:
        committed = gen.ROOT / path.relative_to(tmp_path)
        assert path.read_text(encoding="utf-8") == committed.read_text(encoding="utf-8"), path.name


def test_collect_saves_the_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for doc in gen.DOCUMENTS[1:]:
        put(tmp_path, f"{gen.SUB}/{doc}/build/main.log", "Output written on main.xdv (3 pages, 1 bytes).\n")
    seen: list[Path] = []
    monkeypatch.setattr(gen, "write_all", seen.append)
    assert gen.main(["--collect"], root=tmp_path, run=fake_git) == 0
    assert seen == [tmp_path]
    assert '"pr": 214' in (tmp_path / gen.MERGES).read_text(encoding="utf-8")
    assert '"14-guide": 3' in (tmp_path / gen.PAGES).read_text(encoding="utf-8")


def test_it_runs_as_a_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["gen"])
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(gen.ROOT / gen.SUB / "tools" / gen.GEN), run_name="__main__")
    assert stop.value.code == 0
