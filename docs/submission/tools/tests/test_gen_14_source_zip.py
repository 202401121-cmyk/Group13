from __future__ import annotations

import json
import runpy
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import TEST_EMAIL, TOOLS

import banned_words
import gen_14_source_zip as gen

MakeRepo = Callable[[dict[str, str]], Path]
# Built from parts so this file holds nothing the banned-words check would find.
DB_URL = "postgresql://user:" + "password@localhost:5432/db"
REAL_LOOKING = "someone" + "@" + "mail-host.org"


def test_tree_and_zip_match(make_repo: MakeRepo, tmp_path: Path) -> None:
    repo = make_repo({"a.txt": "hello\n", "dir/b.txt": "x\n"})
    tree = gen.tree_entries(repo, "v1")
    path = gen.build_zip(repo, "v1", tmp_path / "out")
    packed = gen.zip_entries(path, gen.zip_name("v1"))
    assert tree == packed == [gen.Entry("a.txt", 6), gen.Entry("dir/b.txt", 2)]
    assert gen.compare(tree, packed) == []


def test_compare_names_every_difference() -> None:
    a = [gen.Entry("gone", 1), gen.Entry("same", 1)]
    b = [gen.Entry("new", 1), gen.Entry("same", 2)]
    assert gen.compare(a, b) == ["missing from the ZIP: gone", "in the ZIP but not tracked: new", "size differs: same"]


def test_the_zip_is_never_written_inside_the_repository(make_repo: MakeRepo) -> None:
    repo = make_repo({"a.txt": "x\n"})
    for inside in (repo, repo / "out"):
        with pytest.raises(ValueError, match="inside the repository"):
            gen.build_zip(repo, "v1", inside)


def test_forbidden_paths() -> None:
    paths = [".env", "frontend/.env.example", "a/node_modules/x", "x.pyc", "src/main.py"]
    assert [p for p, _ in gen.forbidden(paths)] == [".env", "a/node_modules/x", "x.pyc"]


@pytest.mark.parametrize(
    ("path", "line", "kind", "found", "why"),
    [
        (".mailmap", "", "email address", REAL_LOOKING, "a member's commit address in git's .mailmap"),
        ("ci.yml", DB_URL, "URL with credentials", DB_URL, "a throwaway local test database"),
        ("a.md", "", "email address", TEST_EMAIL, "a placeholder address"),
        ("log.txt", "tests/unit/test_a.py::test_b", "key", "k", "a test's name in a saved test log"),
        ("backend/tests/a.py", "", "key", "k", "a value in a test or a recorded test fixture"),
        ("backend/app/a.py", "", "email address", REAL_LOOKING, gen.NEEDS_REVIEW),
        ("backend/app/a.py", "elsewhere", "URL with credentials", "u", gen.NEEDS_REVIEW),
    ],
)
def test_classify(path: str, line: str, kind: str, found: str, why: str) -> None:
    assert gen.classify(path, line, kind, found) == why


def test_scan_skips_binary_files(tmp_path: Path) -> None:
    path = tmp_path / "z.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("p/", "")
        z.writestr("p/nul.bin", b"a\0b")
        z.writestr("p/latin.bin", b"\xff\xfe\xfa")
        z.writestr("p/tests/t.txt", f"mail {TEST_EMAIL}\nplain\n")
    scan = gen.scan_zip(path, "p", banned_words.load_hashes(), frozenset())
    assert (scan.text_files, scan.binary_files) == (1, 2)
    assert [(f.finding.path, f.finding.line, f.why) for f in scan.findings] == [
        ("tests/t.txt", 1, "a placeholder address")
    ]
    assert gen.scan_rows(scan) == [["email address", "a placeholder address", "1", "1"]]
    assert gen.finding_rows(scan)[0][1:] == ["1", "email address", "a placeholder address"]
    assert [e.path for e in gen.zip_entries(path, "p")] == ["latin.bin", "nul.bin", "tests/t.txt"]


def test_folder_rows_put_root_files_last() -> None:
    rows = gen.folder_rows([gen.Entry("z.txt", 1), gen.Entry("a/b", 2), gen.Entry("a/c", 3)])
    assert [r[1:] for r in rows] == [["2", "5"], ["1", "1"], ["3", "6"]]
    assert rows[1][0] == "(root files)"


def test_generate_writes_everything_and_a_record_only_when_asked(make_repo: MakeRepo, tmp_path: Path) -> None:
    repo = make_repo({"a.txt": "hello\n", "tests/t.txt": f"{TEST_EMAIL}\n"})
    out, generated = tmp_path / "out", tmp_path / "generated"
    written = gen.generate(repo, "v1", out, generated)
    assert sorted(p.name for p in written) == [
        "source-findings.tex",
        "source-folders.tex",
        "source-manifest.csv",
        "source-scan.tex",
        "source-values.tex",
    ]
    assert (generated / "source-manifest.csv").read_text(encoding="utf-8").splitlines()[:2] == [
        "path,size_bytes",
        "a.txt,6",
    ]
    assert r"\setval{14-zip-files}{2}" in (generated / "source-values.tex").read_text(encoding="utf-8")
    record = tmp_path / "record" / "zip.json"
    gen.generate(repo, "v1", out, generated, record)
    info = json.loads(record.read_text(encoding="utf-8"))
    assert info["tag"] == "v1" and info["zip_sha256"] == gen.sha256(out / "ShopSense_source_v1.zip")
    assert info["forbidden_paths"] == []


def test_generate_with_nothing_found_and_a_forbidden_path(make_repo: MakeRepo, tmp_path: Path) -> None:
    repo = make_repo({"x.pyc": "x\n"})
    record = tmp_path / "r.json"
    gen.generate(repo, "v1", tmp_path / "out", tmp_path / "g", record)
    assert "nothing found" in (tmp_path / "g" / "source-scan.tex").read_text(encoding="utf-8")
    assert "nothing found" in (tmp_path / "g" / "source-findings.tex").read_text(encoding="utf-8")
    assert json.loads(record.read_text(encoding="utf-8"))["forbidden_paths"][0]["path"] == "x.pyc"


def test_generate_stops_on_an_unexplained_finding(make_repo: MakeRepo, tmp_path: Path) -> None:
    repo = make_repo({"app.py": f"to = '{REAL_LOOKING}'\n"})
    with pytest.raises(ValueError, match="need review"):
        gen.generate(repo, "v1", tmp_path / "out", tmp_path / "g")


def test_generate_stops_when_the_zip_is_not_the_tree(
    make_repo: MakeRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo({"a.txt": "x\n"})
    monkeypatch.setattr(gen, "zip_entries", lambda path, prefix: [])
    with pytest.raises(ValueError, match="does not match"):
        gen.generate(repo, "v1", tmp_path / "out", tmp_path / "g")


def test_main(make_repo: MakeRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_repo({"a.txt": "x\n"})
    args = ["--repo", str(repo), "--out", str(tmp_path / "out"), "--generated", str(tmp_path / "g")]
    assert gen.main([*args, "--tag", "v1"]) == 0
    assert "wrote" in capsys.readouterr().out
    assert gen.main([*args, "--tag", "no-such-tag"]) == 1
    assert "gen_14_source_zip:" in capsys.readouterr().err


def test_runs_as_a_script(make_repo: MakeRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = make_repo({"a.txt": "x\n"})
    argv = [
        "gen_14_source_zip.py",
        "--repo",
        str(repo),
        "--tag",
        "v1",
        "--out",
        str(tmp_path / "out"),
        "--generated",
        str(tmp_path / "g"),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_14_source_zip.py"), run_name="__main__")
    assert exit_info.value.code == 0
