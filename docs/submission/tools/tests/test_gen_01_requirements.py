from __future__ import annotations

import copy
import dataclasses
import runpy
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import TOOLS

import gen_01_requirements as gen
import stories


@pytest.fixture(scope="module")
def data() -> gen.Data:
    return gen.load(stories.repo_root())


def test_the_real_sources_are_complete_and_the_body_includes_every_table(data: gen.Data, tmp_path: Path) -> None:
    out = tmp_path / "generated"
    values = gen.generate(out, data)
    assert (values["01-fr"], values["01-nfr"], values["01-dr"]) == (28, 17, 10)
    assert values["01-vague-parts"] == 0
    assert values["01-unverified"] == 0
    body = (stories.repo_root() / gen.DOC / "body.tex").read_text(encoding="utf-8")
    for path in out.glob("*.tex"):
        assert f"\\docinput{{generated/{path.stem}}}" in body, path.stem
    assert "UC-14" in (tmp_path / "diagrams" / "use-cases.mmd").read_text(encoding="utf-8")


def _broken(data: gen.Data, change: Callable[[dict[str, Any]], object]) -> gen.Data:
    fields = {f.name: getattr(data, f.name) for f in dataclasses.fields(data)}
    for name in ("lab6", "parts", "cases", "mapping", "why"):
        fields[name] = copy.deepcopy(fields[name])
    change(fields)
    return gen.Data(**fields)


def _req(f: dict[str, Any], i: int = 0) -> dict[str, Any]:
    found: dict[str, Any] = f["lab6"]["requirements"][i]
    return found


def _part(f: dict[str, Any], **changes: Any) -> None:
    first, *rest = f["parts"]["FR-01"]
    f["parts"]["FR-01"] = (dataclasses.replace(first, **changes), *rest)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda f: f["parts"].pop("FR-01"), "without parts"),
        (lambda f: _req(f).update(id="FR-99"), "without parts"),
        (lambda f: f["why"].pop("US-01"), "no rationale"),
        (lambda f: f["mapping"]["US-01"].pop(1), "one to one"),
        (lambda f: f["mapping"]["US-01"].update({1: {"tests": []}}), "neither a test nor a reason"),
        (lambda f: f["mapping"]["US-01"].update({1: {"tests": ["x::y"]}}), "does not exist"),
        (lambda f: _req(f).update(stories=[]), "no story"),
        (lambda f: _req(f).update(stories=["US-01", "US-02"]), "differ from the backlog"),
        (lambda f: _req(f).update(priority="Should"), "priority"),
        (lambda f: _req(f).update(sprints=[6]), "sprints"),
        (lambda f: _req(f).update(stakeholders=["ST-99"]), "stakeholder"),
        (lambda f: _part(f, text="No verb"), "shall"),
        (lambda f: _part(f, criteria=("US-01.99",)), "unknown criterion"),
        (lambda f: _part(f, criteria=("US-02.1",)), "not a story of"),
        (lambda f: f["cases"][0].update(stories=["US-99"]), "unknown story"),
        (lambda f: f["cases"][0].update(actors=["robot"]), "unknown actor"),
    ],
)
def test_check_refuses_broken_sources(data: gen.Data, change: Callable[[dict[str, Any]], object], message: str) -> None:
    with pytest.raises(gen.SourceError, match=message):
        gen.check(_broken(data, change))


def test_check_refuses_a_story_without_a_known_requirement(data: gen.Data) -> None:
    first, *rest = data.backlog.stories
    backlog = dataclasses.replace(data.backlog, stories=(dataclasses.replace(first, req=()), *rest))
    with pytest.raises(gen.SourceError, match="no requirement"):
        gen.check(dataclasses.replace(data, backlog=backlog))


def test_parts_need_the_right_number_of_fields() -> None:
    assert gen.parse_parts({"NFR-01": [["a", "US-01.1 US-01.2", "1", "s"]]})["NFR-01"][0].unit == "s"
    with pytest.raises(gen.SourceError, match="fields"):
        gen.parse_parts({"FR-01": [["only"]]})


def test_text_helpers() -> None:
    assert gen.quoted('run `x` for "a"') == "run \\texttt{x} for “a”"
    assert gen.test_ref("a/test_x.py::test_y").endswith(r"\src{test_y}")
    assert gen.test_ref("a/x.test.ts::shows it").endswith(": shows it")
    entry = {"tests": [], "reason": "by hand", "note": "n", "see": "docs/x.md"}
    assert all(w in gen.criterion_cell(entry) for w in ("No test", "Note", "See"))


def test_the_scans_find_vague_unmeasured_and_alike_statements() -> None:
    assert gen.vague_words("Fast and user-friendly, not breakfast") == ["fast", "user-friendly"]
    parts = [gen.Part("a", "It shall be fast.", ()), gen.Part("b", "It shall be fast: 1 s.", ())]
    assert gen.unmeasured(parts) == ["a"]
    found = gen.similar([("a", "The system shall sort."), ("b", "The system shall sort."), ("c", "Zzz")])
    assert [(a, b) for a, b, _ in found] == [("a", "b")]


def test_scans_with_nothing_alike_and_a_vague_part_left(data: gen.Data, tmp_path: Path) -> None:
    requirement = {"id": "FR-01", "statement": "The system shall be fast."}
    small = dataclasses.replace(
        data,
        lab6={"requirements": [requirement]},
        parts={"FR-01": (gen.Part("FR-01.a", "It shall be fast.", ()),)},
    )
    values = gen.quality(small, tmp_path)
    assert values["01-similar"] == 0
    assert values["01-unverified"] == 1
    assert "Still unmeasured in FR-01.a" in (tmp_path / "quality-vague.tex").read_text(encoding="utf-8")
    assert "none" in (tmp_path / "quality-similar.tex").read_text(encoding="utf-8")


def test_quoted_american_spellings_are_marked(tmp_path: Path) -> None:
    word = gen.QUOTED_SPELLINGS[0]
    (tmp_path / "a.tex").write_text(f"{word} it\nplain\n", encoding="utf-8")
    assert gen.keep_quoted_spellings(tmp_path) == 1
    assert f"codespell:ignore {word}" in (tmp_path / "a.tex").read_text(encoding="utf-8")


def test_run_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["gen", "--out", str(tmp_path / "generated")])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(TOOLS / "gen_01_requirements.py"), run_name="__main__")
    assert done.value.code == 0
    assert "01-requirements: 55" in capsys.readouterr().out
