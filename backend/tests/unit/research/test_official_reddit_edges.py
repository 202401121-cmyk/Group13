"""The official Reddit source at its edges (US-12, build rule 9; US-32 R3): nothing to search for, ids that are not
threads, a second read served from the cache, PRAW failing while comments are read, a breaker that is open, objects
PRAW hands back in a shape that can't be read, and the real clock. Reddit's API is never called: a fake PRAW client.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.db.breaker import CircuitBreaker
from app.research.reddit import OfficialRedditSource, RequestBudget
from app.research.reddit.cache import RedditCache
from app.research.reddit.official import raw_comment, raw_post
from tests.fakes.reddit import NOW, Clock
from tests.fakes.research import thread, web_source
from tests.unit.research.test_official_reddit import FakeComments, FakeReddit, comment, submission

THREAD = "1abcaaa"


def _source(reddit: FakeReddit, breaker: CircuitBreaker | None = None) -> OfficialRedditSource:
    return OfficialRedditSource(
        reddit,
        salt="test-salt",
        cache=RedditCache(folder=None, now=lambda: NOW),
        breaker=breaker or CircuitBreaker(3, 600, clock=Clock()),
        now=lambda: NOW,
    )


def _with_comments(*comments: Any) -> FakeReddit:
    return FakeReddit(thread=submission(THREAD, "Laptop for coding?", comments=FakeComments(list(comments))))


@pytest.mark.parametrize(("query", "subreddits"), [("   ", ["SuggestALaptop"]), ("coding", ["not a subreddit!"])])
def test_with_no_words_or_no_valid_subreddit_nothing_is_searched(query: str, subreddits: list[str]) -> None:
    reddit = FakeReddit()
    found = _source(reddit).search_threads(query, subreddits)
    assert found.failure is not None and found.failure.reason == "not_found"
    assert reddit.searches == []


def test_an_id_that_is_not_a_thread_is_never_asked_for() -> None:
    reddit = FakeReddit(error=AssertionError("must not be called"))
    found = _source(reddit).get_comments("not an id!")
    assert found.failure is not None and found.failure.detail == "not a Reddit thread id"
    other = _source(reddit).with_comments(web_source("https://reviews.example/nova-book-14"))
    assert other.failure is not None and other.failure.detail == "not a Reddit thread"


def test_a_second_read_of_a_threads_comments_is_served_from_the_cache() -> None:
    reddit = _with_comments(comment("c1", f"t3_{THREAD}", "Great keyboard for coding."))
    source = _source(reddit)
    first = source.get_comments(THREAD)
    reddit.error = AssertionError("a cached answer sends nothing")
    again = source.get_comments(THREAD)
    assert [s.text for s in again.sources] == [s.text for s in first.sources] == ["Great keyboard for coding."]
    assert again.origin == "official"


def test_praw_failing_while_comments_are_read_is_named_and_counted_by_the_breaker() -> None:
    breaker = CircuitBreaker(1, 600, clock=Clock())
    reddit = FakeReddit(error=TimeoutError("made up"))
    source = _source(reddit, breaker)
    found = source.get_comments(THREAD)
    assert found.failure is not None and found.failure.reason == "timeout"
    assert not breaker.allow()  # one failure opens this breaker
    paused = source.with_comments(thread(THREAD, subreddit="SuggestALaptop"))
    assert paused.failure is not None and paused.failure.detail == "Reddit API is paused after repeated failures"


def test_praw_failing_while_a_threads_comments_are_added_is_named_and_counted() -> None:
    breaker = CircuitBreaker(1, 600, clock=Clock())
    source = _source(FakeReddit(error=ConnectionError("made up")), breaker)
    found = source.with_comments(thread(THREAD, subreddit="SuggestALaptop"))
    assert found.failure is not None and found.failure.detail == "Reddit API: ConnectionError"
    assert not breaker.allow()


def test_with_no_request_left_a_threads_comments_are_not_asked_for() -> None:
    reddit = FakeReddit(error=AssertionError("must not be called"))
    budget = RequestBudget(1)
    budget.take()
    found = _source(reddit).with_comments(thread(THREAD, subreddit="SuggestALaptop"), budget=budget)
    assert found.failure is not None and found.failure.reason == "quota_exhausted"


def test_objects_praw_hands_back_in_a_shape_that_cannot_be_read_are_skipped() -> None:
    assert raw_post(submission(THREAD, "Laptop?", created_utc="yesterday")) is None
    odd = SimpleNamespace(id="c1", parent_id=f"t3_{THREAD}", body="Fine.", author=None, created_utc="last week")
    assert raw_comment(odd, THREAD, "SuggestALaptop") is None
    reddit = _with_comments(odd, comment("c2", f"t3_{THREAD}", "Battery lasts all day."))
    found = _source(reddit).get_comments(THREAD)
    assert [s.text for s in found.sources] == ["Battery lasts all day."]


def test_without_a_clock_given_sources_carry_the_real_time() -> None:
    reddit = FakeReddit(posts=[submission(THREAD, "Laptop for coding?", selftext="Python and Docker.")])
    source = OfficialRedditSource(reddit, cache=RedditCache(folder=None), breaker=CircuitBreaker(3, 600, clock=Clock()))
    before = datetime.now(UTC)
    (found,) = source.search_threads("laptop for coding", ["SuggestALaptop"]).sources
    assert before <= found.fetched_at <= datetime.now(UTC)
