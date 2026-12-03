from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import TOOLS

import gen_04_contracts as gen
import stories

DOC = Path(stories.repo_root()) / gen.DOC


def write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def fake_root(tmp_path: Path, modules: dict[str, dict[str, str]]) -> Path:
    colour = {"enum": ["red", "blue"], "type": "string"}
    write(
        tmp_path / gen.SCHEMA_DIR / "Intent.json",
        {
            "description": "A request.",
            "$defs": {"Colour": colour, "Money": {"type": "object"}},
            "properties": {
                "price": {"$ref": "#/$defs/Money", "description": "The price."},
                "tags": {"type": "array", "items": {"type": "string"}, "default": []},
            },
        },
    )
    write(tmp_path / gen.SCHEMA_DIR / "Money.json", {"properties": {"amount": {"type": "number", "minimum": 0}}})
    write(tmp_path / gen.SCHEMA_DIR / "Odd.json", {"properties": {"x": {}}})
    write(tmp_path / gen.SCHEMA_DIR / "Later.json", {"properties": {"y": {}}})
    write(tmp_path / gen.VERSION, "9.9.9\n")
    write(tmp_path / gen.INTERFACES, {"contracts": modules})
    return tmp_path


MODULES = {
    "Intent": {"module": "app.contracts.intake", "kind": "model"},
    "Money": {"module": "app.contracts.common", "kind": "model"},
    "Later": {"module": "app.contracts.zzz", "kind": "model"},
    "Contract": {"module": "app.contracts.common", "kind": "model"},
    "Stage": {"module": "app.contracts.pipeline", "kind": "protocol"},
}


@pytest.mark.parametrize(
    ("prop", "text"),
    [
        ({"$ref": "#/$defs/Money"}, "Money"),
        ({"anyOf": [{"type": "string"}, {"type": "null"}]}, "string or null"),
        ({"enum": ["a", 1]}, 'one of "a", 1'),
        ({"const": "x"}, 'always "x"'),
        ({}, "any"),
        ({"type": ["string", "null"]}, "string or null"),
        ({"type": "array", "items": {"type": "integer"}}, "list[integer]"),
        ({"type": "object", "additionalProperties": {"type": "number"}}, "map of str to number"),
        ({"type": "object", "patternProperties": {"^a": {"type": "string"}}}, "map of str to string"),
        ({"type": "object"}, "object"),
        ({"type": "string", "format": "uri"}, "string (uri)"),
        ({"type": "boolean"}, "boolean"),
    ],
)
def test_type_text(prop: dict[str, Any], text: str) -> None:
    assert gen.type_text(prop) == text


def test_constraints_reach_inner_shapes_without_repeats() -> None:
    prop = {
        "maxLength": 5,
        "anyOf": [{"maxLength": 5}, {"minLength": 1}],
        "items": {"pattern": "^a$"},
        "additionalProperties": False,
        "propertyNames": {"maxLength": 3},
    }
    assert gen.constraints(prop) == ["length at most 5", "length at least 1", "pattern ^a$", "key length at most 3"]


def test_small_helpers() -> None:
    assert gen.refs_in({"a": [{"$ref": "#/$defs/A"}], "$ref": {"$ref": "x/B"}, "c": 1}) == {"A", "B"}
    assert gen.default_text({"default": None}) == "null"
    assert gen.default_text({}) == "no default"
    assert gen.code("a_b") == r"\code{a\_b}"
    assert gen.breakable("a.b") == r"\texttt{a.\allowbreak{}b}"
    assert gen.group_of("Nope", {}) == "other"
    bs = chr(92)
    broken = f"{bs}allowbreak{{}}"
    assert gen.prose("See Product.count, 1.5.") == f"See Product.{broken}count, 1.5."
    assert gen.breakable("LLMError") == f"{bs}texttt{{LLM{broken}Error}}"


def test_widths_include_the_padding_and_code_spellings_are_kept(tmp_path: Path) -> None:
    bs = chr(92)
    spec = f"L{{0.5{bs}linewidth}} r"
    assert gen.widths(spec) == f"L{{{bs}dimexpr 0.5{bs}linewidth-2{bs}tabcolsep{bs}relax}} r"
    path = tmp_path / "t.tex"
    path.write_text(chr(10).join(["a cant_tell b", "scant"]), encoding="utf-8")
    assert gen.keep_code_spellings(path).read_text(encoding="utf-8").splitlines() == [
        "a cant_tell b % codespell:ignore cant",
        "scant",
    ]


def test_generate(tmp_path: Path) -> None:
    out = tmp_path / "doc"
    gen.generate(fake_root(tmp_path, MODULES), out)
    overview = (out / "generated" / "contracts-overview.tex").read_text(encoding="utf-8")
    # The groups keep the document's order; unknown groups come after, by name.
    assert overview.index(r"\code{Money}") < overview.index(r"\code{Intent}") < overview.index(r"\code{Odd}")
    assert overview.index(r"\code{Odd}") < overview.index(r"\code{Later}")
    values = (out / "generated" / "contract-values.tex").read_text(encoding="utf-8")
    assert r"\setval{04-schema-version}{9.9.9}" in values
    assert r"\setval{04-contract-count}{4}" in values
    assert r"\setval{04-field-count}{5}" in values
    assert r"\setval{04-not-exported}{Contract}" in values
    assert r"\texttt{red,\allowbreak{} blue}" in (out / "generated" / "contracts-enums.tex").read_text(encoding="utf-8")
    diagram = (out / "diagrams" / "contracts-request.mmd").read_text(encoding="utf-8")
    assert "Intent --> Money : price" in diagram and "class Money:::outside" in diagram


def test_generate_says_none_when_every_model_is_exported(tmp_path: Path) -> None:
    modules = {k: v for k, v in MODULES.items() if k != "Contract"}
    gen.generate(fake_root(tmp_path, modules), tmp_path / "doc")
    values = (tmp_path / "doc" / "generated" / "contract-values.tex").read_text(encoding="utf-8")
    assert r"\setval{04-not-exported}{none}" in values


def test_the_committed_files_are_up_to_date(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    made = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert made
    for p in made:
        assert p.read_text(encoding="utf-8") == (DOC / p.relative_to(tmp_path)).read_text(encoding="utf-8"), p.name


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_04_contracts.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_04_contracts.py"), run_name="__main__")
    assert exit_info.value.code == 0
