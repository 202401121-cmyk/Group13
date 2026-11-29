"""US-35 criterion 2 (#80, DECIDED 3): an LLM or search provider is swapped by configuration only.

Each test writes a copy of a real config file with one change, loads it the way the app does, and runs real modules
on it; the only fakes are the providers at the edge (FakeAdapter for an LLM, a mock HTTP transport for search). No
code is changed between the runs, so whatever moves, the config moved it.

- config/models.yaml: a route's order, or a provider taken off a route, changes which provider the criteria stage's
  call reaches. A copy that would send private or Reddit text to a provider that trains on inputs, or to one that
  is unavailable, is refused at load, for every provider and every difficulty (D-51, build rule 8).
- config/research.yaml: `web_search` names research's web-search providers in order. Set to Firecrawl, research's web
  queries go to Firecrawl's search, and none to Serper.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs

from app.contracts import (
    CriteriaInput,
    DataClass,
    Difficulty,
    Provider,
    ResearchInput,
    SourceType,
    StageContext,
)
from app.criteria import CriteriaStage
from app.criteria.store import InMemoryCriteriaStore
from app.intake.lexicon import load_lexicon
from app.llm import InMemoryCallLog, WrapperLLMClient, load_llm_config
from app.llm.config import DEFAULT_CONFIG_PATH as MODELS_YAML
from app.llm.config import LLMConfig, LLMConfigError
from app.llm.pool import ModelPool
from app.research import LiveResearchStage
from app.research.reddit.settings import RedditSettings
from app.research.settings import DEFAULT_CONFIG_PATH as RESEARCH_YAML
from app.research.settings import load_research_settings
from app.research.usage import UsageBook
from tests.fakes.llm import FakeAdapter
from tests.fakes.research import rubric
from tests.integration import pressure_washer as pw

ANSWER = json.dumps({"criteria": pw.CRITERIA})
KNOWN = "air_fryer"  # in config/categories.yaml, so its label is our own text
SERPER_HOST, FIRECRAWL_HOST = "google.serper.dev", "api.firecrawl.dev"


def _models_copy(tmp_path: Path, change: Callable[[dict[str, Any]], None]) -> Path:
    raw = yaml.safe_load(MODELS_YAML.read_text(encoding="utf-8"))
    change(raw)
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


def _client(config: LLMConfig) -> tuple[WrapperLLMClient, list[Provider]]:
    journal: list[Provider] = []
    adapters = {p: FakeAdapter(p, replies=(ANSWER,), journal=journal) for p in Provider}
    client = WrapperLLMClient(
        config, dict(adapters), InMemoryCallLog(), limiters={}, pool=ModelPool(config.pool, sleep=lambda _: None)
    )
    return client, journal


def _criteria_call(config: LLMConfig) -> list[Provider]:
    """The real criteria stage, on the real wrapper, for a brief of our own words: a category the lexicon knows and no
    use case is public text, with a short answer (a new category's name is the shopper's, so private: see below)."""
    client, journal = _client(config)
    inp = CriteriaInput(category=KNOWN, category_label=load_lexicon().label(KNOWN))
    out = CriteriaStage(client, InMemoryCriteriaStore()).run(inp, StageContext(search_id="presearch", time_limit_s=10))
    assert out.source == "generated" and [c.key for c in out.criteria] == pw.KEYS
    return journal


def test_the_public_route_as_written_reaches_its_first_provider() -> None:
    config = load_llm_config()
    assert config.chain(DataClass.PUBLIC, Difficulty.SHORT)[0] is Provider.MISTRAL
    assert _criteria_call(config)[0] is Provider.MISTRAL


def test_a_new_categorys_criteria_go_only_where_private_text_may(tmp_path: Path) -> None:
    """A new category's name is the shopper's own word, so its brief is private: a public route can't reach it."""

    def mistral_everywhere_public(raw: dict[str, Any]) -> None:
        raw["routes"]["public"] = {d.value: ["mistral"] for d in Difficulty}

    client, journal = _client(load_llm_config(_models_copy(tmp_path, mistral_everywhere_public)))
    inp = CriteriaInput(category=pw.SLUG, category_label=pw.LABEL)
    CriteriaStage(client, InMemoryCriteriaStore()).run(inp, StageContext(search_id="presearch", time_limit_s=10))
    assert journal and set(journal) == {Provider.GROQ}


def test_a_route_reordered_in_models_yaml_reaches_the_new_first_provider(tmp_path: Path) -> None:
    def groq_first(raw: dict[str, Any]) -> None:
        raw["routes"]["public"]["short"] = ["groq", "mistral"]

    journal = _criteria_call(load_llm_config(_models_copy(tmp_path, groq_first)))
    assert journal[0] is Provider.GROQ and Provider.MISTRAL not in journal


def test_a_provider_taken_off_a_route_in_models_yaml_is_never_called(tmp_path: Path) -> None:
    def no_mistral(raw: dict[str, Any]) -> None:
        raw["routes"]["public"]["short"] = ["gemini", "groq"]

    journal = _criteria_call(load_llm_config(_models_copy(tmp_path, no_mistral)))
    assert journal == [Provider.GEMINI] and Provider.MISTRAL not in journal


@pytest.mark.parametrize("data_class", ["private", "reddit"])
@pytest.mark.parametrize("provider", [p.value for p in Provider])
def test_private_and_reddit_text_reach_only_providers_that_never_train(
    tmp_path: Path, data_class: str, provider: str
) -> None:
    """Every provider, put first on every private or Reddit route: loaded only if it neither trains nor is off."""
    entry = next(
        p for p in yaml.safe_load(MODELS_YAML.read_text(encoding="utf-8"))["providers"] if p["name"] == provider
    )
    allowed = not entry["trains_on_inputs"] and entry.get("available", True)

    def first(raw: dict[str, Any]) -> None:
        for difficulty, chain in raw["routes"][data_class].items():
            raw["routes"][data_class][difficulty] = [provider, *(p for p in chain if p != provider)]

    path = _models_copy(tmp_path, first)
    if allowed:
        config = load_llm_config(path)
        assert all(config.chain(DataClass(data_class), d)[0] is Provider(provider) for d in Difficulty)
    else:
        with pytest.raises(LLMConfigError, match=r"train on inputs|unavailable provider"):
            load_llm_config(path)


def test_a_provider_whose_terms_change_to_training_is_refused_while_it_holds_private_text(tmp_path: Path) -> None:
    def groq_trains(raw: dict[str, Any]) -> None:
        next(p for p in raw["providers"] if p["name"] == "groq")["trains_on_inputs"] = True
        for model in raw["models"]:
            if model["provider"] == "groq":
                model["trains_on_free_tier"] = True

    with pytest.raises(LLMConfigError, match=r"private/short may not use providers that train on inputs"):
        load_llm_config(_models_copy(tmp_path, groq_trains))


def test_a_private_route_left_empty_is_refused(tmp_path: Path) -> None:
    def empty(raw: dict[str, Any]) -> None:
        raw["routes"]["private"]["long"] = []

    with pytest.raises(LLMConfigError, match="needs a route with at least one provider"):
        load_llm_config(_models_copy(tmp_path, empty))


# --- research's web search --------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _own_firecrawl_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh Firecrawl gate for each test: the process's shared one may hold earlier tests' minute or a 429."""
    from app.research.readers import FirecrawlGate

    monkeypatch.setattr("app.research.readers.shared_gate", FirecrawlGate)


def _research_copy(tmp_path: Path, providers: list[str] | None) -> Path:
    text = RESEARCH_YAML.read_text(encoding="utf-8")
    assert "\nweb_search: [serper, firecrawl]\n" in text  # as written: Serper, then Firecrawl's search (D-62)
    if providers is not None:
        text = text.replace("\nweb_search: [serper, firecrawl]\n", f"\nweb_search: [{', '.join(providers)}]\n")
    path = tmp_path / "research.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _web_answer(request: httpx.Request) -> httpx.Response:
    link = "https://www.washerworld.example/best-pressure-washers"
    if request.url.host == SERPER_HOST:
        return httpx.Response(200, json={"organic": [{"title": "Best pressure washers", "link": link, "snippet": "x"}]})
    if request.url.host == FIRECRAWL_HOST and request.url.path == "/v2/search":
        web = [{"url": link, "title": "Best pressure washers", "description": "Our picks."}]
        return httpx.Response(200, json={"success": True, "data": {"web": web}})
    return httpx.Response(404)


def _research_hosts(monkeypatch: pytest.MonkeyPatch, path: Path) -> list[str]:
    """Research, wired the way it is live from `path`, with only the HTTP transport faked."""
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return _web_answer(request)

    monkeypatch.setattr(
        "app.research.stage.build_research_client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    monkeypatch.setattr("app.research.stage.load_dotenv", lambda: None)
    monkeypatch.setattr("app.research.stage.load_reddit_settings", lambda: RedditSettings(mode="off"))
    for name, value in {"SERPER_API_KEY": "not-a-real-key", "FIRECRAWL_API_KEY": "not-a-real-key"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("JINA_API_KEY", "")
    settings = load_research_settings(path, env={"RESEARCH_CACHE": "off", "RESEARCH_PAGES": "off"})
    stage = LiveResearchStage(settings=settings, usage=UsageBook(settings.caps, path=None), youtube=None)
    inp = ResearchInput(rubric=rubric(category=pw.SLUG, use=None, at_most=None))
    out = stage.run(inp, StageContext(search_id="srch_" + "b2" * 12, time_limit_s=40))
    assert any(s.type is SourceType.WEB_SEARCH for s in out.sources)
    return [f"{r.url.host}{r.url.path}" for r in sent]


def test_web_search_as_written_goes_to_serper(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    hosts = _research_hosts(monkeypatch, _research_copy(tmp_path, None))
    assert hosts and all(h == f"{SERPER_HOST}/search" for h in hosts)


def test_web_search_set_to_firecrawl_in_research_yaml_sends_web_queries_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    hosts = _research_hosts(monkeypatch, _research_copy(tmp_path, ["firecrawl"]))
    assert hosts and all(h == f"{FIRECRAWL_HOST}/v2/search" for h in hosts)


def test_web_search_reordered_asks_firecrawl_first_and_serper_only_as_its_backup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    hosts = _research_hosts(monkeypatch, _research_copy(tmp_path, ["firecrawl", "serper"]))
    assert hosts and all(h == f"{FIRECRAWL_HOST}/v2/search" for h in hosts)  # Firecrawl answered: Serper not asked


def test_web_search_set_to_firecrawl_with_no_key_is_blocked_and_never_falls_to_serper(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("FIRECRAWL_API_KEY", "")
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return _web_answer(request)

    monkeypatch.setattr(
        "app.research.stage.build_research_client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    monkeypatch.setattr("app.research.stage.load_dotenv", lambda: None)
    monkeypatch.setattr("app.research.stage.load_reddit_settings", lambda: RedditSettings(mode="off"))
    monkeypatch.setenv("SERPER_API_KEY", "not-a-real-key")
    monkeypatch.setenv("JINA_API_KEY", "")
    settings = load_research_settings(_research_copy(tmp_path, ["firecrawl"]), env={"RESEARCH_CACHE": "off"})
    stage = LiveResearchStage(settings=settings, usage=UsageBook(settings.caps, path=None), youtube=None)
    inp = ResearchInput(rubric=rubric(category=pw.SLUG, use=None, at_most=None))
    out = stage.run(inp, StageContext(search_id="srch_" + "c3" * 12, time_limit_s=40))
    assert sent == []  # the only web search named can't be built: nothing goes to Serper instead
    assert [(f.source_type, f.reason) for f in out.failures if f.source_type is SourceType.WEB_SEARCH] == [
        (SourceType.WEB_SEARCH, "blocked")
    ]


def test_firecrawl_first_hands_a_failed_query_to_serper(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(f"{request.url.host}{request.url.path}")
        if request.url.host == FIRECRAWL_HOST:
            return httpx.Response(500)
        return _web_answer(request)

    monkeypatch.setattr(
        "app.research.stage.build_research_client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    monkeypatch.setattr("app.research.stage.load_dotenv", lambda: None)
    monkeypatch.setattr("app.research.stage.load_reddit_settings", lambda: RedditSettings(mode="off"))
    for name in ("SERPER_API_KEY", "FIRECRAWL_API_KEY"):
        monkeypatch.setenv(name, "not-a-real-key")
    monkeypatch.setenv("JINA_API_KEY", "")
    path = _research_copy(tmp_path, ["firecrawl", "serper"])
    settings = load_research_settings(path, env={"RESEARCH_CACHE": "off", "RESEARCH_PAGES": "off"})
    stage = LiveResearchStage(settings=settings, usage=UsageBook(settings.caps, path=None), youtube=None)
    inp = ResearchInput(rubric=rubric(category=pw.SLUG, use=None, at_most=None))
    out = stage.run(inp, StageContext(search_id="srch_" + "d4" * 12, time_limit_s=40))
    assert f"{FIRECRAWL_HOST}/v2/search" in sent and f"{SERPER_HOST}/search" in sent
    assert any(s.type is SourceType.WEB_SEARCH for s in out.sources)  # Serper's answers, as the backup


@pytest.mark.parametrize("value", [["serper", "serper"], ["bing"], [], ["serper", "firecrawl", "serper"]])
def test_a_web_search_list_that_breaks_a_rule_is_refused(value: list[str]) -> None:
    from pydantic import ValidationError

    from app.research.settings import ResearchSettings

    with pytest.raises(ValidationError):
        ResearchSettings.model_validate({"web_search": value})


def test_a_broken_web_search_line_keeps_serper_then_firecrawl(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """As with any bad research.yaml, the search still runs: on the defaults, with a warning (build rule 9)."""
    settings = load_research_settings(_research_copy(tmp_path, ["bing"]), env={})
    assert settings.web_search == ("serper", "firecrawl")
    assert "research.yaml is not usable" in caplog.text


def test_the_backup_keeps_to_the_first_providers_own_cap() -> None:
    """Firecrawl first: its own per-search share used up is not it failing, so Serper is not asked (as for Serper)."""
    from app.contracts import SourceFailure
    from app.research.readers import SearchWithBackup, web_search_chain
    from app.research.serper import SerperResult
    from app.research.settings import ProviderCap
    from tests.fakes.research import FakeSerper

    capped = SerperResult(failure=SourceFailure(source_type=SourceType.WEB_SEARCH, reason="quota_exhausted"))

    class SpentFirecrawl:
        def search(self, query: str, region: str, usage: Any, sites: Any = ()) -> SerperResult:
            usage.take("firecrawl", count=2)
            return capped

    serper = FakeSerper()
    chain = web_search_chain(["firecrawl", "serper"], {"serper": serper, "firecrawl": SpentFirecrawl()})
    assert isinstance(chain, SearchWithBackup) and chain.cap == "firecrawl"
    usage = UsageBook({"firecrawl": ProviderCap(per_search=2, per_day=10)}, path=None).search()
    assert chain.search("q", "IN", usage) is capped and serper.calls == []
    assert web_search_chain(["serper"], {"serper": serper, "firecrawl": None}) is serper
    assert web_search_chain(["firecrawl"], {"serper": serper, "firecrawl": None}) is None


def test_firecrawl_first_with_one_of_its_own_credits_left_keeps_the_query_from_serper() -> None:
    """A Firecrawl search takes 2 credits: one left of its own share is that share used up, not Firecrawl failing."""
    from app.contracts import SourceFailure
    from app.research.readers import web_search_chain
    from app.research.serper import SerperResult
    from app.research.settings import ProviderCap
    from tests.fakes.research import FakeSerper

    capped = SerperResult(failure=SourceFailure(source_type=SourceType.WEB_SEARCH, reason="quota_exhausted"))

    class NearlySpent:
        def search(self, query: str, region: str, usage: Any, sites: Any = ()) -> SerperResult:
            return capped

    serper = FakeSerper()
    chain = web_search_chain(["firecrawl", "serper"], {"serper": serper, "firecrawl": NearlySpent()})
    usage = UsageBook({"firecrawl": ProviderCap(per_search=30, per_day=300)}, path=None).search()
    usage.take("firecrawl", count=29)  # a page read is 1 credit, so an odd count happens
    assert chain.search("q", "IN", usage) is capped and serper.calls == []
    roomy = UsageBook({"firecrawl": ProviderCap(per_search=30, per_day=300)}, path=None).search()
    chain.search("q", "IN", roomy)  # the day's cap, not its own share: Serper is asked
    assert serper.calls == [("q", ())]


@pytest.mark.parametrize("order", [["serper", "firecrawl"], ["firecrawl", "serper"]])
def test_both_web_searches_failing_name_each_once_whichever_went_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, order: list[str]
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500) if request.url.host in (SERPER_HOST, FIRECRAWL_HOST) else httpx.Response(404)

    monkeypatch.setattr(
        "app.research.stage.build_research_client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    monkeypatch.setattr("app.research.stage.load_dotenv", lambda: None)
    monkeypatch.setattr("app.research.stage.load_reddit_settings", lambda: RedditSettings(mode="off"))
    for name in ("SERPER_API_KEY", "FIRECRAWL_API_KEY"):
        monkeypatch.setenv(name, "not-a-real-key")
    monkeypatch.setenv("JINA_API_KEY", "")
    settings = load_research_settings(_research_copy(tmp_path, order), env={"RESEARCH_CACHE": "off"})
    stage = LiveResearchStage(settings=settings, usage=UsageBook(settings.caps, path=None), youtube=None)
    inp = ResearchInput(rubric=rubric(category=pw.SLUG, use=None, at_most=None))
    out = stage.run(inp, StageContext(search_id="srch_" + "f7" * 12, time_limit_s=40))
    web = [f for f in out.failures if f.source_type is SourceType.WEB_SEARCH]
    assert [f.detail.split(":")[0] for f in web if f.detail] == ["Firecrawl"]  # Firecrawl named once, as its own
    own = [f.reason for f in web if not f.detail]
    assert own and len(own) == len(set(own))  # and web search's own failures, each reason once
