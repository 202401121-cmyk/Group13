"""YouTube's odd replies (US-38, US-32 R3): items that are not videos, comments with no usable text, a description
too long for any source, and calls that fail before any reply. Each is passed over or named, never a crash. Every
video, channel and comment here is made up; nothing is ever called.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.contracts.research import MAX_SOURCE_CHARS
from app.llm.retry import RetryClock
from app.research.cache import ResearchCache
from app.research.youtube import COMMENTS_HEADING, YouTubeSource
from tests.unit.research.test_youtube import KEY, NOW, QUERY, Tube, source_of, usage

A, B, C, D, E = (f"vid0000000{n}x" for n in range(1, 6))


def _search(*items: Any) -> httpx.Response:
    return httpx.Response(200, json={"items": list(items)})


def _hit(video_id: Any) -> dict[str, Any]:
    return {"id": {"kind": "youtube#video", "videoId": video_id}}


def _comment(snippet: Any) -> dict[str, Any]:
    return {"snippet": {"topLevelComment": {"snippet": snippet}}}


def _video_params(tube: Tube) -> list[str]:
    return [r.url.params["id"] for r in tube.requests if r.url.path.endswith("/videos")]


def test_search_items_that_are_not_usable_video_ids_are_passed_over(tmp_path: Path) -> None:
    search = _search(
        _hit(A), _hit(A), _hit("has spaces in it"), _hit(42), "not an item", {"id": "not a dict"}, _hit(B), _hit(C)
    )
    tube = Tube([A, B, C], search=search)
    found = source_of(tube, tmp_path).search(QUERY, usage())
    assert _video_params(tube) == [f"{A},{B},{C}"]  # each id once, and only ids YouTube could have given
    assert [str(s.url).rsplit("=", 1)[-1] for s in found.sources] == [A, B, C]


def test_video_items_without_an_id_snippet_or_title_are_left_out_and_odd_dates_are_unknown(tmp_path: Path) -> None:
    videos = httpx.Response(
        200,
        json={
            "items": [
                "not a video",
                {"id": 7, "snippet": {"title": "An id that is not text"}},
                {"id": A, "snippet": "not a snippet"},
                {"id": B, "snippet": {"title": ""}},
                {"id": C, "snippet": {"title": 42}},
                {"id": D, "snippet": {"title": "Nova Buds review", "publishedAt": 20261001}},
                {
                    "id": E,
                    "snippet": {
                        "title": "Nova Buds long test",
                        "channelTitle": "A Made-up Channel",
                        "publishedAt": "next tuesday",
                    },
                },
            ]
        },
    )
    tube = Tube([A, B, C, D, E], videos=videos)
    found = source_of(tube, tmp_path).search(QUERY, usage())
    assert found.failure is None
    assert [s.title for s in found.sources] == ["Nova Buds review", "Nova Buds long test"]
    plain, with_channel = found.sources
    assert plain.published_at is None and with_channel.published_at is None  # a number or words: no date is made up
    assert plain.text.startswith("Nova Buds review\n\n" + COMMENTS_HEADING)  # no channel line, no description
    assert "Video from the channel A Made-up Channel." in with_channel.text


def test_when_no_video_item_is_usable_the_search_says_none_was_found(tmp_path: Path) -> None:
    videos = httpx.Response(200, json={"items": ["junk", {"id": A, "snippet": {"title": None}}]})
    tube = Tube([A], videos=videos)
    found = source_of(tube, tmp_path).search(QUERY, usage())
    assert found.sources == ()
    assert found.failure is not None and found.failure.reason == "not_found"
    assert found.failure.detail == "YouTube: no video found"
    assert tube.paths() == ["search", "videos"]  # no comments are asked for when there is no video


def test_only_a_comments_own_words_are_read_and_display_text_stands_in_for_missing_original(tmp_path: Path) -> None:
    replies = httpx.Response(
        200,
        json={
            "items": [
                {"snippet": {}},  # no topLevelComment
                "not a comment",
                _comment("not a snippet"),
                _comment({"textOriginal": None, "textDisplay": 5}),
                _comment({"textOriginal": None, "textDisplay": "The case feels cheap but they sound fine."}),
            ]
        },
    )
    tube = Tube([A], comments={A: replies})
    (source,) = source_of(tube, tmp_path).search(QUERY, usage()).sources
    assert source.text.endswith(f"{COMMENTS_HEADING}\n\nThe case feels cheap but they sound fine.")


def test_a_comment_too_long_for_the_source_is_skipped_and_a_shorter_one_after_it_still_fits(tmp_path: Path) -> None:
    long_one = "Very long. " * 400
    tube = Tube([A], comments={A: [long_one, "Short and kept."]})
    client = httpx.Client(transport=httpx.MockTransport(tube.handle))
    cache = ResearchCache(tmp_path / "cache", now=lambda: NOW)
    source = YouTubeSource(
        client, KEY, cache=cache, max_tokens=300, now=lambda: NOW, retry=RetryClock(sleep=lambda _: None)
    )
    (found,) = source.search(QUERY, usage()).sources
    assert "Short and kept." in found.text and "Very long." not in found.text


def test_a_video_whose_description_cannot_fit_any_source_is_skipped_and_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    huge = "Battery and fit notes. " * (MAX_SOURCE_CHARS // 10)
    videos = httpx.Response(
        200,
        json={
            "items": [
                {"id": A, "snippet": {"title": "Too much to say", "description": huge}},
                {"id": B, "snippet": {"title": "Nova Buds review", "description": "Short."}},
            ]
        },
    )
    tube = Tube([A, B], videos=videos, comments={A: [], B: []})
    client = httpx.Client(transport=httpx.MockTransport(tube.handle))
    cache = ResearchCache(tmp_path / "cache", now=lambda: NOW)
    # A cap far above the contract's: only the contract's own limit on text stops the first video.
    source = YouTubeSource(
        client, KEY, cache=cache, max_tokens=10_000_000, now=lambda: NOW, retry=RetryClock(sleep=lambda _: None)
    )
    with caplog.at_level(logging.INFO, logger="app.research.youtube"):
        found = source.search(QUERY, usage())
    assert [s.title for s in found.sources] == ["Nova Buds review"]
    assert found.failure is None
    assert "a YouTube video could not be made a source" in caplog.text


def test_a_call_that_fails_before_any_reply_is_an_error_named_by_its_type(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("made-up refusal", request=request)

    client = httpx.Client(transport=httpx.MockTransport(refuse))
    cache = ResearchCache(tmp_path / "cache", now=lambda: NOW)
    source = YouTubeSource(client, KEY, cache=cache, now=lambda: NOW, retry=RetryClock(sleep=lambda _: None))
    found = source.search(QUERY, usage())
    assert found.failure is not None and found.failure.reason == "error"
    assert found.failure.detail == "YouTube search: request failed (ConnectError)"


def test_a_reply_that_is_json_but_not_an_object_is_an_error(tmp_path: Path) -> None:
    tube = Tube([A], search=httpx.Response(200, json=["not", "an", "object"]))
    found = source_of(tube, tmp_path).search(QUERY, usage())
    assert found.failure is not None and found.failure.reason == "error"
    assert found.failure.detail == "YouTube search: the reply was not an object"
    assert tube.paths() == ["search"]


def test_without_a_clock_given_a_source_is_stamped_with_the_real_utc_time(tmp_path: Path) -> None:
    tube = Tube([A])
    client = httpx.Client(transport=httpx.MockTransport(tube.handle))
    cache = ResearchCache(tmp_path / "cache", now=lambda: NOW)
    source = YouTubeSource(client, KEY, cache=cache, retry=RetryClock(sleep=lambda _: None))
    before = datetime.now(UTC)
    (found,) = source.search(QUERY, usage()).sources
    assert before <= found.fetched_at <= datetime.now(UTC)
    assert found.fetched_at.tzinfo is not None
