"""A finished search reaches a real Postgres through the runner, the API and the CLI (US-52). Marker `db`.

Same rules as test_requests_table.py, which owns the fixture: it skips with a reason without TEST_DATABASE_URL, fails
with REQUIRE_DB_TESTS=1, refuses a Supabase host, and builds a throwaway database with every migration applied in
order. The cases that need no database are in tests/unit/test_result_saving.py and
tests/faults/test_result_save_faults.py, so they also run on Windows.
"""

from __future__ import annotations

import json
import re
import secrets
import time
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.cli import main as cli_main
from app.contracts import SearchRequest, SearchResult, Source, SourceComment, SourceType
from app.contracts import examples as ex
from app.db import DatabaseSettings, PostgresRequestStore
from app.main import create_app
from app.pipeline import DatabaseResultStore, PipelineRunner, default_search_stages
from app.research.reddit.archive import add_comments
from app.research.retention import REDDIT_TEXT_NOT_KEPT, without_reddit_text
from tests.fakes.research import thread, web_source
from tests.integration import test_requests_table as requests_table

pytestmark = pytest.mark.db

database_url = requests_table.database_url  # the same fixture: a fresh database of its own for this file

QUERY = "best laptop for coding under 70k"


def new_session() -> str:
    return "sess_" + secrets.token_hex(12)  # the format new_session_id() makes (D-26)


def request(session: str) -> SearchRequest:
    return SearchRequest(session_id=session, raw_query=ex.QUERY, rubric=ex.rubric())


def run_search(store: PostgresRequestStore, session: str) -> SearchResult:
    return PipelineRunner(default_search_stages(), DatabaseResultStore(store)).run(request(session))


def stored_results(url: str, session: str) -> list[dict[str, Any]]:
    with psycopg.connect(url) as conn:  # a separate connection sees only what was committed
        rows = conn.execute("select result from public.searches where session_id = %s", (session,)).fetchall()
    return [row[0] for row in rows]


@pytest.fixture
def store(database_url: str) -> Iterator[PostgresRequestStore]:
    built = PostgresRequestStore(DatabaseSettings(url=database_url, timeout_s=2.0))
    yield built
    built.close()


def test_database_on_gives_saved_true_and_one_row_equal_to_the_response_with_no_reddit_text(
    store: PostgresRequestStore, database_url: str
) -> None:
    session = new_session()
    result = run_search(store, session)
    assert result.saved is True
    [stored] = stored_results(database_url, session)
    # The one difference from the response: Reddit data may be kept at most 24 hours, and a row stays (D-53).
    assert stored == without_reddit_text(result.model_dump(mode="json"))
    assert stored["saved"] is True


def test_the_api_stores_what_it_answers_with_no_reddit_text(
    store: PostgresRequestStore, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.db.default_request_store", lambda: store)
    session = new_session()
    response = TestClient(create_app({})).post("/api/search", json=request(session).model_dump(mode="json"))
    assert response.status_code == 200
    body = response.json()
    assert body["saved"] is True
    [stored] = stored_results(database_url, session)
    assert SearchResult.model_validate(stored) == SearchResult.model_validate(without_reddit_text(body))


def test_the_cli_stores_the_request_and_the_search_under_one_session(
    store: PostgresRequestStore, database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("app.db.default_request_store", lambda: store)
    assert cli_main([QUERY]) == 0
    out = capsys.readouterr().out
    found = re.search(r"Saved: yes \(session (sess_\w+)\)", out)
    assert found is not None
    session = found.group(1)
    [stored] = stored_results(database_url, session)
    assert stored["request"]["session_id"] == session
    assert stored["saved"] is True
    assert "This search could not be saved." not in out
    with psycopg.connect(database_url) as conn:
        requests = conn.execute("select count(*) from public.requests where session_id = %s", (session,)).fetchone()
    assert requests == (1,)


def test_a_failed_insert_gives_saved_false_and_no_row(store: PostgresRequestStore, database_url: str) -> None:
    session = new_session()
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute("alter table public.searches rename to searches_hidden")
        try:
            result = run_search(store, session)
        finally:
            admin.execute("alter table public.searches_hidden rename to searches")
    assert result.saved is False
    assert result.decision is not None
    assert stored_results(database_url, session) == []


@pytest.mark.timing
def test_a_locked_table_gives_saved_false_in_time_and_no_row_lands_later(database_url: str) -> None:
    timeout_s = 0.5
    built = PostgresRequestStore(DatabaseSettings(url=database_url, timeout_s=timeout_s, save_timeout_s=timeout_s))
    session = new_session()
    try:
        built._get_save_pool().wait(timeout=5)  # warm the saves' pool, so the time below is the run and save
        with psycopg.connect(database_url) as blocker:
            blocker.execute("lock table public.searches in access exclusive mode")
            start = time.monotonic()
            store = DatabaseResultStore(built, time_limit_s=timeout_s)
            result = PipelineRunner(default_search_stages(), store).run(request(session))
            assert time.monotonic() - start < timeout_s + 1.0
            blocker.rollback()  # the insert may now go through: it must still not commit
        built._save_workers.shutdown(wait=True)  # let the worker finish, so the rows below are final
    finally:
        built.close()
    assert result.saved is False
    assert stored_results(database_url, session) == []


def test_with_the_breaker_open_the_result_is_unsaved_and_nothing_reaches_the_table(
    store: PostgresRequestStore, database_url: str
) -> None:
    session = new_session()
    for _ in range(3):
        store.breaker.record_failure()
    assert run_search(store, session).saved is False
    assert store._pool is None
    assert stored_results(database_url, session) == []


# --- D-53: what the row really holds, read back with a separate connection --------------------------------------

REDDIT_WORDS = ("A made-up thread title", "A made-up post body.", "Comment one.", "Comment two.", "Comment three.")


def _thread_with_words() -> Source:
    source = thread("abc123", REDDIT_WORDS[0], upvotes=7, comment_count=3, text=REDDIT_WORDS[1], author_digest="b" * 64)
    return add_comments(
        source,
        (
            SourceComment(id="m1", depth=1, upvotes=3, text=REDDIT_WORDS[2], author_hash="a" * 64),
            SourceComment(id="m2", parent_id="m1", depth=2, upvotes=2, text=REDDIT_WORDS[3]),
            SourceComment(id="m3", parent_id="m2", depth=3, upvotes=1, text=REDDIT_WORDS[4]),
        ),
    )


def _on_sources(sources: list[Source]) -> dict[str, Any]:
    """The example result, moved onto these sources. Its citations (1.7.0) must name the result's own sources, so they
    move too: a claim the example took from Reddit to the Reddit source, any other to the first web page."""
    data = ex.search_result().model_dump()
    was_reddit = {s.id for s in ex.sources() if s.type is SourceType.REDDIT}
    reddit = next((s.id for s in sources if s.type is SourceType.REDDIT), sources[0].id)
    web = next((s.id for s in sources if s.type is not SourceType.REDDIT), reddit)
    data["citations"] = [{**c, "source_id": reddit if c["source_id"] in was_reddit else web} for c in data["citations"]]
    return {**data, "sources": sources}


def _saved_with(store: PostgresRequestStore, url: str, sources: list[Source]) -> dict[str, Any]:
    session = new_session()
    result = SearchResult.model_validate({**_on_sources(sources), "request": request(session)})
    assert DatabaseResultStore(store).save(result)
    [row] = stored_results(url, session)
    return row


def test_a_saved_row_read_back_holds_no_reddit_text(database_url: str, store: PostgresRequestStore) -> None:
    row = _saved_with(store, database_url, [_thread_with_words()])
    text = json.dumps(row)
    for words in REDDIT_WORDS:
        assert words not in text
    for author in ("a" * 64, "b" * 64):
        assert author not in text
    assert row["citations"] and all(c["quote"] is None for c in row["citations"])  # every quote here was Reddit's
    assert SearchResult.model_validate(row).sources[0].type is SourceType.REDDIT  # and it still reads back


def test_a_saved_row_read_back_keeps_web_text_and_reddit_links(database_url: str, store: PostgresRequestStore) -> None:
    page = web_source("https://web.example/a", "A web title", "Web text.")
    row = _saved_with(store, database_url, [_thread_with_words(), page])
    reddit, web = row["sources"]
    assert (reddit["url"], reddit["upvotes"], reddit["comment_count"]) == (
        "https://www.reddit.com/r/laptops/comments/abc123/",
        7,
        3,
    )
    assert reddit["fetched_at"]
    assert reddit["type"] == "reddit"
    assert [c["text"] for c in reddit["comments"]] == [REDDIT_TEXT_NOT_KEPT] * 3
    assert [c["upvotes"] for c in reddit["comments"]] == [3, 2, 1]
    assert (web["title"], web["text"]) == ("A web title", "Web text.")
    quotes: dict[str, list[str | None]] = {c["source_id"]: [] for c in row["citations"]}
    for citation in row["citations"]:
        quotes[citation["source_id"]].append(citation["quote"])
    assert quotes[reddit["id"]] and all(q is None for q in quotes[reddit["id"]])  # D-53: Reddit's quotes are dropped
    assert quotes[web["id"]] and all(q for q in quotes[web["id"]])  # a web page's quotes are kept
    assert SearchResult.model_validate(row).citations  # and the row still reads back
