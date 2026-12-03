"""US-35 criterion 3 (#80, DECIDED 5): one integration test per module boundary (docs/modules.md lists them).

Each test runs the two modules on either side of its boundary for real, and checks that what the first gave is what
the second read and used. Fakes stand only at the outside edges: the LLM providers (a scripted client, or FakeAdapter
under the real wrapper), the internet (an HTTP transport, pressure_washer.FakeWeb), the embedding model (a word
embedder in place of the downloaded one) and, except in the one marked `db`, the database.

The search's boundaries share one run of the made-up pressure-washer world, a category no config names, with a spy
on every stage. The others run their own two modules: the LLM wrapper's with each stage that calls it, memory's with
the interview and with the database, and sign-in's and intake's through the API, where they meet.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.presearch import get_llm, get_memory, get_request_store, get_session_store
from app.api.sessions import InMemorySessionStore
from app.auth.http import get_token_verifier
from app.contracts import (
    DataClass,
    ExtractInput,
    IntakeInput,
    InterviewState,
    InterviewTurn,
    LLMTask,
    Provider,
    SearchResult,
    SourceType,
    StageContext,
)
from app.criteria.store import InMemoryCriteriaStore
from app.db import InMemoryRequestStore
from app.decide.rules import PRICE_KEY
from app.explain import ExplainStage
from app.extract import GuardedExtractStage
from app.intake.stage import IntakeStage
from app.interview import AdaptiveInterviewStage
from app.interview.remembered import with_remembered
from app.llm import InMemoryCallLog, WrapperLLMClient, load_llm_config
from app.llm.pool import ModelPool
from app.main import create_app
from app.memory import MemoryService
from app.memory.settings import MemorySettings
from app.memory.store import InMemoryPreferenceStore, PostgresPreferenceStore
from app.pipeline import DatabaseResultStore
from app.presearch import make_criteria
from tests.fakes.auth import TestSigner, bearer, verifier_for
from tests.fakes.llm import FakeAdapter
from tests.integration import pressure_washer as pw
from tests.integration import test_requests_table as requests_table
from tests.integration.test_memory_in_postgres import DIMENSIONS, new_user
from tests.unit.enrich.test_fact_lookup import GOOD, REVIEW, FakePages, FakeSearch, _answer, _find, _lookup
from tests.unit.memory.fakes import WordEmbedder, ready_holder

CTX = StageContext(search_id="presearch", time_limit_s=5)
database_url = requests_table.database_url  # a fresh database of its own, for the one `db` test here
_SHARED: list[tuple[pw.World, pw.Presearch, SearchResult]] = []


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[pw.World, pw.Presearch, SearchResult]:
    """One search of the made-up world, made by the first test that needs it and read by the others (read only)."""
    if not _SHARED:
        world = pw.new_world(monkeypatch, tmp_path, reddit=True)  # with a subreddit, so every source type crosses
        before = pw.presearch(world.llm)
        _SHARED.append((world, before, pw.search(world, before)))
    return _SHARED[0]


def _spy(run: tuple[pw.World, pw.Presearch, SearchResult], name: str) -> pw.Spy:
    """A stage of the shared run. Verify runs again once enrich's claims are in, and decide ranks before and after
    them, so their first call and their last are each read where they belong."""
    spy = run[0].spies[name]
    assert spy.fallbacks == 0 and spy.outputs, name  # the real stage ran and gave its own output
    return spy


def _wrapper(adapters: dict[Provider, Any]) -> tuple[WrapperLLMClient, InMemoryCallLog]:
    config = load_llm_config()
    log = InMemoryCallLog()
    client = WrapperLLMClient(config, adapters, log, limiters={}, pool=ModelPool(config.pool, sleep=lambda _: None))
    return client, log


def _answering(reply: Any) -> dict[Provider, Any]:
    return {p: FakeAdapter(p, replies=(reply,)) for p in Provider}


def _sent(log: InMemoryCallLog) -> set[tuple[DataClass, Provider]]:
    return {(r.data_class, r.provider) for r in log.records if r.outcome == "ok"}


def _users(client: WrapperLLMClient) -> list[str]:
    return [call.user for adapter in client.adapters.values() for call in adapter.calls]  # type: ignore[attr-defined]


# --- before the search ------------------------------------------------------------------------------------------


def test_intake_to_criteria(run: Any) -> None:
    world, before, _ = run
    assert before.criteria.category == before.intent.category == pw.SLUG
    assert before.criteria.use_case == before.intent.use_case
    asked = [c.user for c in world.llm.calls if c.task is LLMTask.GENERATE_CRITERIA]
    assert asked and all(pw.LABEL in user for user in asked)  # the criteria stage asked about intake's category


def test_criteria_to_interview(run: Any) -> None:
    _, before, _ = run
    assert before.step.state.criteria == before.criteria
    asked = {q.question.criterion_key for q in before.step.state.history}
    assert asked and asked <= set(pw.KEYS)  # every question was about one of the criteria it was given
    assert before.step.rubric is not None and [w.key for w in before.step.rubric.weights] == pw.KEYS


def test_interview_to_research(run: Any) -> None:
    world, before, _ = run
    [inp] = _spy(run, "research").inputs
    assert inp.rubric == before.step.rubric
    sent = [json.loads(r.content)["q"] for r in world.web.asked("google.serper.dev", "/search")]
    assert sent and all("pressure washer" in q for q in sent)  # its web queries are the rubric's category


# --- the search ---------------------------------------------------------------------------------------------------


def test_research_to_extract(run: Any) -> None:
    sources = _spy(run, "research").outputs[0].sources
    assert {s.type for s in sources} >= {SourceType.REVIEW_SITE, SourceType.REDDIT}
    read = _spy(run, "extract").inputs
    assert {i.source.id for i in read} == {s.id for s in sources}
    assert all(i.source in sources for i in read)  # each read as research made it from the replies
    _, before, _ = run
    assert all(i.criterion_keys == [w.key for w in before.step.rubric.weights] for i in read)
    assert {i.category_label for i in read} == {pw.SLUG}  # the runner names the category by the rubric's slug


def test_extract_to_match(run: Any) -> None:
    names = {m.raw_name for out in _spy(run, "extract").outputs for m in out.mentions}
    [inp] = _spy(run, "match").inputs
    assert names == set(pw.PRODUCTS) and {m.raw_name for m in inp.mentions} == names
    [out] = _spy(run, "match").outputs
    assert sorted(p.name for p in out.products) == sorted(pw.PRODUCTS)


def test_match_to_verify(run: Any) -> None:
    [matched] = _spy(run, "match").outputs
    inp = _spy(run, "verify").inputs[0]
    assert inp.match == matched
    claims = {c.id for out in _spy(run, "extract").outputs for c in out.claims}
    assert {c.id for c in inp.claims} == claims
    out = _spy(run, "verify").outputs[0]
    assert {v.product_id for v in out.values} == {p.id for p in matched.products}


def test_verify_to_enrich(run: Any) -> None:
    verified = _spy(run, "verify").outputs[0]
    [inp] = _spy(run, "enrich").inputs
    priced = {v.product_id for v in verified.values if v.criterion_key == PRICE_KEY and v.value is not None}
    targets = {(t.product_id, t.criterion_key) for t in inp.targets}
    assert targets and all(key == PRICE_KEY and pid not in priced for pid, key in targets)  # only what verify lacked
    assert set(run[0].web.shopping_queries()) >= {t.product_name for t in inp.targets}


def test_enrich_to_decide(run: Any) -> None:
    [enriched] = _spy(run, "enrich").outputs
    found = {(c.product_mention, c.value) for c in enriched.new_claims if c.criterion_key == PRICE_KEY}
    assert len(found) == len(pw.PRODUCTS)
    inp = _spy(run, "decide").inputs[-1]  # the ranking after enrich
    by_id = {p.id: p.name for p in inp.products}
    prices = {(by_id[v.product_id], v.value) for v in inp.values if v.criterion_key == PRICE_KEY}
    assert prices == found  # enrich's store prices, verified again, are the values decide ranked on
    out = _spy(run, "decide").outputs[-1]
    assert [by_id[f.product_id] for f in out.filtered] == [pw.OVER_BUDGET]  # and the budget read them


def test_decide_to_explain(run: Any) -> None:
    decided = _spy(run, "decide").outputs[-1]
    [inp] = _spy(run, "explain").inputs
    assert [r.product_id for r in inp.ranked] == [r.product_id for r in decided.ranked]
    [out] = _spy(run, "explain").outputs
    assert {e.product_id for e in out.explanations} == {r.product_id for r in decided.ranked}


def test_decide_to_commerce(run: Any) -> None:
    decided = _spy(run, "decide").outputs[-1]
    [inp] = _spy(run, "commerce").inputs
    assert [p.id for p in inp.products] == [r.product_id for r in decided.ranked]
    _, before, _ = run
    assert inp.budget == before.step.rubric.budget
    [out] = _spy(run, "commerce").outputs
    assert {o.product_id for o in out.offers} == {p.id for p in inp.products}


def test_pipeline_to_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The finished search reaches the database as a row: the rubric, the result, and no Reddit text (D-53)."""
    world = pw.new_world(monkeypatch, tmp_path, reddit=True)
    before = pw.presearch(world.llm)
    requests = InMemoryRequestStore()
    result = pw.search(world, before, DatabaseResultStore(requests, time_limit_s=5))
    assert result.saved
    [row] = requests.searches
    saved = json.loads(row.result)
    assert row.session_id == result.request.session_id
    assert json.loads(row.rubric) == result.request.rubric.model_dump(mode="json")
    assert saved["search_id"] == result.search_id
    thread = next(s for s in saved["sources"] if s["type"] == SourceType.REDDIT.value)
    assert "scored" not in json.dumps(thread)  # the thread's words never reach the row


# --- the LLM wrapper, with fake providers ----------------------------------------------------------------------


def test_intake_to_llm() -> None:
    client, log = _wrapper(_answering(json.dumps({"category": "pressure washer", "use_case": "washing a car"})))
    intent = IntakeStage(client).run(IntakeInput(raw_query=pw.QUERY), CTX)
    assert (intent.category, intent.detected_by) == (pw.SLUG, "llm")
    assert _sent(log) == {(DataClass.PRIVATE, Provider.XAI)}  # the shopper's words: private, never a trainer


def test_criteria_to_llm() -> None:
    """The brief's data class picks the route: a new category's name is the shopper's word, so private."""
    client, log = _wrapper(_answering(json.dumps({"criteria": pw.CRITERIA})))
    out = make_criteria(pw.presearch(pw.ScriptedLLM()).intent, llm=client, store=InMemoryCriteriaStore())
    assert out.source == "generated" and [c.key for c in out.criteria] == pw.KEYS
    assert _sent(log) == {(DataClass.PRIVATE, Provider.XAI)}


def test_interview_to_llm() -> None:
    """A reply code can't read goes to the classifier as private text, and its answer sets the weight."""
    client, log = _wrapper(_answering(json.dumps({"reply_type": "answer", "level": "high"})))
    before = pw.presearch(pw.ScriptedLLM(), replies=[])
    state = InterviewState(session_id="sess_" + "b8" * 12, intent=before.intent, criteria=before.criteria)
    stage = AdaptiveInterviewStage(llm=client)
    first = stage.run(InterviewTurn(state=state), CTX)
    assert first.question is not None
    reply = "honestly that one matters a great deal to me"
    step = stage.run(InterviewTurn(state=first.state, reply_text=reply), CTX)
    [asked] = [q for q in step.state.history if q.question.id == first.question.id]
    assert asked.status == "answered" and asked.classification is not None
    assert _sent(log) == {(DataClass.PRIVATE, Provider.XAI)}
    assert any(reply in user for user in _users(client))


def test_extract_to_llm(run: Any) -> None:
    """A review page research made goes out as public text; its Reddit thread as reddit text, to Groq only. The answer
    comes back through the wrapper's strict parsing as claims quoting the source."""
    client, log = _wrapper(_answering(lambda user: json.dumps(pw.extraction_reply(user))))
    stage = GuardedExtractStage(client)
    sources = _spy(run, "research").outputs[0].sources
    page = next(s for s in sources if s.type is SourceType.REVIEW_SITE)
    thread = next(s for s in sources if s.type is SourceType.REDDIT)
    ctx = StageContext(search_id="srch_" + "e5" * 12, time_limit_s=15)
    for source in (page, thread):
        out = stage.run(ExtractInput(source=source, criterion_keys=list(pw.KEYS), category_label=pw.SLUG), ctx)
        assert out.claims and {m.raw_name for m in out.mentions} == set(pw.PRODUCTS)
        assert all(c.quote in source.text for c in out.claims)  # each quote is the source's own words
    public = {p for chain in load_llm_config().routes[DataClass.PUBLIC].values() for p in chain}
    sent = _sent(log)
    assert {c for c, _ in sent} == {DataClass.PUBLIC, DataClass.REDDIT}
    assert {p for c, p in sent if c is DataClass.REDDIT} == {Provider.XAI}
    assert all(p in public for c, p in sent if c is DataClass.PUBLIC)


def test_enrich_to_llm(tmp_path: Path) -> None:
    """Enrich's one fact call reads public pages as public text, on the public route, and only quotes on them count."""
    client, log = _wrapper(_answering(_answer(GOOD).model_dump_json()))
    claims, sources = _find(_lookup(tmp_path, FakeSearch([REVIEW]), FakePages(), client))  # type: ignore[arg-type]
    assert claims == ["Vela Pro 14|battery_life|11.0"] and [str(s.url) for s in sources] == [REVIEW]
    public = {p for chain in load_llm_config().routes[DataClass.PUBLIC].values() for p in chain}
    sent = _sent(log)
    assert sent and {c for c, _ in sent} == {DataClass.PUBLIC} and {p for _, p in sent} <= public


def test_explain_to_llm(run: Any) -> None:
    """The evidence call carries public quotes and product names only: never the shopper's words (D-91)."""
    client, log = _wrapper(_answering(json.dumps({"sentences": []})))
    [inp] = _spy(run, "explain").inputs
    out = ExplainStage(client).run(inp, StageContext(search_id="srch_" + "c9" * 12, time_limit_s=15))
    assert {e.product_id for e in out.explanations} == {r.product_id for r in inp.ranked}  # code's paragraph stays
    calls = [r for r in log.records if r.task is LLMTask.WRITE_EVIDENCE]
    assert calls and {r.data_class for r in calls} == {DataClass.PUBLIC}
    sent = _users(client)
    assert sent and not any("washing my car" in user for user in sent)


# --- memory, sign-in and the database --------------------------------------------------------------------------


def _memory(store: Any = None, size: int = 128) -> MemoryService:
    return MemoryService(MemorySettings(), ready_holder(WordEmbedder(size)), store or InMemoryPreferenceStore())


def _finish(stage: AdaptiveInterviewStage, state: InterviewState) -> Any:
    step = stage.run(InterviewTurn(state=state), CTX)
    while step.kind != "finished":
        step = stage.run(InterviewTurn(state=step.state, reply_text="Skip"), CTX)
    return step


def test_memory_to_interview() -> None:
    """A signed-in shopper's answers for the new category, remembered, start their next interview for it."""
    user = uuid.uuid4()
    memory = _memory()
    first = pw.presearch(pw.ScriptedLLM())
    assert first.step.rubric is not None and memory.remember(user, first.step.state, first.step.rubric) > 0
    answered = {w.key: w.weight for w in first.step.rubric.weights if w.origin == "answered"}

    fresh = InterviewState(session_id="sess_" + "f6" * 12, intent=first.intent, criteria=first.criteria)
    state = with_remembered(fresh, memory.recall(user, fresh))
    assert state.remembered and {r.criterion_key for r in state.remembered} <= set(answered)
    step = _finish(AdaptiveInterviewStage(), state)
    kept = {w.key: w.weight for w in step.rubric.weights if w.origin == "remembered"}
    assert kept and all(answered[key] == weight for key, weight in kept.items())
    memory.close()


@pytest.mark.db
def test_memory_to_db(database_url: str) -> None:
    """Memory keeps the new category's answers in Postgres (public.preferences) and recalls them from there."""
    from app.db import DatabaseSettings, PostgresRequestStore

    requests = PostgresRequestStore(DatabaseSettings(url=database_url, timeout_s=2.0))
    memory = _memory(PostgresPreferenceStore(requests), DIMENSIONS)
    try:
        user = new_user(database_url)
        first = pw.presearch(pw.ScriptedLLM())
        assert first.step.rubric is not None
        assert memory.remember(user, first.step.state, first.step.rubric) > 0
        fresh = InterviewState(session_id="sess_" + "d0" * 12, intent=first.intent, criteria=first.criteria)
        recalled = memory.recall(user, fresh)
        assert recalled and {i.preference.criterion_key for i in recalled} <= set(pw.KEYS)
        assert memory.recall(new_user(database_url), fresh) == []  # another user's rows never come back
    finally:
        memory.close()
        requests.close()


@pytest.fixture
def api() -> Iterator[tuple[TestClient, TestSigner, InMemoryRequestStore, MemoryService]]:
    """The real app and its routes, with the made-up providers, a locally signed token's keys, real memory on a word
    embedder, and the database's request store in memory."""
    signer = TestSigner()
    verifier, _ = verifier_for(signer)
    requests = InMemoryRequestStore()
    memory = _memory()
    sessions = InMemorySessionStore()
    app = create_app(env={})
    app.dependency_overrides[get_llm] = lambda: pw.ScriptedLLM()
    app.dependency_overrides[get_request_store] = lambda: requests
    app.dependency_overrides[get_memory] = lambda: memory
    app.dependency_overrides[get_session_store] = lambda: sessions
    app.dependency_overrides[get_token_verifier] = lambda: verifier
    with TestClient(app) as client:
        yield client, signer, requests, memory
    memory.close()


def _interview(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    """One request through the API, from intake to the end of its interview, answering "High" each time."""

    def post(path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        response = client.post(f"/api/presearch/{path}", json=body, headers=headers)
        assert response.status_code == 200, response.text
        data: dict[str, Any] = response.json()
        return data

    session_id = post("intake", {"text": pw.QUERY})["session_id"]
    post(f"{session_id}/criteria")
    step = started = post(f"{session_id}/interview/start")
    while step["kind"] != "finished":
        step = post(f"{session_id}/interview/reply", {"reply_text": "High", "question_id": step["question"]["id"]})
    return {"session_id": session_id, "started": started, "finished": step}


def test_auth_to_memory(api: Any) -> None:
    """The id in a checked token is whose answers the API remembers and recalls; another user and a guest get none."""
    client, signer, _, _ = api
    alice, bob = uuid.uuid4(), uuid.uuid4()
    first = _interview(client, bearer(signer.token(alice)))
    assert first["started"]["state"]["remembered"] == []
    again = _interview(client, bearer(signer.token(alice)))  # the save ran as a background task after the reply
    assert again["started"]["state"]["remembered"]  # Alice's own answers, from her token alone
    assert _interview(client, bearer(signer.token(bob)))["started"]["state"]["remembered"] == []
    assert _interview(client, {})["started"]["state"]["remembered"] == []  # a guest: never remembered (D-36)


def test_intake_to_db(api: Any) -> None:
    """Intake's understanding of the request is what the request row holds, under the signed-in owner or no one."""
    client, signer, requests, _ = api
    user = uuid.uuid4()
    signed = _interview(client, bearer(signer.token(user)))
    guest = _interview(client, {})
    rows = {row.session_id: row for row in requests.rows}
    for done, owner in ((signed, user), (guest, None)):
        row = rows[done["session_id"]]
        assert row.request_text == pw.QUERY and row.user_id == owner
        assert row.intent is not None and row.intent.category == pw.SLUG and row.intent_source == "llm"
