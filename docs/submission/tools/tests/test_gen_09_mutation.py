from __future__ import annotations

import json
import runpy
import shutil
import sys
from collections import Counter
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_09_mutation as gen
import gen_helpers
import stories

ROOT = stories.repo_root()


def _report(score: str = "66.7%", seconds: bool = True) -> str:
    lines = ["# Report", ""]
    if seconds:
        lines.append("Run time: mutmut 10 s, Stryker 20 s.")
    lines += [
        "| Module | Mutants | Killed | Survived | Timed out | Other | Score | First run | 80% |",
        "|---|---|---|---|---|---|---|---|---|",
        f"| app/x.py | 4 | 2 | 1 | 0 | 1 | {score} | 50.0% | not met |",
        "| src/y.ts | 2 | 1 | 0 | 1 | 0 | 100.0% | - | met |",
        "",
        "| Module | Line | Mutation | Class | Test or reason |",
        "|---|---|---|---|---|",
        "| app/x.py | 3 | `a \\| b` → `a` | equivalent | why |",
    ]
    return "\n".join(lines) + "\n"


def _copy_root(tmp_path: Path) -> Path:
    """A copy of every file the generator reads, so one can be changed."""
    root = tmp_path / "root"
    paths = [
        gen.REPORT,
        gen.FIRST,
        gen.CLASSES,
        gen.PYPROJECT,
        gen.PACKAGE,
        gen.STRYKER,
        gen.NIGHTLY_YML,
        gen.NIGHTLY_REPORT,
        gen.NIGHTLY_RUN,
        gen.NIGHTLY_RUNS,
        gen.PR202,
        gen.PR201,
        gen.RAW,
        gen.SCRIPT,
        stories.STORIES_PATH,
        stories.STATUS_PATH,
        *gen.NEW_TESTS,
    ]
    for module in gen.read_report((ROOT / gen.REPORT).read_text(encoding="utf-8")).modules:
        if module.startswith("src/"):
            paths.append(f"frontend/{module}")
        else:
            paths.append(f"backend/{module}" + ("" if module.endswith(".py") else "/__init__.py"))
    for rel in paths:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, target)
    return root


def test_read_report_counts_modules_and_survivors() -> None:
    report = gen.read_report(_report())
    assert report.modules["app/x.py"] == {"mutants": 4, "killed": 2, "survived": 1, "timed_out": 0, "other": 1}
    assert report.first_scores == {"app/x.py": "50.0%", "src/y.ts": "-"}
    assert report.seconds == (10, 20)
    assert report.survivors == [gen.Survivor("app/x.py", "3", "`a | b` → `a`", "equivalent", "why")]


def test_read_report_refuses_a_score_that_does_not_add_up() -> None:
    with pytest.raises(ValueError, match="does not match"):
        gen.read_report(_report(score="80.0%"))


def test_read_report_needs_the_run_time() -> None:
    with pytest.raises(ValueError, match="no run time"):
        gen.read_report(_report(seconds=False))


def test_pr_facts_reads_the_description_and_refuses_one_without_them() -> None:
    body = "The first runs took 4,906 s and 2,000 s. On a laptop (12 workers). Scores measured on 4e08760, then."
    assert gen.pr_facts(body) == {"mutmut": "4906", "stryker": "2000", "workers": "12", "commit": "4e08760"}
    with pytest.raises(ValueError, match="no longer gives"):
        gen.pr_facts("nothing here")


def test_step_seconds_finds_a_step_or_says_it_is_missing() -> None:
    run = {
        "jobs": [
            {"name": "other", "steps": []},
            {
                "name": "mutation",
                "steps": [
                    {"name": "a", "startedAt": "2026-12-02T17:00:00Z", "completedAt": "2026-12-02T17:00:01Z"},
                    {"name": "b", "startedAt": "2026-12-02T17:00:00Z", "completedAt": "2026-12-02T17:07:06Z"},
                ],
            },
        ]
    }
    assert gen.step_seconds(run, "mutation", "b") == 426
    with pytest.raises(ValueError, match="no step"):
        gen.step_seconds(run, "mutation", "c")


def test_unfence_and_code_cells() -> None:
    assert gen.unfence("(nothing)") is None
    assert gen.unfence("````") == "``"
    assert gen.unfence("`a `b` c`") == "a `b` c"
    assert gen.unfence("`` a `b` ``") == "a `b`"
    assert gen.unfence("``ab``") == "ab"
    assert gen.code_cell("(removed)") == r"\textit{(removed)}"
    assert gen.code_cell("``") == r"\textit{(empty)}"
    assert gen.code_cell("`x_y`") == r"\texttt{x\_\allowbreak{}y}"


def test_mutation_and_inline_text() -> None:
    assert gen.mutation("Mutator: `a` → `b`") == r"Mutator: \texttt{a} $\rightarrow$ \texttt{b}"
    assert gen.mutation("`a` → `b`") == r"\texttt{a} $\rightarrow$ \texttt{b}"
    assert gen.mutation("no arrow at all") == "no arrow at all"
    assert gen.inline("read `x` and `` `` & more") == r"read \texttt{x} and \textit{(empty)} \& more"


def test_docstring_line_takes_the_first_words(tmp_path: Path) -> None:
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "frontend" / "src" / "a.ts").write_text("/**\n * The thing (US-01): more\n */\n", encoding="utf-8")
    (tmp_path / "frontend" / "src" / "b.ts").write_text("/** One line. Two. */\n", encoding="utf-8")
    pkg = tmp_path / "backend" / "app" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""A package, first.\n\nMore: here."""\n', encoding="utf-8")
    (tmp_path / "backend" / "app" / "m.py").write_text("x = 1\n", encoding="utf-8")
    assert gen.docstring_line(tmp_path, "src/a.ts") == "The thing (US-01)"
    assert gen.docstring_line(tmp_path, "src/b.ts") == "One line"
    assert gen.docstring_line(tmp_path, "app/pkg") == "A package, first"
    assert gen.docstring_line(tmp_path, "app/m.py") == ""


def test_count_tests_in_python_and_typescript(tmp_path: Path) -> None:
    (tmp_path / "t.py").write_text("def test_a():\n    pass\n\ndef helper():\n    pass\n", encoding="utf-8")
    (tmp_path / "t.ts").write_text('it("a", f);\nit.each([1])("b", f);\nsplit("x");\n', encoding="utf-8")
    assert gen.count_tests(tmp_path, "t.py") == (1, 0)
    assert gen.count_tests(tmp_path, "t.ts") == (1, 1)


def test_pinned_versions_and_test_files() -> None:
    pyproject = {"project": {"optional-dependencies": {"dev": ["pytest==1", "mutmut==3.9.0"]}}}
    package = {"devDependencies": {"@stryker-mutator/core": "10.1.1", "@stryker-mutator/vitest-runner": "10.1.0"}}
    assert gen.pinned(pyproject, package) == {"mutmut": "3.9.0", "core": "10.1.1", "runner": "10.1.0"}
    assert gen.test_file("a/b.py::test_c") == "a/b.py"
    assert gen.test_file("a/b.test.ts > group > case") == "a/b.test.ts"
    assert gen.right(0.1) == r">{\raggedleft\arraybackslash}p{0.1\linewidth}"


def test_class_tables_refuse_an_unknown_class() -> None:
    survivors = [gen.Survivor("m", "1", "x", "something new", "")]
    with pytest.raises(ValueError, match="does not know"):
        gen.present_classes(survivors)


def test_an_example_must_have_its_class_in_the_final_run() -> None:
    first = json.loads((ROOT / gen.FIRST).read_text(encoding="utf-8"))
    given = gen_helpers.read_data(ROOT / gen.CLASSES)
    final = gen.read_report((ROOT / gen.REPORT).read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="in the final run"):
        gen.example_rows(gen.KILLED_EXAMPLES, "equivalent", first, given, final)


def test_the_nightly_step_times_must_match_its_report(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    run_path = root / gen.NIGHTLY_RUN
    run = json.loads(run_path.read_text(encoding="utf-8"))
    for job in run["jobs"]:
        for step in job["steps"]:
            if step["name"] == "mutmut (backend)":
                step["completedAt"] = step["startedAt"]
    run_path.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(ValueError, match="step times differ"):
        gen.main(["--root", str(root), "--out", str(tmp_path / "out")])


def test_main_writes_every_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    values = (tmp_path / "values.tex").read_text(encoding="utf-8")
    assert r"\setval{09-killed-new}{713}" in values
    assert r"\setval{09-final-score}{97.9\,\%}" in values
    aim = (tmp_path / "aim.tex").read_text(encoding="utf-8")
    assert r"75.6\,\% (not met)" in aim


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_09_mutation.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_09_mutation.py"), run_name="__main__")
    assert exit_info.value.code == 0
    assert (tmp_path / "values.tex").is_file()


def test_the_committed_tables_are_up_to_date(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    for path in sorted(tmp_path.glob("*.tex")):
        assert path.read_text(encoding="utf-8") == (gen.DEFAULT_OUT / path.name).read_text(encoding="utf-8"), path.name


def _stryker(path: Path, status: str, line: int = 1) -> Path:
    mutant = {"location": {"start": {"line": line}}, "mutatorName": "M", "replacement": "r", "status": status}
    path.write_text(json.dumps({"files": {"src\\a.ts": {"mutants": [mutant]}}}), encoding="utf-8")
    return path


def test_extract_raw_counts_both_tools(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    meta = tmp_path / "meta" / "app"
    meta.mkdir(parents=True)
    (meta / "x.py.meta").write_text(json.dumps({"exit_code_by_key": {"a": 1, "b": 0, "c": 1}}), encoding="utf-8")
    nightly = _stryker(tmp_path / "n.json", "Survived")
    laptop = _stryker(tmp_path / "l.json", "Timeout")
    root = tmp_path / "root"
    (root / gen.RAW).parent.mkdir(parents=True)
    (root / "backlog").mkdir()
    (root / "docs" / "reviews").mkdir(parents=True, exist_ok=True)
    for rel in (stories.STORIES_PATH, stories.STATUS_PATH):
        shutil.copyfile(ROOT / rel, root / rel)
    args = ["--root", str(root), "--extract-raw", str(tmp_path / "meta"), str(nightly), str(laptop)]
    assert gen.main(args) == 0
    assert "wrote" in capsys.readouterr().out
    raw = json.loads((root / gen.RAW).read_text(encoding="utf-8"))
    assert raw["nightly_mutmut_exit_codes"] == {"app/x.py": {"0": 1, "1": 2}}
    assert raw["laptop_stryker"] == {"src/a.ts": {"Timeout": 1}}
    assert raw["laptop_to_nightly"] == [["src/a.ts", "Timeout", "Survived", 1]]
    with pytest.raises(ValueError, match="same mutants"):
        gen.extract_raw(tmp_path / "meta", nightly, _stryker(tmp_path / "o.json", "Killed", line=2))


def test_raw_results_must_match_the_report() -> None:
    report = gen.read_report(_report())
    assert gen.agreed_total({"app/x.py": Counter(killed=2, survived=1, other=1)}, report, "raw") == 4
    with pytest.raises(ValueError, match="do not match"):
        gen.agreed_total({"app/x.py": Counter(killed=4)}, report, "raw")


def test_a_module_with_an_unclassed_survivor_is_refused() -> None:
    report = gen.read_report(_report())
    gen.require_all_equivalent(report, "app/x.py")
    with pytest.raises(ValueError, match="not every survivor"):
        gen.require_all_equivalent(gen.Report(report.modules, {}, (0, 0), []), "app/x.py")
