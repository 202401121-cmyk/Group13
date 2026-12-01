"""A site's memory at its edges (US-31, US-32 R3): an address with no host, a cache that fails to read or write, and
the real clock. The memory never stops a search: in doubt a site is tried, and a score that can't be kept is logged.
Every site here is made up; the cache is in memory only.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

import pytest

from app.research.cache import ResearchCache
from app.research.sites import SiteMemory

SITE = "https://www.reviews.example/nova-book-14"


@pytest.mark.parametrize("address", ["", "https://", "   "])
def test_an_address_with_no_host_is_never_skipped_scored_or_remembered(address: str) -> None:
    cache = ResearchCache(folder=None)
    memory = SiteMemory(cache)
    for _ in range(3):
        memory.record(address, "blocked")
    assert memory.skipped(address) is False
    assert memory.score(address) == 0.0
    assert cache._text == {}  # nothing was written for it


class _BrokenCache(ResearchCache):
    """A cache whose every read or write fails, as a damaged disk's would."""

    def __init__(self, *, reads: bool, writes: bool) -> None:
        super().__init__(folder=None)
        self._reads, self._writes = reads, writes

    def get_text(self, key: tuple[str | int, ...]) -> str | None:
        if self._reads:
            raise RuntimeError("made-up: the cache cannot be read")
        return super().get_text(key)

    def put_text(self, key: tuple[str | int, ...], text: str) -> None:
        if self._writes:
            raise OSError("made-up: the cache cannot be written")
        super().put_text(key, text)


def test_a_memory_that_cannot_be_read_lets_the_site_be_tried(caplog: pytest.LogCaptureFixture) -> None:
    memory = SiteMemory(_BrokenCache(reads=True, writes=False))
    with caplog.at_level(logging.WARNING, logger="app.research.sites"):
        assert memory.skipped(SITE) is False
    assert "research: a site's memory could not be read (RuntimeError)" in caplog.text


def test_a_score_that_cannot_be_kept_is_logged_and_the_search_goes_on(caplog: pytest.LogCaptureFixture) -> None:
    memory = SiteMemory(_BrokenCache(reads=False, writes=True))
    with caplog.at_level(logging.WARNING, logger="app.research.sites"):
        memory.record(SITE, "blocked")  # never raises
    assert "research: a site's memory could not be kept (OSError)" in caplog.text
    assert memory.score(SITE) == 0.0


def test_with_no_clock_given_a_site_is_skipped_from_the_real_time_on() -> None:
    cache = ResearchCache(folder=None)
    memory = SiteMemory(cache)
    before = datetime.now(UTC)
    for _ in range(3):
        memory.record(SITE, "blocked")
    assert memory.skipped(SITE) is True
    until = datetime.fromisoformat(json.loads(cache.get_text(("site", "reviews.example")) or "{}")["skip_until"])
    assert until.tzinfo is not None and (until - before).total_seconds() >= 24 * 3600 - 1
