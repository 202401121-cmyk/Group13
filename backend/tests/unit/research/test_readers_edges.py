"""The page readers at their edges (US-38, US-31, US-32 R3): their names never show a key, a reader that can't be
reached, Firecrawl with no key or no credits left, and replies that are not JSON, say they failed or hold no results.
Each is a named failure, never a crash. Recordings only: no network, and every cache is in memory.
"""

from __future__ import annotations

import httpx
import pytest

from app.llm.retry import RetryClock
from app.research.cache import ResearchCache
from app.research.readers import (
    FIRECRAWL_SCRAPE_URL,
    FIRECRAWL_SEARCH_URL,
    JINA_URL,
    FirecrawlClient,
    FirecrawlGate,
    JinaReader,
    SearchWithBackup,
)
from app.research.settings import ProviderCap
from tests.fakes.reddit import NOW
from tests.fakes.research import Web
from tests.unit.research.test_page_readers import PAGE, _usage

KEY = "fc-made-up-key-0123456789"
NO_RETRY = RetryClock(time_left=lambda: 0.0, sleep=lambda _: None)  # no time for the one retry


def _firecrawl(web: Web, key: str | None = KEY) -> FirecrawlClient:
    cache = ResearchCache(folder=None, now=lambda: NOW)
    return FirecrawlClient(web.client(), key, cache=cache, gate=FirecrawlGate(), now=lambda: NOW, retry=NO_RETRY)


def test_no_readers_name_shows_its_key() -> None:
    http = Web().client()
    jina, firecrawl = JinaReader(http, KEY), _firecrawl(Web())
    backup = SearchWithBackup(firecrawl, None, cap="serper", cost=1)
    assert repr(jina) == "JinaReader(key_set=True)" and repr(JinaReader(http, None)) == "JinaReader(key_set=False)"
    assert repr(firecrawl) == "FirecrawlClient(key_set=True)"
    assert repr(backup) == "SearchWithBackup(FirecrawlClient(key_set=True), None)"
    assert all(KEY not in text for text in (repr(jina), repr(firecrawl), repr(backup)))


def test_a_reader_that_cannot_be_reached_is_an_error_named_by_its_type() -> None:
    web = Web().on(f"{JINA_URL}{PAGE}", httpx.ConnectError("made-up refusal"))
    found = JinaReader(web.client(), None, retry=NO_RETRY).read(PAGE, _usage())
    assert found == ("error", "request failed (ConnectError)")


def test_firecrawl_with_no_key_sends_nothing() -> None:
    web = Web()
    client = _firecrawl(web, key=None)
    assert client.scrape(PAGE, _usage()) == ("blocked", "FIRECRAWL_API_KEY is not set")
    searched = client.search("nova book 14 review", "in", _usage())
    assert searched.failure is not None and searched.failure.reason == "blocked"
    assert web.requests == []


def test_firecrawls_search_with_too_few_credits_left_sends_nothing() -> None:
    web = Web()
    usage = _usage(firecrawl=ProviderCap(per_search=1, per_day=30))  # a search needs 2
    found = _firecrawl(web).search("nova book 14 review", "in", usage)
    assert found.failure is not None and found.failure.reason == "quota_exhausted"
    assert web.requests == [] and usage.used["firecrawl"] == 0


@pytest.mark.parametrize(
    ("reply", "detail"),
    [
        (httpx.Response(200, json={"success": True, "data": {"web": "not a list"}}), "the reply had no results list"),
        (httpx.Response(200, json={"success": True, "data": []}), "the reply had no results list"),
        (httpx.Response(200, text="<html>not json</html>"), "the reply was not JSON"),
        (httpx.Response(200, json={"success": False}), "the reply said it failed"),
        (httpx.Response(200, json=["not", "an", "object"]), "the reply said it failed"),
    ],
)
def test_a_firecrawl_search_reply_that_cannot_be_used_is_an_error(reply: httpx.Response, detail: str) -> None:
    found = _firecrawl(Web().on(FIRECRAWL_SEARCH_URL, reply)).search("nova book 14 review", "in", _usage())
    assert found.failure is not None and found.failure.reason == "error"
    assert found.failure.detail is not None and detail in found.failure.detail


def test_firecrawl_that_cannot_be_reached_is_an_error_named_by_its_type() -> None:
    web = Web().on(FIRECRAWL_SCRAPE_URL, httpx.ConnectError("made-up refusal"))
    assert _firecrawl(web).scrape(PAGE, _usage()) == ("error", "request failed (ConnectError)")
