"""The research and Reddit caches when their files go wrong (US-12, US-32 R3): a folder that can't be written, a file
that can't be read or is from another format, a time with no zone. Each is ignored or logged, never a crash, and a
switched-off cache keeps nothing. Every folder is the test's own; nothing touches backend/.cache.
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from pathlib import Path

import pytest

from app.research.cache import REDDIT_PAGES, ROBOTS, ResearchCache
from app.research.reddit.cache import RedditCache, delete_expired
from tests.fakes.reddit import NOW
from tests.fakes.research import thread

PAGE_KEY = ("reddit_page", "https://www.reddit.com/r/laptops/comments/abc123/made_up/")
ROBOTS_KEY = ("robots", "reviews.example")


def _only_file(folder: Path) -> Path:
    (path,) = folder.glob("*.json")
    return path


def test_a_switched_off_cache_keeps_no_reddit_page(tmp_path: Path) -> None:
    ResearchCache(tmp_path, enabled=False, now=lambda: NOW).put_reddit_pages(PAGE_KEY, [thread("abc123")])
    assert not (tmp_path / REDDIT_PAGES).exists() or list((tmp_path / REDDIT_PAGES).iterdir()) == []
    assert ResearchCache(tmp_path, now=lambda: NOW).get_reddit_pages(PAGE_KEY) is None


def test_text_that_cannot_be_written_is_still_served_from_memory_and_the_failure_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / ROBOTS).write_text("a file where the folder should be", encoding="utf-8")
    cache = ResearchCache(tmp_path, now=lambda: NOW)
    with caplog.at_level(logging.WARNING, logger="app.research.cache"):
        cache.put_text(ROBOTS_KEY, "User-agent: *\nDisallow: /cart")
    assert "research cache: could not save (FileExistsError); carrying on" in caplog.text
    assert cache.get_text(ROBOTS_KEY) == "User-agent: *\nDisallow: /cart"
    assert ResearchCache(tmp_path, now=lambda: NOW).get_text(ROBOTS_KEY) is None  # nothing reached the disk


@pytest.mark.parametrize(
    ("body", "logged"),
    [
        ("not json at all", True),
        (json.dumps({"text": "no time"}), True),  # KeyError
        (json.dumps({"saved_at": "2026-11-17T09:00:00", "text": "a time with no zone"}), False),
        (json.dumps({"saved_at": NOW.isoformat(), "text": ["not", "text"]}), False),
    ],
)
def test_a_text_file_that_cannot_be_trusted_is_ignored(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, body: str, logged: bool
) -> None:
    ResearchCache(tmp_path, now=lambda: NOW).put_text(ROBOTS_KEY, "User-agent: *")
    _only_file(tmp_path / ROBOTS).write_text(body, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="app.research.cache"):
        assert ResearchCache(tmp_path, now=lambda: NOW).get_text(ROBOTS_KEY) is None
    assert ("research cache: ignoring an unreadable file" in caplog.text) is logged


def test_a_reddit_answer_that_cannot_be_written_is_still_served_from_memory(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "reddit"
    blocked.write_text("a file where the folder should be", encoding="utf-8")
    cache = RedditCache(folder=blocked, ttl=timedelta(hours=1), now=lambda: NOW)
    source = thread("abc123")
    with caplog.at_level(logging.WARNING, logger="app.research.reddit.cache"):
        cache.put(("arctic_shift", "listing", "laptops"), [source])
    assert "reddit cache: could not save an answer (FileExistsError); carrying on" in caplog.text
    assert cache.get(("arctic_shift", "listing", "laptops")) == (source,)


@pytest.mark.parametrize("change", [{"format": 2}, {"saved_at": "2026-11-17T09:00:00"}])
def test_a_reddit_file_of_another_format_or_with_no_time_zone_is_not_served(
    tmp_path: Path, change: dict[str, object]
) -> None:
    key = ("arctic_shift", "listing", "laptops")
    RedditCache(folder=tmp_path, ttl=timedelta(hours=1), now=lambda: NOW).put(key, [thread("abc123")])
    path = _only_file(tmp_path)
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **change}), encoding="utf-8")
    assert RedditCache(folder=tmp_path, ttl=timedelta(days=3650), now=lambda: NOW).get(key) is None


class _UnreadableFolder:
    """A folder whose listing fails, as a network drive's can."""

    def glob(self, pattern: str) -> list[Path]:
        raise PermissionError("made-up: no listing")


def test_a_folder_that_cannot_be_listed_is_skipped_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.research.reddit.cache"):
        delete_expired(_UnreadableFolder(), timedelta(hours=1), lambda: NOW)  # type: ignore[arg-type]
    assert "cache: could not read a folder (PermissionError); carrying on" in caplog.text
