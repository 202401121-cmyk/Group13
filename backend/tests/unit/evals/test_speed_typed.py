"""US-34 criterion 1 with typed answers (S6-8): the interview's replies typed, classified through the real route. A fake
API and a fake call log answer: no network, no model. Every brief here is made up; the samples are US-39's own."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from evals import speed

BRIEF = speed.Brief("b01", "earbuds", "made-up earbuds for the gym")
CODE = speed.Sample("level-01", "answer", "high")  # a level: code reads it, before any model
MODEL = speed.Sample("answer-01", "answer", "a made-up answer")
UNCLEAR = speed.Sample("unclear-01", "unclear", "a made-up unclear reply")


def _call(outcome: str, task: str = "classify_reply") -> Any:
    return SimpleNamespace(task=task, outcome=outcome, provider="groq", model="m")


Reply = Callable[["TypedApi", str, str], tuple[str, dict[str, Any] | None]]


def model_reads(api: TypedApi, question_id: str, text: str) -> tuple[str, dict[str, Any] | None]:
    """The default route: code reads a level, the model the rest (a 429, then an answer, and another task's call)."""
    if text == "high":
        return "question", {"reply_type": "answer", "classified_by": "fallback"}  # code's readings say "fallback" too
    api.calls += [_call("rate_limited"), _call("ok"), _call("ok", task="extract_claims")]
    return "question", {"reply_type": "answer", "classified_by": "llm"}


class TypedApi:
    """Intake, criteria, then `questions` questions. `reply` says what each reply does: the next step's kind, and the
    reading kept on the asked question (None keeps none, as for a reply that leaves its question pending)."""

    def __init__(
        self, questions: int = 3, *, ready: bool = True, criteria: int = 200, reply: Reply = model_reads
    ) -> None:
        self.questions, self.ready, self.criteria, self.reply = questions, ready, criteria, reply
        self.sent: list[tuple[str, Mapping[str, Any]]] = []
        self.calls: list[Any] = []
        self.asked = 0
        self.history: list[dict[str, Any]] = []

    def _step(self, kind: str = "question") -> dict[str, Any]:
        state = {"history": json.loads(json.dumps(self.history))}
        if kind == "question":
            if self.asked >= self.questions:
                return {"kind": "finished", "question": None, "state": state}
            self.asked += 1
        return {"kind": kind, "question": {"id": f"q{self.asked}"}, "state": state}

    def post(self, path: str, body: Mapping[str, Any]) -> tuple[int, Any]:
        self.sent.append((path, body))
        if path == "/api/presearch/intake":
            return 200, {"session_id": "sess_" + "a" * 24, "ready_for_research": self.ready}
        if path.endswith("/criteria"):
            return self.criteria, {}
        if path.endswith("/interview/start"):
            return 200, self._step()
        if path.endswith("/interview/reply"):
            kind, read = self.reply(self, body["question_id"], body["reply_text"])
            if read is not None:
                self.history.append({"question": {"id": body["question_id"]}, "classification": read})
            return 200, self._step(kind)
        raise AssertionError(path)

    def get(self, path: str) -> tuple[int, Any]:
        raise AssertionError(path)


@pytest.fixture(autouse=True)
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The typing gaps the run waits, recorded instead of slept."""
    waited: list[float] = []
    monkeypatch.setattr(speed.time, "sleep", waited.append)
    return waited


def _run(api: TypedApi, samples: list[speed.Sample], **options: Any) -> dict[str, Any]:
    return speed.run_typed_brief(api, BRIEF, samples, lambda: api.calls, **options)


def test_the_samples_are_us39s_own_seventy_in_a_seeded_order_per_brief() -> None:
    samples = speed.read_samples()
    assert len(samples) == 70 and len({s.type for s in samples}) == 7
    assert speed.typed_order("b01", samples) == speed.typed_order("b01", samples)  # the same every run
    assert speed.typed_order("b01", samples) != speed.typed_order("b02", samples)


def test_each_reply_is_typed_and_only_its_request_is_timed() -> None:
    now = [0.0]

    def clock() -> float:
        now[0] += 0.25  # each request takes 0.25 s between its two readings
        return now[0]

    def type_it(seconds: float) -> None:
        now[0] += seconds  # the shopper's typing moves the clock too

    api = TypedApi(questions=3)
    record = _run(api, [MODEL], clock=clock, pause=type_it)
    replies = [body for path, body in api.sent if path.endswith("/reply")]
    assert all("level" not in body for body in replies)  # typed: the text alone, for the classifier to read
    assert [body["question_id"] for body in replies] == ["q1", "q2", "q3"]
    assert record["finished"] is True and [t["seconds"] for t in record["turns"]] == [0.25] * 3  # never the gap


def test_each_turn_records_who_read_it_and_the_model_that_answered_never_its_text(pauses: list[float]) -> None:
    api = TypedApi(questions=2)
    record = _run(api, [MODEL, CODE])
    assert pauses == [speed.TYPED_GAP_S] * 2
    by_sample = {t["sample"]: t for t in record["turns"]}
    model = by_sample["answer-01"]
    assert model["read_by"] == "llm" and model["provider"] == "groq" and model["model"] == "m"
    assert model["attempts"] == ["rate_limited", "ok"] and model["fallback"] is False  # other tasks' calls aren't its
    code = by_sample["level-01"]
    assert code["read_by"] == "code" and code["provider"] is None and code["attempts"] == []
    assert code["reply_type"] == "answer" and code["fallback"] is False  # code's "fallback" mark isn't the fallback
    assert all(s.reply not in json.dumps(record) for s in (MODEL, CODE))  # never the reply's text


def test_a_call_that_lands_after_the_reply_still_counts_for_its_turn() -> None:
    def late(api: TypedApi, question_id: str, text: str) -> tuple[str, dict[str, Any] | None]:
        return "question", {"reply_type": "answer", "classified_by": "llm"}  # its call comes in after the reply

    api = TypedApi(questions=2, reply=late)
    gaps: list[float] = []

    def typing(seconds: float) -> None:
        gaps.append(seconds)
        if len(gaps) == 2:
            api.calls.append(_call("ok"))  # the first turn's answer, logged while the shopper types the second

    record = _run(api, [MODEL], pause=typing)
    first, second = record["turns"]
    assert first["read_by"] == "llm" and first["attempts"] == ["ok"]
    assert second["read_by"] == "unknown" and second["attempts"] == []  # a reading kept, but no call logged for it


def test_the_keyword_fallback_is_told_apart_from_the_model() -> None:
    def fell_back(api: TypedApi, question_id: str, text: str) -> tuple[str, dict[str, Any] | None]:
        if question_id == "q1":
            api.calls.append(_call("timeout"))  # the model tried and failed
            return "question", {"reply_type": "answer", "classified_by": "llm"}
        return "question", {"reply_type": "answer", "classified_by": "fallback"}  # no call logged, route says so

    record = _run(TypedApi(questions=2, reply=fell_back), [MODEL])
    assert [(t["read_by"], t["fallback"], t["attempts"]) for t in record["turns"]] == [
        ("fallback", True, ["timeout"]),
        ("fallback", True, []),
    ]


@pytest.mark.parametrize(
    ("kind", "reply_type"),
    [("answer_then_repeat", "question"), ("redirect", "off_topic"), ("rephrase", "unclear")],
)
def test_a_reply_that_leaves_its_question_pending_takes_its_type_from_the_next_step(kind: str, reply_type: str) -> None:
    def pending(api: TypedApi, question_id: str, text: str) -> tuple[str, dict[str, Any] | None]:
        api.calls.append(_call("ok"))
        first = sum(1 for path, _ in api.sent if path.endswith("/reply")) == 1
        return (kind, None) if first else ("question", {"reply_type": "answer", "classified_by": "llm"})

    record = _run(TypedApi(questions=1, reply=pending), [UNCLEAR])
    first = record["turns"][0]
    assert first["reply_type"] == reply_type and first["step"] == kind and first["read_by"] == "llm"


def test_a_correction_is_read_from_the_earlier_question_it_changed() -> None:
    def correct(api: TypedApi, question_id: str, text: str) -> tuple[str, dict[str, Any] | None]:
        api.calls.append(_call("ok"))
        if question_id == "q2":
            api.history[0]["classification"] = {"reply_type": "correction", "classified_by": "llm"}
            return "question", None
        return "question", {"reply_type": "answer", "classified_by": "llm"}

    record = _run(TypedApi(questions=2, reply=correct), [MODEL])
    assert [t["reply_type"] for t in record["turns"]] == ["answer", "correction"]


def test_a_reply_the_route_refused_is_labelled_and_never_timed() -> None:
    class Refusing(TypedApi):
        def post(self, path: str, body: Mapping[str, Any]) -> tuple[int, Any]:
            if path.endswith("/interview/reply"):
                self.sent.append((path, body))
                return 409, {"detail": "made up"}
            return super().post(path, body)

    record = _run(Refusing(questions=2), [MODEL])
    assert record["finished"] is False and record["why"] == "the interview did not finish"
    (turn,) = record["turns"]
    assert turn["read_by"] == "refused" and turn["reply_type"] is None
    report = speed.typed_summary({"briefs": [record]})
    assert report["turns"] == 0 and report["not_measured"] == 1


@pytest.mark.parametrize(
    ("api", "why"),
    [
        (TypedApi(ready=False), "intake asked a clarification"),
        (TypedApi(criteria=503), "criteria failed"),
    ],
)
def test_a_typed_brief_that_stops_before_the_interview_says_why(api: TypedApi, why: str) -> None:
    record = _run(api, [MODEL])
    assert record == {"brief": "b01", "category": "earbuds", "turns": [], "finished": False, "why": why}


def test_a_failed_intake_is_recorded() -> None:
    class Down(TypedApi):
        def post(self, path: str, body: Mapping[str, Any]) -> tuple[int, Any]:
            return 503, {}

    assert speed.run_typed_brief(Down(), BRIEF, [MODEL], list)["why"] == "intake failed"


def test_an_interview_that_never_finishes_stops_at_its_turn_limit() -> None:
    record = _run(TypedApi(questions=10**6), [MODEL])
    assert len(record["turns"]) == speed.MAX_TURNS and record["finished"] is False


def test_a_brief_stops_before_a_turn_the_model_budget_cant_pay_for() -> None:
    api = TypedApi(questions=5)

    def room() -> int:
        return speed.TURN_ROOM + 4 - len(api.calls)  # each model turn here logs 3 calls

    record = _run(api, [MODEL], room=room)
    assert len(record["turns"]) == 2 and record["why"] == "the run's model budget is spent"


def test_the_90th_percentile_is_the_time_nine_in_ten_turns_were_within() -> None:
    assert speed.p90([]) is None
    assert speed.p90([3.0]) == 3.0
    assert speed.p90([float(n) for n in range(1, 11)]) == 9.0
    assert speed.p90([float(n) for n in range(1, 21)]) == 18.0


def _turn(seconds: float, by: str, provider: str | None, reply_type: str = "answer", **more: Any) -> dict[str, Any]:
    return {
        "seconds": seconds,
        "sample": f"s{seconds}",
        "reply_type": reply_type,
        "read_by": by,
        "fallback": by == "fallback",
        "provider": provider,
        **more,
    }


def test_the_typed_report_gives_the_share_the_median_the_p90_and_the_slowest() -> None:
    held = _turn(0.0, "fallback", None, budget_refused=True)  # the run's own budget held it back: never measured
    typed = {
        "briefs": [
            {"turns": [_turn(0.2, "code", None, "skip"), _turn(1.5, "llm", "groq"), _turn(6.0, "fallback", None)]},
            {"turns": [_turn(2.5, "llm", "groq"), _turn(4.0, "llm", "groq"), held]},
        ]
    }
    report = speed.typed_summary(typed)
    assert report["turns"] == 5 and report["within_5s"] == 0.8 and report["not_measured"] == 1
    assert report["median_seconds"] == 2.5 and report["p90_seconds"] == 6.0
    assert report["slowest"] == {"seconds": 6.0, "sample": "s6.0", "reply_type": "answer", "read_by": "fallback"}
    assert report["read_by"] == {"code": 1, "fallback": 1, "llm": 3}
    assert report["providers"] == {"None": 2, "groq": 3} and report["fallbacks"] == 1
    assert speed.typed_summary({"briefs": []})["median_seconds"] is None


def test_the_typed_run_goes_through_b01_to_b05_once_saving_after_each() -> None:
    briefs = [speed.Brief(f"b{n:02d}", "earbuds", "a made-up request") for n in range(1, 8)]
    typed: dict[str, Any] = {"briefs": [{"brief": "b02", "turns": []}], "runs": []}
    saves: list[int] = []
    why = speed.run_typed(TypedApi(questions=0), typed, briefs, [MODEL], list, lambda: saves.append(1))
    assert why == "every typed brief has run"
    assert [b["brief"] for b in typed["briefs"]] == ["b02", "b01", "b03", "b04", "b05"]  # never b06: only the first 5
    assert len(saves) == 4


def test_the_typed_run_stops_before_a_brief_the_model_budget_cant_pay_for() -> None:
    briefs = [speed.Brief(f"b{n:02d}", "earbuds", "a made-up request") for n in range(1, 6)]
    typed: dict[str, Any] = {"briefs": [], "runs": []}
    why = speed.run_typed(TypedApi(questions=0), typed, briefs, [MODEL], list, lambda: None, room=lambda: 0)
    assert why == "stopped before b01: the run's model budget is spent" and typed["briefs"] == []


def test_typed_runs_live_with_the_database_early_research_and_serper_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live path with the app, the guard and the briefs made up: nothing reaches the network or a database."""
    import os

    from fastapi import FastAPI

    import app.main
    import app.presearch
    from evals import live_briefs

    budgets: list[Mapping[str, int]] = []

    class Guard:
        def __init__(self, limits: Mapping[str, int]) -> None:
            budgets.append(dict(limits))
            self.limits = dict(limits)
            self.used = {"llm": 0}

        def install(self) -> None:
            pass

    monkeypatch.setenv("DATABASE_URL", "postgresql://made-up")
    monkeypatch.setenv("EARLY_RESEARCH", "on")
    monkeypatch.setattr(app.main, "create_app", lambda: FastAPI())
    monkeypatch.setattr(live_briefs, "LiveBudget", Guard)
    monkeypatch.setattr(app.presearch, "default_llm", lambda: SimpleNamespace(call_log=SimpleNamespace(records=[])))
    monkeypatch.setattr(speed, "read_briefs", lambda: [BRIEF])
    path = tmp_path / "speed.json"
    assert speed.main(["--typed"], path) == 0
    assert os.environ["DATABASE_URL"] == "" and os.environ["EARLY_RESEARCH"] == "off"
    assert budgets == [{"serper": 0, "llm": speed.TYPED_LLM_BUDGET, "reddit": 0, "jina": 0, "firecrawl": 0}]
    typed = json.loads(path.read_text(encoding="utf-8"))["typed"]
    assert typed["runs"][-1]["stopped"] == "every typed brief has run" and typed["runs"][-1]["used"] == {"llm": 0}
    assert typed["briefs"][0]["why"] == "intake failed"  # the made-up app has no routes
    assert typed["summary"]["turns"] == 0


def test_the_report_adds_the_typed_summary_when_typed_turns_are_recorded(tmp_path: Path) -> None:
    path = tmp_path / "speed.json"
    typed = {"briefs": [{"turns": [_turn(1.0, "llm", "groq")]}]}
    speed.write_record({"runs": [], "briefs": [], "typed": typed}, path)
    assert speed.main(["--report"], path) == 0
    assert json.loads(path.read_text(encoding="utf-8"))["typed"]["summary"]["within_5s"] == 1.0
    speed.write_record({"runs": [], "briefs": [], "typed": {**typed, "back_to_back": typed}}, path)
    assert speed.main(["--report"], path) == 0
    kept = json.loads(path.read_text(encoding="utf-8"))["typed"]["back_to_back"]
    assert kept["summary"]["turns"] == 1  # the first run with no typing gap is reported too
    assert speed.main(["--typed", "--report"], path) == 2


def test_the_model_budget_holds_across_the_days_typed_runs() -> None:
    typed = {
        "runs": [{"date": "2026-11-30", "used": {"llm": 30}}, {"date": "2026-11-29", "used": {"llm": 100}}],
        "back_to_back": {"runs": [{"date": "2026-11-30", "used": {"llm": 28}}]},
    }
    assert speed.llm_left(typed, "2026-11-30") == speed.TYPED_LLM_BUDGET - 58  # yesterday's never counts
    assert speed.llm_left({"runs": [{"date": "2026-11-30", "used": {"llm": 500}}]}, "2026-11-30") == 0
    assert speed.llm_left({}, "2026-11-30") == speed.TYPED_LLM_BUDGET


def test_a_question_with_no_reading_yet_is_left_out_of_the_readings() -> None:
    step = {"state": {"history": [{"question": {"id": "q1"}, "classification": None}, {"question": {}}]}}
    assert speed._classifications(step) == {}
    assert speed._classifications({}) == {}
