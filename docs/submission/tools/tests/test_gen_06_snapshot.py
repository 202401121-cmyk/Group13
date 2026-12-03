"""DOC-06's snapshot: statements, branches and excluded lines of made-up files, counted with no test run."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_06_snapshot as snap

CODE = """\
def f(x: int) -> int:
    if x:
        return 1
    return 0


def g() -> None:  # skip me
    return None
"""
CONFIG = '[tool.coverage.report]\nexclude_lines = ["# skip me"]\n'


def _project(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "project"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "a.py").write_text(CODE, encoding="utf-8")
    config = tmp_path / "settings.toml"
    config.write_text(CONFIG, encoding="utf-8")
    return root, config


def test_snapshot_counts_each_file_and_returns_to_the_folder(tmp_path: Path) -> None:
    root, config = _project(tmp_path)
    before = Path.cwd()
    data = snap.snapshot(root, config, ["pkg"])
    assert Path.cwd() == before
    assert data["files"] == {"pkg/a.py": {"statements": 4, "branches": 2, "excluded": 2}}
    assert data["folders"] == ["pkg"]


def test_main_and_the_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, config = _project(tmp_path)
    args = ["--root", str(root), "--config", str(config), "--folders", "pkg", "--out"]
    assert snap.main([*args, str(tmp_path / "one.json")]) == 0
    assert "1 files" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["gen_06_snapshot.py", *args, str(tmp_path / "two.json")])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_06_snapshot.py"), run_name="__main__")
    assert exit_info.value.code == 0
    assert "pkg/a.py" in json.loads((tmp_path / "two.json").read_text(encoding="utf-8"))["files"]
