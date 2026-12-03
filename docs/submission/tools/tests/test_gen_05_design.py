from __future__ import annotations

import dataclasses
import runpy
import shutil
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_05_design as gen
import stories

ROOT = stories.repo_root()


def test_generate_writes_every_file_and_keeps_doc_01_use_cases(tmp_path: Path) -> None:
    written = gen.generate(tmp_path, ROOT, stories.load())
    assert sorted(p.name for p in written) == [
        "contracts.tex",
        "stages.tex",
        "states.tex",
        "usecases.tex",
        "values.tex",
    ]
    cases = gen.use_cases(ROOT)
    assert len(cases) == 14
    diagram = (ROOT / gen.DIAGRAMS / "usecase.mmd").read_text(encoding="utf-8")
    for case in cases:
        assert f'{case["id"].replace("-", "")}(["{case["id"]} {case["name"]}"])' in diagram


def test_use_cases_must_match_the_carriers(tmp_path: Path) -> None:
    target = tmp_path / gen.USE_CASES
    target.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / gen.USE_CASES, target)
    target.write_text("- id: UC-99\n", encoding="utf-8")
    with pytest.raises(ValueError, match="differ"):
        gen.use_cases(tmp_path)


def test_a_story_outside_the_backlog_is_refused() -> None:
    backlog = stories.load()
    empty = dataclasses.replace(backlog, stories=())
    with pytest.raises(ValueError, match="not in the backlog"):
        gen.use_case_rows(gen.use_cases(ROOT), empty)


def test_python_readers() -> None:
    assert gen.py_constant("A = 2 * 60 + 4 - 2  # x\n", "A") == 122
    assert gen.py_constant("B: float = 9 / 3\n", "B") == 3
    assert gen.py_constant("x\nC, D = 1.0, 2.0\n", "D") == 2.0
    with pytest.raises(ValueError, match="names"):
        gen.py_constant("C, D = 1\n", "D")
    for bad in ("E = foo\n", "E = 2 ** 3\n", "E = True\n"):
        with pytest.raises(ValueError, match="plain number"):
            gen.py_constant(bad, "E")
    with pytest.raises(KeyError):
        gen.py_constant("A = 1\n", "Z")
    assert gen.py_default("def f(n: int = 3): ...", "n") == 3
    with pytest.raises(KeyError):
        gen.py_default("", "n")
    assert gen.enum_values('class K(StrEnum):\n    A = "a"\n    B = "b"\n', "K") == ["a", "b"]
    assert gen.literal_values('S = Literal["x", "y"]', "S") == ["x", "y"]
    for reader in (gen.enum_values, gen.literal_values, gen.ts_union, gen.ts_statuses, gen.ts_constant):
        with pytest.raises(KeyError):
            reader("", "Nope")


def test_typescript_readers_and_words() -> None:
    assert gen.ts_constant("export const A = 60_000;", "A") == 60000
    assert gen.ts_constant("export const A = [1_000, 2_000] as const;", "A") == [1000, 2000]
    assert gen.ts_union('export type U = "a" | "b";', "U") == ["a", "b"]
    text = 'export type S =\n  | { status: "a" }\n  | { status: "b" }\n  | { status: "a" };\n\n'
    assert gen.ts_statuses(text, "S") == ["a", "b"]
    assert gen.seconds(1.5) == "1.5"
    assert gen.seconds(30.0) == "30"
    assert gen.joined(["1"]) == "1"
    assert gen.joined(["1", "2", "3"]) == "1, 2 and 3"


def test_run_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["gen", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(TOOLS / "gen_05_design.py"), run_name="__main__")
    assert done.value.code == 0
    assert "usecases.tex" in capsys.readouterr().out
