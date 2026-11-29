"""The service's two routes (US-22, D-93): the secret before anything else, at most 16 pairs of at most 2,000
characters, the model's three probabilities per pair, and never a text in a log or an answer. The model is a fake
here: tests/test_model.py checks the real loading with fakes at the library edge."""

from __future__ import annotations

import logging
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import service
from model import ModelUnavailable
from service import HEADER, MAX_CHARS, MAX_PAIRS, ModelHolder, create_app

SECRET = "s" * 40  # made up for these tests
QUOTE = "The battery lasted eleven hours in our made-up loop test."
SENTENCE = "Its battery lasted about eleven hours in testing."


class FakeScorer:
    """Every pair gets [0.1, 0.8, 0.1]; records what it was given. `fail` raises inside scoring."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.pinned = SimpleNamespace(labels=3)
        self.fail = fail
        self.seen: list[list[tuple[str, str]]] = []

    def probabilities(self, pairs: Any) -> list[list[float]]:
        self.seen.append(list(pairs))
        if self.fail is not None:
            raise self.fail
        return [[0.1, 0.8, 0.1] for _ in pairs]


def ready(scorer: Any) -> ModelHolder:
    holder = ModelHolder(lambda: scorer)
    holder.start()
    for _ in range(200):
        if holder.state == "ready":
            break
        time.sleep(0.01)
    return holder


def client(scorer: Any = None, *, secret: str = SECRET, holder: ModelHolder | None = None) -> TestClient:
    model = holder if holder is not None else ready(scorer if scorer is not None else FakeScorer())
    return TestClient(create_app(env={"NLI_SECRET": secret}, holder=model))


def body(n: int = 1, premise: str = QUOTE, hypothesis: str = SENTENCE) -> dict[str, Any]:
    return {"pairs": [{"premise": premise, "hypothesis": hypothesis} for _ in range(n)]}


def test_a_check_gives_three_probabilities_per_pair_in_the_labels_order() -> None:
    scorer = FakeScorer()
    answer = client(scorer).post("/check", json=body(3), headers={HEADER: SECRET})
    assert answer.status_code == 200
    assert answer.json() == {
        "labels": ["contradiction", "entailment", "neutral"],
        "probabilities": [[0.1, 0.8, 0.1]] * 3,
    }
    assert scorer.seen == [[(QUOTE, SENTENCE)] * 3]


@pytest.mark.parametrize(
    "headers", [{}, {HEADER: ""}, {HEADER: "wrong"}, {HEADER: SECRET + "x"}, {HEADER: SECRET[:-1]}]
)
def test_a_wrong_or_missing_secret_gives_401_and_the_model_never_reads_the_body(headers: dict[str, str]) -> None:
    scorer = FakeScorer()
    answer = client(scorer).post("/check", json=body(), headers=headers)
    assert answer.status_code == 401
    assert QUOTE not in answer.text
    assert scorer.seen == []


def test_the_secret_is_checked_before_the_body_so_17_pairs_without_it_is_401() -> None:
    assert client().post("/check", json=body(MAX_PAIRS + 1)).status_code == 401


@pytest.mark.parametrize("secret", ["", "short", " " * 50])
def test_with_no_secret_set_or_a_short_one_every_check_is_refused(secret: str) -> None:
    for given in ("", secret, "short"):
        assert client(secret=secret).post("/check", json=body(), headers={HEADER: given}).status_code == 401


def test_the_secret_is_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    compared: list[tuple[bytes, bytes]] = []

    def compare(a: bytes, b: bytes) -> bool:
        compared.append((a, b))
        return a == b

    monkeypatch.setattr(service.hmac, "compare_digest", compare)
    assert client().post("/check", json=body(), headers={HEADER: SECRET}).status_code == 200
    assert compared == [(SECRET.encode(), SECRET.encode())]


def test_16_pairs_pass_and_17_give_422_without_echoing_any_text() -> None:
    assert MAX_PAIRS == 16  # the worst input stays at or under 450 MB in four runs in a row (S5-4c review)
    session = client()
    assert session.post("/check", json=body(MAX_PAIRS), headers={HEADER: SECRET}).status_code == 200
    answer = session.post("/check", json=body(MAX_PAIRS + 1), headers={HEADER: SECRET})
    assert answer.status_code == 422
    assert QUOTE not in answer.text and SENTENCE not in answer.text


@pytest.mark.parametrize(
    "sent",
    [
        body(premise="x" * (MAX_CHARS + 1)),
        body(hypothesis="y" * (MAX_CHARS + 1)),
        body(premise=""),
        {"pairs": []},
        {"pairs": [{"premise": QUOTE}]},
        {"pairs": [{"premise": QUOTE, "hypothesis": SENTENCE, "request": "a private word"}]},
        {"other": 1},
    ],
    ids=[
        "premise too long",
        "hypothesis too long",
        "empty text",
        "no pairs",
        "no hypothesis",
        "extra field",
        "no list",
    ],
)
def test_a_body_that_is_not_pairs_of_the_right_size_gives_422(sent: dict[str, Any]) -> None:
    answer = client().post("/check", json=sent, headers={HEADER: SECRET})
    assert answer.status_code == 422
    assert "private word" not in answer.text and QUOTE not in answer.text


def test_2000_characters_is_the_most_a_text_may_hold() -> None:
    sent = body(premise="p" * MAX_CHARS, hypothesis="h" * MAX_CHARS)
    assert client().post("/check", json=sent, headers={HEADER: SECRET}).status_code == 200


@pytest.mark.parametrize("length", [str(service.MAX_BODY_BYTES + 1), "lots"])
def test_a_body_bigger_than_16_full_pairs_is_refused_before_it_is_read(length: str) -> None:
    scorer = FakeScorer()
    answer = client(scorer).post(
        "/check", content=b"{}", headers={HEADER: SECRET, "content-length": length, "content-type": "application/json"}
    )
    assert answer.status_code == 413
    assert scorer.seen == []


def test_a_body_without_its_length_is_refused_before_it_is_read() -> None:
    scorer = FakeScorer()
    chunks = iter([b'{"pairs": [{"premise": "a", ', b'"hypothesis": "b"}]}'])  # sent chunked: no Content-Length
    answer = client(scorer).post("/check", content=chunks, headers={HEADER: SECRET, "content-type": "application/json"})
    assert answer.status_code == 411
    assert scorer.seen == []


def test_health_answers_at_once_and_says_whether_the_model_is_ready() -> None:
    gate = threading.Event()

    def slow() -> Any:
        gate.wait(5)
        return FakeScorer()

    holder = ModelHolder(slow)
    with TestClient(create_app(env={"NLI_SECRET": SECRET}, holder=holder)) as session:
        started = time.monotonic()
        answer = session.get("/health")
        assert time.monotonic() - started < 1.0
        assert answer.status_code == 200
        assert answer.json()["status"] == "ok" and answer.json()["model"] == "loading"
        busy = session.post("/check", json=body(), headers={HEADER: SECRET})
        assert busy.status_code == 503 and "loading" in busy.json()["detail"]
        gate.set()
        for _ in range(200):
            if session.get("/health").json()["model"] == "ready":
                break
            time.sleep(0.01)
        assert session.post("/check", json=body(), headers={HEADER: SECRET}).status_code == 200


def test_health_needs_no_secret_and_reports_the_memory() -> None:
    found = client().get("/health").json()
    assert found["model"] == "ready"
    assert found["peak_mb"] >= found["now_mb"] > 0


def test_a_model_that_fails_to_load_gives_503_with_its_reason_and_is_tried_again_later() -> None:
    tries: list[int] = []
    now = [0.0]

    def broken() -> Any:
        tries.append(1)
        raise ModelUnavailable("the download failed (ConnectError)")

    holder = ModelHolder(broken, retry_after_s=600.0, clock=lambda: now[0])
    holder.start()
    for _ in range(200):
        if holder.state == "failed":
            break
        time.sleep(0.01)
    session = client(holder=holder)
    answer = session.post("/check", json=body(), headers={HEADER: SECRET})
    assert answer.status_code == 503 and answer.json() == {"detail": "the download failed (ConnectError)"}
    assert len(tries) == 1  # not again within RETRY_AFTER_S
    now[0] = 601.0
    session.get("/health")
    for _ in range(200):
        if len(tries) == 2 and holder.state == "failed":
            break
        time.sleep(0.01)
    assert len(tries) == 2


def test_a_library_bug_while_loading_is_a_failed_load(caplog: pytest.LogCaptureFixture) -> None:
    def bug() -> Any:
        raise RuntimeError("boom")

    holder = ModelHolder(bug)
    with caplog.at_level(logging.WARNING, logger="nli_service"):
        holder.start()
        for _ in range(200):
            if holder.state == "failed":
                break
            time.sleep(0.01)
    with pytest.raises(ModelUnavailable, match=r"could not be loaded \(RuntimeError\)"):
        holder.get()
    assert holder.state == "failed"


def test_a_holder_not_yet_started_says_so() -> None:
    holder = ModelHolder(FakeScorer)
    assert holder.state == "not started"


def test_a_scoring_failure_gives_500_and_logs_its_type_only(caplog: pytest.LogCaptureFixture) -> None:
    secret_word = "made-up-quote-text"
    scorer = FakeScorer(fail=ValueError(secret_word))
    with caplog.at_level(logging.DEBUG):
        answer = client(scorer).post("/check", json=body(premise=secret_word), headers={HEADER: SECRET})
    assert answer.status_code == 500 and secret_word not in answer.text
    assert any("ValueError" in r.getMessage() for r in caplog.records)
    assert all(secret_word not in r.getMessage() for r in caplog.records)


def test_no_text_is_ever_logged_on_a_check(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        session = client()
        session.post("/check", json=body(2), headers={HEADER: SECRET})
        session.post("/check", json=body(MAX_PAIRS + 1), headers={HEADER: SECRET})
        session.post("/check", json=body(), headers={HEADER: "wrong"})
    assert all(QUOTE not in r.getMessage() and SENTENCE not in r.getMessage() for r in caplog.records)


def test_one_batch_is_scored_at_a_time() -> None:
    inside: list[int] = []
    most: list[int] = [0]
    lock = threading.Lock()

    class Slow(FakeScorer):
        def probabilities(self, pairs: Any) -> list[list[float]]:
            with lock:
                inside.append(1)
                most[0] = max(most[0], len(inside))
            time.sleep(0.05)
            with lock:
                inside.pop()
            return super().probabilities(pairs)

    session = client(Slow())
    threads = [
        threading.Thread(target=lambda: session.post("/check", json=body(), headers={HEADER: SECRET})) for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert most[0] == 1


def test_the_api_has_no_docs_or_schema_pages() -> None:
    session = client()
    assert [session.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")] == [404, 404, 404]


def test_the_default_app_reads_its_secret_and_cache_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(service, "load_scorer", lambda cache: seen.append(cache) or FakeScorer())
    app = create_app(env={"NLI_SECRET": SECRET, "NLI_CACHE_DIR": str(tmp_path)})
    with TestClient(app) as session:
        for _ in range(200):
            if session.get("/health").json()["model"] == "ready":
                break
            time.sleep(0.01)
        assert session.post("/check", json=body(), headers={HEADER: SECRET}).status_code == 200
    assert seen == [tmp_path]
    default = create_app(env={"NLI_SECRET": SECRET})
    assert default.state.model is not None
    assert service.default_load({})  # with no NLI_CACHE_DIR: .model-cache/ beside the service


def test_the_module_app_is_built_from_the_process_environment() -> None:
    assert service.app.state.model.state in ("not started", "loading", "ready", "failed")


def test_16_full_pairs_fit_the_body_limit() -> None:
    sent = body(MAX_PAIRS, premise="é" * MAX_CHARS, hypothesis="₹" * MAX_CHARS)
    assert client().post("/check", json=sent, headers={HEADER: SECRET}).status_code == 200
