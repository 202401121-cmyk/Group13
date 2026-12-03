from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_04_frontend as gen
import stories

DOC = Path(stories.repo_root()) / gen.DOC

CLIENT = """\
export async function get<T extends object>(url: string, done: () => void,): Promise<{ a: T }> {
  return null;
}
export function plain() {
  return 1;
}
export declare function declared(a: number): string;
export const LIMIT: number = 3;
export let loose = 4;
export abstract class Base {}
export interface Shape { a: string }
"""


def test_exports_are_read_with_their_types() -> None:
    found = {e.name: e for e in gen.exports_of(CLIENT)}
    assert found["get"].signature == "<T extends object>(url: string, done: () => void): Promise<{ a: T }>"
    assert found["plain"].signature == "()" and found["plain"].line == 4
    assert found["declared"].signature == "(a: number): string"
    assert found["LIMIT"].signature == ": number" and found["LIMIT"].kind == "constant"
    assert found["loose"].signature == ""
    assert found["Base"].kind == "class" and found["Shape"].kind == "interface"


def test_an_unclosed_bracket_runs_to_the_end() -> None:
    assert gen.balanced("(a, b", 0) == 5
    assert gen.return_type("): string", 1) == "string"


def test_generate(tmp_path: Path) -> None:
    lib = tmp_path / gen.LIB
    (lib / "api").mkdir(parents=True)
    (lib / "api" / "client.ts").write_text(CLIENT, encoding="utf-8")
    (lib / "api" / "client.test.ts").write_text("export const no = 1;", encoding="utf-8")
    (lib / "other.tsx").write_text("export const one = 1;", encoding="utf-8")
    (lib / "notes.tsbuildinfo").write_text("", encoding="utf-8")
    out = tmp_path / "doc"
    gen.generate(tmp_path, out)
    files = (out / "generated" / "frontend-files.tex").read_text(encoding="utf-8")
    assert "not detailed here" in files and "client.test" not in files
    assert "missing at this commit" in (out / "generated" / "frontend-adapters.tex").read_text(encoding="utf-8")
    values = (out / "generated" / "frontend-values.tex").read_text(encoding="utf-8")
    assert r"\setval{04-fe-file-count}{2}" in values and r"\setval{04-fe-export-count}{8}" in values
    assert r"\setval{04-fe-detailed-count}{1}" in values


def test_the_committed_files_are_up_to_date(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    made = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert made
    for p in made:
        assert p.read_text(encoding="utf-8") == (DOC / p.relative_to(tmp_path)).read_text(encoding="utf-8"), p.name


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_04_frontend.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_04_frontend.py"), run_name="__main__")
    assert exit_info.value.code == 0
