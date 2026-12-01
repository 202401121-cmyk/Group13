"""Review pages at their edges (US-12, US-31, US-38, D-53; US-32 R3): an address httpx can't read, a Reddit thread
Firecrawl can't read or reads as nothing, pages that can't be sources, the page cap reached by robots.txt, redirects
with nowhere to go, a robots.txt that can't be fetched, odd statuses, a body that breaks while it is read, two pages of
one host arriving together, and the process's page pacing kept to its size. Recordings only: no network, and every
cache is in memory.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from collections.abc import Iterator
from datetime import datetime

import httpx
import pytest

from app.research import pages as pages_module
from app.research.cache import ResearchCache
from app.research.pages import PageReaders, ReviewPages, is_logged_in_page
from app.research.readers import FIRECRAWL_SCRAPE_URL, FirecrawlClient, FirecrawlGate, JinaReader
from app.research.settings import ProviderCap
from tests.fakes.reddit import NOW, Clock
from tests.fakes.research import Web, html_page
from tests.unit.research.test_page_readers import (
    PAGE,
    SITE,
    THIN,
    THREAD,
    _jina,
    _pages,
    _scrape,
    _settings,
    _usage,
)

ROBOTS = f"{SITE}/robots.txt"
NAIVE = datetime(2026, 11, 3, 12, 0)  # a clock with no time zone: nothing it stamps can be a source


def _pages_at(web: Web, now: datetime = NOW, *, jina: bool = False, firecrawl: bool = False) -> ReviewPages:
    clock = Clock()
    http = web.client()
    cache = ResearchCache(folder=None, now=lambda: NOW)
    readers = PageReaders(
        jina=JinaReader(http, None) if jina else None,
        firecrawl=FirecrawlClient(http, "fc-made-up", cache=cache, gate=FirecrawlGate(), now=lambda: NOW)
        if firecrawl
        else None,
    )
    return ReviewPages(http, _settings(), cache=cache, readers=readers, now=lambda: now, clock=clock, sleep=clock.sleep)


def test_an_address_httpx_cannot_read_counts_as_logged_in_and_is_never_read() -> None:
    assert is_logged_in_page("https://www.reviews.example:notaport/nova") is True


# --- Reddit through Firecrawl ----------------------------------------------------------------------------------------


def test_a_reddit_thread_firecrawl_cannot_read_names_firecrawl() -> None:
    web = Web().on(FIRECRAWL_SCRAPE_URL, _scrape(status=402))
    found = _pages(web).read_reddit(THREAD, _usage())
    assert found.source is None and found.reason == "quota_exhausted"
    (lost,) = found.lost_to
    assert lost.detail is not None and lost.detail.startswith("Firecrawl")


def test_a_reddit_thread_read_as_nothing_is_not_found() -> None:
    web = Web().on(FIRECRAWL_SCRAPE_URL, _scrape(markdown=""))
    found = _pages(web).read_reddit(THREAD, _usage())
    assert found.source is None and found.reason == "not_found"


def test_a_reddit_thread_that_cannot_be_a_source_is_an_error_and_is_not_kept() -> None:
    web = Web().on(FIRECRAWL_SCRAPE_URL, _scrape())
    pages = _pages_at(web, NAIVE, firecrawl=True)
    found = pages.read_reddit(THREAD, _usage())
    assert found.source is None and found.reason == "error"
    assert pages.cache.get_reddit_pages(("reddit_page", THREAD)) is None


# --- pages that can't be sources -------------------------------------------------------------------------------------


def test_a_page_read_directly_that_cannot_be_a_source_is_an_error() -> None:
    web = Web().on(PAGE, html_page())
    found = _pages_at(web, NAIVE).fetch(PAGE, _usage())
    assert found.source is None and found.reason == "error"


def test_a_page_a_reader_read_that_cannot_be_a_source_is_an_error() -> None:
    web = Web().on(PAGE, THIN).on(*_jina(PAGE))
    found = _pages_at(web, NAIVE, jina=True).fetch(PAGE, _usage())
    assert found.source is None and found.reason == "error" and web.asked(_jina(PAGE)[0]) == 1


# --- caps, redirects and statuses ------------------------------------------------------------------------------------


def test_when_robots_txt_takes_the_last_page_the_page_itself_is_not_fetched() -> None:
    web = Web().on(PAGE, html_page())
    found = _pages_at(web).fetch(PAGE, _usage(pages=ProviderCap(per_search=1, per_day=200)))
    assert found.reason == "quota_exhausted"
    assert web.asked(ROBOTS) == 1 and web.asked(PAGE) == 0


def test_a_redirect_with_nowhere_to_go_is_an_error() -> None:
    web = Web().on(PAGE, httpx.Response(302, headers={"location": ""}))
    found = _pages_at(web).fetch(PAGE, _usage())
    assert found.source is None and found.reason == "error"


@pytest.mark.parametrize(
    "answer",
    [httpx.Response(302, headers={"location": ""}), httpx.UnsupportedProtocol("made-up")],
    ids=["redirect-to-nowhere", "cannot-be-fetched"],
)
def test_robots_txt_that_redirects_nowhere_or_cannot_be_fetched_stops_the_page(answer: object) -> None:
    web = Web().on(PAGE, html_page()).on(ROBOTS, answer)  # type: ignore[arg-type]
    found = _pages_at(web).fetch(PAGE, _usage())
    assert found.reason == "blocked" and web.asked(PAGE) == 0


def test_an_unexpected_status_is_an_error() -> None:
    web = Web().on(PAGE, httpx.Response(418))
    found = _pages_at(web).fetch(PAGE, _usage())
    assert found.source is None and found.reason == "error"


class _BreaksWhileRead(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield b"<html><body>"
        raise httpx.ReadError("made-up: the connection dropped")


def test_a_body_that_breaks_while_it_is_read_is_an_error_and_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    broken = httpx.Response(200, headers={"content-type": "text/html"}, stream=_BreaksWhileRead())
    web = Web().on(PAGE, broken)
    with caplog.at_level(logging.INFO, logger="app.research.pages"):
        found = _pages_at(web).fetch(PAGE, _usage())
    assert found.source is None and found.reason == "error"
    assert "research: a page could not be read (ReadError)" in caplog.text


# --- one host, two pages at once -------------------------------------------------------------------------------------


class _SecondWaits:
    """The host's robots lock, which says when a second page starts waiting for it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._asked = 0
        self._count = threading.Lock()
        self.second_waiting = threading.Event()

    def __enter__(self) -> None:
        with self._count:
            self._asked += 1
            if self._asked == 2:
                self.second_waiting.set()
        self._lock.acquire()

    def __exit__(self, *exc: object) -> None:
        self._lock.release()


def test_two_pages_of_one_host_arriving_together_read_its_robots_txt_once() -> None:
    other = f"{SITE}/nova-book-14-specs"
    lock = _SecondWaits()

    def robots(request: httpx.Request) -> httpx.Response:
        assert lock.second_waiting.wait(5.0), "the second page never came"
        return httpx.Response(404)

    web = Web().on(ROBOTS, robots).on(PAGE, html_page()).on(other, html_page())
    pages = _pages_at(web)
    pages._robots_locks["www.reviews.example"] = lock  # type: ignore[assignment]
    found: dict[str, object] = {}
    threads = [
        threading.Thread(target=lambda u=u: found.__setitem__(u, pages.fetch(u, _usage()))) for u in (PAGE, other)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10.0)
    assert not any(thread.is_alive() for thread in threads)  # neither reader hung
    assert web.asked(ROBOTS) == 1
    assert all(getattr(found[u], "source", None) is not None for u in (PAGE, other))


# --- pacing ----------------------------------------------------------------------------------------------------------


def test_the_processs_page_pacing_forgets_the_site_used_longest_ago(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pages_module, "MAX_LIMITERS", 2)
    monkeypatch.setattr(pages_module, "_page_limiters", OrderedDict())  # the process's own set is left as it was
    clock = Clock()
    sleep = clock.sleep  # one object, as a page reader keeps it
    first = pages_module._shared_page_limiter("a.example", 1.0, clock, sleep)
    pages_module._shared_page_limiter("b.example", 1.0, clock, sleep)
    latest = pages_module._shared_page_limiter("c.example", 1.0, clock, sleep)
    assert pages_module._shared_page_limiter("c.example", 1.0, clock, sleep) is latest
    assert pages_module._shared_page_limiter("a.example", 1.0, clock, sleep) is not first
