"""Edges of the database layer (D-28, US-15, US-30, US-11, US-52) that need no database: the off store's account
reads, the alias store after shutdown or with its table missing, a search save with no time left or a breaker that
opens between the check and the call, and a URL whose host cannot be read."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from psycopg import errors

import app.db as db
from app.contracts import examples as ex
from app.db import (
    AccountsUnavailable,
    CircuitBreaker,
    DatabaseSettings,
    InMemoryAliasStore,
    InMemoryRequestStore,
    NullAccountStore,
    NullRequestStore,
    PostgresAliasStore,
    PostgresRequestStore,
    describe_host,
)
from app.db.accounts import saved_search_row
from tests.unit.db.test_search_saving import closed_port

FAKE_PASSWORD = "not-a-real-password"  # a made-up login for a port nothing listens on
SESSION = "sess_abc123def456"
TIMEOUT_S = 0.5
MISSING_TABLE = "product_aliases table is missing: aliases are kept in memory until the migration is applied"


@pytest.fixture
def down() -> Iterator[PostgresRequestStore]:
    url = "postgresql://" + "shopper:" + FAKE_PASSWORD + f"@127.0.0.1:{closed_port()}/shopsense"
    built = PostgresRequestStore(DatabaseSettings(url=url, timeout_s=TIMEOUT_S, save_timeout_s=TIMEOUT_S))
    yield built
    built.close()


# --- the account store the API uses (US-30) ----------------------------------------------------------------------


def test_with_the_database_off_the_account_store_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "default_request_store", lambda: NullRequestStore())
    store = db.default_account_store()
    assert isinstance(store, NullAccountStore)
    with pytest.raises(AccountsUnavailable, match="the database is off"):
        store.account_rows(uuid4())


def test_with_the_database_on_the_account_store_is_the_request_store(
    monkeypatch: pytest.MonkeyPatch, down: PostgresRequestStore
) -> None:
    """Account reads share the request store's pool and breaker: the very same object answers them."""
    monkeypatch.setattr(db, "default_request_store", lambda: down)
    assert db.default_account_store() is down


def test_an_in_memory_store_that_is_down_refuses_the_account_read_back() -> None:
    store = InMemoryRequestStore(fail=True)
    with pytest.raises(AccountsUnavailable, match="the database is down"):
        store.account_rows(uuid4())


def test_the_in_memory_read_back_counts_only_this_users_rows() -> None:
    store = InMemoryRequestStore()
    mine, theirs = uuid4(), uuid4()
    rubric, result = ex.rubric().model_dump(mode="json"), ex.search_result().model_dump(mode="json")
    assert store.save_request(SESSION, "quiet earbuds under 3000", None, mine) == "saved"
    assert store.save_request(SESSION, "quiet earbuds under 3000", None, theirs) == "saved"
    assert store.save_search(SESSION, rubric, result, mine)
    assert store.save_search(SESSION, rubric, result, mine)
    store.ensure_profile(mine)
    assert store.account_rows(mine) == {"requests": 1, "searches": 2, "profiles": 1, "preferences": 0}
    assert store.account_rows(uuid4()) == {"requests": 0, "searches": 0, "profiles": 0, "preferences": 0}


def test_a_scored_top_product_missing_from_the_products_has_no_name() -> None:
    """The first ranked id names no product in the list: the summary leaves the top product empty, never a guess."""
    result = {
        "request": {"raw_query": "a quiet fan for a bedroom"},
        "decision": {"ranked": [{"product_id": "prd_fan_one", "score": 0.81}]},
        "products": [{"product": {"id": "prd_fan_two", "name": "Fan Two"}}],
    }
    row = saved_search_row(uuid4(), datetime.now(UTC), result, {"category": "fans"})
    assert row.top_product is None
    assert (row.request_text, row.category) == ("a quiet fan for a bedroom", "fans")


# --- the alias store (US-15) -------------------------------------------------------------------------------------


def test_after_shutdown_the_alias_store_keeps_aliases_in_memory_and_never_raises(down: PostgresRequestStore) -> None:
    store = PostgresAliasStore(down, InMemoryAliasStore())
    store._background.shutdown(wait=True)
    store.prefetch("headphones")  # nothing can be started any more: no error
    assert store.save("headphones", {"xm5": "prd_sony_xm5"}) is True
    assert store._pending == []  # nothing was handed to the closed worker
    assert store.settle(1.0)
    assert store.load("headphones") == {"xm5": "prd_sony_xm5"}


def test_a_missing_table_on_write_is_logged_once_and_stops_later_writes(caplog: pytest.LogCaptureFixture) -> None:
    class NoTable(PostgresAliasStore):
        def _select(self, category: str) -> dict[str, str]:
            raise errors.UndefinedTable("relation public.product_aliases does not exist")

        def _upsert(self, category: str, rows: object) -> None:
            raise errors.UndefinedTable("relation public.product_aliases does not exist")

    breaker = CircuitBreaker(max_failures=1, cooldown_s=60)
    requests = PostgresRequestStore(DatabaseSettings(url="postgresql://localhost/x", timeout_s=TIMEOUT_S), breaker)
    try:
        store = NoTable(requests, InMemoryAliasStore())
        with caplog.at_level(logging.WARNING, logger="app.db"):
            assert store.save("headphones", {"xm5": "prd_sony_xm5"}) is True
            assert store.settle(5.0)
            assert store._table_missing is True
            assert store._read("headphones") == {}  # found missing again: still one log line
        assert store.load("headphones") == {"xm5": "prd_sony_xm5"}
        assert breaker.state == "closed"  # a missing table is not a database failure
        assert [r.getMessage() for r in caplog.records].count(MISSING_TABLE) == 1
        store._background.shutdown(wait=True)
    finally:
        requests.close()


# --- saving a search (US-52, P-38) --------------------------------------------------------------------------------


def test_a_search_save_with_no_time_left_is_skipped_with_one_line(
    down: PostgresRequestStore, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="app.db"):
        saved = down.save_search(
            SESSION, ex.rubric().model_dump(mode="json"), ex.search_result().model_dump(mode="json"), within_s=0.0
        )
    assert saved is False
    assert [r.getMessage() for r in caplog.records] == [
        "database search save skipped (host=127.0.0.1): no time was left for it"
    ]
    assert down.breaker.state == "closed"  # the database was never asked, so nothing counts against it
    assert down._pool is None and down._save_pool is None


class OpensInBetween(CircuitBreaker):
    """Another save opens the breaker after this one checked its state, before it asks to go through."""

    @property
    def state(self) -> str:  # type: ignore[override]
        return "closed"

    def allow(self) -> bool:
        return False


def test_a_breaker_that_opens_between_the_check_and_the_call_skips_the_save_with_one_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    url = "postgresql://" + "shopper:" + FAKE_PASSWORD + f"@127.0.0.1:{closed_port()}/shopsense"
    store = PostgresRequestStore(DatabaseSettings(url=url, timeout_s=TIMEOUT_S), OpensInBetween())
    try:
        with caplog.at_level(logging.WARNING, logger="app.db"):
            saved = store.save_search(
                SESSION, ex.rubric().model_dump(mode="json"), ex.search_result().model_dump(mode="json")
            )
        assert saved is False
        assert [r.getMessage() for r in caplog.records] == [
            "database search save skipped (host=127.0.0.1): the circuit breaker is open"
        ]
        assert store._pool is None and store._save_pool is None
    finally:
        store.close()


# --- settings ----------------------------------------------------------------------------------------------------


def test_a_url_whose_host_cannot_be_read_is_described_as_unknown() -> None:
    """A broken IPv6 host makes urlsplit raise: the logs say "unknown" and never the URL."""
    assert describe_host("postgresql://" + "shopper:" + FAKE_PASSWORD + "@[::1/shopsense") == "unknown"


@pytest.mark.parametrize("value", [float("inf"), float("nan")])
def test_a_request_whose_rule_number_json_cant_hold_keeps_its_text_but_not_its_intent(
    value: float, caplog: pytest.LogCaptureFixture
) -> None:
    """Bug found in S6-4 R5: jsonb refuses NaN and Infinity, so such an intent failed the whole save."""
    from app.contracts import HardRule, Intent
    from app.contracts import examples as ex
    from app.db import request_row

    odd = HardRule(attribute="battery_hours", operator=">=", value=value, source_text="battery for ever")
    intent = Intent.model_validate({**ex.intent().model_dump(), "hard_rules": [odd.model_dump()]})
    caplog.set_level(logging.WARNING, logger="app.db")
    row = request_row("sess_abc123def456", ex.QUERY, intent)
    assert (row.request_text, row.intent, row.intent_source) == (ex.QUERY, None, intent.detected_by)
    assert [r.getMessage() for r in caplog.records] == [
        "request saved without its intent: it holds a number JSON cannot hold (NaN or Infinity)"
    ]
    assert request_row("sess_abc123def456", ex.QUERY, ex.intent()).intent == ex.intent()  # a finite one is kept


def test_with_no_database_no_share_link_can_be_made_turned_off_or_opened() -> None:
    """US-37 (D-28): the share calls are unavailable with no database, as every account read is."""
    import uuid
    from datetime import UTC, datetime

    now = datetime(2026, 12, 1, tzinfo=UTC)
    store = NullAccountStore()
    for call in (
        lambda: store.share_search(uuid.uuid4(), uuid.uuid4(), "a" * 64, now, now),
        lambda: store.unshare_search(uuid.uuid4(), uuid.uuid4()),
        lambda: store.shared_search("a" * 64, now),
    ):
        with pytest.raises(AccountsUnavailable):
            call()
