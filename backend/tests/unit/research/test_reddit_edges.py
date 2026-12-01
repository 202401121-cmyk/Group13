"""Reddit's small parts at their edges (US-12, US-31, US-32 R3): items that are not objects, an install with no
package metadata, a settings value with an empty part, a subreddit list that names one subreddit twice or can't be read,
an item the contract refuses, and an archive whose rate-limit headers or budget leave no room for the retry.
Every subreddit, thread and archive address here is made up or the project's own config; nothing is ever called.
"""

from __future__ import annotations

import logging
import random
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import httpx
import pytest

from app.db.breaker import CircuitBreaker
from app.research.reddit import settings as reddit_settings
from app.research.reddit.base import IntervalLimiter, RequestBudget, make_source
from app.research.reddit.http import ArchiveHttp, reset_wait
from app.research.reddit.parsing import RawPost, parse_items
from app.research.reddit.subreddits import SubredditConfig, SubredditConfigError, load_subreddits
from tests.fakes.reddit import NOW, Clock

BASE = "https://archive.example"


def test_items_that_are_not_objects_are_dropped_and_the_rest_kept() -> None:
    items = ["a string", 7, None, ["a", "list"], {"id": "abc123", "subreddit": "laptops", "title": "Nova Book 14?"}]
    (post,) = parse_items(items, RawPost)
    assert (post.id, post.subreddit, post.title) == ("abc123", "laptops", "Nova Book 14?")


def test_without_package_metadata_the_user_agent_still_names_a_version(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> str:
        raise PackageNotFoundError(name)

    monkeypatch.setattr(reddit_settings, "version", missing)
    assert reddit_settings.app_version() == "0.1.0"
    assert reddit_settings.archive_user_agent().startswith("ShopSense/0.1.0 (IT314 student project; +https://")


def test_an_empty_part_of_reddit_archives_is_skipped_without_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.research.reddit.settings"):
        found = reddit_settings.load_reddit_settings(
            {"REDDIT_ARCHIVES": "pullpush, ,,arctic_shift", "REDDIT_USER_SALT": "s"}
        )
    assert found.archives == ("pullpush", "arctic_shift")
    assert "unknown archive" not in caplog.text


def test_a_subreddit_a_category_and_its_shared_group_both_name_is_searched_once() -> None:
    data = load_subreddits().model_dump()
    data["categories"]["laptop"] = {"subreddits": ["SuggestALaptop", "indiatech"], "relevance": {}, "family": None}
    config = SubredditConfig.model_validate(data)
    # IndiaTech is shared by the computing family too: written in another case, it is still one subreddit.
    assert config.for_category("laptop") == ["SuggestALaptop", "indiatech", "IndianGaming"]


def test_a_subreddit_list_that_cannot_be_read_is_refused_with_the_reason(tmp_path: Path) -> None:
    missing = tmp_path / "no_such_list.yaml"
    with pytest.raises(SubredditConfigError, match="cannot read"):
        load_subreddits(missing)


def test_an_item_the_contract_refuses_is_skipped_never_raised() -> None:
    made = make_source(
        origin="arctic_shift",
        subreddit="laptops",
        thread_id="abc123",
        title="Nova Book 14 for coding?",
        text="Is the Nova Book 14 good for coding?",
        published_at=NOW,
        author_digest="x" * 129,  # longer than any salted hash the contract allows
        fetched_at=NOW,
    )
    assert made is None


def _archive(
    answer: httpx.Response | None = None, clock: Clock | None = None
) -> tuple[ArchiveHttp, list[httpx.Request]]:
    sent: list[httpx.Request] = []
    clock = clock or Clock()

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return answer if answer is not None else httpx.Response(200, json={"data": []})

    http = ArchiveHttp(
        "Arctic Shift",
        BASE,
        httpx.Client(transport=httpx.MockTransport(handle)),
        IntervalLimiter(0.0, clock=clock, sleep=clock.sleep),
        CircuitBreaker(3, 600, clock=clock),
        sleep=clock.sleep,
        rng=random.Random(7),
    )
    return http, sent


class _TakenMeanwhile(RequestBudget):
    """One request left when asked, but another thread of the search takes it before this one can."""

    def take(self) -> bool:
        return False


def test_a_request_whose_last_unit_is_taken_meanwhile_is_not_sent_and_counts_as_no_failure() -> None:
    """Bug found (S6-4 R3): this was reported as rate limited and counted against the archive's breaker, shared by
    every search, though nothing was sent. It is the search's budget running out, as an empty budget reports it."""
    http, sent = _archive()
    for _ in range(3):  # three such races: before the fix, the breaker (3 failures) paused the archive for 600 s
        found = http.get("/api/posts/search", {"subreddit": "laptops"}, _TakenMeanwhile(1))
        assert found.failure is not None and found.failure.reason == "quota_exhausted"
        assert found.failure.detail == "Arctic Shift: this search's Reddit requests are used up"
    assert sent == []
    assert http.breaker.allow()  # the archive is not paused: it never failed


class _NoTimeLeft(RequestBudget):
    def time_left(self) -> float:
        return 1.0  # too little for a second request of REQUEST_TIMEOUT_S


def test_a_server_error_with_no_time_left_for_the_retry_is_returned_at_once() -> None:
    clock = Clock()
    http, sent = _archive(httpx.Response(503), clock)
    budget = _NoTimeLeft(5)
    found = http.get("/api/posts/search", {"subreddit": "laptops"}, budget)
    assert len(sent) == 1 and budget.used == 1 and clock.slept == []  # no retry, no wait
    assert found.failure is not None and found.failure.detail == "Arctic Shift: HTTP 503"


@pytest.mark.parametrize(
    ("headers", "wait"),
    [
        ({"x-ratelimit-reset": "soon", "retry-after": "4"}, 4.0),  # not a number: Retry-After decides
        ({"x-ratelimit-reset": "-3", "retry-after": "6"}, 6.0),  # a negative wait: Retry-After decides
        ({"x-ratelimit-reset": "soon"}, None),  # neither says how long
        ({"x-ratelimit-reset": "2.5", "retry-after": "9"}, 2.5),
    ],
)
def test_an_unusable_reset_header_falls_back_to_retry_after(headers: dict[str, str], wait: float | None) -> None:
    assert reset_wait(httpx.Headers(headers)) == wait
