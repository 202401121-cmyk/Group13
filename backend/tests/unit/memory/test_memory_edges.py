"""US-06 and US-11 at their edges: the embedder's loading steps with fake libraries (no model is ever downloaded), what
a finished interview leaves out, recall's skipped rows, the service's every failure, and the stores' refusals."""

from __future__ import annotations

import logging
import sys
import threading
import types
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import app.memory.lasting as lasting_module
import app.memory.store as store_module
from app.contracts import Exclusion, HardRule, PreferenceEdit
from app.db import DatabaseSettings, InMemoryRequestStore, PostgresRequestStore
from app.interview.rubric_builder import build_rubric
from app.memory import embedder as embedder_module
from app.memory.embedder import (
    EmbedderHolder,
    MemoryUnavailable,
    OnnxEmbedder,
    check_against,
    load_embedder,
    load_reference,
    onnx_session,
    sha256_of,
    text_tokenizer,
)
from app.memory.lasting import Lasting, lasting_items
from app.memory.recall import rank
from app.memory.service import EditRefused
from app.memory.settings import MemorySettings, load_memory_settings
from app.memory.store import (
    OFF,
    Change,
    InMemoryPreferenceStore,
    NullPreferenceStore,
    PostgresPreferenceStore,
    preference_store_for,
)
from tests.unit.db.test_search_saving import closed_port
from tests.unit.memory.fakes import WordEmbedder, ready_holder, vector_of
from tests.unit.memory.test_embedder import FakeSession, FakeTokenizer
from tests.unit.memory.test_recall import CRITERIA, NOW, row, unit
from tests.unit.memory.test_service import A, B, one_warning, service, state_for
from tests.unit.memory.test_text_and_lasting import answered, items_of

FAKE_PASSWORD = "not-a-real-password"  # a made-up login for a port nothing listens on

# --- the embedder: loading with fake libraries ------------------------------------------------------------------------


def _pinned_files(tmp_path: Path) -> tuple[MemorySettings, Any]:
    """Settings pinned to two made-up files, and a fake download that gives them."""
    model, tokenizer = tmp_path / "model.onnx", tmp_path / "tokenizer.json"
    model.write_bytes(b"made-up model bytes")
    tokenizer.write_bytes(b"made-up tokenizer bytes")
    settings = MemorySettings.model_validate(
        {
            **load_memory_settings(env={}).model_dump(),
            "model_sha256": sha256_of(model),
            "tokenizer_sha256": sha256_of(tokenizer),
            "dimensions": 4,
        }
    )
    return settings, lambda **asked: str(model if asked["filename"] == settings.model_file else tokenizer)


def test_a_pinned_model_that_matches_its_reference_is_loaded(tmp_path: Path) -> None:
    settings, download = _pinned_files(tmp_path)
    opened: list[tuple[str, Any]] = []

    def open_session(path: Path) -> FakeSession:
        opened.append(("session", path.name))
        return FakeSession(dims=4)

    def open_tokenizer(path: Path, max_length: int) -> FakeTokenizer:
        opened.append(("tokenizer", (path.name, max_length)))
        return FakeTokenizer()

    texts = ["one", "one two three"]
    reference = list(zip(texts, OnnxEmbedder(FakeSession(dims=4), FakeTokenizer(), 4).embed(texts), strict=True))
    loaded = load_embedder(
        settings,
        tmp_path,
        download=download,
        open_session=open_session,
        open_tokenizer=open_tokenizer,
        reference=reference,
    )
    assert isinstance(loaded, OnnxEmbedder) and loaded.dimensions == 4
    assert opened == [("session", "model.onnx"), ("tokenizer", ("tokenizer.json", settings.max_length))]


def test_a_model_the_runtime_cannot_open_is_a_plain_reason(tmp_path: Path) -> None:
    settings, download = _pinned_files(tmp_path)

    def broken(path: Path) -> FakeSession:
        raise RuntimeError("made-up onnxruntime error")

    with pytest.raises(MemoryUnavailable) as caught:
        load_embedder(settings, tmp_path, download=download, open_session=broken, reference=[("a", [1.0])])
    assert caught.value.reason == "the model could not be loaded (RuntimeError)"


def test_the_check_passes_on_a_machine_whose_vectors_agree_and_gives_the_lowest_cosine() -> None:
    reference = [("battery life", vector_of("battery life")), ("screen", vector_of("screen"))]
    assert check_against(WordEmbedder(), reference, MemorySettings()) == pytest.approx(1.0)


def test_the_models_own_reason_passes_through_the_check_unchanged() -> None:
    class Refuses:
        def embed(self, texts: Any) -> list[list[float]]:
            raise MemoryUnavailable("the model gave vectors of shape (1, 2, 3), not 384 wide")

    with pytest.raises(MemoryUnavailable) as caught:
        check_against(Refuses(), [("a", [1.0, 0.0])], MemorySettings())
    assert caught.value.reason == "the model gave vectors of shape (1, 2, 3), not 384 wide"


def test_a_bug_while_embedding_the_reference_is_a_plain_reason() -> None:
    class TooFew:
        def embed(self, texts: Any) -> list[list[float]]:
            return []  # one vector short: zip(strict=True) refuses it

    with pytest.raises(MemoryUnavailable) as caught:
        check_against(TooFew(), [("a", [1.0, 0.0])], MemorySettings())
    assert caught.value.reason == "the model could not embed the reference sentences (ValueError)"


@pytest.mark.parametrize("content", [None, "not json", '{"sentences": [{"text": "a"}]}', '{"sentences": 3}'])
def test_a_reference_file_that_cannot_be_read_gives_nothing_to_check_against(
    tmp_path: Path, content: str | None
) -> None:
    if content is not None:
        (tmp_path / "memory_reference.json").write_text(content, encoding="utf-8")
    assert load_reference(MemorySettings(), tmp_path) == []


def _real(name: str) -> Any:
    """The module's own download function: the session-wide guard in tests/conftest.py swaps it out, and keeps it."""
    found = sys.modules["tests.conftest"]._REAL_DOWNLOADS[name]
    assert (found.__module__, found.__name__) == (name, "_hf_download")
    return found


def test_the_download_hands_every_argument_to_hugging_face_and_gives_a_path_string(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[dict[str, Any]] = []

    def hf_hub_download(**kwargs: Any) -> Path:
        asked.append(kwargs)
        return tmp_path / "model.onnx"

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(hf_hub_download=hf_hub_download))
    found = _real("app.memory.embedder")(repo_id="made/up", filename="model.onnx", token=False)
    assert found == str(tmp_path / "model.onnx")
    assert asked == [{"repo_id": "made/up", "filename": "model.onnx", "token": False}]


class _FakeOrt:
    """Stands in for onnxruntime: records how the session was asked for."""

    class SessionOptions:
        log_severity_level = 0

    def __init__(self) -> None:
        self.made: list[tuple[str, Any, list[str]]] = []

    def InferenceSession(self, path: str, sess_options: Any, providers: list[str]) -> str:
        self.made.append((path, sess_options, providers))
        return "session"


def test_the_session_runs_on_the_cpu_and_logs_errors_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ort = _FakeOrt()
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    opened: object = onnx_session(tmp_path / "model.onnx")
    assert opened == "session"
    [(path, options, providers)] = ort.made
    assert path == str(tmp_path / "model.onnx")
    assert options.log_severity_level == 3 and providers == ["CPUExecutionProvider"]


class _FakeTokenizerFile:
    """Stands in for tokenizers.Tokenizer: records truncation and padding."""

    def __init__(self, pad_id: int | None) -> None:
        self.pad_id = pad_id
        self.calls: list[tuple[str, Any]] = []

    def enable_truncation(self, max_length: int) -> None:
        self.calls.append(("truncation", max_length))

    def token_to_id(self, token: str) -> int | None:
        return self.pad_id

    def enable_padding(self, pad_id: int, pad_token: str) -> None:
        self.calls.append(("padding", (pad_id, pad_token)))


@pytest.mark.parametrize(("pad_id", "used"), [(7, 7), (None, 0)])
def test_the_tokenizer_cuts_to_the_max_length_and_pads_with_pad(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pad_id: int | None, used: int
) -> None:
    made = _FakeTokenizerFile(pad_id)
    opened: list[str] = []

    def from_file(path: str) -> _FakeTokenizerFile:
        opened.append(path)
        return made

    fake = types.SimpleNamespace(Tokenizer=types.SimpleNamespace(from_file=from_file))
    monkeypatch.setitem(sys.modules, "tokenizers", fake)
    tokenizer: object = text_tokenizer(tmp_path / "tokenizer.json", 256)
    assert tokenizer is made
    assert opened == [str(tmp_path / "tokenizer.json")]
    assert made.calls == [("truncation", 256), ("padding", (used, "[PAD]"))]


def test_no_thread_to_load_in_is_a_failed_load_never_a_stuck_one(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 100.0}
    holder = EmbedderHolder(MemorySettings(), lambda s: WordEmbedder(), retry_after_s=60, clock=lambda: clock["now"])

    class NoThread:
        def __init__(self, **kwargs: Any) -> None:
            raise RuntimeError("can't start new thread")

    with monkeypatch.context() as patched:
        patched.setattr(embedder_module, "threading", types.SimpleNamespace(Thread=NoThread))
        with pytest.raises(MemoryUnavailable) as caught:
            holder.get(5.0)
    assert caught.value.reason == "the model could not be loaded (RuntimeError)"
    clock["now"] = 130.0  # within the retry time: not tried again, the same reason at once
    with pytest.raises(MemoryUnavailable, match=r"could not be loaded \(RuntimeError\)"):
        holder.get(0.0)


def test_a_config_that_is_not_a_mapping_gives_no_model_and_one_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    listed = tmp_path / "memory.yaml"
    listed.write_text("- repo\n- revision\n", encoding="utf-8")
    caplog.set_level(logging.WARNING, logger="app.memory")
    settings = load_memory_settings(listed, env={"MEMORY": "on"})
    assert settings == MemorySettings(enabled=True) and not settings.pinned
    assert one_warning(caplog) == "memory: memory.yaml could not be read (ValueError); nothing is recalled"


# --- what lasts: items left out -------------------------------------------------------------------------------------


def test_an_item_that_breaks_the_contract_is_left_out_with_one_line_naming_only_its_kind(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A fault put in on purpose: a brand left out with Always but tied to one category, which PreferenceItem refuses.
    That item is left out and the others still last."""
    brand = {"kind": "brand", "value": "Zenith", "always": True}
    wrong = Lasting("exclusion", "laptop", None, "Never Zenith", None, brand, True, "Never Zenith")
    monkeypatch.setattr(lasting_module, "_leave_outs", lambda rubric: [wrong])
    state = answered(state_for(), "processor_speed", 8.0)
    caplog.set_level(logging.WARNING, logger="app.memory")
    found = lasting_items(state, build_rubric(state))
    assert [i.kind for i in found] == ["weight"]
    assert one_warning(caplog) == "memory: a exclusion was not saved: it breaks the contract (ValidationError)"


def test_nul_in_a_list_value_is_dropped_from_each_item_and_the_id_made_again() -> None:
    rule = HardRule(attribute="ports", operator="in", value=["usb\x00c", "hdmi"], source_text="usb c or hdmi")
    [item] = [i for i in items_of(state_for(hard_rules=[rule])) if i.kind == "hard_rule"]
    assert item.rule is not None and item.rule["value"] == ["usbc", "hdmi"]
    assert item.rule["id"] == HardRule(attribute="ports", operator="in", value=["usbc", "hdmi"], source_text="x").id


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_a_rule_whose_number_the_database_cant_hold_is_not_remembered(value: float) -> None:
    """Bug found in S6-4 R5: Postgres's jsonb refuses Infinity and NaN, so such a rule failed the whole interview's
    save. It is not remembered now, and the interview's other rules still are."""
    endless = HardRule(attribute="battery_hours", operator=">=", value=value, source_text="battery for ever")
    ram = HardRule(attribute="ram_gb", operator=">=", value=16, unit="GB", source_text="at least 16 GB of RAM")
    kept = [i.rule for i in items_of(state_for(hard_rules=[endless, ram])) if i.kind == "hard_rule"]
    assert [r["attribute"] for r in kept if r is not None] == ["ram_gb"]


def test_a_rule_or_leave_out_with_no_words_left_after_cleaning_never_lasts() -> None:
    blank_rule = HardRule(attribute="ram_gb", operator=">=", value=16, unit="GB", source_text="\x00\x01")
    blank_out = Exclusion(kind="brand", value="\x00\x01", always=True)
    state = state_for(hard_rules=[blank_rule], exclusions=[blank_out])
    assert [i for i in items_of(state) if i.kind in ("hard_rule", "exclusion")] == []


# --- recall: rows it skips ------------------------------------------------------------------------------------------


def test_a_row_with_no_embedding_or_one_of_another_width_is_skipped() -> None:
    settings = MemorySettings()
    no_vector = row("weight", vector=[1.0, 0.0], embedding=())
    other_width = row("hard_rule", vector=unit(1, 0, 0), criterion_key=None)
    assert rank([no_vector, other_width], CRITERIA, NOW, settings) == []


def test_an_older_weight_for_the_same_criterion_never_replaces_the_better_one() -> None:
    newer, older = row("weight", days=1), row("weight", days=200)
    [kept] = rank([newer, older], CRITERIA, NOW, MemorySettings(min_score=0.1))
    assert kept.row is newer and kept.criterion_key == "battery_life"


# --- the service: every failure -------------------------------------------------------------------------------------


def test_a_closed_service_recalls_nothing_and_never_raises() -> None:
    store = InMemoryPreferenceStore(clock=lambda: NOW)
    memory = service(store)
    state = answered(state_for(), "processor_speed", 8.0)
    assert memory.remember(A, state, build_rubric(state)) == 1
    assert memory.recall(A, state_for()) != []  # remembered while open
    memory.close()
    assert memory.recall(A, state_for()) == []


def test_a_bug_in_recall_gives_an_empty_list_and_one_line_naming_only_its_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryPreferenceStore(clock=lambda: NOW)
    state = answered(state_for(), "processor_speed", 8.0)
    assert service(store).remember(A, state, build_rubric(state)) == 1

    class Buggy:
        def start(self) -> None:
            pass

        def get(self, timeout: float) -> Any:
            raise KeyError("made-up bug")

    caplog.set_level(logging.WARNING, logger="app.memory")
    assert service(store, holder=Buggy()).recall(A, state_for()) == []
    assert one_warning(caplog) == "memory: nothing recalled: recall failed (KeyError)"


def test_an_interview_with_nothing_lasting_saves_nothing_and_never_asks_for_the_model() -> None:
    embedder = WordEmbedder()
    store = InMemoryPreferenceStore(clock=lambda: NOW)
    state = state_for()  # nothing answered: every weight is a default
    assert service(store, holder=ready_holder(embedder)).remember(A, state, build_rubric(state)) == 0
    assert embedder.calls == [] and store.count() == 0


def test_a_bug_while_saving_saves_nothing_and_logs_one_line(caplog: pytest.LogCaptureFixture) -> None:
    class Broken:
        def embed(self, texts: Any) -> list[list[float]]:
            raise ZeroDivisionError("made-up bug")

    store = InMemoryPreferenceStore(clock=lambda: NOW)
    state = answered(state_for(), "processor_speed", 8.0)
    caplog.set_level(logging.WARNING, logger="app.memory")
    assert service(store, holder=ready_holder(Broken())).remember(A, state, build_rubric(state)) == 0
    assert one_warning(caplog) == "memory: nothing saved: the save failed (ZeroDivisionError)"
    assert store.count() == 0


def _seeded(item: Lasting, user: uuid.UUID = A) -> tuple[InMemoryPreferenceStore, uuid.UUID]:
    store = InMemoryPreferenceStore(clock=lambda: NOW)
    assert store.save(user, [(item, vector_of(item.topic))]) == 1
    [saved] = store.rows(user)
    return store, saved.id


def _weight(text: str = "Battery life: high importance") -> Lasting:
    return Lasting("weight", "laptop", "battery_life", text, 8.0, None, False, "Battery life: how long it lasts")


def _criterion_topic(key: str) -> str:
    criterion = next(c for c in state_for().criteria.criteria if c.key == key)
    return f"{criterion.label}: {criterion.definition}"


@pytest.mark.parametrize(
    "rule",
    [None, {"attribute": "Not A Slug", "operator": ">=", "value": 16, "source_text": "x"}],
    ids=["no-rule", "rule-that-no-longer-fits"],
)
def test_a_remembered_must_have_without_a_rule_that_fits_is_left_out(rule: dict[str, Any] | None) -> None:
    topic = _criterion_topic("processor_speed")
    store, _ = _seeded(Lasting("hard_rule", "laptop", None, "Must have: a fast processor", None, rule, False, topic))
    assert len(store.candidates(A, "laptop")) == 1  # it is a candidate, close to a criterion...
    assert service(store).recall(A, state_for()) == []  # ...but never reaches the interview


def test_a_deleted_preference_mid_edit_is_not_found() -> None:
    store, preference_id = _seeded(_weight())

    class DeletedMeanwhile(InMemoryPreferenceStore):
        def update(self, user_id: uuid.UUID, preference_id: uuid.UUID, change: Change) -> Any:
            store.delete(user_id, preference_id)  # the shopper deleted it in another tab
            return None

        def one(self, user_id: uuid.UUID, preference_id: uuid.UUID) -> Any:
            return store.one(user_id, preference_id)

    memory = service(DeletedMeanwhile())
    assert memory.edit(A, preference_id, PreferenceEdit(weight=2.0)) is None


def test_with_memory_off_an_edit_to_words_keeps_the_old_embedding() -> None:
    store, preference_id = _seeded(_weight())
    before = store.rows(A)[0].embedding
    memory = service(store, settings=MemorySettings(enabled=False))
    edited = memory.edit(A, preference_id, PreferenceEdit(text="Battery life matters most"))
    assert edited is not None and edited.embedding_kept is True
    assert edited.row.text == "Battery life matters most"
    assert store.rows(A)[0].embedding == before


def test_a_bug_while_embedding_new_words_keeps_the_old_embedding_with_one_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Broken:
        def embed(self, texts: Any) -> list[list[float]]:
            raise IndexError("made-up bug")

    store, preference_id = _seeded(_weight())
    before = store.rows(A)[0].embedding
    caplog.set_level(logging.WARNING, logger="app.memory")
    edited = service(store, holder=ready_holder(Broken())).edit(
        A, preference_id, PreferenceEdit(text="Battery life matters most")
    )
    assert edited is not None and edited.embedding_kept is True
    assert store.rows(A)[0].embedding == before
    assert one_warning(caplog) == "memory: an edited preference kept its old embedding (IndexError)"


def test_words_that_clean_to_nothing_are_refused() -> None:
    store, preference_id = _seeded(_weight())
    blank = PreferenceEdit(text="\x00")  # not empty to the contract, but nothing is left once NUL goes
    with pytest.raises(EditRefused, match=r"^The words can't be empty\.$"):
        service(store).edit(A, preference_id, blank)
    assert store.rows(A)[0].text == "Battery life: high importance"


def test_a_new_weight_keeps_the_shoppers_own_words() -> None:
    store, preference_id = _seeded(_weight(text="Battery matters to me"))
    edited = service(store).edit(A, preference_id, PreferenceEdit(weight=3.0))
    assert edited is not None and (edited.row.text, edited.row.weight) == ("Battery matters to me", 3.0)


def test_a_change_that_leaves_the_row_outside_the_contract_is_refused() -> None:
    broken_rule = {"attribute": "ram_gb", "active": True}  # a stored rule that no longer fits HardRule
    item = Lasting("hard_rule", "laptop", None, "Must have: 16 GB", None, broken_rule, False, "16 GB")
    store, preference_id = _seeded(item)
    switch_off = PreferenceEdit(active=False)
    with pytest.raises(EditRefused, match=r"^That change doesn't fit this preference\.$"):
        service(store).edit(A, preference_id, switch_off)
    assert store.rows(A)[0].rule == broken_rule  # nothing was written


# --- the stores -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("save", (A, [])),
        ("candidates", (A, "laptop")),
        ("listing", (A,)),
        ("one", (A, B)),
        ("update", (A, B, Change("x", None, None))),
        ("delete", (A, B)),
        ("delete_all", (A,)),
    ],
)
def test_with_no_database_every_store_call_is_unavailable(method: str, args: tuple[Any, ...]) -> None:
    with pytest.raises(MemoryUnavailable) as caught:
        getattr(NullPreferenceStore(), method)(*args)
    assert caught.value.reason == OFF


def test_an_in_memory_update_of_an_unknown_or_another_users_row_changes_nothing() -> None:
    store, preference_id = _seeded(_weight())
    assert store.update(A, uuid.uuid4(), Change("x", 1.0, None)) is None
    assert store.update(B, preference_id, Change("x", 1.0, None)) is None
    assert store.rows(A)[0].text == "Battery life: high importance"


@pytest.fixture
def down() -> Iterator[PostgresRequestStore]:
    url = "postgresql://" + "shopper:" + FAKE_PASSWORD + f"@127.0.0.1:{closed_port()}/shopsense"
    built = PostgresRequestStore(DatabaseSettings(url=url, timeout_s=0.5))
    yield built
    built.close()


def test_the_preference_store_is_postgres_only_with_a_postgres_request_store(down: PostgresRequestStore) -> None:
    assert isinstance(preference_store_for(down), PostgresPreferenceStore)
    assert isinstance(preference_store_for(InMemoryRequestStore()), NullPreferenceStore)


def test_saving_nothing_never_reaches_the_database(down: PostgresRequestStore) -> None:
    prefs = PostgresPreferenceStore(down)
    assert prefs.save(A, []) == 0
    assert down._pool is None and prefs.breaker.state == "closed"


def test_an_open_breaker_skips_the_database_with_a_plain_reason(down: PostgresRequestStore) -> None:
    prefs = PostgresPreferenceStore(down)
    for _ in range(prefs.breaker.max_failures):
        prefs.breaker.record_failure()
    with pytest.raises(MemoryUnavailable) as caught:
        prefs.candidates(A, "laptop")
    assert caught.value.reason == "the database is skipped for a while after failures"
    assert down._pool is None


def test_a_closed_store_refuses_the_shoppers_controls_with_a_plain_reason(down: PostgresRequestStore) -> None:
    prefs = PostgresPreferenceStore(down)
    prefs._workers.shutdown(wait=True)
    with pytest.raises(MemoryUnavailable) as caught:
        prefs.listing(A)
    assert caught.value.reason == "the database could not be read (the store is closed)"


class _Conn:
    """A pooled connection that records its statements and whether its transaction was rolled back."""

    def __init__(self, on_execute: Any = None) -> None:
        self.on_execute = on_execute
        self.rolled_back = False

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def transaction(self) -> _Conn:
        outer = self

        class Tx:
            def __enter__(self) -> None:
                return None

            def __exit__(self, kind: object, *rest: object) -> None:
                outer.rolled_back = kind is not None

        return Tx()  # type: ignore[return-value]

    def execute(self, sql: str, values: Any) -> Any:
        if self.on_execute is not None:
            self.on_execute()
        return types.SimpleNamespace(fetchone=lambda: None, fetchall=list, rowcount=0)


class _Requests:
    """The parts of PostgresRequestStore the preference store uses: a pool and a time limit."""

    def __init__(self, conn: _Conn, timeout_s: float = 0.5) -> None:
        self._timeout_s = timeout_s
        self.conn = conn

    def _get_pool(self) -> Any:
        return types.SimpleNamespace(connection=lambda timeout: self.conn)


def test_an_edit_that_runs_past_its_time_is_rolled_back_and_reported_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 0.0}
    monkeypatch.setattr(store_module, "time", types.SimpleNamespace(monotonic=lambda: clock["now"]))
    conn = _Conn(on_execute=lambda: clock.update(now=1000.0))  # the statement takes far longer than the limit
    prefs = PostgresPreferenceStore(_Requests(conn))  # type: ignore[arg-type]
    try:
        with pytest.raises(MemoryUnavailable) as caught:
            prefs.update(A, B, Change("Battery life: low importance", 2.0, None))
        assert caught.value.reason == "the database could not be written (TimeoutError)"
        assert conn.rolled_back is True
        assert prefs.breaker._failures == 1
    finally:
        prefs._workers.shutdown(wait=True)


def test_a_control_that_gets_no_answer_in_time_fails_and_counts_once() -> None:
    release = threading.Event()
    conn = _Conn(on_execute=lambda: release.wait(5))
    prefs = PostgresPreferenceStore(_Requests(conn))  # type: ignore[arg-type]
    prefs._control_timeout_s = 0.05
    try:
        with pytest.raises(MemoryUnavailable) as caught:
            prefs.delete(A, B)
        assert caught.value.reason == "the database could not be written in time"
        assert prefs.breaker._failures == 1
    finally:
        release.set()
        prefs._workers.shutdown(wait=True)
