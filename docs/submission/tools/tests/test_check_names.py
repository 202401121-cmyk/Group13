from __future__ import annotations

import runpy
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import STORIES_YAML, TOOLS, git

import check_names as cn

CODE = {
    "backend/app/decide/rubric.py": "def build_rubric():\n    return LLMClient\n",
    "backend/app/decide/__init__.py": "",
    "backend/app/api/routes.py": 'ROUTE = "/api/search/runs"\n',
    "frontend/src/lib/api.ts": "export const x = 1;\n",
    "backlog/stories.yaml": STORIES_YAML,
    "docs/notes.md": "Decided in D-10 and P-45.\n",
    "docs/submission/x.tex": "OnlyInSubmission\n",
}


@pytest.fixture
def repo(make_repo: Callable[[dict[str, str]], Path]) -> cn.Repo:
    return cn.Repo(make_repo(CODE), "v1")


def test_names_in_tex(tmp_path: Path) -> None:
    tex = tmp_path / "a.tex"
    tex.write_text(
        "\\code{build\\_rubric()} and \\code{x{y}z} % \\code{commented}\n"
        "\\story{US-01} \\decision{ D-10 } 50\\% \\code{after_percent_escape}\n",
        encoding="utf-8",
    )
    names = list(cn.names_in_tex(tex))
    assert [(n.line, n.kind, n.text) for n in names] == [
        (1, "code", "build_rubric()"),
        (1, "code", "x{y}z"),
        (2, "code", "after_percent_escape"),
        (2, "story", "US-01"),
        (2, "decision", "D-10"),
    ]


def test_names_in_mmd_and_names_txt(tmp_path: Path) -> None:
    mmd = tmp_path / "d.mmd"
    mmd.write_text("%% a comment\n%% names: a, b  c\nflowchart LR\n%% names:\n", encoding="utf-8")
    assert [(n.line, n.text) for n in cn.names_in_mmd(mmd)] == [(2, "a"), (2, "b"), (2, "c")]
    lst = tmp_path / "names.txt"
    lst.write_text("# heading\nLLMClient  # the wrapper\n\n", encoding="utf-8")
    assert [(n.line, n.text) for n in cn.names_in_list(lst)] == [(2, "LLMClient")]


def test_collect_walks_folders_and_skips_build_output(tmp_path: Path) -> None:
    (tmp_path / "diagrams").mkdir()
    (tmp_path / "build").mkdir()
    (tmp_path / "body.tex").write_text("\\code{a}\n", encoding="utf-8")
    (tmp_path / "diagrams" / "x.mmd").write_text("%% names: b\n", encoding="utf-8")
    (tmp_path / "diagrams" / "names.txt").write_text("c\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("\\code{ignored}\n", encoding="utf-8")
    (tmp_path / "build" / "main.tex").write_text("\\code{skipped}\n", encoding="utf-8")
    assert sorted(n.text for n in cn.collect([tmp_path])) == ["a", "b", "c"]
    assert [n.text for n in cn.collect([tmp_path / "body.tex"])] == ["a"]
    with pytest.raises(FileNotFoundError):
        cn.collect([tmp_path / "missing.tex"])


def test_repo_needs_a_real_commit(make_repo: Callable[[dict[str, str]], Path]) -> None:
    with pytest.raises(RuntimeError, match="rev-parse"):
        cn.Repo(make_repo({"a.txt": "a"}), "no-such-tag")


def test_files_and_dirs_leave_out_the_submission_folder(repo: cn.Repo) -> None:
    assert "backend/app/decide/rubric.py" in repo.files
    assert "docs/submission/x.tex" not in repo.files
    assert "backend/app/decide" in repo.dirs()
    assert repo.stories() == frozenset({"US-01", "US-02", "US-03"})


@pytest.mark.parametrize(
    ("name", "found"),
    [
        ("()", True),
        ("/api/search/runs", True),
        ("/api/nothing", False),
        ("backend/app/decide/", True),
        ("./backend/app/decide/rubric.py", True),
        ("app/decide/rubric.py", True),
        ("app/decide", True),
        ("app/missing", False),
        ("rubric.py", True),
        ("missing.py", False),
        ("app.decide.rubric", True),
        ("app.decide", True),
        ("lib.api", True),
        ("LLMClient.build_rubric", True),
        ("LLMClient.missing", False),
        ("build_rubric()", True),
        ("build", False),
        ("OnlyInSubmission", False),
    ],
)
def test_code_name_exists(repo: cn.Repo, name: str, found: bool) -> None:
    assert repo.code_name_exists(name) is found


def test_register_ids(tmp_path: Path) -> None:
    assert cn.register_ids(tmp_path / "none.md") == (frozenset(), "")
    reg = tmp_path / "reg.md"
    reg.write_text("| ID | Decision |\n|---|---|\n| D-01 | x |\n| P-02 | y |\nText names D-77.\n", encoding="utf-8")
    rows, text = cn.register_ids(reg)
    assert rows == frozenset({"D-01", "P-02"})
    assert "D-77" in text


def test_check_reports_every_miss(repo: cn.Repo, tmp_path: Path) -> None:
    reg = tmp_path / "reg.md"
    reg.write_text("| D-01 | x |\nAlso D-77.\n", encoding="utf-8")
    names = [
        cn.Name("a.tex", 1, "code", "build_rubric"),
        cn.Name("a.tex", 2, "code", "nothing_here"),
        cn.Name("a.tex", 3, "story", "US-01"),
        cn.Name("a.tex", 4, "story", "US-99"),
        cn.Name("a.tex", 5, "decision", "D-01"),
        cn.Name("a.tex", 6, "decision", "D-77"),
        cn.Name("a.tex", 7, "decision", "P-45"),
        cn.Name("a.tex", 8, "decision", "D-999"),
    ]
    assert cn.check(names, lambda commit: repo, ids=True, register=reg) == [
        "a.tex:2: code name 'nothing_here' not found at v1",
        "a.tex:4: story ID (backlog/stories.yaml) 'US-99' not found at v1",
        "a.tex:8: decision ID 'D-999' not found at v1",
    ]
    assert cn.check(names, lambda commit: repo, ids=False, register=reg) == [
        "a.tex:2: code name 'nothing_here' not found at v1"
    ]


def test_git_root(tmp_path: Path) -> None:
    assert (cn.git_root(TOOLS) / "backlog").is_dir()
    with pytest.raises(RuntimeError, match="not inside a git repository"):
        cn.git_root(tmp_path)


def test_main(make_repo: Callable[[dict[str, str]], Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_repo(CODE)
    good = tmp_path / "good.tex"
    good.write_text("\\code{LLMClient} \\story{US-01}\n", encoding="utf-8")
    bad = tmp_path / "bad.tex"
    bad.write_text("\\code{Nope} \\story{US-99}\n", encoding="utf-8")
    assert cn.main([str(good), "--repo", str(root), "--commit", "v1"]) == 0
    assert "2 name(s) checked at v1, 0 not found" in capsys.readouterr().out
    assert cn.main([str(bad), "--repo", str(root), "--commit", "v1"]) == 1
    out = capsys.readouterr().out
    assert "bad.tex:1: code name 'Nope' not found at v1" in out
    assert cn.main([str(bad), "--repo", str(root), "--commit", "v1", "--no-ids"]) == 1
    assert "1 not found" in capsys.readouterr().out
    assert cn.main([str(good), "--repo", str(root), "--commit", "missing"]) == 2
    assert cn.main([str(tmp_path / "none.tex"), "--repo", str(root), "--commit", "v1"]) == 2


def test_main_finds_its_own_repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "empty.tex"
    empty.write_text("No names.\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["check_names.py", str(empty), "--commit", "HEAD"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "check_names.py"), run_name="__main__")
    assert exit_info.value.code == 0


def test_a_file_can_name_its_own_commit(
    make_repo: Callable[[dict[str, str]], Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_repo({"backend/app/old.py": "OldThing = 1\n"})
    (root / "backend" / "app" / "old.py").write_text("NewThing = 1\n", encoding="utf-8")
    git(root, "commit", "-q", "-am", "rename")
    git(root, "tag", "v2")
    docs = tmp_path / "build" / "doc"  # a folder named build above the document is not skipped
    docs.mkdir(parents=True)
    (docs / "old.tex").write_text("% names-commit: v1\n\\code{OldThing}\n", encoding="utf-8")
    (docs / "new.mmd").write_text("%% names: NewThing\n", encoding="utf-8")
    (docs / "names.txt").write_text("# names-commit: v1\nOldThing\n", encoding="utf-8")
    names = cn.collect([docs])
    assert [(Path(n.path).name, n.text, n.commit) for n in names] == [
        ("names.txt", "OldThing", "v1"),
        ("new.mmd", "NewThing", None),
        ("old.tex", "OldThing", "v1"),
    ]
    assert cn.main([str(docs), "--repo", str(root), "--commit", "v2"]) == 0
    assert "3 name(s) checked at v2, v1, 0 not found" in capsys.readouterr().out
    (docs / "old.tex").write_text("% names-commit: v2\n\\code{OldThing}\n", encoding="utf-8")
    assert cn.main([str(docs), "--repo", str(root), "--commit", "v2"]) == 1
    assert "old.tex:2: code name 'OldThing' not found at v2" in capsys.readouterr().out
