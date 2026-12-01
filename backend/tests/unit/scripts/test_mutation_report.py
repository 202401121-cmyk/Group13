"""S6-6: the mutation report is read from what mutmut and Stryker wrote, and says what each survivor is."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scripts import mutation_report as report
from scripts.mutation_report import Mutant

MUTATED = '''def x_bump__mutmut_orig(a):
    """Made-up: one more."""
    return a + 1


def x_bump__mutmut_1(a):
    """Made-up: one more."""
    return a - 1


def x_bump__mutmut_2(a):
    """Made-up: one more."""
    return a + 2


def x_bump__mutmut_3(a):
    """Made-up: one more."""
    return a + 1


def x_bump__mutmut_4(a):
    """Made-up: one more."""
'''


def _mutants(tmp_path: Path) -> Path:
    """A mutants folder laid out as mutmut 3.9.0 lays it out, for one decide file, one verify file and one file
    outside S6-6's scope."""
    root = tmp_path / "mutants"
    exits = {"1": 1, "2": 0, "3": 36, "4": 34}
    for file in ("app/decide/variants.py", "app/verify/combine.py", "app/decide/units.py"):
        dotted = file.removesuffix(".py").replace("/", ".")
        path = root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(MUTATED, encoding="utf-8")
        meta = {
            "exit_code_by_key": {f"{dotted}.x_bump__mutmut_{n}": code for n, code in exits.items()},
            "source_span_by_key": {f"{dotted}.x_bump__mutmut_{n}": [12, 4, 12, 16] for n in ("1", "2", "4")},
        }
        path.with_name(path.name + ".meta").write_text(json.dumps(meta), encoding="utf-8")
    return root


def _stryker(tmp_path: Path) -> Path:
    def mutant(line: int, status: str, replacement: str = "a >= b") -> dict[str, Any]:
        start = {"line": line, "column": 10}
        return {
            "mutatorName": "EqualityOperator",
            "replacement": replacement,
            "location": {"start": start},
            "status": status,
        }

    data = {
        "files": {
            "src\\lib\\results\\rerank.ts": {
                "source": "// made-up\nconst first = a > b;\n",
                "mutants": [
                    mutant(2, "Survived"),
                    mutant(2, "Killed", "true"),
                    mutant(9, "NoCoverage"),
                    mutant(2, "Timeout", "false"),
                ],
            },
            "src/lib/results/refilter.ts": {"source": "x\n", "mutants": [mutant(1, "CompileError")]},
            "src/lib/other.ts": {"source": "y\n", "mutants": [mutant(1, "Survived")]},
        }
    }
    path = tmp_path / "mutation.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_mutmut_statuses_and_modules_are_read_as_the_report_counts_them() -> None:
    assert [report.mutmut_status(c) for c in (1, 3, 37, 0, 5, 33, 36, 255, 34, None)] == [
        *["killed"] * 3,
        *["survived"] * 3,
        "timed_out",
        "timed_out",
        "other",
        "other",
    ]
    assert report.module_of("app/verify/trust.py") == "app/verify"
    assert report.module_of("app/decide/rules.py") == "app/decide/rules.py"
    assert report.module_of("app/decide/units.py") is None  # outside S6-6's scope


def test_a_mutation_is_the_first_line_that_changed() -> None:
    original = "def f(a):\n    x = 1\n    return a + 1\n"
    assert report.change(original, "def g(a):\n    x = 1\n    return a - 1\n") == "`return a + 1` → `return a - 1`"
    assert report.change(original, "def g(a):\n    x = 1\n") == "`return a + 1` → `(removed)`"
    assert report.change("def f(a):\n", "def g(a):\n    pass\n") == "`(nothing)` → `pass`"
    assert report.change(original, "def g(a):\n    x = 1\n    return a + 1\n") == "(no change in the function's text)"


def test_mutmut_results_are_read_from_its_meta_files_and_its_mutated_copies(tmp_path: Path) -> None:
    found = report.read_mutmut(_mutants(tmp_path))
    assert {m.module for m in found} == {"app/decide/variants.py", "app/verify"}  # units.py is out of scope
    variants = {m.id.rpartition("_")[2]: m for m in found if m.module == "app/decide/variants.py"}
    assert variants["1"] == Mutant(
        "app.decide.variants.x_bump__mutmut_1",
        "app/decide/variants.py",
        "app/decide/variants.py",
        12,
        "`return a + 1` → `return a - 1`",
        "killed",
    )
    assert (variants["2"].status, variants["2"].mutation) == ("survived", "`return a + 1` → `return a + 2`")
    assert (variants["3"].status, variants["3"].line) == ("timed_out", 0)  # no span recorded: line 0
    assert variants["4"].mutation == "`return a + 1` → `(removed)`" and variants["4"].status == "other"


def test_stryker_results_are_read_by_place_and_change(tmp_path: Path) -> None:
    found = report.read_stryker(_stryker(tmp_path))
    rerank = [m for m in found if m.module == "src/lib/results/rerank.ts"]
    assert [m.status for m in rerank] == ["survived", "killed", "survived", "timed_out"]  # no coverage: survived
    assert rerank[0].id == "src/lib/results/rerank.ts:2:10-2:10:EqualityOperator:a >= b"  # no end: its start
    assert rerank[0].mutation == "EqualityOperator: `const first = a > b;` → `a >= b`"
    assert rerank[2].mutation == "EqualityOperator: (nothing) → `a >= b`"  # a line past the source: no original text
    assert [m.status for m in found if m.module == "src/lib/results/refilter.ts"] == ["other"]
    assert not any(m.module == "src/lib/other.ts" for m in found)  # outside S6-6's scope
    assert report.read_stryker(tmp_path / "missing.json") == []


def test_the_numbers_per_module_leave_out_what_never_ran() -> None:
    mutants = [
        Mutant("a", "m", "m", 1, "", "killed"),
        Mutant("b", "m", "m", 1, "", "timed_out"),
        Mutant("c", "m", "m", 1, "", "survived"),
        Mutant("d", "m", "m", 1, "", "other"),
        Mutant("e", "n", "n", 1, "", "other"),
    ]
    tallied = report.tally(mutants)
    assert tallied["m"] == {"mutants": 4, "killed": 1, "survived": 1, "timed_out": 1, "other": 1, "score": 0.6667}
    assert tallied["n"]["score"] is None  # nothing ran


def test_the_classes_file_names_each_survivor_one_way(tmp_path: Path) -> None:
    path = tmp_path / "classes.yaml"
    assert report.classes(path) == {}
    path.write_text("", encoding="utf-8")
    assert report.classes(path) == {}
    path.write_text("a: {killed_by: tests/x.py::test_a}\nb: {equivalent: same output}\n", encoding="utf-8")
    assert report.classes(path) == {"a": {"killed_by": "tests/x.py::test_a"}, "b": {"equivalent": "same output"}}
    for bad in ("c: {killed_by: t, equivalent: r}\n", "c: {because: r}\n", "c: plain\n"):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError, match="c needs exactly one of killed_by or equivalent"):
            report.classes(path)


def _first(*ids: str) -> list[dict[str, Any]]:
    return [{"id": i, "module": "m", "line": n, "mutation": f"change {i}"} for n, i in enumerate(ids, 1)]


def test_every_survivor_of_the_first_run_gets_its_class() -> None:
    now = [
        Mutant("killed", "m", "m", 1, "", "killed"),
        Mutant("equal", "m", "m", 2, "", "survived"),
        Mutant("claimed", "m", "m", 3, "", "survived"),
        Mutant("quiet", "m", "m", 4, "", "timed_out"),
        Mutant("open", "m", "m", 5, "", "survived"),
        Mutant("fresh", "m", "m", 9, "change fresh", "survived"),
    ]
    given = {
        "killed": {"killed_by": "tests/x.py::test_kills"},
        "equal": {"equivalent": "the same output either way"},
        "claimed": {"killed_by": "tests/x.py::test_claims"},
    }
    rows = report.survivor_rows(_first("killed", "equal", "claimed", "quiet", "open"), now, given)
    assert [(r["id"], r["class"], r["detail"]) for r in rows] == [
        ("killed", "killed by a new test", "tests/x.py::test_kills"),
        ("equal", "equivalent", "the same output either way"),
        ("claimed", "named as killed, but it still survives", "tests/x.py::test_claims"),
        ("quiet", "killed now, test not named", ""),
        ("open", "not classified", ""),
        ("fresh", "not classified", ""),  # a survivor the first run didn't have
    ]
    assert rows[-1]["line"] == 9 and rows[-1]["mutation"] == "change fresh"


def test_the_report_gives_each_module_and_every_survivor() -> None:
    now = [
        Mutant("app.decide.rules.x_a__mutmut_1", "app/decide/rules.py", "f", 7, "`a | b` → `a`", "survived"),
        *[Mutant(f"k{i}", "app/decide/rules.py", "f", 1, "", "killed") for i in range(4)],
        Mutant("r1", "src/lib/results/rerank.ts", "r", 3, "x", "killed"),
        Mutant("o1", "app/verify", "v", 2, "multi\nline", "other"),
        Mutant("x1", "elsewhere", "e", 2, "z", "survived"),
    ]
    survivor = {
        "id": "app.decide.rules.x_a__mutmut_1",
        "module": "app/decide/rules.py",
        "line": 7,
        "mutation": "`a | b` → `a`",
    }
    first = {"modules": {"app/decide/scoring.py": {"score": 0.5}}, "survivors": [survivor]}
    md = report.markdown(first, now, {}, {"mutmut": 1234, "stryker": None})
    assert md.startswith("# Mutation testing report (S6-6, US-32)\n") and md.endswith("\n")
    assert "Run time: mutmut 1234 s, Stryker - s." in md
    assert "| app/decide/rules.py | 5 | 4 | 1 | 0 | 0 | 80.0% | - | met |" in md
    assert "| app/decide/scoring.py | not run | | | | | | 50.0% | |" in md
    assert "| src/lib/results/rerank.ts | 1 | 1 | 0 | 0 | 0 | 100.0% | - | met |" in md
    assert "| app/verify | 1 | 0 | 0 | 0 | 1 | - | - | not met |" in md
    assert "In all: 2 not classified." in md
    assert r"| app/decide/rules.py | 7 | `a \| b` → `a` | not classified | - |" in md  # the pipe kept as text
    assert md.index("| app/decide/rules.py | 7 |") < md.index("| elsewhere | 2 | z |")  # an unknown module last
    assert report._md("a | b\nc") == "a \\| b c"
    no_survivor = report.markdown({}, [Mutant("k", "app/verify", "v", 1, "", "killed")], {}, {})
    assert "In all: none." in no_survivor


def test_main_keeps_the_first_run_then_writes_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mutants, stryker = _mutants(tmp_path), _stryker(tmp_path)
    classes = tmp_path / "classes.yaml"
    classes.write_text("app.decide.variants.x_bump__mutmut_2: {equivalent: made-up reason}\n", encoding="utf-8")
    first, out = tmp_path / "docs" / "first.json", tmp_path / "docs" / "report.md"
    paths = {"mutants": mutants, "stryker": stryker, "classes_path": classes, "first_path": first, "report": out}
    assert report.main(["--first-run"], **paths) == 0
    kept = json.loads(first.read_text(encoding="utf-8"))
    assert [s["id"] for s in kept["survivors"]][:2] == [
        "app.decide.variants.x_bump__mutmut_2",
        "app.verify.combine.x_bump__mutmut_2",
    ]
    assert "Kept the first run: 4 survivors" in capsys.readouterr().out
    assert report.main(["--mutmut-seconds", "60", "--stryker-seconds", "30"], **paths) == 0
    md = out.read_text(encoding="utf-8")
    assert "Run time: mutmut 60 s, Stryker 30 s." in md
    assert "| app/decide/variants.py | 12 | `return a + 1` → `return a + 2` | equivalent | made-up reason |" in md
    assert f"Written: {out}" in capsys.readouterr().out


def test_main_without_a_first_run_reads_this_one_as_the_first(tmp_path: Path) -> None:
    out = tmp_path / "report.md"
    paths = {"mutants": _mutants(tmp_path), "stryker": tmp_path / "none.json", "classes_path": tmp_path / "none.yaml"}
    assert report.main([], **paths, first_path=tmp_path / "none-first.json", report=out) == 0
    assert "| app/verify | 4 | 1 | 1 | 1 | 1 | 66.7% | 66.7% | not met |" in out.read_text(encoding="utf-8")


def test_main_with_no_results_says_to_run_the_tools(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert report.main([], mutants=tmp_path / "none", stryker=tmp_path / "none.json") == 1
    assert "No mutation results found" in capsys.readouterr().err


def test_the_report_runs_as_a_script(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import runpy
    import sys

    monkeypatch.setattr(sys, "argv", ["python -m scripts.mutation_report", "--help"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_module("scripts.mutation_report", run_name="__main__")
    assert ended.value.code == 0 and "--first-run" in capsys.readouterr().out


def test_two_mutants_starting_at_one_place_with_one_replacement_are_told_apart_by_their_end(tmp_path: Path) -> None:
    def twin(end_column: int, status: str) -> dict[str, Any]:
        location = {"start": {"line": 1, "column": 5}, "end": {"line": 1, "column": end_column}}
        return {"mutatorName": "ConditionalExpression", "replacement": "false", "location": location, "status": status}

    path = tmp_path / "mutation.json"
    files = {
        "src/lib/results/refilter.ts": {
            "source": "if (a && b) {}\n",
            "mutants": [twin(11, "Survived"), twin(7, "Killed")],
        }
    }
    path.write_text(json.dumps({"files": files}), encoding="utf-8")
    found = report.read_stryker(path)
    assert [(m.id, m.status) for m in found] == [
        ("src/lib/results/refilter.ts:1:5-1:11:ConditionalExpression:false", "survived"),
        ("src/lib/results/refilter.ts:1:5-1:7:ConditionalExpression:false", "killed"),
    ]


def test_code_with_backticks_stays_one_code_span() -> None:
    assert report.code("a + b") == "`a + b`"
    assert report.code("`${n} GB`") == "`` `${n} GB` ``"  # a template literal: a longer fence, padded
    assert report.code("x ``y`` z") == "```x ``y`` z```"
    assert report.code("") == "(nothing)"


def test_a_class_is_checked_against_what_this_run_did() -> None:
    now = [
        Mutant("equal_but_killed", "m", "m", 1, "", "killed"),
        Mutant("skipped", "m", "m", 2, "", "other"),
        Mutant("equal_but_slow", "m", "m", 3, "", "timed_out"),
    ]
    given = {
        "equal_but_killed": {"equivalent": "made-up reason"},
        "equal_but_slow": {"equivalent": "made-up reason too"},
        "skipped": {"killed_by": "tests/x.py::test_a"},
        "absent": {"killed_by": "tests/x.py::test_b"},
    }
    rows = report.survivor_rows(_first("equal_but_killed", "equal_but_slow", "skipped", "absent"), now, given)
    assert [(r["class"], r["detail"]) for r in rows] == [
        ("classed equivalent, but killed now", "made-up reason"),
        ("equivalent, timed out this run", "made-up reason too"),  # slower is no other result
        ("not run this time", "tests/x.py::test_a"),  # mutmut stopped before it (exit code null)
        ("not run this time", "tests/x.py::test_b"),  # its tool didn't run at all
    ]
