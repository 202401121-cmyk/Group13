"""The conflict finder's other paths (scripts/find_conflicts.py), offline: every search, page read, extraction and key
is faked, .env is never read, and nothing is written outside a temporary folder. Every product here is made up."""

from __future__ import annotations

import dataclasses
import io
import os
import re
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import dotenv
import httpx
import pytest

import app.extract
import app.presearch
import app.research.client
import app.research.pages
import app.research.serper
import app.research.settings
from app.contracts import MatchResult, Source, SourceType, StageContext
from app.contracts import examples as ex
from scripts import find_conflicts as fc
from tests.unit.test_find_conflicts import NOVA, TABLE, found, hours, one_candidate, page
from tests.unit.verify.build import claim, match

MAKER_URL = "https://nova.example/book-14/specs"


# --- candidates and the maker's words ---------------------------------------------------------------------------------


def test_a_name_resolving_to_no_product_is_left_out() -> None:
    """A valid MatchResult can't point a name at a product it lacks; a constructed one shows the guard holds."""
    a, b = hours(page("https://techdesk.example/nova"), 10), hours(page("https://gadgets.example/nova"), 14)
    ghost = MatchResult.model_construct(products=[], alias_map={NOVA: "prd_ghost"}, unmatched=[], method="fuzzy")
    base = found(a, b)
    funnel = fc.Funnel()
    assert fc.find_candidates(fc.Found(base.category, ghost, base.claims, base.sources), TABLE, set(), funnel) == []
    assert (funnel.on_a_product, funnel.candidates) == (2, 0)


def test_a_figure_that_cannot_be_read_as_a_number_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real pattern only finds digits float() reads; a looser one shows the guard skips what it can't read."""
    monkeypatch.setattr(fc, "_FIGURE", re.compile(r"\d+x|\d+"))
    assert fc._stated_at("Model 9x lasts 9 hours.", 9, "h") == (15, 22)


def test_a_price_in_another_currency_is_not_the_figure() -> None:
    assert fc._words_around("It costs $49,990 abroad.", 49990, "inr", 200) is None
    text = "It costs $49,990 abroad. In India it is ₹49,990 now."
    assert fc._words_around(text, 49990, "inr", 200) == "In India it is ₹49,990 now."


def test_a_long_sentence_with_no_space_near_the_cut_is_cut_where_it_falls() -> None:
    sentence = "A " + "b" * 80 + "-9 hours," + "c" * 80 + "."
    words = fc._words_around(sentence, 9, "h", 40)
    assert words is not None and len(words) == 40 and words in sentence and "9 hours" in words


def test_a_missing_file_has_no_rows_and_ids_start_at_c001(tmp_path: Path) -> None:
    missing = tmp_path / "none.csv"
    assert fc.categories(missing) == [] and fc.known_pairs(missing) == set()
    ids = fc.next_conflict_ids(missing)
    assert [next(ids), next(ids), next(ids)] == ["c001", "c002", "c003"]


def test_no_maker_page_proposes_nothing_and_never_asks_the_extractor() -> None:
    asked: list[str] = []
    maker = SimpleNamespace(find=lambda candidate, f: None)
    extractor = SimpleNamespace(claims=lambda p, candidate: asked.append("asked") or [])
    assert fc._ask_maker(one_candidate(), found(), maker, extractor) == fc.Proposal()
    assert asked == []


@pytest.mark.parametrize(
    ("url", "service"),
    [("https://r.jina.ai/https://made-up.example", "jina"), ("https://jina.ai/reader", "jina")],
)
def test_a_jina_call_counts_against_jina(url: str, service: str) -> None:
    assert fc.service_of(httpx.URL(url)) == (service, 1)


# --- the match wrapper and one search -------------------------------------------------------------------------------


class _Match:
    name = "match"

    def __init__(self, matched: MatchResult) -> None:
        self.matched = matched

    def run(self, inp: Any, ctx: Any) -> MatchResult:
        return self.matched

    def fallback(self, inp: Any, ctx: Any, error: Exception) -> MatchResult:
        return self.matched

    def note(self) -> str:
        return "asked of the stage itself"


def test_the_match_wrapper_keeps_what_run_or_fallback_matched() -> None:
    matched = match(NOVA)
    seer = fc._SeesMatch(_Match(matched))
    assert seer.matched is None and seer.is_placeholder is False
    assert seer.fallback(None, StageContext(search_id="srch_fc01"), RuntimeError("made up")) is matched
    assert seer.matched is matched
    seer.matched = None
    assert seer.run(None, StageContext(search_id="srch_fc01")) is matched and seer.matched is matched
    assert seer.note() == "asked of the stage itself"


@pytest.fixture
def search(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """One search with every stage faked: what the runner did is set by each test."""
    state: dict[str, Any] = {"intent": ex.intent(), "match": True}
    matched = match(NOVA)
    src = page("https://techdesk.example/nova-search")
    kept = hours(src, 10)

    class Recorder:
        def __init__(self, extract: Any) -> None:
            self.extract = extract

        def claims(self) -> dict[str, Any]:
            return {kept.id: kept}

    class Runner:
        def __init__(self, stages: Any, store: Any) -> None:
            self.stages = stages

        def run(self, request: Any) -> Any:
            state["request"] = request
            if state["match"]:
                self.stages.match.run(None, StageContext(search_id="srch_fc02"))
            return SimpleNamespace(sources=[src])

    monkeypatch.setattr(app.presearch, "start_request", lambda query: state["intent"])
    monkeypatch.setattr(app.presearch, "make_criteria", lambda intent: ex.criteria())
    monkeypatch.setattr(fc, "default_search_stages", lambda: SimpleNamespace(extract="extract", match=_Match(matched)))
    monkeypatch.setattr(fc, "ClaimRecorder", Recorder)
    monkeypatch.setattr(fc, "PipelineRunner", Runner)
    state.update(matched=matched, src=src, kept=kept)
    return state


def test_a_search_needing_a_clarification_is_skipped(
    search: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    search["intent"] = ex.unclear_intent()
    assert fc.run_search("laptop", "a made-up request") is None
    assert capsys.readouterr().out == "  laptop: the request needs a clarification; skipped\n"


def test_a_search_that_matched_nothing_gives_nothing(
    search: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    search["match"] = False
    assert fc.run_search("laptop", "a made-up request") is None
    assert capsys.readouterr().out == "  laptop: no products were matched\n"


def test_a_search_keeps_its_claims_sources_and_matched_products(
    search: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    result = fc.run_search("laptop", "a made-up request")
    assert result == fc.Found("laptop", search["matched"], [search["kept"]], {search["src"].id: search["src"]})
    assert search["request"].raw_query == "a made-up request"
    assert capsys.readouterr().out == "  laptop: 1 sources, 1 claims, 1 products\n"


# --- the maker pages and the extractor --------------------------------------------------------------------------------

SETTINGS = app.research.settings.load_research_settings(env={"RESEARCH_CACHE": "off"})


class _Serper:
    searched: ClassVar[list[tuple[str, Any]]] = []

    def __init__(self, http: Any, key: str, cache: Any) -> None:
        self.key = key

    def search(self, query: str, region: str, usage: Any, sites: Any) -> Any:
        _Serper.searched.append((query, sites))
        hits = [SimpleNamespace(url="https://dell.example/a"), SimpleNamespace(url="https://dell.example/b")]
        return SimpleNamespace(sources=hits)


class _Pages:
    def __init__(self, http: Any, settings: Any, cache: Any, readers: Any) -> None:
        self.readers = readers
        self.fetched: list[str] = []

    def fetch(self, url: str, usage: Any) -> Any:
        self.fetched.append(url)
        return SimpleNamespace(source=None if url.endswith("/a") else page(MAKER_URL, SourceType.MANUFACTURER))


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """The maker-page reader's parts faked; no key set but those a test sets, each obviously fake."""
    sent: list[httpx.Request] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(599)

    for name in ("FIRECRAWL_API_KEY", "JINA_API_KEY", "SERPER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(app.research.settings, "load_research_settings", lambda: SETTINGS)
    monkeypatch.setattr(
        app.research.client, "build_research_client", lambda: httpx.Client(transport=httpx.MockTransport(refuse))
    )
    monkeypatch.setattr(app.research.serper, "SerperSource", _Serper)
    monkeypatch.setattr(app.research.pages, "ReviewPages", _Pages)
    _Serper.searched = []
    return sent


def _candidate(brand: str | None, product: str = NOVA) -> fc.Candidate:
    base = one_candidate()
    return dataclasses.replace(base, brand=brand, product=product)


def test_a_maker_page_the_search_read_is_used_first(live: list[httpx.Request]) -> None:
    maker = page("https://nova.example/specs", SourceType.MANUFACTURER, text=f"The {NOVA} specs.")
    review = page("https://techdesk.example/nova-review", text=f"The {NOVA} review.")
    pages = fc.LiveMakerPages()
    assert pages.serper is None
    assert pages.find(_candidate("Nova"), found(extra=[review, maker])) is maker
    assert live == []


def test_without_a_maker_site_or_a_search_key_there_is_no_page(live: list[httpx.Request]) -> None:
    pages = fc.LiveMakerPages()
    assert pages.find(_candidate(None, "Madeup Gizmo 3"), found()) is None  # no maker site for "madeup"
    assert pages.find(_candidate("Dell"), found()) is None  # a maker site, but no search key
    assert _Serper.searched == [] and live == []


def test_a_search_on_the_makers_site_reads_its_hits_until_one_reads(
    live: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SERPER_API_KEY", "fake-serper-key-DO-NOT-USE")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fake-firecrawl-key-DO-NOT-USE")
    pages = fc.LiveMakerPages()
    got = pages.find(_candidate("Dell"), found())
    assert got is not None and str(got.url) == MAKER_URL
    assert _Serper.searched == [(NOVA, SETTINGS.maker_domains["dell"])]
    assert pages.pages.fetched == ["https://dell.example/a", "https://dell.example/b"]  # type: ignore[attr-defined]
    assert pages.pages.readers.firecrawl is not None  # type: ignore[attr-defined]
    assert live == []


def test_every_hit_unreadable_gives_no_page(live: list[httpx.Request], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERPER_API_KEY", "fake-serper-key-DO-NOT-USE")
    monkeypatch.setattr(_Pages, "fetch", lambda self, url, usage: SimpleNamespace(source=None))
    assert fc.LiveMakerPages().find(_candidate("Dell"), found()) is None


class _Stage:
    def __init__(self, note: str | None) -> None:
        self.note = note
        self.asked: list[tuple[list[str], bool]] = []
        self.given: list[Any] = []

    def ask_for_specs(self, search_id: str, keys: list[str], has_budget: bool) -> None:
        self.asked.append((keys, has_budget))

    def run(self, given: Any, ctx: Any) -> Any:
        self.given.append(given)
        return SimpleNamespace(claims=["a made-up claim"])

    def coverage_note(self, search_id: str) -> str | None:
        return self.note


def _extractor(monkeypatch: pytest.MonkeyPatch, note: str | None) -> tuple[fc.LiveExtractor, _Stage]:
    stage = _Stage(note)
    monkeypatch.setattr(app.extract, "default_extract_stage", lambda: stage)
    monkeypatch.setattr(app.research.settings, "load_research_settings", lambda: SETTINGS)
    return fc.LiveExtractor(), stage


def test_the_extractor_asks_only_about_the_candidates_criterion(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor, stage = _extractor(monkeypatch, None)
    maker: Source = page(MAKER_URL, SourceType.MANUFACTURER)
    assert extractor.claims(maker, one_candidate()) == ["a made-up claim"]
    assert stage.asked == [(["battery_life"], False)]
    (given,) = stage.given
    assert given.criterion_keys == ["battery_life"] and given.category_label == "laptop"
    assert extractor.max_tokens == SETTINGS.max_source_tokens


def test_a_page_the_stage_could_not_read_is_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor, _ = _extractor(monkeypatch, "1 source could not be read")
    price = dataclasses.replace(one_candidate(), criterion="price_inr")
    with pytest.raises(fc.PageNotRead, match="1 source could not be read"):
        extractor.claims(page(MAKER_URL, SourceType.MANUFACTURER), price)


# --- main ---------------------------------------------------------------------------------------------------------


def test_an_unknown_category_is_refused_before_any_call(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        fc.main(["--categories", "made_up_category"])
    assert stop.value.code == 2
    assert "no request for made_up_category: add one to QUERIES" in capsys.readouterr().err


def test_an_existing_out_file_is_never_overwritten(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "earlier.csv"
    out.write_text("made up\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        fc.main(["--categories", "laptop", "--out", str(out)])
    assert "already exists; an earlier run's candidates are never overwritten" in capsys.readouterr().err
    assert out.read_text(encoding="utf-8") == "made up\n"


def test_main_runs_each_search_in_its_share_and_writes_what_it_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = found(hours(page("https://techdesk.example/nova"), 10))
    searched: list[str] = []

    def run_search(category: str, query: str) -> fc.Found | None:
        searched.append(category)
        if category == "earbuds":
            raise RuntimeError("made-up failure")
        return kept if category == "laptop" else None

    written: dict[str, Any] = {}

    def write_found(founds: Any, maker: Any, extractor: Any, out: Path, *rest: Any) -> int:
        written.update(founds=list(founds), maker=maker, extractor=extractor, out=out)
        return 2

    loaded: list[bool] = []
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: loaded.append(True) or False)
    monkeypatch.setattr(fc.Budget, "install", lambda self: lambda: None)
    monkeypatch.setattr(fc, "run_search", run_search)
    monkeypatch.setattr(fc, "LiveMakerPages", lambda: "maker pages")
    monkeypatch.setattr(fc, "LiveExtractor", lambda: "extractor")
    monkeypatch.setattr(fc, "write_found", write_found)
    monkeypatch.setenv("REDDIT_SOURCE", "off")  # main sets both; monkeypatch puts them back
    monkeypatch.setenv("EXTRACT_MAX_SOURCES", "5")
    stream = io.StringIO()  # a plain stream: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    out = tmp_path / "candidates.csv"
    assert fc.main(["--categories", "laptop", "earbuds", "--out", str(out), "--max-sources", "3"]) == 0
    assert searched == ["laptop", "earbuds"] and loaded == [True]
    assert written == {"founds": [kept], "maker": "maker pages", "extractor": "extractor", "out": out}
    text = stream.getvalue()
    assert "  earbuds: the search failed (RuntimeError)" in text
    assert f"\n2 candidates in {out}\n" in text
    assert "calls used: llm 0 of 60, serper 0 of 15, jina 0 of 20, firecrawl 0 of 15, reddit 0" in text
    assert os.environ["EXTRACT_MAX_SOURCES"] == "3"


def test_running_the_module_parses_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.find_conflicts", "--help"])
    monkeypatch.delitem(sys.modules, "scripts.find_conflicts", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.find_conflicts", run_name="__main__")
    assert stop.value.code == 0
    assert "Propose candidate conflicts" in stream.getvalue()


def test_claims_for_a_found_product_need_its_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """A claim whose page is not among the search's sources is left out before it counts."""
    src = page("https://techdesk.example/nova-orphan")
    orphan = claim(src, NOVA, "battery_life", value=10, unit="h", quote="Battery lasts 10 hours.")
    funnel = fc.Funnel()
    fc.find_candidates(fc.Found("laptop", match(NOVA), [orphan], {}), TABLE, set(), funnel)
    assert (funnel.claims, funnel.with_figure) == (1, 0)
