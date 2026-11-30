"""US-49's replay gate (evals/gate.py): the replay client's edge cases and main's reporting, with the measure faked."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from app.contracts import (
    DataClass,
    Difficulty,
    LLMTask,
    LLMUnavailable,
    ResearchInput,
    SearchResult,
    StageContext,
)
from app.contracts import examples as ex
from evals import gate


class _Answer(BaseModel):
    pick: str


def _row(user: Any, reply: str, status: int = 200) -> dict[str, Any]:
    return {
        "status": status,
        "request_body": {"messages": [{"role": "user", "content": user}]} if user is not None else "not a dict",
        "response_body": {"choices": [{"message": {"content": reply}}]},
    }


def _complete(llm: gate.ReplayLLM, user: str) -> _Answer:
    return llm.complete(
        LLMTask.EXTRACT_CLAIMS, "sys", user, _Answer, data_class=DataClass.PUBLIC, difficulty=Difficulty.LONG
    )


# --- the replay client ----------------------------------------------------------------------------------------------


def test_a_request_body_that_is_not_an_object_has_no_user_text() -> None:
    assert gate._user_text("a plain string") is None
    assert gate._user_text(["a", "list"]) is None
    llm = gate.ReplayLLM([_row(None, '{"pick": "x"}')])
    assert llm.replies == []


def test_a_prompt_matching_nothing_gets_no_reply() -> None:
    llm = gate.ReplayLLM([_row("criteria\n\npage one", '{"pick": "x"}')])
    assert llm.reply_for("criteria\n\npage two") is None
    assert llm.reply_for("other criteria\n\npage one") == '{"pick": "x"}'  # the data block alone matches


def test_a_reply_that_does_not_parse_moves_on_to_the_next_one() -> None:
    llm = gate.ReplayLLM([_row("p", "not json at all"), _row("p", '{"pick": "Nova"}')])
    assert _complete(llm, "p") == _Answer(pick="Nova")
    assert (llm.answered, llm.unanswered) == (1, 0)


def test_when_no_recorded_reply_parses_the_call_is_unavailable() -> None:
    llm = gate.ReplayLLM([_row("p", "not json"), _row("p", "still not json")])
    with pytest.raises(LLMUnavailable, match="no recorded reply parses"):
        _complete(llm, "p")
    assert llm.unanswered == 1


def test_a_prompt_with_no_recording_is_unavailable() -> None:
    with pytest.raises(LLMUnavailable, match="no recorded reply to this prompt"):
        _complete(gate.ReplayLLM([]), "p")


# --- the stand-in stages ----------------------------------------------------------------------------------------------


def test_the_recorded_researchs_fallback_gives_the_recorded_sources() -> None:
    sources = ex.sources()
    stage = gate._RecordedResearch(sources)
    out = stage.fallback(ResearchInput(rubric=ex.rubric()), StageContext(search_id="srch_gate01"), RuntimeError("x"))
    assert out.sources == sources and out.queries == ["recorded"]


def test_no_prices_fallback_is_its_own_run(monkeypatch: pytest.MonkeyPatch) -> None:
    stage = gate._NoPrices()
    monkeypatch.setattr(gate._NoPrices, "run", lambda self, inp, ctx: ("no prices for", inp))
    assert stage.fallback("input", StageContext(search_id="srch_gate02"), RuntimeError("x")) == (
        "no prices for",
        "input",
    )


# --- recordings and measures ------------------------------------------------------------------------------------------


def test_a_recording_without_expected_products_is_named(tmp_path: Path) -> None:
    for name, expected in (("has_list", ["Nova Phone 7"]), ("no_list", [])):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "pipeline.json").write_text("[]", encoding="utf-8")
        (folder / "manifest.json").write_text(json.dumps({"expected_products": expected}), encoding="utf-8")
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "no_pipeline").mkdir()
    assert [p.name for p in gate.recordings(tmp_path)] == ["has_list", "no_list"]
    assert gate.without_expected(tmp_path) == ["no_list"]


def test_an_expected_name_with_no_words_never_survives() -> None:
    assert gate.survives("", ["Nova Phone 7"]) is False
    assert gate.survives("--", ["--"]) is False


def test_a_result_with_no_decision_has_nothing_shown_without_a_source() -> None:
    result = ex.search_result()
    empty = SearchResult.model_validate({**result.model_dump(), "decision": None})
    assert gate._shown_without_source(empty) == 0


# --- main ----------------------------------------------------------------------------------------------------------


def _record(survival: float = 1.0, meets: bool = True, without: list[str] | None = None) -> dict[str, Any]:
    measure = gate._measure("gate.expected_survival", survival, "rate", "made up")
    return {
        "recordings": {"one": {}},
        "meets_target": meets,
        "label_problems": [],
        "without_expected": without or [],
        "measures": [measure],
    }


@pytest.fixture
def faked(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"record": _record()}
    monkeypatch.setattr(gate, "measure", lambda: state["record"])
    monkeypatch.setattr(gate, "floor_problems", lambda measures: [])
    return state


def test_main_names_a_missed_target_without_failing_on_it(faked: dict[str, Any], capsys: Any) -> None:
    faked["record"] = _record(survival=0.5, meets=False)
    assert gate.main([]) == 0
    out = capsys.readouterr().out
    assert f"US-49's target of {gate.SURVIVAL_TARGET} is not met: expected survival is 0.5." in out
    assert "gate.expected_survival: 0.5 rate" in out


def test_main_fails_a_recording_with_no_expected_list(faked: dict[str, Any], capsys: Any) -> None:
    faked["record"] = _record(without=["made_up"])
    assert gate.main([]) == 1
    assert "FAIL recording made_up has no expected_products in its manifest" in capsys.readouterr().out


def test_main_compares_with_a_baseline_file(faked: dict[str, Any], tmp_path: Path, capsys: Any) -> None:
    path = tmp_path / "main.json"
    path.write_text(json.dumps(_record(survival=1.0)), encoding="utf-8")
    faked["record"] = _record(survival=0.5)
    assert gate.main(["--baseline", str(path)]) == 1
    assert "FAIL gate.expected_survival fell 50.0 points from main" in capsys.readouterr().out


def test_main_with_a_missing_baseline_checks_only_the_floors(
    faked: dict[str, Any], tmp_path: Path, capsys: Any
) -> None:
    missing = tmp_path / "nowhere.json"
    assert gate.main(["--baseline", str(missing)]) == 0
    assert f"No baseline at {missing}: only the floors are checked." in capsys.readouterr().out


def test_main_writes_its_record_with_the_date_and_commit(
    faked: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scripts.eval_trust

    out = tmp_path / "us49-gate.json"
    monkeypatch.setattr(gate, "GATE_OUT", out)
    monkeypatch.setattr(gate, "_today", lambda: "2026-12-01")
    monkeypatch.setattr(scripts.eval_trust, "current_commit", lambda: "abc1234")
    assert gate.main(["--write"]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert (written["generated"], written["commit"]) == ("2026-12-01", "abc1234")
    assert written["measures"] == faked["record"]["measures"]


def test_today_is_an_iso_date() -> None:
    from datetime import date

    assert date.fromisoformat(gate._today())


def test_running_the_module_parses_its_arguments(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(sys, "argv", ["evals.gate", "--help"])
    monkeypatch.delitem(sys.modules, "evals.gate", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("evals.gate", run_name="__main__")
    assert stop.value.code == 0
    assert "US-49's replay gate." in capsys.readouterr().out
