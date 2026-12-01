"""US-51's live runner (S5-13), with a fake app: no network, no model call. Every request and product is made up."""

from __future__ import annotations

import gzip
import json
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.contracts import (
    CommunitySignal,
    DecideInput,
    Intent,
    InterviewTurn,
    ProductSummary,
    RoughLevel,
    SearchRequest,
)
from app.pipeline import SAMPLE_NOTE
from evals import us51_live as live
from evals.interview_sim import criteria_for, state_for
from evals.us51_inputs import Pair, Persona

BRIEF = Path(__file__).resolve().parents[2] / "fixtures" / "decide" / "phone_camera_30k.json"
NOON_IST = datetime(2026, 11, 27, 6, 30, tzinfo=UTC)  # 12:00 IST
PAIRS = [
    Pair("p01", "earbuds", "made-up earbuds a", "made-up earbuds b"),
    Pair("p02", "laptop", "laptop a", "laptop b"),
]
ROOMY = {"serper": 80, "reddit_archive": 400, "jina": 200, "firecrawl": 300}


def _decide_input() -> DecideInput:
    inp = DecideInput.model_validate(json.loads(BRIEF.read_text(encoding="utf-8"))["input"])
    signal = CommunitySignal(product_id=inp.products[0].id, label="split", note="a made-up note")
    return DecideInput.model_validate({**inp.model_dump(mode="json"), "community": [signal.model_dump(mode="json")]})


class FakeApp:
    """Intake, an interview of two questions, and a search whose top pick is the input's first product."""

    def __init__(
        self,
        *,
        ready: bool = True,
        rubric: bool = True,
        ranked: bool = True,
        fail: bool = False,
        scored: bool = True,
        note: str | None = None,
    ) -> None:
        self.ready, self.rubric, self.ranked, self.fail = ready, rubric, ranked, fail
        self.scored, self.note = scored, note
        self.queries: list[str] = []
        self.answers: list[tuple[str | None, RoughLevel | None]] = []
        self.criteria_used: list[str] = []

    def app(self) -> live.App:
        return live.App(self.start_request, self.make_criteria, self.turn, lambda: "sess_madeup000001", self.search)

    def start_request(self, query: str) -> Intent:
        self.queries.append(query)
        if self.fail:
            raise RuntimeError("a made-up provider error with text that must never be recorded")
        intent = state_for(criteria_for("earbuds")).intent
        if not self.ready:  # intake asks a clarification: no research
            return SimpleNamespace(category="earbuds", ready_for_research=False)  # type: ignore[return-value]
        return intent

    def make_criteria(self, intent: Intent) -> Any:
        self.criteria_used.append("stage")
        return criteria_for("earbuds")

    def turn(self, turn: InterviewTurn) -> Any:
        if turn.reply_text is None and turn.level is None:  # a new interview
            self.step = 0
        else:
            self.answers.append((self.key, turn.level))
            self.step += 1
        keys = [*[c.key for c in turn.state.criteria.criteria][:2], "not_a_criterion"]
        if self.step < len(keys):
            self.key = keys[self.step]
            question = SimpleNamespace(criterion_key=self.key)
            return SimpleNamespace(kind="question", question=question, state=turn.state, rubric=None)
        return SimpleNamespace(
            kind="finished", question=None, state=turn.state, rubric=_rubric() if self.rubric else None
        )

    def search(self, request: SearchRequest) -> tuple[Any, DecideInput | None]:
        inp = _decide_input()
        top = inp.products[0]
        ranked = [SimpleNamespace(product_id=top.id, score=0.8 if self.scored else None)] if self.ranked else []
        summaries = [ProductSummary(product=top, values=[])]  # the real contract: what the live run reads
        result = SimpleNamespace(
            decision=SimpleNamespace(ranked=ranked),
            products=summaries,
            coverage_note=self.note,
            sources=[],  # no source known not to be Reddit: every text value is marked
            citations=[],
        )
        return result, inp


def _rubric() -> Any:
    return _decide_input().rubric


class FakeBudget:
    def __init__(self, cost: Mapping[str, int] | None = None) -> None:
        self.used: dict[str, int] = {}
        self.cost = cost or {"llm": 12, "serper": 6}
        self.shares: list[dict[str, int]] = []

    @contextmanager
    def share(self, **parts: int) -> Any:
        self.shares.append(parts)
        yield
        for service, n in self.cost.items():
            self.used[service] = self.used.get(service, 0) + n


def _room(today: Mapping[str, int] | None = None, budget: FakeBudget | None = None, now: datetime = NOON_IST) -> Any:
    saved: list[str] = []
    counts = dict(today or {})
    room = live.Room(
        lambda: counts, ROOMY, budget or FakeBudget(), "abc1234", lambda r: saved.append(json.dumps(r)), lambda: now
    )
    return room, saved, counts


# --- the shopper and one search ---------------------------------------------------------------------------------------


def test_a_pairs_shopper_answers_the_same_key_the_same_way_whichever_request() -> None:
    first = [live.shopper_level("p01", key, 6.0) for key in ("battery_life", "fit", "sound")]
    again = [live.pair_shopper("p01")(key, 6.0) for key in ("battery_life", "fit", "sound")]
    assert first == again  # the seed is the pair and the key: never the request's words
    others = {tuple(live.shopper_level(f"p{n:02}", key, 6.0) for key in ("a", "b", "c", "d")) for n in range(1, 11)}
    assert len(others) > 1  # each pair has its own shopper
    assert live.skip_all("battery_life", 6.0) is None


def test_a_search_answers_as_the_shopper_and_records_the_top_pick_without_community_text() -> None:
    fake = FakeApp()
    out = live.search(fake.app(), "made-up earbuds", live.pair_shopper("p01"), None)
    assert out.finished and out.top == {"id": _decide_input().products[0].id, "name": _decide_input().products[0].name}
    keys = [c.key for c in criteria_for("earbuds").criteria][:2]
    assert fake.answers == [
        (keys[0], live.shopper_level("p01", keys[0], criteria_for("earbuds").criteria[0].default_weight)),
        (keys[1], live.shopper_level("p01", keys[1], criteria_for("earbuds").criteria[1].default_weight)),
        ("not_a_criterion", None),  # a question about no criterion: skipped
    ]
    assert out.decide_input is not None and out.decide_input["community"] == []  # notes are text: left out
    assert DecideInput.model_validate(out.decide_input).products == _decide_input().products


def test_given_criteria_replace_the_criteria_stage() -> None:
    fake = FakeApp()
    live.search(fake.app(), "a made-up phone", live.skip_all, criteria_for("smartphone"))
    assert fake.criteria_used == [] and all(level is None for _, level in fake.answers)


@pytest.mark.parametrize(
    ("fake", "why"),
    [
        (FakeApp(ready=False), live.FAILED[0]),
        (FakeApp(rubric=False), live.FAILED[1]),
        (FakeApp(fail=True), live.FAILED[2]),
        (FakeApp(ranked=False), live.FAILED[3]),
        (FakeApp(scored=False), live.FAILED[4]),
        (FakeApp(note=f"Some pages failed. {SAMPLE_NOTE}"), live.FAILED[5]),
    ],
)
def test_a_failed_search_is_recorded_with_a_fixed_reason(fake: FakeApp, why: str) -> None:
    out = live.search(fake.app(), "made-up earbuds", live.skip_all, None)
    assert not out.finished and out.why == why and out.top is None
    assert "made-up provider error" not in json.dumps(out.as_record())
    assert (out.decide_input is not None) == (why in live.FAILED[3:5])  # no pick, but a real input still counts


# --- the day's room ---------------------------------------------------------------------------------------------------


def test_runs_start_only_after_0530_ist() -> None:
    assert live.after_day_start(datetime(2026, 11, 27, 0, 0, tzinfo=UTC))  # 05:30 IST
    assert not live.after_day_start(datetime(2026, 11, 26, 23, 59, tzinfo=UTC))  # 05:29 IST
    assert live.after_day_start(NOON_IST)


def test_the_days_room_names_every_service_short_for_the_searches() -> None:
    per_day = {"serper": 80, "reddit_archive": 400, "jina": 200, "firecrawl": None}
    assert live.day_room({"serper": 56}, per_day, 2) == []  # 24 left, 24 needed
    assert live.day_room({"serper": 57, "jina": 197}, per_day, 2) == [
        "serper (23 left today, 24 needed)",
        "jina (3 left today, 8 needed)",
    ]


# --- the run ----------------------------------------------------------------------------------------------------------


def test_the_run_does_the_personas_then_each_pair_and_saves_after_each_search() -> None:
    fake, record = FakeApp(), live.new_record()
    room, saved, _ = _room()
    assert live.run(fake.app(), room, record, PAIRS, "a made-up shared brief") == live.ALL_RUN
    assert fake.queries == ["a made-up shared brief", "made-up earbuds a", "made-up earbuds b", "laptop a", "laptop b"]
    assert len(saved) == 5
    persona = record[live.PERSONAS]
    assert persona["finished"] and persona["criteria"]["category"] == "smartphone"
    assert persona["calls"]["llm"] == 12 and persona["date"] == "2026-11-27" and persona["commit"] == "abc1234"
    assert set(record["pairs"]) == {"p01", "p02"} and record["calls_used"]["llm"] == 60
    shares = room.budget.shares
    assert shares[0]["llm"] == 60 and shares[-1]["llm"] == (300 - 48) // 1  # an even part of what is left
    assert all(s["serper"] == 12 and s["reddit"] == 14 and s["jina"] == 4 and s["firecrawl"] == 2 for s in shares)


def test_the_run_stops_for_the_day_and_resumes_where_it_stopped() -> None:
    fake, record = FakeApp(), live.new_record()
    room, _, counts = _room({"serper": 50})  # 30 left: the personas' search and one pair fit, not two
    counts_after = {"serper": 57}

    def today() -> Mapping[str, int]:
        return counts if record[live.PERSONAS] is None or not record["pairs"] else counts_after

    room.today = today
    why = live.run(fake.app(), room, record, PAIRS, "a made-up shared brief")
    assert why == "no room today for pair p02: serper (23 left today, 24 needed)"
    assert set(record["pairs"]) == {"p01"}
    room.today = lambda: {}
    assert live.run(fake.app(), room, record, PAIRS, "a made-up shared brief") == live.ALL_RUN
    assert fake.queries.count("made-up earbuds a") == 1 and fake.queries.count("laptop b") == 1  # nothing run twice


def test_no_room_for_the_personas_search_stops_before_it() -> None:
    record = live.new_record()
    room, saved, _ = _room({"reddit_archive": 390})
    assert live.run(FakeApp().app(), room, record, PAIRS, "brief").startswith("no room today for the personas' search")
    assert record[live.PERSONAS] is None and saved == []


def test_a_failed_search_is_kept_and_not_run_again() -> None:
    fake, record = FakeApp(fail=True), live.new_record()
    room, _, _ = _room()
    live.run(fake.app(), room, record, PAIRS[:1], "brief")
    assert record["pairs"]["p01"]["a"]["why"] == live.FAILED[2]
    assert live.run(fake.app(), room, record, PAIRS[:1], "brief") == live.ALL_RUN
    assert fake.queries == ["brief", "made-up earbuds a", "made-up earbuds b", "brief"]  # the pair's never again
    shared = record[live.PERSONAS]
    assert shared["tries"] == 2 and shared["earlier"]["why"] == live.FAILED[2]  # the shared search: once more
    assert live.run(fake.app(), room, record, PAIRS[:1], "brief") == live.ALL_RUN and len(fake.queries) == 4


def test_the_run_stops_once_the_llm_budget_is_spent_and_never_before_0530() -> None:
    record = live.new_record()
    record[live.PERSONAS] = {"finished": True}
    record["calls_used"]["llm"] = 300
    room, _, _ = _room()
    assert live.run(FakeApp().app(), room, record, PAIRS, "brief") == "the LLM budget of 300 is spent"
    early, _, _ = _room(now=datetime(2026, 11, 26, 20, 0, tzinfo=UTC))  # 01:30 IST
    assert live.run(FakeApp().app(), early, live.new_record(), PAIRS, "brief").startswith("before 05:30 IST")


def test_a_half_run_pair_runs_only_its_other_request() -> None:
    fake, record = FakeApp(), live.new_record()
    record[live.PERSONAS] = {"finished": True}
    record["pairs"]["p01"] = {"a": {"finished": True}}
    room, _, _ = _room()
    live.run(fake.app(), room, record, PAIRS[:1], "brief")
    assert fake.queries == ["made-up earbuds b"] and live.searches_left(record, PAIRS[:1]) == 0
    assert live.todo(record, PAIRS[:1]) == []


# --- main, the record, the real app and room --------------------------------------------------------------------------


def test_main_runs_what_is_left_and_writes_the_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import dataclasses

    from evals.us51_inputs import read_all

    # The team's pairs, and personas on the fake's own decide input (its keys are a made-up brief's, not the phone set).
    keys = [w.key for w in _decide_input().rubric.weights]
    made_up = [Persona(f"x{n}", "made up", {k: float(n + i) for i, k in enumerate(keys)}) for n in range(5)]
    monkeypatch.setattr(live, "read_all", lambda: dataclasses.replace(read_all(), personas=made_up))
    path = tmp_path / "us51-live.json"
    room, _, _ = _room()
    room.save = lambda record: live.write_record(record, path)
    assert live.main([], FakeFakeApp().app(), room, path) == 0
    record = live.load_record(path)
    assert record["runs"] == [{"date": "2026-11-27", "commit": "abc1234", "stopped": live.ALL_RUN}]
    text = gzip.decompress(path.read_bytes())
    assert len(record["pairs"]) == 10 and text.endswith(b"}\n") and b"\r\n" not in text
    live.write_record(record, tmp_path / "again.json.gz")
    assert (tmp_path / "again.json.gz").read_bytes() == path.read_bytes()  # the same record, the same bytes
    shared, first = record[live.PERSONAS], record["pairs"]["p01"]["a"]
    assert set(shared["live_picks"]) == {f"x{n}" for n in range(5)}  # decided on the unmarked input, before the write
    assert first["live_scenario"] == shared["live_scenario"] and "live_picks" not in first
    assert live.main(["--anything"]) == 2


class FakeFakeApp(FakeApp):
    """Ten pairs' worth: the real input files, a fake app."""


def test_a_new_record_starts_empty(tmp_path: Path) -> None:
    record = live.load_record(tmp_path / "none.json")
    assert record["pairs"] == {} and record[live.PERSONAS] is None and record["calls_used"]["llm"] == 0


def test_the_real_app_records_decides_last_input(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.pipeline as pipeline

    first, last = _decide_input(), _decide_input()

    class Stages:
        decide: Any = SimpleNamespace(run=lambda inp, ctx: "ranked")

    class Runner:
        def __init__(self, stages: Any, store: Any) -> None:
            self.stages = stages

        def run(self, request: Any) -> str:
            self.stages.decide.run(first, None)
            self.stages.decide.run(last, None)
            return "the result"

    monkeypatch.setattr(pipeline, "default_search_stages", Stages)
    monkeypatch.setattr(pipeline, "PipelineRunner", Runner)
    result, kept = live.real_app().run_search(SimpleNamespace())  # type: ignore[arg-type]
    assert result == "the result" and kept is last


def test_the_real_app_with_no_decide_input_keeps_none(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.pipeline as pipeline

    class Runner:
        def __init__(self, stages: Any, store: Any) -> None:
            pass

        def run(self, request: Any) -> str:
            return "the result"

    monkeypatch.setattr(pipeline, "default_search_stages", lambda: SimpleNamespace(decide=None))
    monkeypatch.setattr(pipeline, "PipelineRunner", Runner)
    assert live.real_app().run_search(SimpleNamespace()) == ("the result", None)  # type: ignore[arg-type]


def test_the_live_room_reads_the_caps_and_installs_the_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    import dotenv

    from evals import live_briefs

    installed: list[Any] = []
    monkeypatch.setattr(dotenv, "load_dotenv", lambda: None)  # never the developer's keys in a test
    monkeypatch.setattr(live_briefs.LiveBudget, "install", lambda self: installed.append(self))
    monkeypatch.setenv("EXTRACT_MAX_SOURCES", "40")
    monkeypatch.setenv("MATCHER", "model")
    record = live.new_record()
    record["calls_used"]["llm"] = 100
    room = live.live_room(record)
    assert installed and room.budget.limits["llm"] == 200 and room.budget.limits["serper"] == live.UNLIMITED
    assert room.per_day["serper"] == 80 and set(room.per_day) <= set(live.DAY_NAMES.values())
    import os

    assert (os.environ["EXTRACT_MAX_SOURCES"], os.environ["MATCHER"]) == ("8", "fuzzy")
    assert callable(room.today) and room.save is live.write_record  # usage.json is only read, and not here


def test_a_search_through_the_real_pipeline_with_stub_stages_records_its_pick(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real PipelineRunner and SearchResult (every stage its stub, nothing live): the result is read by its own
    contract, never a fake's shape."""
    import app.pipeline as pipeline
    from tests.unit.test_sample_label import stub_stages

    monkeypatch.setattr(pipeline, "default_search_stages", stub_stages)
    fake = FakeApp()
    real = live.real_app()
    app = live.App(fake.start_request, fake.make_criteria, fake.turn, lambda: "sess_madeup000002", real.run_search)
    out = live.search(app, "made-up earbuds", live.pair_shopper("p01"), None)
    assert out.why == live.FAILED[5]  # every stage a stub: sample data, never recorded as a pick
    request = SearchRequest(session_id="sess_madeup000003", raw_query="made-up earbuds", rubric=_rubric())
    result, decided = real.run_search(request)
    unsampled = type(result).model_validate({**result.model_dump(), "coverage_note": None})
    read = live.outcome_of(unsampled, decided, "earbuds")  # the same real result, read past the sample check
    assert read.finished and read.top is not None and read.decide_input is not None
    assert read.top["id"] in {p.id for p in DecideInput.model_validate(read.decide_input).products}
    assert read.top["name"] != read.top["id"]


def test_an_interview_that_never_finishes_is_a_failed_search(monkeypatch: pytest.MonkeyPatch) -> None:
    class Endless(FakeApp):
        def turn(self, turn: InterviewTurn) -> Any:
            question = SimpleNamespace(criterion_key="x")
            return SimpleNamespace(kind="question", question=question, state=turn.state, rubric=None)

    monkeypatch.setattr(live, "MAX_TURNS", 3)
    out = live.search(Endless().app(), "made-up earbuds", live.skip_all, None)
    assert out.why == live.FAILED[1]


def test_the_runner_prints_utf8_runs_as_a_script_and_reads_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import runpy
    import sys

    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    assert live.main(["--unknown"]) == 2
    room, _, _ = _room()
    record = live.new_record()
    record[live.PERSONAS] = {"finished": True}
    record["calls_used"]["llm"] = 300  # nothing left to spend: the run stops at once
    monkeypatch.setattr(live, "load_record", lambda path: record)
    assert live.main([], FakeApp().app(), room) == 0 and sys.stdout.encoding == "utf-8"
    monkeypatch.setattr(sys, "stdout", io.StringIO())  # not a text wrapper: printed as it is
    assert live.main([], FakeApp().app(), room) == 0
    assert live.utc_now().tzinfo is UTC
    monkeypatch.setattr(sys, "argv", ["python -m evals.us51_live", "--unknown"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_module("evals.us51_live", run_name="__main__")
    assert ended.value.code == 2


def test_a_fault_in_this_scripts_own_reading_stops_the_run_and_records_nothing() -> None:
    class Broken(FakeApp):
        def search(self, request: SearchRequest) -> tuple[Any, DecideInput | None]:
            result, _ = super().search(request)
            return result, "not a decide input"  # type: ignore[return-value]

    record = live.new_record()
    room, saved, _ = _room()
    with pytest.raises(AttributeError):
        live.run(Broken().app(), room, record, PAIRS[:1], "brief")
    assert record[live.PERSONAS] is None and saved == []  # never a failed search, locked in


def test_calls_finishing_after_their_search_are_still_counted_and_saved_on_a_stop(tmp_path: Path) -> None:
    path = tmp_path / "live.json"
    record = live.new_record()
    record["calls_used"]["llm"] = 40  # from earlier days
    live.write_record(record, path)
    budget = FakeBudget()
    room, _, _ = _room(budget=budget)
    room.save = lambda r: live.write_record(r, path)

    class Stopped(FakeApp):
        def start_request(self, query: str) -> Intent:
            budget.used["llm"] = budget.used.get("llm", 0) + 3  # a stage thread still sending
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        live.main([], Stopped().app(), room, path)
    saved = live.load_record(path)
    assert saved["calls_used"]["llm"] == 40 + 3 and saved["runs"][-1]["stopped"] == "stopped before it finished"
    assert not path.with_name(f"{path.name}.writing").exists()  # written whole, then moved over the record


class _Dumped(SimpleNamespace):
    """A source or citation as the retention function reads it: only what it reads, as JSON."""

    def model_dump(self, mode: str = "json") -> dict[str, Any]:
        return dict(vars(self))


def test_reddit_words_in_the_decide_input_become_the_marker_at_the_write() -> None:
    from app.research.retention import REDDIT_TEXT_NOT_KEPT

    inp = _decide_input()
    first, second = [i for i, v in enumerate(inp.values) if v.score is not None][:2]
    values = [v.model_dump(mode="json") for v in inp.values]
    values[first] |= {"value": "a made-up post's words", "supporting_claim_ids": ["clm_aaaaaaaa"]}
    values[second] |= {"value": "a made-up review's words", "supporting_claim_ids": ["clm_bbbbbbbb"]}
    marked_in = DecideInput.model_validate({**inp.model_dump(mode="json"), "values": values})
    result = SimpleNamespace(
        sources=[_Dumped(id="src_r", type="reddit", text="t"), _Dumped(id="src_v", type="review_site", text="t")],
        citations=[
            _Dumped(claim_id="clm_aaaaaaaa", source_id="src_r"),
            _Dumped(claim_id="clm_bbbbbbbb", source_id="src_v"),
        ],
    )
    kept, marked = live.kept_input(marked_in, result)
    assert kept["values"][first]["value"] == REDDIT_TEXT_NOT_KEPT  # the same function a saved search uses (D-53)
    assert kept["values"][second]["value"] == "a made-up review's words"  # public words stay
    assert marked >= 1 and kept["community"] == []
    assert [p["name"] for p in kept["products"]] == [p.name for p in inp.products]  # names stay
    numbers = [
        i for i, v in enumerate(inp.values) if isinstance(v.value, int | float) and not isinstance(v.value, bool)
    ]
    assert all(kept["values"][i]["value"] == inp.values[i].value for i in numbers)


def test_a_result_without_a_decide_input_records_its_pick_and_no_input() -> None:
    result, _ = FakeApp().search(SimpleNamespace())  # type: ignore[arg-type]
    out = live.outcome_of(result, None, "earbuds")
    assert out.finished and out.decide_input is None and out.live == {}


# --- S6-11: the fresh record (--final) --------------------------------------------------------------------------------


def test_a_final_record_holds_its_own_share_and_each_record_keeps_the_share_it_began_with() -> None:
    final = live.new_record(final=True)
    assert final["story"] == live.FINAL_STORY and final["runner"] == live.FINAL_RUNNER
    assert (
        final["budget"]["per_search"] == live.FINAL_PER_SEARCH == {"serper": 6, "reddit": 14, "jina": 4, "firecrawl": 7}
    )
    assert final["calls_used"] == {"llm": 0, "serper": 0, "reddit": 0, "jina": 0, "firecrawl": 0}
    final["budget"]["per_search"]["serper"] = 1
    assert live.FINAL_PER_SEARCH["serper"] == 6  # the record holds a copy, never the constant itself
    assert live.shares(final) == {"serper": 1, "reddit": 14, "jina": 4, "firecrawl": 7}  # read from the record
    first = live.new_record()
    assert first["runner"] == live.RUNNER and live.shares(first) == live.PER_SEARCH
    assert live.shares({"budget": {"per_search": {"serper": "6"}}}) == {"serper": 6}


def test_the_days_room_uses_the_share_it_is_given() -> None:
    per_day = {"serper": 80, "reddit_archive": 400, "jina": 200, "firecrawl": 300}
    assert live.day_room({"serper": 68}, per_day, 2, live.FINAL_PER_SEARCH) == []  # 12 left, 2 x 6 needed
    assert live.day_room({"serper": 69, "firecrawl": 287}, per_day, 2, live.FINAL_PER_SEARCH) == [
        "serper (11 left today, 12 needed)",
        "firecrawl (13 left today, 14 needed)",
    ]
    assert live.day_room({"serper": 68}, per_day, 2) == ["serper (12 left today, 24 needed)"]  # S5-13's own share


def test_a_final_runs_searches_take_the_records_share() -> None:
    record = live.new_record(final=True)
    room, saved, _ = _room({"serper": 74})  # 6 left: one search at the final share, never two
    why = live.run(FakeApp().app(), room, record, PAIRS, "a made-up shared brief")
    assert why == "no room today for pair p01: serper (6 left today, 12 needed)"
    assert record[live.PERSONAS]["finished"] and len(saved) == 1
    assert room.budget.shares == [{"llm": 300 // 5, **live.FINAL_PER_SEARCH}]


def _made_up_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    import dataclasses

    from evals.us51_inputs import read_all

    keys = [w.key for w in _decide_input().rubric.weights]
    made_up = [Persona(f"x{n}", "made up", {k: float(n + i) for i, k in enumerate(keys)}) for n in range(5)]
    monkeypatch.setattr(live, "read_all", lambda: dataclasses.replace(read_all(), personas=made_up, pairs=PAIRS[:1]))


def test_main_final_starts_a_fresh_record_at_its_path_then_resumes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _made_up_inputs(monkeypatch)
    path = tmp_path / "us51-live-final.json.gz"
    room, _, _ = _room()
    room.save = lambda record: live.write_record(record, path)
    assert live.main(["--final"], FakeApp().app(), room, path) == 0
    record = live.load_record(path)
    assert record["story"] == live.FINAL_STORY and record["budget"]["per_search"] == live.FINAL_PER_SEARCH
    assert record["runs"] == [{"date": "2026-11-27", "commit": "abc1234", "stopped": live.ALL_RUN}]
    assert len(room.budget.shares) == 3  # the personas' search and both sides of p01
    assert all({k: s[k] for k in live.FINAL_PER_SEARCH} == live.FINAL_PER_SEARCH for s in room.budget.shares)
    assert live.main(["--final"], FakeApp().app(), room, path) == 0  # the record exists: read, never begun again
    again = live.load_record(path)
    assert len(again["runs"]) == 2 and set(again["pairs"]) == {"p01"} and len(room.budget.shares) == 3


@pytest.mark.parametrize("argv", [["--final", "--final"], ["--final", "x"], ["final"], ["--anything"]])
def test_any_other_argument_is_refused(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert live.main(argv) == 2
    assert "usage: python -m evals.us51_live [--final]" in capsys.readouterr().err


@pytest.mark.parametrize(("argv", "final"), [([], False), (["--final"], True)])
def test_main_with_no_room_given_saves_the_live_rooms_record_to_its_own_path(
    argv: list[str], final: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _made_up_inputs(monkeypatch)
    paths = {"first": tmp_path / "us51-live.json.gz", "final": tmp_path / "us51-live-final.json.gz"}
    monkeypatch.setattr(live, "LIVE_RECORD", paths["first"])  # the defaults, moved out of evals/results/
    monkeypatch.setattr(live, "FINAL_RECORD", paths["final"])
    room, _, _ = _room()
    room.save = lambda record: pytest.fail("the live room's own save must be replaced")
    given: list[dict[str, Any]] = []

    def live_room(record: Mapping[str, Any]) -> Any:
        given.append(json.loads(json.dumps(record)))  # as it was when the live room was made
        return room

    monkeypatch.setattr(live, "live_room", live_room)
    assert live.main(argv, FakeApp().app()) == 0
    expected, other = (paths["final"], paths["first"]) if final else (paths["first"], paths["final"])
    assert given[0]["runner"] == (live.FINAL_RUNNER if final else live.RUNNER) and given[0]["pairs"] == {}
    assert room.save.func is live.write_record and room.save.keywords == {"path": expected}  # type: ignore[attr-defined]
    assert expected.exists() and not other.exists()
    assert live.load_record(expected)["runs"][-1]["stopped"] == live.ALL_RUN
    given_path = tmp_path / "given.json.gz"
    room.save = lambda record: pytest.fail("replaced again")
    assert live.main(argv, FakeApp().app(), None, given_path) == 0  # a path given wins over the default
    assert room.save.keywords == {"path": given_path} and given_path.exists()  # type: ignore[attr-defined]
