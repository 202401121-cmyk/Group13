"""The runner at its edges (US-52, D-27, build rules 9 and 10; US-32 R3): a stage stopped by something that is not an
error, an error that can't even be read, a search whose owner is not a user's id, verify's keys that can't be
forgotten, a decide whose fallback fails too, and a stage method with no signature to read. The search finishes, or
the stop reaches the caller, and never a crash. Stub stages and fakes only; no database, model or network.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

import app.contracts as C
from app import pipeline
from app.contracts import examples as ex
from app.pipeline import (
    SOMETHING_WENT_WRONG,
    DatabaseResultStore,
    InMemoryResultStore,
    PipelineRunner,
    default_search_stages,
    plain_reason,
    run_stage,
)


def _request(**changes: Any) -> C.SearchRequest:
    return C.SearchRequest(session_id=ex.SESSION_ID, raw_query=ex.QUERY, rubric=ex.rubric(), **changes)


def _report(result: C.SearchResult, stage: C.StageName) -> C.StageReport:
    return next(r for r in result.stage_reports if r.stage is stage)


class _Stop(BaseException):
    """Like KeyboardInterrupt: not a stage failure, so no fallback may swallow it."""


class _Stopped:
    name = C.StageName.RESEARCH

    def __init__(self) -> None:
        self.fell_back = False

    def run(self, inp: Any, ctx: C.StageContext) -> Any:
        raise _Stop

    def fallback(self, inp: Any, ctx: C.StageContext, error: Exception) -> Any:
        self.fell_back = True
        return None


def test_a_stage_stopped_by_something_that_is_not_an_error_is_not_given_its_fallback() -> None:
    stage = _Stopped()
    with pytest.raises(_Stop):
        run_stage(stage, C.ResearchInput(rubric=ex.rubric()), C.StageContext(search_id=ex.SEARCH_ID), 5.0)
    assert not stage.fell_back


class _Unreadable(Exception):
    """An error whose response can't even be looked at."""

    @property
    def response(self) -> Any:
        raise RuntimeError("made-up: reading this fails")


def test_an_error_that_cannot_be_read_is_something_went_wrong() -> None:
    assert plain_reason(_Unreadable()) == SOMETHING_WENT_WRONG


class _RequestsThatMustNotSave:
    """A request store the save must never reach."""

    def __init__(self) -> None:
        self.saves = 0

    def save_search(self, *args: Any, **kwargs: Any) -> bool:
        self.saves += 1
        return True


def test_a_search_whose_owner_is_not_a_users_id_is_not_saved(caplog: pytest.LogCaptureFixture) -> None:
    requests = _RequestsThatMustNotSave()
    store = DatabaseResultStore(requests, time_limit_s=5.0)  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING, logger="app.pipeline"):
        result = PipelineRunner(default_search_stages(), store).run(_request(user_id="not-a-user-id"))
    assert result.saved is False and requests.saves == 0
    assert "search not saved: its user_id is not a user's id" in caplog.text
    assert "not-a-user-id" not in caplog.text  # never the value itself


class _VerifyThatCannotForget:
    """The stub verify, whose search keys can't be forgotten afterwards."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.name = real.name

    def run(self, inp: Any, ctx: C.StageContext) -> Any:
        return self.real.run(inp, ctx)

    def fallback(self, inp: Any, ctx: C.StageContext, error: Exception) -> Any:
        return self.real.fallback(inp, ctx, error)

    def forget(self, search_id: str) -> None:
        raise RuntimeError(f"made-up: {search_id} could not be forgotten")


def test_keys_verify_cannot_forget_are_logged_and_the_search_goes_on(caplog: pytest.LogCaptureFixture) -> None:
    stages = default_search_stages()
    stages.verify = _VerifyThatCannotForget(stages.verify)
    with caplog.at_level(logging.WARNING, logger="app.pipeline"):
        result = PipelineRunner(stages, InMemoryResultStore()).run(_request())
    assert "verify's filter keys were not forgotten: RuntimeError" in caplog.text
    assert _report(result, C.StageName.VERIFY).status is C.StageStatus.OK
    assert result.stage_reports[-1].stage is C.StageName.COMMERCE and not result.partial


class _BrokenDecide:
    """Both run() and fallback() fail, so no decision exists."""

    name = C.StageName.DECIDE

    def run(self, inp: Any, ctx: C.StageContext) -> Any:
        raise RuntimeError("made-up: decide crashed")

    def fallback(self, inp: Any, ctx: C.StageContext, error: Exception) -> Any:
        raise RuntimeError("made-up: its fallback crashed too")


def test_a_decide_whose_fallback_fails_too_ends_the_search_with_no_decision() -> None:
    stages = default_search_stages()
    stages.decide = _BrokenDecide()
    result = PipelineRunner(stages, InMemoryResultStore()).run(_request())
    statuses = {r.stage: r.status for r in result.stage_reports}
    assert statuses[C.StageName.DECIDE] is C.StageStatus.FAILED
    assert statuses[C.StageName.EXPLAIN] is C.StageStatus.SKIPPED
    assert result.partial and result.decision is None


def test_a_missing_input_is_refused_loudly() -> None:
    with pytest.raises(RuntimeError, match="verify is missing; the runner should have stopped earlier"):
        pipeline._require(None, "verify")


def test_a_method_with_no_signature_to_read_takes_no_new_parameter() -> None:
    assert pipeline._takes(min, "features") is False  # a builtin with no signature
    assert pipeline._takes(lambda features: features, "features") is True
