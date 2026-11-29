"""US-35 criterion 3 (#80, DECIDED 4): every module has a documented input and output, and one integration test per
boundary. docs/modules.md is written from the code by tests/integration/module_table.py; these tests keep it true."""

from __future__ import annotations

import ast

import pytest

import app.contracts as contracts
from app.contracts import STAGE_TIME_LIMITS_S, StageName
from tests.integration import module_table as table

REQUIRED = ["intake", "criteria", "interview", "research", "extract", "match", "verify", "enrich", "decide", "explain",
            "commerce", "memory", "db", "auth", "llm"]  # fmt: skip


def test_docs_modules_md_is_what_the_code_gives() -> None:
    assert table.DOC.read_bytes().decode("utf-8") == table.render(), (
        "docs/modules.md is stale: run python -m tests.integration.module_table from backend/"
    )


def test_every_module_the_story_names_has_one_row_in_order() -> None:
    assert [row[0] for row in table.rows()] == REQUIRED


def test_a_stage_added_without_a_row_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(table.MODULES, StageName.ENRICH)
    with pytest.raises(KeyError):
        table.rows()


def test_each_stage_row_is_its_contracts_and_its_runner_limit() -> None:
    rows = {row[0]: row for row in table.rows()}
    for stage in StageName:
        inp, out = rows[stage.value][2:4]
        assert isinstance(getattr(contracts, inp), type) and isinstance(getattr(contracts, out), type)
        assert rows[stage.value][5].startswith(f"{STAGE_TIME_LIMITS_S[stage]:g} s")
    assert rows["research"][2:4] == ["ResearchInput", "ResearchResult"]
    assert rows["intake"][2:4] == ["IntakeInput", "Intent"]


def test_every_config_a_row_names_exists() -> None:
    for row in table.rows():
        for name in row[6].split(", "):
            assert (table.CONFIG / name).exists() or name.isupper(), (
                row[0],
                name,
            )  # a file, or an environment variable


def test_a_contract_named_by_a_module_that_is_not_a_stage_exists() -> None:
    for name, module in table.MODULES.items():
        if module.interface is None:
            continue
        for part in ", ".join(module.interface).split(", "):
            word = part.split(".")[0]
            if word[:1].isupper() and " " not in word and word not in {"Bearer", "SaveOutcome"}:
                assert hasattr(contracts, word) or word in {"SignedInUser", "LLMCallRecord"}, (name, word)


def test_every_boundary_has_its_one_integration_test_and_joins_known_modules() -> None:
    tree = ast.parse(table.BOUNDARY_TESTS.read_text(encoding="utf-8"))
    tests = [node.name for node in tree.body if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")]
    expected = [f"test_{a}_to_{b}" for a, b, _ in table.BOUNDARIES]
    assert sorted(tests) == sorted(expected)  # one each, and no test without a boundary
    known = {*REQUIRED, "pipeline"}  # the runner joins the search's stages and saves the result
    assert all(a in known and b in known for a, b, _ in table.BOUNDARIES)
    stages = [s.value for s in StageName]
    chain = [(a, b) for a, b, _ in table.BOUNDARIES if a in stages and b in stages]
    assert {s for pair in chain for s in pair} == set(stages)  # every stage sits on a tested boundary
