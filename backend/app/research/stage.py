"""The research stage (US-12, US-27, US-38): rubric in, sources from Reddit, web search, review sites and YouTube out.

ResearchStage is the US-52 stub. It stays as the baseline: what the live stage's fallback hands over to, and what tests
use for default stages. LiveResearchStage does the real work, with no LLM call:

1. Queries come from the rubric in code (queries.py).
2. Reddit, up to 5 Serper queries and one YouTube search are queued at once, on one fixed-size pool (fetching.py).
   YouTube (US-38) is left out with no note when no key is set, as Firecrawl is: it is an extra source.
3. When all the first round's replies are in, their results on review sites are queued as pages, best-ranked first, so
   the same answers read the same pages whichever reply arrived first. Then the held Serper slot runs: "X vs Y" if two
   candidates are known, otherwise the sixth query. It waits for Reddit's listing, because those titles name products
   far more often than search results do, but only for half the deadline: a stuck archive must not cost the query.
4. At the deadline, whatever finished is returned, and each source type that failed or did not finish is named as a
   SourceFailure, which the pipeline turns into the coverage note.

One source failing never stops another (build rule 9). No shopper text, URL or error message reaches a log.
"""

from __future__ import annotations

import logging
import os
import threading
from collections import OrderedDict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from time import monotonic
from typing import Protocol

import httpx
from dotenv import load_dotenv

from app.contracts import (
    ResearchInput,
    ResearchResult,
    Source,
    SourceFailure,
    SourceType,
    StageContext,
    StageName,
    examples,
)
from app.llm.retry import RetryClock

from .cache import ResearchCache, sweep_expired_files
from .capping import cap_source
from .client import ClientUnavailable, build_research_client
from .fetching import FetchRun, shared_pool
from .pages import PageReaders, PageResult, ReviewPages, page_kind, thread_id
from .queries import (
    SearchQuery,
    build_queries,
    comparison_query,
    first_round,
    held_query,
    reddit_query,
    youtube_query,
)
from .readers import FirecrawlClient, JinaReader, web_search_chain
from .reddit.base import FailureReason, RedditSource
from .reddit.factory import build_reddit_source
from .reddit.quality import ThreadScore
from .reddit.settings import load_reddit_settings
from .serper import SerperResult, SerperSource, shared_limiter, url_key
from .settings import ResearchSettings, load_research_settings
from .sites import skipped_detail
from .threads import CountingBudget, ThreadProgress, find_threads, read_comments
from .usage import SearchUsage, UsageBook
from .youtube import YouTubeResult, YouTubeSource

log = logging.getLogger(__name__)

DEADLINE_MARGIN_S = 3.0  # the search's own limit may be nearer than ours; returning late would lose everything
MAX_TALLIES = 64  # searches whose reader tally is kept at once (D-100 item 1)
HELD_SLOT_WAIT_SHARE = 0.5  # of the deadline: long enough for a normal listing, with time left for the query and pages
HELD_SLOT_MIN_SHARE = 0.1  # of the deadline: with less left, a reply would not arrive and the credit would be wasted
REDDIT, WEB, REVIEW, YOUTUBE = SourceType.REDDIT, SourceType.WEB_SEARCH, SourceType.REVIEW_SITE, SourceType.YOUTUBE
LIVE_TYPES = (REDDIT, WEB, REVIEW, YOUTUBE)


class ResearchStage:
    """Returns the three example sources.

    `fail=True` makes run() raise, so fault tests can prove the pipeline survives a research failure.
    """

    name = StageName.RESEARCH
    is_placeholder = True
    fallback_is_example = False  # one query and no sources: nothing from the examples (S4-35)

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def run(self, inp: ResearchInput, ctx: StageContext) -> ResearchResult:
        if self.fail:
            raise RuntimeError("simulated research failure")
        # The example shows what a timeout looks like, but no search ran here: a shopper must not be told one failed.
        return ResearchResult.model_validate({**examples.research().model_dump(), "failures": []})

    def fallback(self, inp: ResearchInput, ctx: StageContext, error: Exception) -> ResearchResult:
        # One query and no sources: the search goes on, and the coverage note says research fell back.
        query = " ".join(part for part in ("best", inp.rubric.category, inp.rubric.use_case) if part)
        return ResearchResult(queries=[query], sources=[])


class SerperLike(Protocol):
    def search(self, query: str, region: str, usage: SearchUsage, sites: Sequence[str] = ()) -> SerperResult: ...


class PagesLike(Protocol):
    def fetch(self, url: str, usage: SearchUsage) -> PageResult: ...


class YouTubeLike(Protocol):
    def search(self, query: str, usage: SearchUsage) -> YouTubeResult: ...


class RedditPagesLike(Protocol):
    def read_reddit(self, url: str, usage: SearchUsage) -> PageResult: ...


class _Unset:
    """Not given: build the real one. None is a real answer for Reddit (REDDIT_SOURCE=off)."""


_UNSET = _Unset()
_shared_books: dict[str, UsageBook] = {}
_shared_books_lock = threading.Lock()


def _shared_book(settings: ResearchSettings) -> UsageBook:
    """One book per process, because a stage is built per search and counts must add up across them."""
    with _shared_books_lock:
        return _shared_books.setdefault("book", UsageBook(settings.caps))


@dataclass(frozen=True)
class ResearchReport:
    """How a run went, for the CLI and the log: times and counts only. No query text and no URL."""

    seconds: dict[SourceType, float]
    total_seconds: float
    counts: dict[SourceType, int]
    used: dict[str, int]
    today: dict[str, int]
    caps: dict[str, int]
    comparison: str | None = None  # "X vs Y": product names from titles or known candidates, never the shopper's words


class LiveResearchStage:
    name = StageName.RESEARCH
    is_placeholder = False
    baseline = ResearchStage()

    def __init__(
        self,
        *,
        settings: ResearchSettings | None = None,
        reddit: RedditSource | _Unset | None = _UNSET,
        serper: SerperLike | None = None,
        pages: PagesLike | None = None,
        youtube: YouTubeLike | _Unset | None = _UNSET,
        usage: UsageBook | None = None,
        pool: ThreadPoolExecutor | None = None,
    ) -> None:
        self._settings = settings
        self.reddit = reddit
        self.serper = serper
        self.pages = pages
        self.youtube = youtube
        self._usage = usage
        self._pool = pool
        self.last_report: ResearchReport | None = None
        # For the CLI's --claims (US-13), and kept off the report, which the log reads and which holds no URL.
        self.last_dropped_threads: tuple[ThreadScore, ...] = ()  # Reddit threads that scored too low
        self.last_estimated_threads: frozenset[str] = frozenset()  # the URLs of those scored with an unknown value
        # Each search's reader tally (D-100 item 1): its note, and the live briefs' counts. The last MAX_KEPT only.
        self._tallies: OrderedDict[str, dict[str, int]] = OrderedDict()
        self._tallies_lock = threading.Lock()

    def fallback(self, inp: ResearchInput, ctx: StageContext, error: Exception) -> ResearchResult:
        return self.baseline.fallback(inp, ctx, error)

    def run(self, inp: ResearchInput, ctx: StageContext) -> ResearchResult:
        settings = self._settings if self._settings is not None else load_research_settings()
        book = self._usage if self._usage is not None else _shared_book(settings)
        pool = self._pool if self._pool is not None else shared_pool(settings.pool_size)
        wiring = self._wire(settings)
        job = _Job(inp, ctx, settings, book.search(), pool, wiring)
        result = job.run()
        tally = getattr(wiring.pages, "tally", None)
        if callable(tally):
            self._keep_tally(ctx.search_id, tally())
        self.last_report = job.report(book)
        self.last_dropped_threads = tuple(job.threads.dropped)
        self.last_estimated_threads = job.threads.estimated
        _log_report(self.last_report)
        if wiring.client is not None and not job.unfinished:
            wiring.client.close()  # one that a worker still holds at the deadline is left for it to finish with
        return result

    def _keep_tally(self, search_id: str, tally: dict[str, int]) -> None:
        with self._tallies_lock:
            self._tallies[search_id] = dict(tally)
            while len(self._tallies) > MAX_TALLIES:
                self._tallies.popitem(last=False)

    def reader_tally(self, search_id: str) -> dict[str, int]:
        """The search's pages: wanted, read by each reader, thin by each reader, and blocked (ReviewPages.tally)."""
        with self._tallies_lock:
            return dict(self._tallies.get(search_id, {}))

    def coverage_note(self, search_id: str) -> str | None:
        """Which readers read the search's hard pages (D-100 item 1). The tally stays for reader_tally: the last
        MAX_TALLIES searches are kept."""
        tally = self.reader_tally(search_id)
        return readers_note(tally) if tally else None

    def _wire(self, settings: ResearchSettings) -> _Wiring:
        """The real sources, unless a test gave its own. What can't be built is skipped, with a reason."""
        if self.serper is None or self.pages is None or isinstance(self.reddit, _Unset):
            sweep_expired_files()
        wiring = _Wiring(serper=self.serper, pages=self.pages)
        client: httpx.Client | None = None
        no_client = False
        if self.serper is None or self.pages is None:
            try:
                client = build_research_client()
            except ClientUnavailable:
                wiring.serper_problem = wiring.pages_problem = "error"
                no_client = True
        wiring.client = client
        if client is not None:
            cache = ResearchCache(enabled=settings.cache_on)
            retry = wiring.retry = RetryClock()
            load_dotenv()
            # The page readers (US-38). Jina works without a key; Firecrawl needs one, and without it is simply absent.
            jina_key = os.environ.get("JINA_API_KEY", "").strip() or None
            firecrawl_key = os.environ.get("FIRECRAWL_API_KEY", "").strip() or None
            firecrawl = FirecrawlClient(client, firecrawl_key, cache=cache, retry=retry) if firecrawl_key else None
            if self.serper is None:
                key = os.environ.get("SERPER_API_KEY", "").strip() or None
                limiter = shared_limiter(settings.serper_interval_s)
                serper = SerperSource(client, key, cache=cache, limiter=limiter, retry=retry)
                # research.yaml's `web_search` gives the order (US-35, D-62): Serper, then Firecrawl's search.
                wiring.serper = web_search_chain(settings.web_search, {"serper": serper, "firecrawl": firecrawl})
                if wiring.serper is None:
                    wiring.serper_problem = "blocked"  # it names Firecrawl alone, and FIRECRAWL_API_KEY is not set
            if self.pages is None:
                readers = PageReaders(jina=JinaReader(client, jina_key, retry=retry), firecrawl=firecrawl)
                wiring.pages = ReviewPages(client, settings, cache=cache, readers=readers, retry=retry)
        self._wire_youtube(wiring, settings, client, no_client)
        if isinstance(self.reddit, _Unset):
            try:
                wiring.reddit = build_reddit_source(load_reddit_settings(), http=client)
                if wiring.reddit is None:
                    wiring.reddit_problem = "blocked"  # REDDIT_SOURCE=off
            except Exception as exc:  # no client, or PRAW refusing its settings: only Reddit is lost (rule 9)
                log.warning("research: no Reddit source could be built (%s)", type(exc).__name__)
                wiring.reddit_problem = "error"
        else:
            wiring.reddit = self.reddit
            if self.reddit is None:
                wiring.reddit_problem = "blocked"
        return wiring

    def _wire_youtube(
        self, wiring: _Wiring, settings: ResearchSettings, client: httpx.Client | None, no_client: bool
    ) -> None:
        """YouTube (US-38) when a key is set. With no key it is simply absent, as Firecrawl is: an extra source."""
        if not isinstance(self.youtube, _Unset):
            wiring.youtube = self.youtube
            return
        if settings.max_youtube_videos == 0:
            return
        key = os.environ.get("YOUTUBE_API_KEY", "").strip() or None
        if key is None:
            return
        if client is None:
            wiring.youtube_problem = "error" if no_client else None  # tests that give Serper and pages leave it out
            return
        cache = ResearchCache(enabled=settings.cache_on)
        wiring.youtube = YouTubeSource(
            client,
            key,
            cache=cache,
            max_videos=settings.max_youtube_videos,
            comments_per_video=settings.youtube_comments_per_video,
            max_tokens=settings.max_source_tokens,
            retry=wiring.retry,
        )


@dataclass
class _Wiring:
    serper: SerperLike | None = None
    pages: PagesLike | None = None
    reddit: RedditSource | None = None
    youtube: YouTubeLike | None = None
    serper_problem: FailureReason | None = None
    pages_problem: FailureReason | None = None
    reddit_problem: FailureReason | None = None
    youtube_problem: FailureReason | None = None
    client: httpx.Client | None = None  # built for this search, so closed after it
    retry: RetryClock | None = None  # the sources' one retry (US-31): told this search's time left once it starts


@dataclass
class _Timing:
    """When each source type started and last finished."""

    clock: Callable[[], float] = monotonic
    started_at: float = field(default_factory=monotonic)
    finished: dict[SourceType, float] = field(default_factory=dict)

    def mark(self, kind: SourceType) -> None:
        self.finished[kind] = self.clock() - self.started_at


class _Job:
    """One search's research. Its callbacks all run in the stage's own thread (FetchRun.wait), so it needs no locks."""

    def __init__(
        self,
        inp: ResearchInput,
        ctx: StageContext,
        settings: ResearchSettings,
        usage: SearchUsage,
        pool: ThreadPoolExecutor,
        wiring: _Wiring,
    ) -> None:
        self.inp = inp
        self.rubric = inp.rubric
        self.settings = settings
        self.usage = usage
        self.wiring = wiring
        self.queries = build_queries(self.rubric, settings.known_uses)
        self.comparison: SearchQuery | None = None
        self.deadline_s = min(settings.deadline_s, max(0.0, ctx.seconds_left - DEADLINE_MARGIN_S))
        self.fetches = FetchRun(pool, self.deadline_s)
        if wiring.pages is not None and hasattr(wiring.pages, "ends"):  # the rendered step goes only before it (D-100)
            wiring.pages.ends = monotonic() + self.deadline_s
        if wiring.retry is not None:  # a retry must fit before this search's deadline (US-31)
            wiring.retry.time_left = self.fetches.time_left
        self.threads = ThreadProgress()
        self.web: dict[str, tuple[int, int, Source]] = {}  # url_key -> (query number, rank in its reply, source)
        self.review: dict[str, tuple[int, int, Source]] = {}
        self.landed_on: dict[str, str] = {}  # url_key of a link read -> url_key of where it redirected
        self.reddit_titles: list[str] = []
        self.pages_queued: dict[str, int] = {}  # domain -> pages queued
        self.kinds_queued: dict[str, int] = {}  # "maker" or "store" -> pages queued (US-38)
        self.reddit_links: list[str] = []  # thread links from search, for one the archive lacks (US-38)
        self.reddit_pages: dict[str, tuple[int, int, Source]] = {}  # threads read through Firecrawl
        self.videos: list[Source] = []  # YouTube's (US-38), in its order of relevance
        self.reader_failures: list[SourceFailure] = []  # readers that failed or were capped, named in the note
        self.reddit_tried: set[str] = set()  # kept apart from links_tried: they never use the review pages' share
        self.first_round_left = 0
        self.reddit_listing_done = False
        self.slot_wait_over = False
        self.held_slot_used = False
        self.unfinished: list[str] = []
        self.problems: dict[SourceType, list[FailureReason]] = {}
        self.page_failures: list[FailureReason] = []
        self.links_tried: set[str] = set()
        self.skipped_sites: set[str] = set()  # sites skipped for 24 hours after they kept failing (US-31)
        self.timing = _Timing()
        self.started = monotonic()
        self.total_seconds = 0.0

    def run(self) -> ResearchResult:
        self._start_reddit()
        self._start_serper()
        self._start_youtube()
        self.fetches.after(self.deadline_s * HELD_SLOT_WAIT_SHARE, self._stop_waiting)
        self.unfinished = self.fetches.wait()
        self.total_seconds = monotonic() - self.started
        for label in self.unfinished:
            self._problem(SourceType(label), "timeout")
        return self._result()

    # --- Reddit ---------------------------------------------------------------------------------

    def _start_reddit(self) -> None:
        reddit = self.wiring.reddit
        if reddit is None:
            self._problem(REDDIT, self.wiring.reddit_problem or "blocked")
            self.reddit_listing_done = True
            return
        budget = CountingBudget(self.usage, self.fetches.time_left)
        query = reddit_query(self.rubric, self.settings.known_uses)

        def find() -> None:
            find_threads(reddit, query, self.rubric.category, budget, self.settings, self.threads)

        def read() -> None:
            read_comments(reddit, budget, self.settings, self.threads, self.fetches.time_left)

        def listing_done(_: object) -> None:
            self.timing.mark(REDDIT)
            self.reddit_listing_done = True
            self._run_held_slot()
            if not self.threads.finished:
                self.fetches.submit(
                    REDDIT.value, read, on_done=lambda _: self._comments_done(), on_error=comments_failed
                )

        def listing_failed(_: Exception) -> None:
            self.timing.mark(REDDIT)
            self._problem(REDDIT, "error")
            self.reddit_listing_done = True
            self._run_held_slot()

        def comments_failed(_: Exception) -> None:
            self.timing.mark(REDDIT)
            self._problem(REDDIT, "error")

        self.fetches.submit(REDDIT.value, find, on_done=listing_done, on_error=listing_failed)

    def _comments_done(self) -> None:
        self.timing.mark(REDDIT)
        if not self.threads.finished:
            self._problem(REDDIT, "timeout")

    # --- YouTube (US-38) ------------------------------------------------------------------------

    def _start_youtube(self) -> None:
        youtube = self.wiring.youtube
        if youtube is None:
            if self.wiring.youtube_problem is not None:
                self._problem(YOUTUBE, self.wiring.youtube_problem)
            return
        query = youtube_query(self.rubric, self.settings.known_uses)

        def done(found: YouTubeResult) -> None:
            self.timing.mark(YOUTUBE)
            self.videos = list(found.sources[: self.settings.max_youtube_videos])
            if found.failure is not None:
                self._problem(YOUTUBE, found.failure.reason)

        def failed(_: Exception) -> None:
            self.timing.mark(YOUTUBE)
            self._problem(YOUTUBE, "error")

        self.fetches.submit(YOUTUBE.value, lambda: youtube.search(query, self.usage), done, failed)

    # --- Serper ---------------------------------------------------------------------------------

    def _start_serper(self) -> None:
        serper = self.wiring.serper
        if serper is None:
            reason = self.wiring.serper_problem or "blocked"
            self._problem(WEB, reason)
            self._problem(REVIEW, reason)
            return
        round_one = first_round(self.queries)
        self.first_round_left = len(round_one)
        for number, query in enumerate(round_one):
            self._search(query, number, is_first_round=True)

    def _search(self, query: SearchQuery, number: int, *, is_first_round: bool) -> None:
        serper = self.wiring.serper
        assert serper is not None  # only called once _start_serper has seen it
        sites = self.settings.review_domains if query.goes_to == "review" else ()

        def done(found: SerperResult) -> None:
            self.timing.mark(WEB)
            self._read_serper(found, number)
            if is_first_round:
                self._first_round_step()
            else:
                self._queue_pages()

        def failed(_: Exception) -> None:
            self.timing.mark(WEB)
            self._problem(WEB, "error")
            if is_first_round:
                self._first_round_step()

        self.fetches.submit(
            WEB.value, lambda: serper.search(query.text, self.rubric.region, self.usage, sites), done, failed
        )

    def _first_round_step(self) -> None:
        self.first_round_left -= 1
        if self.first_round_left == 0 or self.slot_wait_over:  # past halfway, nothing waits for a stuck query
            self._queue_pages()
        self._run_held_slot()

    def _stop_waiting(self) -> None:
        """Half the deadline has gone: read what we have, and stop waiting for whatever is stuck."""
        self.slot_wait_over = True
        self._queue_pages()
        self._run_held_slot()

    def _run_held_slot(self) -> None:
        """Once: when the first round is in, and so is Reddit's listing or the wait for it is over."""
        if self.held_slot_used or self.first_round_left > 0 or self.wiring.serper is None:
            return
        if not self.reddit_listing_done and not self.slot_wait_over:
            return
        self.held_slot_used = True
        if self.fetches.time_left() < self.deadline_s * HELD_SLOT_MIN_SHARE:
            return
        self.comparison = comparison_query(self.inp.known_candidates, self._titles(), self.rubric.category)
        held = self.comparison or held_query(self.queries)
        if held is not None:
            self._search(held, len(self.queries), is_first_round=False)

    def _titles(self) -> list[tuple[str, str]]:
        titles = [(str(s.site), s.title) for _, _, s in (*self.web.values(), *self.review.values())]
        reddit = [title for _, title in self.threads.titles] + self.reddit_titles
        # By its title, so one thread seen by the listing and by two searches is still one source.
        return titles + [(f"reddit:{title.casefold()}", title) for title in reddit]

    def _read_serper(self, found: SerperResult, number: int) -> None:
        if found.failure is not None:
            self._problem(WEB, found.failure.reason)
        self.reddit_titles += found.reddit_titles
        self.reader_failures += found.also_failed
        self.reddit_links += [link for link in found.reddit_links if link not in self.reddit_links]
        for rank, source in enumerate(found.sources):
            url = str(source.url)
            key = url_key(url)
            key = self.landed_on.get(key, key)  # a link we already followed is the page it led to
            place = (number, rank)
            page = self.review.get(key)
            snippet = self.web.get(key)
            if page is not None:
                if place < page[:2]:  # the same order, whichever query answered first
                    self.review[key] = (number, rank, page[2])
            elif snippet is None or place < snippet[:2]:
                self.web[key] = (number, rank, source)

    # --- review pages ---------------------------------------------------------------------------

    def _queue_pages(self) -> None:
        """Best-ranked first, so the caps pick the same pages from the same answers, whichever arrived first."""
        ranked = sorted(self.web.items(), key=lambda pair: (pair[1][0], pair[1][1], pair[0]))
        for _, (_, _, source) in ranked:
            self._queue_page(str(source.url))
        self._queue_reddit_pages()

    def _queue_page(self, url: str) -> None:
        pages = self.wiring.pages
        found = page_kind(url, self.settings)
        key = url_key(url)
        if pages is None or found is None or key in self.links_tried or not self.settings.pages_on:
            return
        skipped = getattr(pages, "skipped_site", None)
        site = skipped(url) if skipped is not None else None
        if site is not None:  # it kept failing: no request, no cap and no thread for it for 24 hours (US-31)
            self.skipped_sites.add(site)
            return
        domain, kind = found
        if len(self.links_tried) >= self.settings.max_review_pages:
            return
        if self.pages_queued.get(domain, 0) >= self.settings.max_pages_per_domain:
            return
        kind_cap = {"maker": self.settings.max_maker_pages, "store": self.settings.max_store_pages}.get(kind)
        if kind_cap is not None and self.kinds_queued.get(kind, 0) >= kind_cap:
            return
        self.pages_queued[domain] = self.pages_queued.get(domain, 0) + 1
        if kind_cap is not None:
            self.kinds_queued[kind] = self.kinds_queued.get(kind, 0) + 1
        self.links_tried.add(key)

        def done(found: PageResult) -> None:
            self.timing.mark(REVIEW)
            self._read_page(url, found)

        def failed(_: Exception) -> None:
            self.timing.mark(REVIEW)
            self.page_failures.append("error")

        self.fetches.submit(REVIEW.value, lambda: pages.fetch(url, self.usage), done, failed)

    def _queue_reddit_pages(self) -> None:
        """A thread search found but the archive didn't return, read through Firecrawl (US-38). Only with a Reddit
        source on, and only once its listing is in: REDDIT_SOURCE=off keeps Reddit off, and the archive's copy wins."""
        pages = self.wiring.pages
        reader = getattr(pages, "read_reddit", None)
        if self.wiring.reddit is None or reader is None or not self.reddit_listing_done or not self.settings.pages_on:
            return
        archived = {thread_id(str(source.url)) for source in self.threads.snapshot()}
        room = self.usage.per_search("firecrawl_pages")  # no more jobs than Firecrawl could ever read in a search
        for rank, link in enumerate(self.reddit_links):
            key = url_key(link)
            tid = thread_id(link)
            if len(self.reddit_tried) >= room:
                return
            if tid is None or tid in archived or key in self.reddit_tried:
                continue
            self.reddit_tried.add(key)
            self._read_reddit_page(reader, link, rank)

    def _read_reddit_page(self, reader: Callable[[str, SearchUsage], PageResult], link: str, rank: int) -> None:
        def done(found: PageResult) -> None:
            self.timing.mark(REDDIT)
            if found.source is not None:
                self.reddit_pages[url_key(link)] = (len(self.queries), rank, found.source)
            self.reader_failures += found.lost_to

        def failed(_: Exception) -> None:
            self.timing.mark(REDDIT)

        self.fetches.submit(REDDIT.value, lambda: reader(link, self.usage), done, failed)

    def _read_page(self, url: str, found: PageResult) -> None:
        self.reader_failures += found.lost_to
        if found.source is None:
            self.page_failures.append(found.reason or "error")
            return
        link = url_key(url)
        final = url_key(str(found.source.url))  # a redirect can land on a page another result links to
        self.landed_on[link] = final
        known = (self.web.pop(link, None), self.web.pop(final, None), self.review.get(final))
        places = [(entry[0], entry[1]) for entry in known if entry is not None]
        number, rank = min(places, default=(len(self.queries), len(self.review)))
        self.review[final] = (number, rank, found.source)

    # --- the result -----------------------------------------------------------------------------

    def _problem(self, kind: SourceType, reason: FailureReason) -> None:
        self.problems.setdefault(kind, []).append(reason)

    def _review_problems(self) -> list[FailureReason]:
        """Review sites failed if pages were tried and none came back, or none could even be looked for."""
        problems = list(self.problems.get(REVIEW, ()))
        if self.review:  # one page failing while others are read is ordinary, but a cap and running out of time are not
            return [*problems, *(reason for reason in self.page_failures if reason == "quota_exhausted")]
        if problems or self.page_failures:
            return [*problems, *self.page_failures]
        if not self.settings.pages_on:
            return ["blocked"]
        if self.skipped_sites:
            return []  # every page found was on a skipped site: that has its own line
        if not self.links_tried and WEB not in self.problems and self.wiring.serper is not None:
            return ["not_found"]
        return self.problems.get(WEB, [])

    def _failures(self) -> list[SourceFailure]:
        """Every different thing that went wrong, by source type. One reason must not hide another."""
        found: dict[SourceType, list[FailureReason]] = {
            REDDIT: [*self.problems.get(REDDIT, ()), *self.threads.failures],
            WEB: self.problems.get(WEB, []),
            REVIEW: self._review_problems(),
            YOUTUBE: self.problems.get(YOUTUBE, []),
        }
        # One line per reader and reason, and Firecrawl as Serper's backup apart from Firecrawl reading pages
        named = {(f.detail.split(":")[0], f.source_type is WEB, f.reason): f for f in self.reader_failures}
        skipped = (
            [SourceFailure(source_type=REVIEW, reason="blocked", detail=skipped_detail(sorted(self.skipped_sites)))]
            if self.skipped_sites
            else []
        )
        return [
            *(
                SourceFailure(source_type=kind, reason=reason)
                for kind in LIVE_TYPES
                for reason in dict.fromkeys(found[kind])
            ),
            *named.values(),
            *skipped,
        ]

    def _ordered(self, found: dict[str, tuple[int, int, Source]], limit: int) -> list[Source]:
        """By query, then rank in its reply, so the same answers give the same order however the threads finished."""
        ranked = sorted(found.items(), key=lambda pair: (pair[1][0], pair[1][1], pair[0]))
        return [source for _, (_, _, source) in ranked[:limit]]

    def _result(self) -> ResearchResult:
        read_through = self._ordered(self.reddit_pages, self.settings.max_reddit_threads)
        threads = [*self.threads.snapshot(), *read_through][: self.settings.max_reddit_threads]
        # Videos with comments and Reddit threads share extraction's Reddit share and budget (both are reddit class),
        # so they take turns: listed after them, the videos would never be read (US-38).
        community = _taking_turns(threads, self.videos[: self.settings.max_youtube_videos])
        sources = (
            community
            + self._ordered(self.web, self.settings.max_web_results)
            + self._ordered(self.review, self.settings.max_review_pages)
        )
        texts = [q.text for q in self.queries]
        if self.comparison is not None:
            texts.append(self.comparison.text)
        capped = [cap_source(source, self.settings.max_source_tokens) for source in sources]
        return ResearchResult(queries=texts, sources=capped, failures=self._failures())

    def report(self, book: UsageBook) -> ResearchReport:
        threads = len(self.threads.snapshot())
        counts = {
            REDDIT: min(threads, self.settings.max_reddit_threads),
            WEB: min(len(self.web), self.settings.max_web_results),
            REVIEW: min(len(self.review), self.settings.max_review_pages),
            YOUTUBE: min(len(self.videos), self.settings.max_youtube_videos),
        }
        seconds = {kind: self.timing.finished.get(kind, 0.0) for kind in LIVE_TYPES}
        return ResearchReport(
            seconds=seconds,
            total_seconds=max(self.total_seconds, *seconds.values()),
            counts=counts,
            used=dict(self.usage.used),
            today=book.today(),
            caps={name: cap.per_day for name, cap in book.caps.items()},
            comparison=self.comparison.text if self.comparison is not None else None,
        )


def _taking_turns(first: Sequence[Source], second: Sequence[Source]) -> list[Source]:
    """One from each in turn, then the rest of whichever is longer: a thread, a video, a thread, a video..."""
    turns: list[Source] = []
    for index in range(max(len(first), len(second))):
        turns += [*first[index : index + 1], *second[index : index + 1]]
    return turns


def _log_report(report: ResearchReport) -> None:
    per_source = ", ".join(f"{kind.value} {report.seconds[kind]:.1f}s ({report.counts[kind]})" for kind in LIVE_TYPES)
    used = ", ".join(f"{name} {count}" for name, count in report.used.items())
    log.info("research: %s; total %.1fs; used %s", per_source, report.total_seconds, used)


def readers_note(tally: dict[str, int]) -> str | None:
    """The coverage note's sentence on the readers that worked (D-100 item 1): "3 hard-to-read pages were read, 2 by
    Jina Reader and 1 by Firecrawl (1 after the page's scripts ran)." None when no reader read a page."""
    jina = tally.get("read_jina", 0)
    rendered = tally.get("read_firecrawl_rendered", 0)
    firecrawl = tally.get("read_firecrawl", 0) + rendered
    if not jina and not firecrawl:
        return None
    parts = [f"{jina} by Jina Reader"] if jina else []
    if firecrawl:
        parts.append(f"{firecrawl} by Firecrawl" + (f" ({rendered} after the page's scripts ran)" if rendered else ""))
    total = jina + firecrawl
    verb = "page was" if total == 1 else "pages were"
    return f"{total} hard-to-read {verb} read, {' and '.join(parts)}."
