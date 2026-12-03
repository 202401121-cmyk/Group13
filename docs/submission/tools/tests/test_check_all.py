from __future__ import annotations

import runpy
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from conftest import TOOLS

import check_all


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    sub = tmp_path / "docs" / "submission"
    tools = sub / "tools"
    (tools / "tests").mkdir(parents=True)
    for name in ("gen_01_req.py", "gen_02_other.py", "tests/test_gen_01_req.py"):
        (tools / name).write_text("", encoding="utf-8")
    (sub / "01-requirements").mkdir()
    (sub / "01-requirements" / "main.tex").write_text("", encoding="utf-8")
    monkeypatch.setattr(check_all, "SUBMISSION", sub)
    monkeypatch.setattr(check_all, "TOOLS", tools)
    monkeypatch.setattr(check_all, "REPO", tmp_path)
    return sub


def test_doc_files(site: Path) -> None:
    assert check_all.doc_files("01-requirements") == [
        "docs/submission/01-requirements",
        "docs/submission/tools/gen_01_req.py",
        "docs/submission/tools/tests/test_gen_01_req.py",
    ]
    assert check_all.doc_files("template") == ["docs/submission/template"]
    assert check_all.doc_files("appendix-a") == ["docs/submission/appendix-a"]


def test_steps_run_the_four_checks(site: Path) -> None:
    names = [name for name, _ in check_all.steps("01-requirements", "sprint-3")]
    assert names == ["build", "check_names", "banned_words", "spelling"]
    cmd = dict(check_all.steps("01-requirements", "sprint-3"))["check_names"]
    assert cmd[-2:] == ["--commit", "sprint-3"]


class Fake:
    def __init__(self, fail: str = "", build_output: str = "01-requirements: OK (12 pages, 30 s)") -> None:
        self.fail = fail
        self.build_output = build_output

    def __call__(self, cmd: Sequence[str], cwd: Path, env: dict[str, str]) -> tuple[int, str]:
        joined = " ".join(cmd)
        code = 1 if self.fail and self.fail in joined else 0
        return code, self.build_output if "build.py" in joined else "ok"


def test_main(site: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check_all.main(["01-requirements"], Fake()) == 0
    out = capsys.readouterr().out
    assert "build         PASS" in out and "pages         12" in out and "all checks passed" in out
    assert check_all.main(["01-requirements"], Fake(fail="codespell", build_output="no count")) == 1
    out = capsys.readouterr().out
    assert "spelling      FAIL (exit 1)" in out and "pages         unknown" in out and "1 check(s) failed" in out
    assert check_all.main(["99-none"], Fake()) == 2


def test_runs_as_a_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["check_all.py", "99-no-such-doc"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "check_all.py"), run_name="__main__")
    assert exit_info.value.code == 2
