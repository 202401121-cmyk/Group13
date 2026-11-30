"""The live-briefs runner's edges (evals/live_briefs.py), with every call and key faked: nothing is sent."""

from __future__ import annotations

import io
import json
import logging
import runpy
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.contracts import examples as ex
from evals import live_briefs as lb

LIVE = lb.RESULTS_DIR / "sprint-4-live.json"


# --- the budget -------------------------------------------------------------------------------------------------------


def test_a_plain_page_read_counts_against_no_budget() -> None:
    budget = lb.LiveBudget({"llm": 1})
    budget.admit(httpx.Request("GET", "https://made-up-reviews.example/page"))
    assert budget.used == {"llm": 0}


# --- the extract wrapper ----------------------------------------------------------------------------------------------


class _Extract:
    name = "extract"

    def run(self, inp: Any, ctx: Any) -> Any:
        return SimpleNamespace(source_id=inp.source.id, mentions=[SimpleNamespace(is_product=True)])


def test_extract_without_a_client_watcher_marks_its_source_not_sent() -> None:
    keep = lb._KeepExtract(_Extract())
    source = ex.sources()[0]
    out = keep.run(SimpleNamespace(source=source), None)
    assert keep.outputs == [out]
    row = keep.sources[source.id]
    assert (row["sent"], row["answer"], row["claims_returned"]) == (False, "not_sent", 0)


# --- the client watcher -----------------------------------------------------------------------------------------------


def test_a_log_with_its_own_record_gets_it_back_and_an_unwatched_entry_is_not_noted() -> None:
    seen: list[Any] = []

    def original(entry: Any) -> None:
        seen.append(entry)

    log = SimpleNamespace(record=original)  # the record function is the log's own attribute
    returned = lb._Returned(SimpleNamespace(call_log=log))
    undo = returned.watch()
    assert log.record is not original
    log.record(SimpleNamespace(outcome="ok"))  # outside a call: passed on, nothing noted
    assert len(seen) == 1 and getattr(returned._local, "outcomes", None) is None
    undo()
    assert log.record is original


def test_an_answer_without_a_claims_list_counts_nothing() -> None:
    inner = SimpleNamespace(complete=lambda *args, **kwargs: SimpleNamespace(claims=None))
    returned = lb._Returned(inner)
    returned.complete("task", "system", "made-up user text")
    assert returned.counts == {}
    assert returned.last() == {"price_asked": False, "price_returned": 0, "claims_returned": 0, "answer": "ok"}


# --- the parser's drop log ----------------------------------------------------------------------------------------


def _log(message: str, args: Any) -> logging.LogRecord:
    return logging.LogRecord("app.extract", logging.INFO, __file__, 1, message, args, None)


def test_only_the_parsers_drop_lines_with_counts_are_noted() -> None:
    noted: list[tuple[dict[str, int], bool]] = []
    extract = SimpleNamespace(note_drops=lambda counts, price: noted.append((dict(counts), price)))
    handler = lb._Dropped(extract)  # type: ignore[arg-type]
    handler.emit(_log("extract: claims dropped %s", ("one",)))  # not two arguments
    handler.emit(_log("extract: claims dropped %s %s", ("src", "not a dict")))
    handler.emit(_log("extract: something else %s %s", ("src", {"quote": 1})))  # not a drop line
    assert noted == []
    handler.emit(_log("extract: price claims dropped %s %s", ("src", {"quote": 2})))
    assert noted == [({"quote": 2}, True)]


def test_one_extraction_per_source_the_first_kept() -> None:
    first, late, other = (SimpleNamespace(source_id=s) for s in ("src_a", "src_a", "src_b"))
    assert lb._first_per_source([first, late, other]) == [first, other]


# --- the measures ---------------------------------------------------------------------------------------------------


def test_an_old_record_names_its_sources_read_and_counts_research_types() -> None:
    old = {"extraction": {"sources_read": 3}, "research": {"sources_by_type": {"reddit": 3}}}
    assert lb._given(old) == (3, {"reddit": 3})
    new = {"extraction": {"sources_given": 2, "sources_given_by_type": {"lab": 2}}, "research": {"sources_by_type": {}}}
    assert lb._given(new) == (2, {"lab": 2})


def test_the_committed_live_record_rebuilds_to_its_own_measures() -> None:
    record = json.loads(LIVE.read_text(encoding="utf-8"))
    rebuilt = lb.measures(record["briefs"], lb.SOURCE, lb._recorded_cap(record, lb.MAX_SOURCES))
    assert rebuilt == record["measures"]
    ids = {m["id"] for m in rebuilt}
    assert any(i.startswith("live.claims_per_source.") for i in ids)
    assert any(i.startswith("live.stage_seconds_max.") for i in ids)


def test_numbers_and_fixed_labels_are_not_text() -> None:
    assert lb.text_paths({"value": 3, "detail": "free words here"}) == []
    assert lb.text_in({"value": 3.5, "detail": "free words here"}) == []
    assert lb.text_in({"value": "Nova Book 14"}) == ["Nova Book 14"]


# --- main -----------------------------------------------------------------------------------------------------------


def test_rebuild_on_a_plain_stream(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "live.json"
    shutil.copyfile(LIVE, out)
    stream = io.StringIO()  # not a TextIOWrapper: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    assert lb.main(["--rebuild", "--out", str(out)]) == 0
    count = len(json.loads(out.read_text(encoding="utf-8"))["measures"])
    assert stream.getvalue() == f"Rebuilt {count} measures from the recorded briefs; no call was made\n"


def test_a_record_holding_free_text_is_never_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import dotenv

    loaded: list[bool] = []
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: loaded.append(True) or False)
    monkeypatch.setattr(lb.LiveBudget, "install", lambda self: None)
    monkeypatch.setattr(lb, "run_all", lambda opts, budget, run: {"briefs": [{"name": "Made-up Quote Here"}]})
    monkeypatch.setenv("EXTRACT_MAX_SOURCES", "8")  # main sets both; monkeypatch puts them back
    monkeypatch.setenv("MATCHER", "fuzzy")
    out = tmp_path / "live.json"
    assert lb.main(["--categories", "laptop", "--out", str(out)]) == 1
    assert loaded == [True]
    assert not out.exists()
    assert capsys.readouterr().out == "refused to write: 1 strings are not fixed labels, at ['briefs.0.name']\n"


def test_running_the_module_parses_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["evals.live_briefs", "--help"])
    monkeypatch.delitem(sys.modules, "evals.live_briefs", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("evals.live_briefs", run_name="__main__")
    assert stop.value.code == 0
    assert "--rebuild" in stream.getvalue()
