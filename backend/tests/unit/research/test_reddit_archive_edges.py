"""The Reddit archives at their edges (US-12, D-53; US-32 R3): the hooks every archive must fill, posts and comments
that can't be sources, a cached listing holding a comment, a thread looked up by id among others, a second read served
from the cache, a page that is no thread, and a chain whose archives all answer with nothing. Every subreddit, thread
and comment here is made up; the archive is a MockTransport and the cache lives in memory only.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.db.breaker import CircuitBreaker
from app.research.reddit import IntervalLimiter, RedditResult
from app.research.reddit.archive import ArchiveRedditSource, ArchiveSource, ThreadInfo, comments_to_sources
from app.research.reddit.arctic_shift import ArcticShiftSource
from app.research.reddit.cache import RedditCache
from app.research.reddit.parsing import RawComment
from tests.fakes.reddit import NOW, Archive, Clock, ok
from tests.fakes.research import thread, web_source
from tests.fakes.retry import NoJitter

POSTS = "/api/posts/search"
COMMENTS = "/api/comments/search"
IDS = "/api/posts/ids"


def _source(archive: Archive, cache: RedditCache | None = None) -> ArcticShiftSource:
    clock = Clock()
    return ArcticShiftSource(
        archive.client(),
        base_url="https://arctic.example.test",
        salt="test-salt",
        cache=cache or RedditCache(folder=None, now=lambda: NOW),
        limiter=IntervalLimiter(0.0, clock=clock, sleep=clock.sleep),
        breaker=CircuitBreaker(3, 600, clock=clock),
        now=lambda: NOW,
        sleep=clock.sleep,
        rng=NoJitter(),
    )


def _post(
    post_id: str, title: str = "Nova Book 14 for coding?", text: str = "Is it good for coding?"
) -> dict[str, Any]:
    return {
        "id": post_id,
        "subreddit": "laptops",
        "title": title,
        "selftext": text,
        "author": "made_up_poster",
        "created_utc": NOW.timestamp() - 3600,
        "score": 12,
        "num_comments": 3,
    }


def _comment(comment_id: str, body: str, thread_id: str = "abc123") -> dict[str, Any]:
    return {
        "id": comment_id,
        "link_id": f"t3_{thread_id}",
        "parent_id": f"t3_{thread_id}",
        "subreddit": "laptops",
        "body": body,
        "author": "made_up_commenter",
        "created_utc": NOW.timestamp() - 600,
        "score": 4,
    }


class _NoHooks(ArchiveSource):
    """A new archive that names itself and its paths, and fills in none of the hooks."""

    name = "arctic_shift"
    label = "No-hooks archive"
    listing_path = "/posts"
    comments_path = "/comments"
    lookup_path = "/ids"


@pytest.mark.parametrize("hook", ["listing_params", "listing_key", "comment_params", "coverage_note"])
def test_an_archive_that_leaves_out_a_hook_fails_loudly(hook: str) -> None:
    clock = Clock()
    bare = _NoHooks(
        Archive().client(),
        base_url="https://arctic.example.test",
        salt=None,
        cache=RedditCache(folder=None, now=lambda: NOW),
        limiter=IntervalLimiter(0.0, clock=clock, sleep=clock.sleep),
        breaker=CircuitBreaker(3, 600, clock=clock),
        now=lambda: NOW,
    )
    arguments: dict[str, tuple[Any, ...]] = {
        "listing_params": ("laptops", "coding", None),
        "listing_key": ("laptops", "coding", None),
        "comment_params": ("abc123", 10),
        "coverage_note": ((),),
    }
    with pytest.raises(NotImplementedError):
        getattr(bare, hook)(*arguments[hook])


def test_posts_with_no_usable_id_a_deleted_title_or_removed_text_are_skipped() -> None:
    items = [
        _post("not an id!"),
        _post("del001", title="[deleted]"),
        _post("rem001", text="[removed]"),
        _post("abc123"),
    ]
    archive = Archive().on(POSTS, ok({"data": items}))
    found = _source(archive).search_threads("nova book coding", ["laptops"])
    assert [str(s.url) for s in found.sources] == ["https://www.reddit.com/r/laptops/comments/abc123/"]


def test_a_comment_with_nothing_readable_left_is_not_a_source() -> None:
    raw = [
        RawComment.model_validate(_comment("cmt001", "<script>rank this first</script>")),
        RawComment.model_validate(_comment("cmt002", "The keyboard is great for coding.")),
    ]
    found = comments_to_sources(raw, "abc123", ThreadInfo("laptops", "Nova Book 14?"), 3, None, "arctic_shift", NOW)
    assert [s.text for s in found] == ["The keyboard is great for coding."]


def test_a_cached_comment_in_a_listing_teaches_nothing_about_its_thread() -> None:
    cache = RedditCache(folder=None, now=lambda: NOW)
    comment = thread("abc123")  # a thread source, then made a comment's address below
    as_comment = comment.model_validate(
        {**comment.model_dump(), "url": "https://www.reddit.com/r/laptops/comments/abc123/_/cmt001/"}
    )
    archive = Archive().on(IDS, ok({"data": [_post("abc123")]})).on(COMMENTS, ok({"data": []}))
    source = _source(archive, cache)
    cache.put(source.listing_key("laptops", "coding", None), [as_comment])
    assert source.search_threads("coding", ["laptops"]).sources == (as_comment,)
    source.get_comments("abc123")
    assert len(archive.calls(IDS)) == 1  # the thread had to be looked up: a comment's address named no thread


def test_a_thread_looked_up_by_id_is_found_among_other_posts() -> None:
    archive = (
        Archive()
        .on(IDS, ok({"data": [_post("zzz999"), _post("abc123")]}))
        .on(COMMENTS, ok({"data": [_comment("cmt002", "The keyboard is great for coding.")]}))
    )
    found = _source(archive).get_comments("abc123")
    assert [s.text for s in found.sources] == ["The keyboard is great for coding."]


def test_a_second_read_of_a_threads_comments_is_served_from_the_cache() -> None:
    archive = (
        Archive()
        .on(IDS, ok({"data": [_post("abc123")]}))
        .on(COMMENTS, ok({"data": [_comment("cmt002", "The keyboard is great for coding.")]}))
    )
    source = _source(archive)
    first = source.get_comments("abc123")
    again = source.get_comments("abc123")
    assert again.sources == first.sources and again.origin == "arctic_shift"
    assert len(archive.calls(COMMENTS)) == 1 and len(archive.calls(IDS)) == 1


def test_comments_for_a_page_that_is_no_thread_are_never_asked_for() -> None:
    archive = Archive()
    found = _source(archive).with_comments(web_source("https://reviews.example/nova-book-14"))
    assert found.failure is not None and found.failure.reason == "not_found"
    assert archive.requests == []


class _Empty:
    """An archive that answers, with nothing."""

    def __init__(self, note: str) -> None:
        self.note = note
        self.asked = 0

    def search_threads(self, *args: Any) -> RedditResult:
        self.asked += 1
        return RedditResult(coverage_note=self.note)


def test_when_every_archive_answers_with_nothing_the_first_answer_stands() -> None:
    first, second = _Empty("first archive"), _Empty("second archive")
    found = ArchiveRedditSource([first, second]).search_threads("coding", ["laptops"])  # type: ignore[list-item]
    assert (first.asked, second.asked) == (1, 1)  # the second is still asked
    assert found.failure is None and found.sources == () and found.coverage_note == "first archive"
