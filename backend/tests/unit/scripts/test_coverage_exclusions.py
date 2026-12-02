"""The coverage exclusions list (scripts/coverage_exclusions.py, US-32, D-106): every marker is listed with its reason,
a marker without one fails, and --check fails when the committed list is out of date.

The markers are built from pieces here, so this file never reads as a marker to the script or to coverage itself."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest

from scripts import coverage_exclusions as ce
from scripts.coverage_exclusions import Marker

PRAGMA = "# pr" + "agma: no cover"
BRANCH = "# pr" + "agma: no branch"
REASONED_PY = PRAGMA + " - unreachable: the loop always returns first"
V8 = "/* v8 ig" + "nore next"
REASONED_TS = V8 + " -- unreachable: the ref is always set */"
START = "/* v8 ig" + "nore start -- unreachable: it comes from the decision */"
STOP = "/* v8 ig" + "nore stop */"


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("line", "reason", "kind"),
    [
        (f"    raise AssertionError  {REASONED_PY}", "the loop always returns first", "cover"),
        (f"    if found:  {BRANCH} - unreachable: the list is never empty", "the list is never empty", "branch"),
        (f"x = 1  {PRAGMA}", None, ""),  # bare
        (f"    if found:  {BRANCH}", None, ""),  # bare
        (f"x = 1  {PRAGMA} - a guard on our own text", None, ""),  # a reason, but not in the one form that counts
        (f"x = 1  {PRAGMA} - unreachable:   ", None, ""),  # the form with nothing after it
        ("x = 1  # pr" + "agma: NO COVER", None, ""),
        ("x = 1  #\tpr" + "agma: no cover - unreachable: a tab is not what coverage reads", None, ""),
    ],
)
def test_a_python_marker_counts_only_in_its_reasoned_form(line: str, reason: str | None, kind: str) -> None:
    found = ce.markers_in("backend/app/x.py", f"a = 0\n{line}\n")
    assert found == [Marker("backend/app/x.py", 2, reason, kind)]


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        (f"  {REASONED_TS}", "the ref is always set"),
        (f"  {V8} */", None),
        ("  /* istanbul ig" + "nore next */", None),
        ("  /* c8 ig" + "nore start */", None),
        (f"  {V8} -- @preserve */", None),
    ],
)
def test_a_script_marker_counts_only_in_its_reasoned_form(line: str, reason: str | None) -> None:
    found = ce.markers_in("frontend/src/a.tsx", f"const a = 1;\n{line}\n")
    assert found == [Marker("frontend/src/a.tsx", 2, reason, "next" if reason else "")]


@pytest.mark.parametrize("kind", ["if", "else"])
def test_an_if_or_else_hint_with_a_reason_counts(kind: str) -> None:
    line = f"  /* v8 ig{'nore'} {kind} -- unreachable: both callers check first */"
    found = ce.markers_in("frontend/src/a.ts", line)
    assert found == [Marker("frontend/src/a.ts", 1, "both callers check first", kind)]


def test_a_reasoned_start_is_listed_once_and_its_stop_is_not() -> None:
    text = f"a();\n  {START}\n  for (const f of xs ?? []) {{\n    {STOP}\n    b(f);\n  }}\n"
    found = ce.markers_in("frontend/src/a.ts", text)
    assert found == [Marker("frontend/src/a.ts", 2, "it comes from the decision", "start")]


@pytest.mark.parametrize(
    ("text", "bare_lines"),
    [
        (f"{STOP}\n", [1]),  # a stop with no start
        (f"{START}\nx;\n", [1]),  # a start never stopped would leave out the rest of the file
        (f"{START}\n{START}\n{STOP}\n", [2]),  # a start inside a start
        (f"{REASONED_TS}\n{STOP}\n", [2]),  # next is not a range
    ],
)
def test_an_unpaired_start_or_stop_fails(text: str, bare_lines: list[int]) -> None:
    found = ce.markers_in("frontend/src/a.ts", text)
    assert [m.line for m in found if m.reason is None] == bare_lines


def test_each_language_is_read_for_its_own_marker_only() -> None:
    assert ce.markers_in("backend/app/x.py", f"# {V8} */\n") == []
    assert ce.markers_in("frontend/src/a.ts", f"// {PRAGMA}\n") == []
    assert ce.markers_in("docs/notes.md", f"{REASONED_PY}\n") == []


def test_only_the_measured_code_is_scanned(tmp_path: Path) -> None:
    _write(tmp_path, "backend/app/a.py", f"x = 1  {REASONED_PY}\n")
    _write(tmp_path, "backend/tests/test_a.py", f"x = 1  {PRAGMA}\n")  # tests are not measured
    _write(tmp_path, "ml/scripts/pkg/__pycache__/a.py", f"x = 1  {PRAGMA}\n")
    _write(tmp_path, "frontend/src/node_modules/lib/a.js", f"{V8} */\n")
    _write(tmp_path, "frontend/src/types/contracts/a.ts", f"{V8} */\n")  # generated
    _write(tmp_path, "frontend/src/routeTree.gen.ts", f"{V8} */\n")  # generated
    _write(tmp_path, "frontend/src/notes.md", f"{V8} */\n")
    _write(tmp_path, "frontend/src/b.tsx", f"const b = 1;\n{REASONED_TS}\n")
    # backend/scripts and backend/evals don't exist here: a missing folder is simply skipped
    assert ce.scan(tmp_path) == [
        Marker("backend/app/a.py", 1, "the loop always returns first", "cover"),
        Marker("frontend/src/b.tsx", 2, "the ref is always set", "next"),
    ]


def test_the_list_is_sorted_by_file_then_line_and_escapes_table_characters() -> None:
    markers = [Marker("b.py", 3, "a | b", "branch"), Marker("a.py", 10, "back\\slash", "else")]
    text = ce.render(sorted(markers, key=lambda m: (m.path, m.line)))
    rows = [line for line in text.splitlines() if line.startswith("| `")]
    assert rows == ["| `a.py` | 10 | the else branch | back\\\\slash |", "| `b.py` | 3 | one branch | a \\| b |"]
    assert text.endswith("\n")
    assert "Do not edit it by hand" in text


def test_with_no_markers_the_list_says_so() -> None:
    assert "No line is left out of coverage." in ce.render([])


def test_writing_then_checking_the_list(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path, "backend/app/a.py", f"x = 1  {REASONED_PY}\n")
    assert ce.main(["--root", str(tmp_path), "--check"]) == 1  # no list yet
    assert "is out of date" in capsys.readouterr().out
    assert ce.main(["--root", str(tmp_path)]) == 0
    written = (tmp_path / ce.OUTPUT).read_bytes()
    assert b"\r\n" not in written
    assert b"| `backend/app/a.py` | 1 | the line | the loop always returns first |" in written
    assert "1 marker(s)" in capsys.readouterr().out
    assert ce.main(["--root", str(tmp_path), "--check"]) == 0
    assert "is up to date" in capsys.readouterr().out
    assert (tmp_path / ce.OUTPUT).read_bytes() == written  # --check writes nothing

    _write(tmp_path, "ml/scripts/b.py", f"y = 2  {REASONED_PY}\n")  # a new marker, list not regenerated
    assert ce.main(["--root", str(tmp_path), "--check"]) == 1
    assert (tmp_path / ce.OUTPUT).read_bytes() == written


@pytest.mark.parametrize("check", [False, True])
def test_a_marker_without_a_reason_fails_and_names_where_it_is(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], check: bool
) -> None:
    _write(tmp_path, "backend/evals/a.py", f"x = 1\nx = 2  {PRAGMA}\n")
    assert ce.main(["--root", str(tmp_path), *(["--check"] if check else [])]) == 1
    out = capsys.readouterr().out
    assert "without a reason" in out
    assert "- backend/evals/a.py:2" in out
    assert not (tmp_path / ce.OUTPUT).exists()  # nothing is written while a marker has no reason


def test_running_the_module_checks_this_repository(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The committed list matches the code, and no marker in it lacks a reason: what CI's step runs."""
    monkeypatch.setattr(sys, "argv", ["coverage_exclusions", "--check"])
    monkeypatch.delitem(sys.modules, "scripts.coverage_exclusions", raising=False)
    with pytest.raises(SystemExit) as done:
        runpy.run_module("scripts.coverage_exclusions", run_name="__main__")
    assert done.value.code == 0, capsys.readouterr().out
