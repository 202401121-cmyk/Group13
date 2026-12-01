"""Edge paths of the interview: a fallback that can't stamp its step, a number the reply doesn't state next to a level,
remembered preferences that can't be added, and edits that can't be carried. Each leaves a valid state, never a guess.
Every request here is made up."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.contracts import (
    CriteriaInput,
    Exclusion,
    HardRule,
    Intent,
    InterviewState,
    InterviewTurn,
    RememberedPreference,
    RubricEdit,
    StageContext,
)
from app.contracts import examples as ex
from app.criteria import fallback_set
from app.interview import AdaptiveInterviewStage, InterviewStage
from app.interview.parsing import RawReply, to_classification
from app.interview.remembered import with_remembered, with_switches
from app.interview.rubric_builder import apply_edits, build_rubric, carry_edits, with_edits_of
from app.memory import RememberedItem

CTX = StageContext(search_id="srch_edgepaths01")
RAM = ex.intent().hard_rules[0]  # ram_gb at least 16


def _state(**fields: Any) -> InterviewState:
    return InterviewState(session_id=ex.SESSION_ID, intent=ex.intent(), criteria=ex.criteria(), **fields)


def _intent(**changes: Any) -> Intent:
    return Intent.model_validate({**ex.intent().model_dump(), **changes})


def _pending_state() -> InterviewState:
    """The state after the first turn: one question asked, not yet answered."""
    step = InterviewStage().run(InterviewTurn(state=_state()), CTX)
    assert step.kind == "question" and step.question is not None
    return step.state


# --- the fallbacks ---------------------------------------------------------------------------------------------------


def test_the_fallback_asks_the_pending_question_again_when_no_reply_came() -> None:
    state = _pending_state()
    step = InterviewStage().fallback(InterviewTurn(state=state), CTX, RuntimeError("made-up fault"))
    pending = [e for e in state.history if e.status == "pending"]
    assert step.kind == "question" and step.question is not None
    assert step.question.id == pending[0].question.id
    assert step.state.history == state.history  # nothing abandoned, nothing added


def test_the_smart_fallback_returns_the_fixed_step_when_it_cant_stamp_it(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> object:
        raise RuntimeError("made-up fault")

    turn = InterviewTurn(state=_pending_state())
    fixed = InterviewStage().fallback(turn, CTX, RuntimeError("made-up fault"))
    monkeypatch.setattr("app.interview.adaptive._stamped", broken)
    step = AdaptiveInterviewStage().fallback(turn, CTX, RuntimeError("made-up fault"))
    assert step == fixed


# --- reading a reply -------------------------------------------------------------------------------------------------


def test_a_number_the_reply_does_not_state_gives_way_to_the_level() -> None:
    state = _pending_state()
    pending = next(e for e in state.history if e.status == "pending")
    raw = RawReply(reply_type="answer", number=6, level="high")
    read = to_classification(raw, "pretty important to me", state, pending)
    assert read.weight == 8.0  # high, never the 6 the reply never said
    assert read.classified_by == "llm"


# --- remembered preferences ------------------------------------------------------------------------------------------


def _remembered(kind: str, text: str, **item: Any) -> RememberedItem:
    found = RememberedPreference(preference_id=uuid.uuid4(), kind=kind, text=text, similarity=0.9, age_days=2)
    return RememberedItem(found, **item)


def test_the_same_remembered_preference_is_added_once() -> None:
    item = _remembered("exclusion", "Never Acme", exclusion=Exclusion(kind="brand", value="Acme", always=True))
    state = with_remembered(_state(), [item, item])
    assert [r.preference_id for r in state.remembered] == [item.preference.preference_id]
    assert [e.value for e in state.manual_exclusions_added] == ["Acme"]


def test_a_remembered_rule_or_leave_out_with_nothing_to_add_leaves_the_state_alone() -> None:
    state = _state()
    rule_less = _remembered("hard_rule", "Must have: a made-up rule")
    leave_out_less = _remembered("exclusion", "Never a made-up brand")
    assert with_remembered(state, [rule_less, leave_out_less]) == state


def test_a_remembered_rule_is_left_out_when_the_request_has_20_rules(caplog: pytest.LogCaptureFixture) -> None:
    rules = [
        HardRule(attribute=f"spec_{n}", operator=">=", value=float(n), source_text=f"made-up rule {n}")
        for n in range(20)
    ]
    state = InterviewState(
        session_id=ex.SESSION_ID, intent=_intent(hard_rules=[r.model_dump() for r in rules]), criteria=ex.criteria()
    )
    extra = HardRule(attribute="weight_kg", operator="<=", value=2.0, unit="kg", source_text="under 2 kg")
    caplog.set_level("WARNING", logger="app")
    assert with_remembered(state, [_remembered("hard_rule", "Must have: under 2 kg", rule=extra)]) == state
    assert "was not used" not in caplog.text  # the 20-rule limit left it out, not a refused contract


def test_a_switch_that_is_not_on_or_off_leaves_the_state_alone() -> None:
    state = _state()
    assert with_switches(state, {RAM.id: "sometimes"}) == state  # type: ignore[dict-item]
    assert with_switches(state, {RAM.id: False}).manual_rule_switches == {RAM.id: False}  # the control


# --- the rubric's leave-outs and edits -------------------------------------------------------------------------------


def test_an_added_leave_out_the_request_already_has_is_listed_once() -> None:
    zenith = ex.intent().exclusions[0]
    state = _state(manual_exclusions_added=[Exclusion(kind=zenith.kind, value=zenith.value.upper(), always=True)])
    assert build_rubric(state).exclusions == [zenith]  # the request's own, as it was


def test_adding_the_same_new_leave_out_twice_stores_it_once() -> None:
    add = RubricEdit(kind="add_exclusion", exclusion=Exclusion(kind="brand", value="Acme"))
    state = apply_edits(_state(), [add, add])
    assert state.manual_exclusions_added == [Exclusion(kind="brand", value="Acme")]


def _phone_criteria() -> Any:
    return fallback_set(CriteriaInput(category="smartphone", category_label="Smartphone"))


def test_edits_made_for_another_category_are_not_carried() -> None:
    old = _state(manual_weights={"battery_life": 9.0})
    phone = _intent(category="smartphone", category_label="Smartphone")
    assert carry_edits(old, phone, _phone_criteria()) is None


def test_edits_are_not_carried_to_a_request_that_still_needs_a_question() -> None:
    old = _state(manual_weights={"battery_life": 9.0})
    unclear = _intent(needs_clarification=True, clarification_question="Which kind of laptop do you mean?")
    assert carry_edits(old, unclear, ex.criteria()) is None


def test_a_new_interview_for_another_category_starts_without_the_old_edits() -> None:
    old = _state(manual_weights={"battery_life": 9.0})
    phone = _intent(category="smartphone", category_label="Smartphone")
    fresh = InterviewState(session_id=ex.SESSION_ID, intent=phone, criteria=_phone_criteria())
    assert with_edits_of(old, fresh) is fresh
