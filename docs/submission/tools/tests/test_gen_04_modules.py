from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import TOOLS

import gen_04_modules as gen
import stories

DOC = Path(stories.repo_root()) / gen.DOC
MD = """\
# Modules

| Module | Code | Time limit |
|---|---|---|
| intake | app/intake/ | 5 s |

## Boundaries

| Other | table |
|---|---|
| no | no |
"""


def method(name: str, kind: str = "method", signature: str = "() -> None") -> dict[str, Any]:
    return {"name": name, "kind": kind, "signature": signature, "doc": "", "raises": [], "line": 1}


def klass(name: str, kind: str = "class", methods: Any = (), bases: Any = ()) -> dict[str, Any]:
    return {
        "name": name,
        "kind": kind,
        "file": "backend/app/intake/s.py",
        "line": 2,
        "doc": "",
        "bases": list(bases),
        "methods": list(methods),
    }


def function(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "kind": "function",
        "file": "backend/app/intake/f.py",
        "line": 3,
        "doc": "Does.",
        "signature": "(a: Intent) -> None",
        "raises": ["ValueError"],
    }


def intake() -> dict[str, Any]:
    run = method("run", signature="(inp: IntakeInput, ctx: StageContext) -> Intent")
    return {
        "title": "intake",
        "module": "app.intake",
        "path": "backend/app/intake/",
        "public_from": "__all__",
        "names": [
            klass("Port", "protocol", [method("__init__"), method("send")]),
            klass("Sender", "class", [method("__init__"), method("send"), method("size", "property", "() -> int")]),
            klass("Real", methods=[run, method("fallback")], bases=["Sender", "Base", "Protocol"]),
            klass("Many", methods=[method(f"m{i}") for i in range(12)]),
            *[function(f"f{i}") for i in range(11)],
            {"name": "LIMIT", "kind": "constant", "file": "", "line": 0, "doc": "", "type": "int", "value": "3"},
        ],
    }


EMPTY = {
    "title": "early search",
    "module": "app.early_search",
    "path": "backend/app/early_search.py",
    "public_from": "defined here",
    "names": [klass("Bare", "enum")],
}


def test_modules_md_rows_reads_only_the_first_table() -> None:
    assert gen.modules_md_rows(MD) == {"intake": {"Module": "intake", "Code": "app/intake/", "Time limit": "5 s"}}


def test_a_table_may_end_the_file() -> None:
    text = chr(10).join(["| Module |", "|---|", "| a |"])
    assert list(gen.modules_md_rows(text)) == ["a"]


def test_facts_say_when_there_is_no_row() -> None:
    assert "has no row for early search" in gen.facts_tex("early search", None)
    assert r"\label{04:tab:mod-intake-facts}" in gen.facts_tex("intake", {"Module": "intake", "Code": "x"})


def test_places_and_name_rows() -> None:
    assert gen.place({"file": ""}, "a/") == "(a value)"
    assert gen.place({"file": "a/b/c.py", "line": 4}, "a/") == r"\src{b/c.py}:4"
    assert gen.place({"file": "a/b/c.py", "line": 4}, "a/b/c.py") == r"\src{c.py}:4"
    assert gen.name_rows(intake())[-1][3] == "int = 3"


def test_signature_rows_list_large_classes_by_name_only() -> None:
    rows, summarised = gen.signature_rows(intake(), max_rows=100)
    assert summarised == []
    assert r"\code{Port}" not in [r[0] for r in rows]  # a Protocol's own __init__ is left out
    assert any("property:" in str(r[1]) for r in rows)
    rows, summarised = gen.signature_rows(intake(), max_rows=18)
    assert summarised == ["Sender", "Many"]  # the class implementing Port first, then the largest
    many = [r for r in rows if r[0] == r"\code{Many}"]
    assert many[0][2] == "see the source" and "m11" in str(many[0][1])


def test_class_diagram() -> None:
    text = gen.class_diagram(intake(), {"IntakeInput", "Intent", "StageContext"})
    assert "<<interface>> Port" in text
    assert "Many : 2 more methods" in text
    assert "m_app_intake : 1 more functions" in text
    assert "Sender <|-- Real" in text and "Base <|-- Real" in text and "Protocol <|--" not in text
    assert "Stage <|.. Real" in text and "Real ..> IntakeInput : run" in text
    assert "class Base:::outside" in text and "StageContext" not in text.split("%% names")[0].split("..>")[-1]
    bare = gen.class_diagram(EMPTY, set())
    assert "functions" not in bare


def test_routes_and_coverage_rows() -> None:
    route = {"method": "GET", "path": "/x", "endpoint": "x", "file": "backend/app/api/x.py", "status": None, "doc": ""}
    assert gen.route_rows([route, {**route, "status": 202}])[1][4] == "202"
    assert gen.route_rows([route])[0][4] == ""
    rows = gen.coverage_rows({"a": {}, "b": {}}, ["b", "c"])
    assert [(r[0], r[1]) for r in rows] == [("a", "yes"), ("b", "yes"), ("c", "no")]
    assert rows[0][2] == "not covered"


def test_generate(tmp_path: Path) -> None:
    (tmp_path / "docs" / "submission" / "04-object-design" / "source").mkdir(parents=True)
    (tmp_path / gen.MODULES_MD).write_text(MD, encoding="utf-8")
    big = {
        **intake(),
        "title": "big",
        "module": "app.big",
        "names": [klass(f"C{c}", methods=[method(f"m{i}") for i in range(30)]) for c in "ab"],
    }
    data = {
        "python": "3.11.0",
        "contracts": {"Intent": {}},
        "modules": [intake(), EMPTY, big],
        "routes": [
            {"method": "GET", "path": "/x", "endpoint": "x", "file": "backend/app/api/x.py", "status": 200, "doc": ""}
        ],
    }
    (tmp_path / gen.INTERFACES).write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "doc"
    gen.generate(tmp_path, out)
    assert "exports no functions or methods" in (out / "generated" / "module-early-search-signatures.tex").read_text(
        encoding="utf-8"
    )
    assert "listed by name only" in (out / "generated" / "module-big-signatures.tex").read_text(encoding="utf-8")
    values = (out / "generated" / "module-values.tex").read_text(encoding="utf-8")
    assert r"\setval{04-module-count}{3}" in values and r"\setval{04-modules-md-count}{1}" in values


def test_the_committed_files_are_up_to_date(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    made = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert made
    for p in made:
        assert p.read_text(encoding="utf-8") == (DOC / p.relative_to(tmp_path)).read_text(encoding="utf-8"), p.name


def test_every_module_of_modules_md_has_a_section() -> None:
    root = Path(stories.repo_root())
    listed = gen.modules_md_rows((root / gen.MODULES_MD).read_text(encoding="utf-8"))
    body = (DOC / "body.tex").read_text(encoding="utf-8")
    for name in listed:
        assert rf"\label{{04:sec:mod-{gen.slug(name)}}}" in body, name


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_04_modules.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_04_modules.py"), run_name="__main__")
    assert exit_info.value.code == 0
