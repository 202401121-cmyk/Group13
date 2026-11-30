"""The Reddit archive smoke script's other paths (scripts/smoke_sources.py), offline: the archives and readers are
fakes or httpx.MockTransport, every key is fake, and .env is never read (the settings come from an empty env)."""

from __future__ import annotations

import io
import runpy
import sys
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import dotenv
import httpx
import pytest

import app.research.client
import app.research.reddit
from app.research.reddit import load_reddit_settings
from scripts import smoke_sources

WHEN = datetime(2026, 11, 1, tzinfo=UTC)


def _thread(n: int, published: datetime | None) -> Any:
    return SimpleNamespace(url=f"https://www.reddit.com/r/laptops/comments/made{n}/", published_at=published)


class _Archive:
    """An archive with scripted answers: what search_threads and get_comments give, and what they were asked."""

    label = "Made-up Archive"

    def __init__(self, found: Any, comments: Any) -> None:
        self.found, self.comments = found, comments
        self.asked: list[tuple[str, Any]] = []

    def search_threads(self, query: str, subreddits: list[str], *, limit: int, budget: Any) -> Any:
        self.asked.append(("search", query))
        budget.used += 1
        return self.found

    def get_comments(self, thread_id: str, *, limit: int, budget: Any) -> Any:
        self.asked.append(("comments", thread_id))
        budget.used += 1
        return self.comments


def test_a_sample_lists_dated_threads_and_reads_the_oldest_comments() -> None:
    threads = [_thread(1, WHEN), _thread(2, None), _thread(3, datetime(2026, 10, 1, tzinfo=UTC))]
    found = SimpleNamespace(sources=threads, failure=None, newest_at=WHEN, coverage_note="made-up note")
    comments = SimpleNamespace(sources=[object(), object()], failure=SimpleNamespace(detail="partly read"))
    archive = _Archive(found, comments)
    lines = smoke_sources.sample(archive, "a made-up laptop request")  # type: ignore[arg-type]
    assert lines[0].startswith("Made-up Archive: 3 threads in ")
    assert lines[0].endswith(", newest 2026-11-01 | made-up note | no failure")
    assert lines[1:3] == [
        "  2026-11-01 https://www.reddit.com/r/laptops/comments/made1/",
        "  2026-10-01 https://www.reddit.com/r/laptops/comments/made3/",
    ]
    assert [a for a in archive.asked if a[0] == "comments"] == [("comments", "made3"), ("comments", "made1")]
    assert "comments of https://www.reddit.com/r/laptops/comments/made3/: 2 in " in lines[3]
    assert lines[3].endswith("(partly read)")
    assert lines[-1] == "  requests used: 3 of 4"


def test_a_failed_sample_says_why_and_has_no_newest_date() -> None:
    found = SimpleNamespace(sources=[], failure=SimpleNamespace(detail="HTTP 522"), newest_at=None, coverage_note=None)
    lines = smoke_sources.sample(_Archive(found, None), "a made-up request")  # type: ignore[arg-type]
    assert "newest" not in lines[0] and lines[0].endswith("| no coverage note | HTTP 522")
    assert lines[1:] == ["  requests used: 1 of 4"]


def test_a_reader_whose_read_raises_is_reported_as_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def read(self, url: str, usage: Any) -> Any:
            raise ValueError("a made-up message that could quote https://made-up.example")

    monkeypatch.setattr(smoke_sources, "JinaReader", Broken)
    lines = smoke_sources.readers(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(599))), {})
    jina = next(line for line in lines if line.startswith("jina"))
    assert jina.split()[1] == "no" and jina.endswith("error: ValueError")
    assert "made-up.example" not in jina


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Settings from an empty env (never .env), and a client whose every archive is down."""
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404)  # not retried: the check never sleeps

    settings = load_reddit_settings(env={})
    monkeypatch.setattr(smoke_sources, "load_reddit_settings", lambda: settings)
    monkeypatch.setattr(
        smoke_sources, "build_research_client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    return seen


def test_main_with_sample_and_readers_prints_both(
    offline: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    loaded: list[bool] = []
    monkeypatch.setattr(smoke_sources, "load_dotenv", lambda: loaded.append(True))
    monkeypatch.setattr(smoke_sources, "sample", lambda source, query: [f"sampled {source.label} for {query}"])
    monkeypatch.setattr(smoke_sources, "readers", lambda http, env: ["readers checked"])
    stream = io.StringIO()  # a plain stream: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    assert smoke_sources.main(["--sample", "a made-up request", "--readers"]) == 0
    out = stream.getvalue()
    assert "sampled Arctic Shift for a made-up request" in out and "sampled PullPush for a made-up request" in out
    assert out.rstrip().endswith("readers checked")
    assert loaded == [True]
    assert {r.url.host for r in offline} == {"arctic-shift.photon-reddit.com", "api.pullpush.io"}  # listings only
    assert {r.url.params["subreddit"] for r in offline} == {"laptops"}


def test_running_the_module_checks_both_archives(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404)  # not retried: the check never sleeps

    settings = load_reddit_settings(env={})
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
    monkeypatch.setattr(app.research.reddit, "load_reddit_settings", lambda: settings)
    monkeypatch.setattr(
        app.research.client, "build_research_client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.smoke_sources"])
    monkeypatch.delitem(sys.modules, "scripts.smoke_sources", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.smoke_sources", run_name="__main__")
    assert stop.value.code == 0
    assert {r.url.host for r in seen} == {"arctic-shift.photon-reddit.com", "api.pullpush.io"}
    assert "Arctic Shift: HTTP 404" in stream.getvalue() and "PullPush: HTTP 404" in stream.getvalue()
