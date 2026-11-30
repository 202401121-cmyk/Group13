"""The recorder's other paths (scripts/record_run.py), offline: no call is sent, no key is real, .env is never read,
and nothing is written under the real recordings."""

from __future__ import annotations

import argparse
import io
import json
import os
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

import app.cli
import app.pipeline
from app.contracts import DataClass, LLMTask, ResearchInput, StageContext
from app.contracts import examples as ex
from scripts import record_run


def test_a_firecrawl_request_counts_both_of_its_units() -> None:
    request = httpx.Request("POST", "https://api.firecrawl.dev/v1/scrape")
    assert record_run.app_units(request, "firecrawl") == ("firecrawl", "firecrawl_pages")


def test_a_reddit_fullname_under_name_is_kept_and_other_text_is_not() -> None:
    memory = record_run.RedditMemory("a made-up request")
    assert record_run.clean_reddit_text("t3_1qx7aaa", memory, "name") == "t3_1qx7aaa"
    assert record_run.clean_reddit_text("Made Up Name", memory, "name") == record_run.MARKER


def test_leftovers_from_an_earlier_write_are_cleared_first(tmp_path: Path) -> None:
    for leftover in (".demo.writing", ".demo.old"):
        (tmp_path / leftover).mkdir()
        (tmp_path / leftover / "stale.json").write_text("{}", encoding="utf-8")
    record_run.write_files(tmp_path, "demo", {"groq.json": "[]\n"}, "# index\n")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["README.md", "demo"]
    assert (tmp_path / "demo" / "groq.json").read_text(encoding="utf-8") == "[]\n"


class _Reply(BaseModel):
    quote: str


def test_only_a_parsed_extraction_reply_is_kept() -> None:
    record_run.ACCEPTED.clear()
    try:
        args = (LLMTask.EXTRACT_CLAIMS, "system", "criteria\n\nmade-up page text")
        record_run.keep_accepted(args, {}, DataClass.PUBLIC, "a plain string, not a model")
        assert record_run.ACCEPTED == []
        record_run.keep_accepted(args, {}, DataClass.PUBLIC, _Reply(quote="made up"))
        (kept,) = record_run.ACCEPTED
        assert kept["task"] == LLMTask.EXTRACT_CLAIMS.value and kept["reply"] == {"quote": "made up"}
        assert kept | record_run.prompt_hashes(args[2]) == kept
    finally:
        record_run.ACCEPTED.clear()


class _Research:
    name = "research"

    def __init__(self) -> None:
        self.sources = ex.sources()

    def run(self, inp: Any, ctx: Any) -> Any:
        return SimpleNamespace(sources=self.sources[:1])

    def fallback(self, inp: Any, ctx: Any, error: Exception) -> Any:
        return SimpleNamespace(sources=self.sources[1:])

    def extra(self) -> str:
        return "asked of the stage itself"


def test_the_research_wrapper_keeps_a_fallbacks_sources_too() -> None:
    inner = _Research()
    keeps = record_run._KeepsResearch(inner)
    keeps.fallback(None, None, RuntimeError("made up"))
    assert keeps.sources == inner.sources[1:]
    assert keeps.extra() == "asked of the stage itself"


def test_the_research_wrapper_without_its_stage_has_no_inner() -> None:
    bare = object.__new__(record_run._KeepsResearch)  # as a copy is made: no __init__, so no inner yet
    with pytest.raises(AttributeError, match="inner"):
        _ = bare.inner


def test_run_app_turns_the_research_cache_off_and_puts_the_setting_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESEARCH_CACHE", "made-up-folder")
    during: list[str | None] = []

    def fake_cli(argv: list[str]) -> int:
        during.append(os.environ.get("RESEARCH_CACHE"))
        return 0

    monkeypatch.setattr(app.cli, "main", fake_cli)
    assert record_run.run_app("a made-up request") == 0
    assert during == ["off"]
    assert os.environ["RESEARCH_CACHE"] == "made-up-folder"


def test_recorded_sources_answer_research_with_no_call() -> None:
    sources = ex.sources()
    stage = record_run._RecordedSources(sources)
    inp, ctx = ResearchInput(rubric=ex.rubric()), StageContext(search_id="srch_record01")
    out = stage.run(inp, ctx)
    assert (out.queries, out.sources) == (["recorded"], sources)
    assert stage.fallback(inp, ctx, RuntimeError("made up")) == out


def test_a_reextraction_runs_the_pipeline_on_the_recorded_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = ex.sources()
    rubric = ex.rubric()
    recorded = [{"rubric": rubric.model_dump(mode="json"), "sources": [s.model_dump(mode="json") for s in sources]}]
    (tmp_path / record_run.PIPELINE).write_text(json.dumps(recorded), encoding="utf-8")
    ran: list[Any] = []

    class FakeRunner:
        def __init__(self, stages: Any, store: Any) -> None:
            self.stages = stages

        def run(self, request: Any) -> Any:
            ran.append((self.stages.research, request))
            return SimpleNamespace(products=[], decision=None, citations=[])

    monkeypatch.setattr(app.pipeline, "default_search_stages", lambda: SimpleNamespace(research=None))
    monkeypatch.setattr(app.pipeline, "PipelineRunner", FakeRunner)
    record_run.ACCEPTED.append({"stale": True})
    record_run.PIPELINE_RUNS.clear()
    try:
        assert record_run.reextract_runner(tmp_path)("a made-up request") == 0
        ((research, request),) = ran
        assert isinstance(research, record_run._RecordedSources) and research.sources == sources
        assert request.raw_query == "a made-up request" and request.rubric == rubric
        assert record_run.ACCEPTED == []
        (record,) = record_run.PIPELINE_RUNS
        assert record["shown"] == [] and len(record["sources"]) == len(sources)
    finally:
        record_run.PIPELINE_RUNS.clear()
        record_run.ACCEPTED.clear()


def test_no_log_yet_starts_at_sprint_1(tmp_path: Path) -> None:
    assert record_run.read_log(tmp_path / "none.json") == {"current_sprint": 1, "sessions": []}


@pytest.mark.parametrize("value", ["made_up=1", "groq=many", "groq"])
def test_a_budget_entry_needs_a_known_service_and_a_number(value: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError, match="use service=number"):
        record_run.budget_entry(value)


def test_the_real_recordings_use_the_real_log_and_dotenv(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An existing recording without --force stops before any call, log read or write."""
    loaded: list[bool] = []
    monkeypatch.setattr(record_run, "load_dotenv", lambda: loaded.append(True))
    read: list[Path] = []

    def read_log(path: Path) -> dict[str, Any]:
        read.append(path)
        return {}

    monkeypatch.setattr(record_run, "read_log", read_log)
    log = record_run.RECORDINGS_LOG
    before = log.read_bytes() if log.is_file() else None
    sent: list[httpx.Request] = []

    def send(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(599)

    argv = ["a made-up request", "--name", "gate_laptop", "--by", "Test Person"]
    assert record_run.main(argv, send=send) == 1
    assert loaded == [True] and sent == [] and read == []
    assert "Recording gate_laptop already exists" in capsys.readouterr().out
    assert (log.read_bytes() if log.is_file() else None) == before


def test_running_the_module_parses_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.record_run", "--help"])
    monkeypatch.delitem(sys.modules, "scripts.record_run", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.record_run", run_name="__main__")
    assert stop.value.code == 0
    assert "Record a capped, redacted run." in stream.getvalue()
