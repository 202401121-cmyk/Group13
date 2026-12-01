"""The live research stage at its edges (US-12, US-31, US-38, build rule 9; US-32 R3): only one of the web search and
the page reader given, so the stage builds the other; no HTTP client at all while YouTube has a key; a kind of page
whose cap is reached before its sites' caps; and a Reddit thread read through Firecrawl that finds nothing or fails.
The real client is swapped for a MockTransport and the real cache folder for the test's own; nothing leaves the test.
"""

from __future__ import annotations

import functools
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.contracts import ResearchInput, SourceType, StageContext
from app.research import stage as stage_module
from app.research.cache import ResearchCache
from app.research.client import ClientUnavailable
from app.research.pages import PageResult
from app.research.serper import SerperResult
from app.research.settings import ProviderCap, ResearchSettings
from app.research.stage import LiveResearchStage
from app.research.usage import SearchUsage, UsageBook
from tests.fakes.research import FakePages, FakeReddit, FakeSerper, Web, html_page, review_source, rubric, thread
from tests.fakes.research import web_source as web_result
from tests.unit.research.test_page_readers import CAPS, PAGE

KEYS = ("SERPER_API_KEY", "FIRECRAWL_API_KEY", "JINA_API_KEY")


def _settings(**changes: Any) -> ResearchSettings:
    base = ResearchSettings(
        review_domains=("reviews.example",),
        maker_domains={"nova": ("maker.example",)},
        retailer_domains=("store.example",),
        deadline_s=5.0,
        page_interval_s=0.0,
        serper_interval_s=0.0,
    )
    return ResearchSettings.model_validate({**base.model_dump(), **changes})


def _book() -> UsageBook:
    return UsageBook(CAPS | {"reddit_archive": ProviderCap(per_search=10, per_day=500)}, path=None)


def _run(stage: LiveResearchStage, search_id: str = "srch_stage_edges") -> Any:
    return stage.run(ResearchInput(rubric=rubric()), StageContext(search_id=search_id))


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Web:
    """The stage's own client is this made-up web, its cache this test's folder, and no key is set."""
    web = Web()
    monkeypatch.setattr(stage_module, "build_research_client", web.client)
    monkeypatch.setattr(stage_module, "ResearchCache", functools.partial(ResearchCache, tmp_path / "research"))
    for key in KEYS:
        monkeypatch.setenv(key, "")
    return web


def test_with_only_a_web_search_given_the_stage_builds_its_own_page_reader(wired: Web) -> None:
    wired.on(PAGE, html_page())
    stage = LiveResearchStage(
        settings=_settings(),
        serper=FakeSerper(default=SerperResult(sources=(web_result(PAGE),))),  # type: ignore[arg-type]
        pages=None,
        reddit=None,
        youtube=None,
        usage=_book(),
    )
    result = _run(stage)
    assert wired.asked(PAGE) == 1  # read by the stage's own reader, over its own client
    assert [str(s.url) for s in result.sources if s.type is SourceType.REVIEW_SITE] == [PAGE]
    assert stage.reader_tally("srch_stage_edges")["read_direct"] == 1


def test_with_only_a_page_reader_given_the_stage_builds_its_own_web_search(wired: Web) -> None:
    pages = FakePages()
    stage = LiveResearchStage(
        settings=_settings(),
        serper=None,
        pages=pages,
        reddit=None,
        youtube=None,
        usage=_book(),  # type: ignore[arg-type]
    )
    result = _run(stage)
    web = [f for f in result.failures if f.source_type is SourceType.WEB_SEARCH]
    assert web and web[0].reason == "blocked"  # its own Serper, with no key: nothing is sent
    assert wired.requests == []


def test_with_no_client_youtube_is_named_as_an_error_too(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_client() -> httpx.Client:
        raise ClientUnavailable("ImportError")

    monkeypatch.setattr(stage_module, "build_research_client", no_client)
    monkeypatch.setenv("YOUTUBE_API_KEY", "made-up-youtube-key")
    stage = LiveResearchStage(settings=_settings(), serper=None, pages=FakePages(), reddit=None, usage=_book())  # type: ignore[arg-type]
    result = _run(stage)
    youtube = [f for f in result.failures if f.source_type is SourceType.YOUTUBE]
    assert [f.reason for f in youtube] == ["error"]


@pytest.fixture
def pool() -> Iterator[ThreadPoolExecutor]:
    """The stage's worker pool, shut down when the test ends so no thread outlives it."""
    with ThreadPoolExecutor(max_workers=4) as workers:
        yield workers


def test_a_kind_of_page_stops_at_its_own_cap_across_its_sites(pool: ThreadPoolExecutor) -> None:
    settings = _settings(maker_domains={"nova": ("maker-a.example", "maker-b.example")}, max_maker_pages=2)
    makers = [f"https://www.maker-{site}.example/nova-{i}" for site in "ab" for i in range(2)]
    pages = FakePages(pages={url: review_source(url) for url in makers})
    stage = LiveResearchStage(
        settings=settings,
        serper=FakeSerper(default=SerperResult(sources=tuple(web_result(url) for url in makers))),  # type: ignore[arg-type]
        pages=pages,  # type: ignore[arg-type]
        reddit=None,
        youtube=None,
        usage=_book(),
        pool=pool,
    )
    _run(stage)
    assert len(pages.calls) == 2  # each site is under its own cap of 3: the makers' cap of 2 stops the rest


class _RedditPages(FakePages):
    """A reader of Reddit threads the archive lacks: one finds nothing, one breaks."""

    def __init__(self, empty: str, broken: str) -> None:
        super().__init__()
        self.empty, self.broken = empty, broken
        self.reddit_calls: list[str] = []

    def read_reddit(self, url: str, usage: SearchUsage) -> PageResult:
        with self._lock:
            self.reddit_calls.append(url)
        if url == self.broken:
            raise RuntimeError("made-up: the reader broke")
        return PageResult(reason="not_found")


def test_a_reddit_thread_read_that_finds_nothing_or_breaks_adds_nothing_and_the_search_goes_on(
    pool: ThreadPoolExecutor,
) -> None:
    archived = thread("aaa111")
    empty = "https://www.reddit.com/r/laptops/comments/bbb222/nothing_here/"
    broken = "https://www.reddit.com/r/laptops/comments/ccc333/a_broken_read/"
    pages = _RedditPages(empty, broken)
    stage = LiveResearchStage(
        settings=_settings(),
        serper=FakeSerper(default=SerperResult(reddit_links=(empty, broken))),  # type: ignore[arg-type]
        pages=pages,  # type: ignore[arg-type]
        reddit=FakeReddit(threads=[archived]),  # type: ignore[arg-type]
        youtube=None,
        usage=_book(),
        pool=pool,
    )
    result = _run(stage)
    assert sorted(pages.reddit_calls) == sorted([empty, broken])
    assert [str(s.url) for s in result.sources if s.type is SourceType.REDDIT] == [str(archived.url)]
