"""The API's edges (US-32 R4): what each route does when a stored row no longer fits its contract, a session or run it
never had, an edit that can't be applied, and the app's own shutdown. Made-up sessions, products and rows only; no
database, no network and no real model."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

import app.api.account as account
import app.api.evidence as evidence
import app.api.presearch as presearch
from app.api import SearchRuns, load_run_settings
from app.api.presearch import NO_CRITERIA, NOT_READY, get_session_store, plain_validation_message
from app.api.search_runs import RecentIds, _as_saved, _without_owner
from app.api.sessions import InMemorySessionStore
from app.auth import SignedInUser
from app.auth.settings import AdminSettings
from app.contracts import PresearchSession, SearchResult, SearchRun
from app.contracts import examples as ex
from app.db.accounts import SavedSearchRow
from app.main import Housekeeping, create_app
from app.memory import StoredPreference
from app.pipeline import InMemoryResultStore, PipelineRunner, default_search_stages
from tests.unit.api.test_account_routes import A, World

SID = ex.SESSION_ID
NOW = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)


class _Strict(BaseModel):
    count: int


def _validation_error() -> ValidationError:
    try:
        _Strict.model_validate({"count": "not a number"})
    except ValidationError as exc:
        return exc
    raise AssertionError("it validated")


# --- the account routes' factories and stored rows ------------------------------------------------------------------


def test_the_account_routes_build_their_stores_from_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    store, memory = object(), object()
    monkeypatch.setattr(account.db, "default_account_store", lambda: store)
    monkeypatch.setattr(account, "default_memory", lambda: memory)
    assert account.get_account_store() is store
    assert account.get_memory_controls() is memory


def test_deleting_accounts_is_built_only_with_its_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    account.get_auth_admin.cache_clear()
    try:
        monkeypatch.setattr(account, "load_admin_settings", lambda: None)
        assert account.get_auth_admin() is None
        account.get_auth_admin.cache_clear()
        settings = AdminSettings(project_url="https://testproject.supabase.test", secret_key="made-up")
        monkeypatch.setattr(account, "load_admin_settings", lambda: settings)
        admin = account.get_auth_admin()
        assert isinstance(admin, account.SupabaseAuthAdmin)
        assert account.get_auth_admin() is admin  # built once
    finally:
        account.get_auth_admin.cache_clear()


@pytest.fixture
def accounts(monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    built = World(monkeypatch)
    yield built
    built.close()


def test_a_saved_search_that_no_longer_reads_as_a_result_is_not_found(
    accounts: World, caplog: pytest.LogCaptureFixture
) -> None:
    saved = accounts.save(A, result={"not": "a search result"})
    with caplog.at_level(logging.WARNING):
        reply = accounts.get(f"/api/me/searches/{saved}", A)
    assert reply.status_code == 404 and reply.json()["detail"] == account.NOT_FOUND
    assert "a saved search could not be read back as a result" in caplog.text
    assert "not a search result" not in caplog.text


def _preference(**changes: Any) -> StoredPreference:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "kind": "weight",
        "category": "laptop",
        "criterion_key": "battery_life",
        "text": "Battery life matters a lot to me",
        "weight": 9.0,
        "rule": None,
        "always": False,
        "created_at": NOW,
        "updated_at": NOW,
        "embedding": (),
    }
    return StoredPreference(**{**fields, **changes})


def test_a_remembered_row_that_no_longer_fits_is_left_out_and_its_kind_logged(caplog: pytest.LogCaptureFixture) -> None:
    assert account.preference_of(_preference()) is not None
    with caplog.at_level(logging.WARNING):
        assert account.preference_of(_preference(kind="a kind no contract knows")) is None
    assert "a remembered a kind no contract knows could not be read back" in caplog.text


def test_a_saved_search_with_no_request_text_has_no_summary() -> None:
    row = SavedSearchRow(id=uuid.uuid4(), created_at=NOW, request_text="   ", category="laptop", top_product=None)
    assert account.summary_of(row) is None


def test_a_category_that_is_not_a_slug_is_left_out_of_the_summary() -> None:
    row = SavedSearchRow(
        id=uuid.uuid4(), created_at=NOW, request_text="A made-up request", category="Not A Slug!", top_product="Nova"
    )
    summary = account.summary_of(row)
    assert summary is not None and summary.category is None and summary.top_product == "Nova"


# --- evidence: a value or claim that can't be shown ---------------------------------------------------------------


def _a_value() -> tuple[str, str]:
    summary = ex.search_result().products[0]
    value = next(v for v in summary.values if v.supporting_claim_ids)
    return summary.product.id, value.criterion_key


def test_an_answer_the_contract_refuses_is_a_404_never_a_500(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(**fields: Any) -> Any:
        raise _validation_error()

    monkeypatch.setattr(evidence, "EvidenceResponse", refuse)
    product_id, key = _a_value()
    with caplog.at_level(logging.WARNING), pytest.raises(evidence.EvidenceUnavailable) as gone:
        evidence.evidence_for(ex.search_result(), {c.id: c for c in ex.claims()}, product_id, key)
    assert gone.value.status_code == 404
    assert "ValidationError" in caplog.text


def test_a_claim_the_contract_refuses_is_left_out_and_the_rest_are_shown(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    result = ex.search_result()
    claims = {c.id: c for c in ex.claims()}
    summary = result.products[0]
    value = next(v for v in summary.values if v.supporting_claim_ids)
    kept = value.supporting_claim_ids[0]
    twin = claims[kept].model_validate({**claims[kept].model_dump(), "id": "clm_" + "b" * 24})
    claims[twin.id] = twin
    two = value.model_validate({**value.model_dump(), "supporting_claim_ids": [kept, twin.id]})
    values = [two if v.criterion_key == value.criterion_key else v for v in summary.values]
    products = [
        p.model_validate({**p.model_dump(), "values": [v.model_dump() for v in values]}) if p is summary else p
        for p in result.products
    ]
    citations = [*result.citations]
    first = next(c for c in result.citations if c.claim_id == kept)
    citations.append(first.model_validate({**first.model_dump(), "claim_id": twin.id}))
    changed = SearchResult.model_validate(
        {
            **result.model_dump(),
            "products": [p.model_dump() for p in products],
            "citations": [c.model_dump() for c in citations],
        }
    )
    real = evidence._claim_evidence

    def refuse_the_first(claim: Any, source: Any) -> Any:
        if claim.id == kept:
            raise _validation_error()
        return real(claim, source)

    monkeypatch.setattr(evidence, "_claim_evidence", refuse_the_first)
    with caplog.at_level(logging.WARNING):
        answer = evidence.evidence_for(changed, claims, summary.product.id, value.criterion_key)
    assert [c.claim_id for c in answer.claims] == [twin.id]  # the refused claim is left out; the other is shown
    assert "a claim was left out of the evidence: ValidationError" in caplog.text


# --- presearch: sessions it can't use, and edits it can't apply ---------------------------------------------------


def test_the_owners_table_keeps_only_its_newest_sessions() -> None:
    owners = presearch._Owners(limit=2)
    people = [uuid.uuid4() for _ in range(3)]
    for n, person in enumerate(people):
        owners.started(f"sess_{n:024d}", SignedInUser(id=person))
    assert owners.owner(f"sess_{0:024d}") is None  # the oldest went first
    assert [owners.owner(f"sess_{n:024d}") for n in (1, 2)] == people[1:]


@pytest.fixture
def sessions() -> InMemorySessionStore:
    return InMemorySessionStore()


@pytest.fixture
def client(sessions: InMemorySessionStore) -> Any:
    app = create_app(env={})
    app.dependency_overrides[get_session_store] = lambda: sessions
    with TestClient(app) as test_client:
        yield test_client


def test_what_was_understood_cant_be_edited_before_intake_understood_anything(
    client: TestClient, sessions: InMemorySessionStore
) -> None:
    sessions.put(PresearchSession(session_id=SID, request=ex.QUERY))
    reply = client.put(f"/api/presearch/{SID}/intent", json={"changes": {}})
    assert reply.status_code == 409 and reply.json()["detail"] == NOT_READY


def test_an_interview_on_criteria_for_another_category_is_refused(
    client: TestClient, sessions: InMemorySessionStore
) -> None:
    other = ex.criteria().model_validate({**ex.criteria().model_dump(), "category": "smartphone"})
    sessions.put(PresearchSession(session_id=SID, request=ex.QUERY, intent=ex.intent(), criteria=other))
    reply = client.post(f"/api/presearch/{SID}/interview/start")
    assert reply.status_code == 409 and reply.json()["detail"] == NO_CRITERIA


def _started(client: TestClient, sessions: InMemorySessionStore) -> None:
    sessions.put(PresearchSession(session_id=SID, request=ex.QUERY, intent=ex.intent(), criteria=ex.criteria()))
    assert client.post(f"/api/presearch/{SID}/interview/start").status_code == 200


def test_an_edit_that_leaves_an_invalid_rubric_is_refused_in_plain_words(
    client: TestClient, sessions: InMemorySessionStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _started(client, sessions)

    def invalid(state: Any, edits: Any) -> Any:
        raise _validation_error()

    monkeypatch.setattr(presearch, "apply_edits", invalid)
    edit = {"kind": "set_weight", "criterion_key": "weight", "weight": 9}
    reply = client.post(f"/api/presearch/{SID}/rubric", json={"edits": [edit]})
    assert reply.status_code == 422
    assert reply.json()["detail"] == (
        "That change doesn't work: count - Input should be a valid integer, unable to parse string as an integer."
    )  # the field and the rule, never the value given


def test_an_edit_with_no_step_kept_changes_the_interview_alone(
    client: TestClient, sessions: InMemorySessionStore
) -> None:
    _started(client, sessions)
    stored = sessions.get(SID)
    assert stored is not None
    sessions.put(stored.changed(interview_step=None))
    edit = {"kind": "set_weight", "criterion_key": "weight", "weight": 9}
    assert client.post(f"/api/presearch/{SID}/rubric", json={"edits": [edit]}).status_code == 200
    after = sessions.get(SID)
    assert after is not None and after.interview_step is None
    assert after.interview is not None and after.interview.manual_weights == {"weight": 9.0}


def test_an_edit_keeps_a_step_with_no_rubric_without_one(client: TestClient, sessions: InMemorySessionStore) -> None:
    _started(client, sessions)
    stored = sessions.get(SID)
    assert stored is not None and stored.interview_step is not None
    step = stored.interview_step.model_validate({**stored.interview_step.model_dump(), "rubric": None})
    sessions.put(stored.changed(interview_step=step))
    edit = {"kind": "set_weight", "criterion_key": "weight", "weight": 9}
    assert client.post(f"/api/presearch/{SID}/rubric", json={"edits": [edit]}).status_code == 200
    after = sessions.get(SID)
    assert after is not None and after.interview_step is not None and after.interview_step.rubric is None
    assert after.interview_step.state.manual_weights == {"weight": 9.0}


def test_a_validation_message_with_no_errors_is_the_lead_alone() -> None:
    assert plain_validation_message([], "That change doesn't work") == "That change doesn't work."


# --- sessions and search runs ---------------------------------------------------------------------------------------


def test_a_session_used_too_long_ago_is_gone_when_read() -> None:
    now = [0.0]
    store = InMemorySessionStore(ttl_s=10, clock=lambda: now[0])
    store.put(PresearchSession(session_id=SID, request=ex.QUERY))
    now[0] = 11.0
    assert store.get(SID) is None and len(store) == 0


def test_putting_a_session_drops_every_expired_one_before_it() -> None:
    now = [0.0]
    store = InMemorySessionStore(ttl_s=10, clock=lambda: now[0])
    first, second, third = (f"sess_{n:024d}" for n in range(3))
    store.put(PresearchSession(session_id=first, request=ex.QUERY))
    store.put(PresearchSession(session_id=second, request=ex.QUERY))
    now[0] = 11.0
    store.put(PresearchSession(session_id=third, request=ex.QUERY))
    assert len(store) == 1 and store.get(third) is not None


def test_a_store_that_keeps_nothing_drops_even_the_session_just_put() -> None:
    store = InMemorySessionStore(ttl_s=-1, clock=lambda: 0.0)  # a keep-time below zero: nothing is ever kept
    store.put(PresearchSession(session_id=SID, request=ex.QUERY))
    assert len(store) == 0 and store.get(SID) is None


def test_recent_ids_count_an_id_added_twice_once() -> None:
    ids = RecentIds(limit=3)
    for item in ("a", "a", "b", "c"):
        ids.add(item)
    assert "a" in ids  # added twice but kept once, so "b" and "c" never pushed it out
    ids.add("d")
    assert "a" not in ids and "d" in ids


def test_a_stream_for_a_search_it_never_had_ends_at_once() -> None:
    runs = SearchRuns(lambda: PipelineRunner(default_search_stages(), InMemoryResultStore()), load_run_settings({}))

    async def read() -> list[Any]:
        return [event async for event in runs.stream("srch_neverstarted01", 0)]

    try:
        assert anyio.run(read) == []
        assert runs.open_streams == 0  # opened and closed again
    finally:
        runs.close()


def test_a_result_that_cant_be_kept_without_its_owner_is_none(caplog: pytest.LogCaptureFixture) -> None:
    result = ex.search_result()
    owned = SearchResult.model_validate(
        {**result.model_dump(), "request": {**result.request.model_dump(), "user_id": str(A)}}
    )
    kept = _without_owner(owned)
    assert kept is not None and kept.request.user_id is None

    class Unreadable:
        """A result whose owner is set but which can't be read back: the run then ends with no result."""

        request = owned.request

        def model_dump(self) -> Any:
            raise ValueError("made up")

    with caplog.at_level(logging.WARNING):
        assert _without_owner(Unreadable()) is None  # type: ignore[arg-type]
    assert "ValueError" in caplog.text and str(A) not in caplog.text


def test_a_run_with_no_result_is_saved_as_it_is() -> None:
    run = SearchRun.model_validate(ex.search_run_done().model_dump() | {"result": None, "status": "failed"})
    assert _as_saved(run) is run


# --- the app's own shutdown -------------------------------------------------------------------------------------------


def test_shutting_down_asks_running_searches_to_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(env={})
    app.state.housekeeping = Housekeeping(app.state.search_runs, sweep=lambda: None, sweep_results=lambda: None)
    closed: list[bool] = []
    monkeypatch.setattr(app.state.search_runs, "close", lambda: closed.append(True))

    async def start_and_stop() -> None:
        async with app.router.lifespan_context(app):
            assert closed == []  # never at start-up

    anyio.run(start_and_stop)
    assert closed == [True]
