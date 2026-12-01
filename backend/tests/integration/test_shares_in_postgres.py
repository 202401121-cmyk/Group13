"""US-37 (D-110) on a real Postgres: a saved search's share link, its migration and its down SQL (db).

Same rules as test_requests_table.py, which owns the fixture: a throwaway database with every migration applied,
never Supabase. Users exist in the stub auth.users the user tables' migration makes on a plain Postgres.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import errors
from psycopg.types.json import Jsonb

from app.api.account import get_account_store
from app.api.share import get_clock
from app.auth import get_token_verifier
from app.contracts import SearchRequest, SharedResult
from app.contracts import examples as ex
from app.db import AccountsUnavailable, DatabaseSettings, PostgresRequestStore
from app.main import create_app
from tests.fakes.auth import TestSigner, bearer, verifier_for
from tests.integration import test_requests_table as requests_table

pytestmark = pytest.mark.db

database_url = requests_table.database_url  # a fresh database of its own for this file
MIGRATIONS = requests_table.MIGRATIONS
ROLLBACK = MIGRATIONS.parent / "rollback"
SIGNER = TestSigner()
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
HASH = "a" * 64


def up_path() -> Path:
    [path] = MIGRATIONS.glob("*_add_search_shares.sql")
    return path


def down_sql() -> str:
    version = up_path().name.split("_", 1)[0]
    return (ROLLBACK / f"{version}_search_shares_down.sql").read_text(encoding="utf-8")


@pytest.fixture
def store(database_url: str) -> Iterator[PostgresRequestStore]:
    built = PostgresRequestStore(DatabaseSettings(url=database_url, timeout_s=2.0))
    yield built
    built.close()


@pytest.fixture
def users(database_url: str) -> tuple[uuid.UUID, uuid.UUID]:
    a, b = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(database_url, autocommit=True) as conn:
        for user in (a, b):
            conn.execute("insert into auth.users (id) values (%s)", (user,))
    return a, b


def _save(url: str, owner: uuid.UUID | None, result: Any = None) -> uuid.UUID:
    with psycopg.connect(url, autocommit=True) as conn:
        row = conn.execute(
            "insert into public.searches (session_id, rubric, result, user_id) values (%s, %s, %s, %s) returning id",
            (
                "sess_" + secrets.token_hex(12),
                Jsonb(ex.rubric().model_dump(mode="json")),
                Jsonb(ex.search_result().model_dump(mode="json") if result is None else result),
                owner,
            ),
        ).fetchone()
    assert row is not None
    found: uuid.UUID = row[0]
    return found


def _link(url: str, search_id: uuid.UUID) -> tuple[Any, ...] | None:
    with psycopg.connect(url) as conn:
        return conn.execute(
            "select share_token_hash, share_created_at, share_expires_at from public.searches where id = %s",
            (search_id,),
        ).fetchone()


# --- the store ----------------------------------------------------------------------------------------------------


def test_the_owner_sets_and_clears_a_link_and_only_the_hash_is_kept(
    store: PostgresRequestStore, database_url: str, users: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = users
    mine = _save(database_url, a)
    expires = NOW + timedelta(days=30)
    assert store.share_search(b, mine, HASH, NOW, expires) is False  # another user's: nothing changes
    assert _link(database_url, mine) == (None, None, None)
    assert store.share_search(a, mine, HASH, NOW, expires) is True
    assert _link(database_url, mine) == (HASH, NOW, expires)
    found = store.shared_search(HASH, NOW)
    assert found is not None and found.expires_at == expires
    assert found.result["request"]["raw_query"] == ex.QUERY  # the saved row; the route decides what is shown
    assert store.shared_search(HASH, expires) is None  # stops working at its time
    assert store.shared_search("b" * 64, NOW) is None
    assert store.unshare_search(b, mine) is False
    assert store.unshare_search(a, mine) is True
    assert _link(database_url, mine) == (None, None, None)
    assert store.shared_search(HASH, NOW) is None
    assert store.unshare_search(a, mine) is True  # no link left: still theirs
    assert store.unshare_search(a, uuid.uuid4()) is False
    assert store.breaker.state == "closed"


def test_a_guests_search_cant_be_shared(store: PostgresRequestStore, database_url: str) -> None:
    guests = _save(database_url, None)
    assert store.share_search(uuid.uuid4(), guests, HASH, NOW, NOW + timedelta(days=30)) is False
    assert _link(database_url, guests) == (None, None, None)


def test_a_row_whose_result_isnt_an_object_opens_nothing(
    store: PostgresRequestStore, database_url: str, users: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, _ = users
    odd = _save(database_url, a, result=[])
    assert store.share_search(a, odd, "c" * 64, NOW, NOW + timedelta(days=30)) is True
    assert store.shared_search("c" * 64, NOW) is None


def test_a_database_that_is_down_makes_the_share_calls_unavailable() -> None:
    down = PostgresRequestStore(DatabaseSettings(url="postgresql://nobody@127.0.0.1:1/none", timeout_s=0.5))
    try:
        for call in (
            lambda: down.share_search(uuid.uuid4(), uuid.uuid4(), HASH, NOW, NOW + timedelta(days=1)),
            lambda: down.unshare_search(uuid.uuid4(), uuid.uuid4()),
            lambda: down.shared_search(HASH, NOW),
        ):
            with pytest.raises(AccountsUnavailable):
                call()
    finally:
        down.close()


# --- the table's rules --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "values",
    [
        ("A" * 64, NOW, NOW + timedelta(days=30)),  # not lower-case hex
        ("a" * 63, NOW, NOW + timedelta(days=30)),  # not a sha256
        (HASH, None, NOW + timedelta(days=30)),  # all three, or none
        (HASH, NOW, None),
        (None, NOW, NOW + timedelta(days=30)),
        (HASH, NOW, NOW),  # stops working after it was made
    ],
    ids=["upper-case", "short", "no-made-time", "no-end", "no-hash", "ends-as-made"],
)
def test_the_table_refuses_a_link_that_breaks_its_rules(
    database_url: str, users: tuple[uuid.UUID, uuid.UUID], values: tuple[Any, ...]
) -> None:
    mine = _save(database_url, users[0])
    with psycopg.connect(database_url) as conn, pytest.raises(errors.CheckViolation):
        conn.execute(
            "update public.searches set share_token_hash = %s, share_created_at = %s, share_expires_at = %s "
            "where id = %s",
            (*values, mine),
        )


def test_one_hash_names_one_search(database_url: str, users: tuple[uuid.UUID, uuid.UUID]) -> None:
    a, _ = users
    first, second = _save(database_url, a), _save(database_url, a)
    query = (
        "update public.searches set share_token_hash = %s, share_created_at = %s, share_expires_at = %s where id = %s"
    )
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(query, ("d" * 64, NOW, NOW + timedelta(days=30), first))
        with pytest.raises(errors.UniqueViolation):
            conn.execute(query, ("d" * 64, NOW, NOW + timedelta(days=30), second))
        conn.execute(query, (None, None, None, first))
        conn.execute(query, (None, None, None, second))  # many searches with no link at all


def test_deleting_the_owner_deletes_the_link_with_the_search(
    store: PostgresRequestStore, database_url: str, users: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, _ = users
    mine = _save(database_url, a)
    store.share_search(a, mine, "e" * 64, NOW, NOW + timedelta(days=30))
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("delete from auth.users where id = %s", (a,))
    assert store.shared_search("e" * 64, NOW) is None


# --- the migration and its down SQL -------------------------------------------------------------------------------

CATALOGUE = {
    "columns": "select column_name, data_type, is_nullable, column_default from information_schema.columns "
    "where table_schema = 'public' and table_name = 'searches' order by ordinal_position",
    "constraints": "select conname, pg_get_constraintdef(oid) from pg_constraint "
    "where conrelid = 'public.searches'::regclass order by 1",
    "indexes": "select indexname, indexdef from pg_indexes where schemaname = 'public' and tablename = 'searches' "
    "order by 1",
    # by column name: a column dropped and added again comes back with a new number
    "comments": "select coalesce(a.attname, ''), d.description from pg_description d left join pg_attribute a "
    "on a.attrelid = d.objoid and a.attnum = d.objsubid where d.objoid = 'public.searches'::regclass order by 1",
    "grants": "select grantee, privilege_type from information_schema.role_table_grants "
    "where table_schema = 'public' and table_name = 'searches' order by 1, 2",
    "policies": "select policyname, cmd, qual from pg_policies where tablename = 'searches' order by 1",
}


def _catalogue(conn: psycopg.Connection[Any]) -> dict[str, list[tuple[Any, ...]]]:
    return {name: conn.execute(query).fetchall() for name, query in CATALOGUE.items()}


def test_running_the_migration_again_changes_nothing(database_url: str) -> None:
    with psycopg.connect(database_url) as conn:  # one transaction, rolled back below
        before = _catalogue(conn)
        conn.execute(up_path().read_text(encoding="utf-8").encode("utf-8"))
        assert _catalogue(conn) == before


def test_down_takes_out_exactly_what_up_added_and_keeps_every_search() -> None:
    with requests_table.migrated_database(leave_out=up_path().name) as base, psycopg.connect(base) as conn:
        never = _catalogue(conn)
    with requests_table.migrated_database() as url, psycopg.connect(url, autocommit=True) as conn:
        up = _catalogue(conn)
        assert up != never
        user = uuid.uuid4()
        conn.execute("insert into auth.users (id) values (%s)", (user,))
        kept = _save(url, user)
        conn.execute(
            "update public.searches set share_token_hash = %s, share_created_at = %s, share_expires_at = %s",
            (HASH, NOW, NOW + timedelta(days=30)),
        )
        conn.execute(down_sql().encode("utf-8"))
        assert _catalogue(conn) == never
        assert conn.execute("select count(*) from public.searches where id = %s", (kept,)).fetchone() == (1,)
        conn.execute(down_sql().encode("utf-8"))  # a second run finds nothing to undo
        assert _catalogue(conn) == never
        conn.execute(up_path().read_text(encoding="utf-8").encode("utf-8"))
        assert _catalogue(conn) == up


def test_the_down_sql_carries_the_migrations_version() -> None:
    version = up_path().name.split("_", 1)[0]
    assert [p.name for p in ROLLBACK.glob(f"{version}_*.sql")] == [f"{version}_search_shares_down.sql"]


# --- through the API ----------------------------------------------------------------------------------------------


def test_through_the_api_a_link_opens_signed_out_and_b_cant_touch_it(
    store: PostgresRequestStore,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    users: tuple[uuid.UUID, uuid.UUID],
) -> None:
    a, b = users
    monkeypatch.setattr("app.db.default_request_store", lambda: store)
    app = create_app(env={})
    verifier, _ = verifier_for(SIGNER)
    app.dependency_overrides[get_token_verifier] = lambda: verifier
    app.dependency_overrides[get_account_store] = lambda: store
    now = [datetime.now(UTC)]
    app.dependency_overrides[get_clock] = lambda: lambda: now[0]
    body = SearchRequest(session_id="sess_" + secrets.token_hex(12), raw_query=ex.QUERY, rubric=ex.rubric())
    with TestClient(app) as client:
        searched = client.post("/api/search", json=body.model_dump(mode="json"), headers=bearer(SIGNER.token(a)))
        assert searched.status_code == 200 and searched.json()["saved"] is True
        [item] = client.get("/api/me/searches", headers=bearer(SIGNER.token(a))).json()["items"]
        path = f"/api/me/searches/{item['id']}/share"
        assert client.post(path, headers=bearer(SIGNER.token(b))).status_code == 404
        made = client.post(path, headers=bearer(SIGNER.token(a)))
        assert made.status_code == 201
        found = re.fullmatch(r"/shared/([A-Za-z0-9_-]{22})", made.json()["path"])
        assert found is not None
        token = found.group(1)
        assert _link(database_url, uuid.UUID(item["id"])) == (
            hashlib.sha256(token.encode()).hexdigest(),
            now[0],
            now[0] + timedelta(days=30),
        )
        opened = client.get(f"/api/share/{token}")  # signed out
        assert opened.status_code == 200
        shared = SharedResult.model_validate(opened.json())
        assert shared.products and ex.QUERY not in opened.text and str(a) not in opened.text
        assert client.delete(path, headers=bearer(SIGNER.token(b))).status_code == 404
        assert client.get(f"/api/share/{token}").status_code == 200
        now[0] += timedelta(days=30)
        assert client.get(f"/api/share/{token}").status_code == 404  # 30 days on
        now[0] -= timedelta(days=30)
        assert client.delete(path, headers=bearer(SIGNER.token(a))).status_code == 204
        assert client.get(f"/api/share/{token}").status_code == 404
