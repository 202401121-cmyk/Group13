"""US-22, S5-4c (D-93, P-49): NLI=remote sends the check's pairs to the citation service (nli_service/).

At most 16 pairs and 2 seconds a call; the service down, slow or answering wrongly gives the same fallback as a missing
model, with one log line; NLI=remote without a usable NLI_URL and NLI_SECRET is off; the wake call never delays a
search; and what is sent is only public quotes and evidence sentences (D-91). The internet is an httpx transport."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest

import app.contracts as C
from app.contracts import examples
from app.explain import ExplainStage, nli_remote
from app.explain import nli as nli_module
from app.explain.nli import NliHolder, NliUnavailable, clear_shared_nli, sentence_probabilities, shared_nli
from app.explain.nli_remote import CALL_TIMEOUT_S, HEADER, MAX_PAIRS, WAKE_EVERY_S, RemoteHolder, RemoteNli
from app.explain.nli_settings import NliSettings, load_nli_settings, nli_mode
from app.pipeline import InMemoryResultStore, PipelineRunner, SearchStages
from tests.unit.test_sample_label import stub_stages

from .build import NOVA, claim, contribution, ranked
from .test_stage import POST, PRIORITIES, ByProduct, _claims, _ctx, _input, _settings

URL = "https://nli.example"
SECRET = "s" * 40  # made up for these tests
LABELS = ["contradiction", "entailment", "neutral"]


def remote(**changes: Any) -> NliSettings:
    return _settings(**{"remote_url": URL, "remote_secret": SECRET, **changes})


class Service:
    """The citation service on the fake internet: every pair gets `entailment`; records each request."""

    def __init__(
        self,
        entailment: float = 0.99,
        *,
        status: int = 200,
        answer: Callable[[dict[str, Any]], Any] | None = None,
        wait: float = 0.0,
        down: bool = False,
    ) -> None:
        self.entailment = entailment
        self.status = status
        self.answer = answer
        self.wait = wait
        self.down = down
        self.requests: list[httpx.Request] = []
        self.health = threading.Event()

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._handle))

    def checks(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.url.path == "/check"]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        if request.url.path == "/health":
            self.health.set()
            return httpx.Response(200, json={"status": "ok", "model": "ready"})
        if self.wait:
            time.sleep(self.wait)
        body = json.loads(request.content)
        if self.answer is not None:
            return httpx.Response(self.status, json=self.answer(body))
        rows = [[0.0, self.entailment, 1.0 - self.entailment] for _ in body["pairs"]]
        return httpx.Response(self.status, json={"labels": LABELS, "probabilities": rows})


def scorer(service: Service, **changes: Any) -> RemoteNli:
    return RemoteNli(remote(**changes), service.client())


# --- the settings: NLI=remote, NLI_URL, NLI_SECRET --------------------------------------------------------------------


def test_nli_remote_with_an_address_and_a_secret_asks_the_service() -> None:
    settings = load_nli_settings(env={"NLI": " Remote ", "NLI_URL": f"{URL}/", "NLI_SECRET": SECRET})
    assert settings.enabled and settings.remote and settings.pinned
    assert settings.remote_url == URL  # no trailing slash
    assert settings.remote_secret.get_secret_value() == SECRET
    assert SECRET not in repr(settings) and SECRET not in str(settings)


@pytest.mark.parametrize(
    ("env", "said"),
    [
        ({}, "NLI_URL is not set"),
        ({"NLI_URL": "  ", "NLI_SECRET": SECRET}, "NLI_URL is not set"),
        ({"NLI_URL": "http://nli.example", "NLI_SECRET": SECRET}, "not an https address"),
        ({"NLI_URL": "nli.example", "NLI_SECRET": SECRET}, "not an https address"),
        ({"NLI_URL": "ftp://nli.example", "NLI_SECRET": SECRET}, "not an https address"),
        ({"NLI_URL": URL}, "NLI_SECRET is unset or shorter"),
        ({"NLI_URL": URL, "NLI_SECRET": "short"}, "NLI_SECRET is unset or shorter"),
    ],
    ids=["no url", "blank url", "plain http", "no scheme", "other scheme", "no secret", "short secret"],
)
def test_nli_remote_without_a_usable_service_is_off_with_one_log_line(
    env: dict[str, str], said: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.explain.nli_settings"):
        settings = load_nli_settings(env={"NLI": "remote", **env})
    assert not settings.enabled and not settings.remote
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 1 and said in lines[0]
    assert SECRET not in caplog.text


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_plain_http_is_allowed_only_to_this_machine(host: str) -> None:
    settings = load_nli_settings(env={"NLI": "remote", "NLI_URL": f"http://{host}:8765", "NLI_SECRET": SECRET})
    assert settings.remote and settings.enabled


def test_remote_is_a_mode_of_its_own_and_on_and_off_are_unchanged() -> None:
    assert [nli_mode({"NLI": v}) for v in ("", "on", "OFF", "remote", "maybe")] == ["on", "on", "off", "remote", "on"]
    on = load_nli_settings(env={"NLI_URL": URL, "NLI_SECRET": SECRET})
    assert on.enabled and not on.remote  # NLI=on keeps the model in this process, whatever NLI_URL says
    assert not load_nli_settings(env={"NLI": "off", "NLI_URL": URL, "NLI_SECRET": SECRET}).enabled


# --- the client -------------------------------------------------------------------------------------------------------


def test_a_check_posts_the_pairs_with_the_secret_and_reads_the_entailment_probability() -> None:
    service = Service(0.97)
    assert scorer(service).entailment([("a quote", "a sentence"), ("another quote", "another sentence")]) == [0.97] * 2
    (request,) = service.requests
    assert str(request.url) == f"{URL}/check" and request.method == "POST"
    assert request.headers[HEADER] == SECRET
    assert json.loads(request.content) == {
        "pairs": [
            {"premise": "a quote", "hypothesis": "a sentence"},
            {"premise": "another quote", "hypothesis": "another sentence"},
        ]
    }


def test_more_than_16_pairs_go_in_calls_of_at_most_16() -> None:
    assert MAX_PAIRS == 16  # the service's largest batch (nli_service/service.py)
    service = Service()
    found = scorer(service).entailment([(f"quote {i}", f"sentence {i}") for i in range(2 * MAX_PAIRS + 2)])
    assert len(found) == 34
    assert [len(c["pairs"]) for c in service.checks()] == [16, 16, 2]


def test_no_pairs_make_no_call_and_a_quote_is_one_premise() -> None:
    service = Service()
    assert scorer(service).entailment([]) == []
    assert scorer(service).premises("A quote of up to 600 characters.") == ["A quote of up to 600 characters."]
    assert service.requests == []


def test_each_call_waits_at_most_2_seconds_by_default() -> None:
    assert CALL_TIMEOUT_S == 2.0
    assert RemoteNli(remote()).timeout_s == 2.0


@pytest.mark.parametrize(
    ("service", "reason"),
    [
        (Service(down=True), "could not be reached (ConnectError)"),
        (Service(status=401), "answered HTTP 401"),
        (Service(status=503), "answered HTTP 503"),
        (Service(status=422), "answered HTTP 422"),
        (Service(answer=lambda b: ["not", "a", "mapping"]), "not probabilities per pair"),
        (Service(answer=lambda b: {"labels": LABELS, "probabilities": []}), "not probabilities per pair"),
        (Service(answer=lambda b: {"labels": LABELS, "probabilities": [[0.5, 0.5]]}), "not probabilities per pair"),
        (
            Service(answer=lambda b: {"labels": LABELS, "probabilities": [[0.0, 1.5, 0.0]]}),
            "not probabilities per pair",
        ),
        (
            Service(
                answer=lambda b: {"labels": ["entailment", "neutral", "contradiction"], "probabilities": [[1, 0, 0]]}
            ),
            "labels are not the model's",
        ),
        (Service(answer=lambda b: {"labels": LABELS[:2], "probabilities": [[1, 0]]}), "labels are not the model's"),
    ],
    ids=["down", "401", "503", "422", "not json object", "too few rows", "short row", "out of range", "order", "count"],
)
def test_a_service_that_is_down_refuses_or_answers_wrongly_is_unavailable(service: Service, reason: str) -> None:
    with pytest.raises(NliUnavailable) as caught:
        scorer(service).entailment([("a quote", "a sentence")])
    assert reason in caught.value.reason


def test_an_answer_that_is_not_json_is_unavailable() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>")))
    with pytest.raises(NliUnavailable, match="not probabilities per pair"):
        RemoteNli(remote(), client).entailment([("a quote", "a sentence")])


@pytest.mark.timing
def test_a_call_slower_than_its_limit_is_unavailable_and_not_waited_for() -> None:
    service = Service(wait=0.6)
    started = time.monotonic()
    with pytest.raises(NliUnavailable, match=r"took longer than 0.2 s"):
        RemoteNli(remote(), service.client(), timeout_s=0.2).entailment([("a quote", "a sentence")])
    assert time.monotonic() - started < 0.5


def test_a_text_over_2000_characters_is_never_sent() -> None:
    service = Service()
    with pytest.raises(NliUnavailable, match="longer than the citation service reads"):
        scorer(service).entailment([("q" * 2001, "a sentence")])
    with pytest.raises(NliUnavailable):
        scorer(service).entailment([("a quote", "s" * 2001)])
    assert service.requests == []


def test_the_service_is_reached_through_the_checks_one_interface() -> None:
    service = Service(0.95)
    found = sentence_probabilities(scorer(service), [("sentence one", ["quote a", "quote b"]), ("two", [])], 5.0)
    assert found == [0.95, 0.0]
    assert [p["premise"] for p in service.checks()[0]["pairs"]] == ["quote a", "quote b"]


# --- the holder, the wake call and the shared holder ------------------------------------------------------------------


def test_the_holder_is_always_ready_with_the_services_scorer() -> None:
    holder = RemoteHolder(remote(), Service().client())
    assert holder.get(0.0) is holder.scorer
    assert isinstance(holder, NliHolder)


@pytest.mark.timing
def test_the_wake_call_never_delays_a_search() -> None:
    gate = threading.Event()
    asked = threading.Event()

    def asleep(request: httpx.Request) -> httpx.Response:
        asked.set()
        gate.wait(5)  # a free host starting up
        return httpx.Response(200, json={"status": "ok"})

    holder = RemoteHolder(remote(), httpx.Client(transport=httpx.MockTransport(asleep)))
    started = time.monotonic()
    ExplainStage(ByProduct(), settings=remote(), nli=holder)
    assert time.monotonic() - started < 0.2
    assert asked.wait(2)
    gate.set()


def test_each_search_wakes_the_service_once_with_one_get_health() -> None:
    service = Service()
    holder = RemoteHolder(remote(), service.client())
    ExplainStage(ByProduct(), settings=remote(), nli=holder)
    assert service.health.wait(2)
    time.sleep(0.05)
    assert [(r.method, str(r.url)) for r in service.requests] == [("GET", f"{URL}/health")]
    assert HEADER not in service.requests[0].headers  # /health needs no secret, so none is sent


def test_a_wake_call_that_fails_is_silent(caplog: pytest.LogCaptureFixture) -> None:
    service = Service(down=True)
    holder = RemoteHolder(remote(), service.client())
    with caplog.at_level(logging.DEBUG, logger="app.explain"):
        holder.start()
        for _ in range(100):
            if service.requests:
                break
            time.sleep(0.01)
        time.sleep(0.05)
    assert service.requests and caplog.records == []


class Clock:
    def __init__(self) -> None:
        self.now = 500.0

    def __call__(self) -> float:
        return self.now


def _wakes(service: Service) -> int:
    return sum(r.url.path == "/health" for r in service.requests)


def _settled(holder: RemoteHolder) -> None:
    """Every wake thread this holder started has ended."""
    for thread in threading.enumerate():
        if thread.name == "nli-wake":
            thread.join(timeout=2.0)
    assert not holder._waking


def test_a_search_built_twice_wakes_the_service_once() -> None:
    """S6-9 (#182): early research builds the search's stages during the interview and the confirm builds them again,
    each calling start(). The service answered the first wake moments ago, so the second sends nothing."""
    service = Service()
    clock = Clock()
    holder = RemoteHolder(remote(), service.client(), clock=clock)
    ExplainStage(ByProduct(), settings=remote(), nli=holder)  # the early job's stages
    _settled(holder)
    clock.now += 120.0  # the interview goes on
    ExplainStage(ByProduct(), settings=remote(), nli=holder)  # the confirmed search's own
    _settled(holder)
    assert _wakes(service) == 1


def test_a_wake_still_on_its_way_is_never_sent_twice() -> None:
    gate = threading.Event()
    asked: list[httpx.Request] = []

    def asleep(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        gate.wait(5)  # a free host starting up
        return httpx.Response(200, json={"status": "ok"})

    holder = RemoteHolder(remote(), httpx.Client(transport=httpx.MockTransport(asleep)))
    holder.start()
    for _ in range(200):
        if asked:
            break
        time.sleep(0.01)
    holder.start()
    holder.start()
    gate.set()
    _settled(holder)
    assert len(asked) == 1


def test_the_service_is_woken_again_once_its_last_answer_is_old() -> None:
    service = Service()
    clock = Clock()
    holder = RemoteHolder(remote(), service.client(), clock=clock)
    holder.start()
    _settled(holder)
    clock.now += WAKE_EVERY_S - 1.0
    holder.start()
    _settled(holder)
    assert _wakes(service) == 1
    clock.now += 1.0  # the host may be near its 15 minutes asleep: the next search wakes it
    holder.start()
    _settled(holder)
    assert _wakes(service) == 2
    assert WAKE_EVERY_S + 150.0 < 15 * 60.0  # a whole search (150 s) still ends before a woken host sleeps again


def test_a_wake_that_failed_is_tried_again_by_the_next_search() -> None:
    service = Service(down=True)
    holder = RemoteHolder(remote(), service.client(), clock=Clock())
    holder.start()
    _settled(holder)
    holder.start()
    _settled(holder)
    assert _wakes(service) == 2


@pytest.mark.parametrize("status", [502, 503, 404])
def test_a_wake_the_host_answered_with_an_error_is_tried_again(status: int) -> None:
    asked: list[httpx.Request] = []

    def starting(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(status)  # the host's own page while the service starts or redeploys

    holder = RemoteHolder(remote(), httpx.Client(transport=httpx.MockTransport(starting)), clock=Clock())
    holder.start()
    _settled(holder)
    holder.start()
    _settled(holder)
    assert len(asked) == 2


def test_with_no_thread_to_be_had_the_next_search_tries_again(monkeypatch: pytest.MonkeyPatch) -> None:
    service = Service()
    holder = RemoteHolder(remote(), service.client())

    class NoThread:
        def __init__(self, *_: Any, **__: Any) -> None:
            raise RuntimeError("can't start new thread")

    with monkeypatch.context() as patch:
        patch.setattr(nli_remote.threading, "Thread", NoThread)
        holder.start()
    assert not holder._waking
    holder.start()
    _settled(holder)
    assert _wakes(service) == 1


def test_with_no_thread_to_be_had_the_wake_call_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    class NoThread:
        def __init__(self, *_: Any, **__: Any) -> None:
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(nli_remote.threading, "Thread", NoThread)
    RemoteHolder(remote(), Service().client()).start()  # no error


def test_the_shared_holder_is_the_services_for_nli_remote_and_the_models_otherwise() -> None:
    clear_shared_nli()
    try:
        first = shared_nli(remote())
        assert isinstance(first, RemoteHolder) and shared_nli(remote()) is first
        assert shared_nli(remote(remote_url="https://other.example")) is not first
        assert shared_nli(remote(remote_secret="t" * 40)) is not first
        local = shared_nli(_settings())
        assert type(local) is NliHolder
        assert all(SECRET not in str(key) for key in nli_module._holders)
    finally:
        clear_shared_nli()


def test_by_default_the_holder_has_its_own_http_client() -> None:
    assert isinstance(RemoteNli(remote()).http, httpx.Client)


# --- the stage: the check through the service, and its fallback -------------------------------------------------------


def test_with_the_service_up_each_product_is_checked_by_it() -> None:
    service = Service(0.99)
    holder = RemoteHolder(remote(), service.client())
    out = ExplainStage(ByProduct(), settings=remote(), nli=holder).run(_input(), _ctx())
    assert [e.method for e in out.explanations[:3]] == ["llm_checked"] * 3
    assert len(service.checks()) == 3  # one call per product


@pytest.mark.parametrize(
    ("service", "reason"),
    [
        (Service(down=True), "could not be reached"),
        (Service(status=503), "answered HTTP 503"),
        (Service(status=401), "answered HTTP 401"),
    ],
    ids=["down", "asleep or loading", "wrong secret"],
)
def test_the_service_down_or_refusing_gives_the_fallback_with_one_log_line(
    service: Service, reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    holder = RemoteHolder(remote(), service.client())
    with caplog.at_level(logging.INFO, logger="app.explain"):
        out = ExplainStage(ByProduct(), settings=remote(), nli=holder).run(_input(), _ctx())
    assert [e.method for e in out.explanations[:3]] == ["llm_unchecked"] * 3
    assert all(s.supported is None for e in out.explanations for s in e.sentences)
    lines = [r.getMessage() for r in caplog.records if "fell back" in r.getMessage()]
    assert len(lines) == 1 and reason in lines[0]
    assert all(r.levelno < logging.WARNING for r in caplog.records)  # nothing else to say: one INFO line
    assert len(service.checks()) <= 1  # the first failure falls back for the rest


@pytest.mark.timing
@pytest.mark.slow
def test_the_service_slower_than_2_seconds_gives_the_fallback_with_one_log_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service = Service(wait=2.5)
    holder = RemoteHolder(remote(), service.client())
    started = time.monotonic()
    with caplog.at_level(logging.INFO, logger="app.explain"):
        out = ExplainStage(ByProduct(), settings=remote(), nli=holder).run(_input(), _ctx())
    assert time.monotonic() - started < 2.4  # 2 s for the call, never the service's 2.5 s
    assert [e.method for e in out.explanations[:3]] == ["llm_unchecked"] * 3
    lines = [r.getMessage() for r in caplog.records if "fell back" in r.getMessage()]
    assert len(lines) == 1 and "took longer than 2 s" in lines[0]


def test_nli_remote_without_an_address_never_calls_anything_and_uses_the_6_word_rule() -> None:
    settings = load_nli_settings(env={"NLI": "remote"})
    out = ExplainStage(ByProduct(), settings=settings).run(_input(), _ctx())
    assert [e.method for e in out.explanations[:3]] == ["llm_unchecked"] * 3


# --- D-91: what reaches the service -----------------------------------------------------------------------------------

SHOPPER_CRITERION = "zorblaxian_hinge_feel"  # made up: a criterion the shopper named in the interview
SHOPPER_WORD = "zorblaxian"
VIDEO = "https://www.youtube.com/watch?v=madeup01"
VIDEO_COMMENT = "the hinge on mine creaked after a week, total letdown honestly"


def test_the_payload_holds_only_public_quotes_and_evidence_sentences() -> None:
    """Never the shopper's words or criterion names, and never Reddit or video comment text (D-91, D-53)."""
    hinge = "The hinge opens with one finger and stays put at any angle."
    product = ranked(
        NOVA,
        1,
        contribution("battery_life", 8.0, 0.4),
        contribution("keyboard_comfort", 9.0, 0.3),
        contribution(SHOPPER_CRITERION, 7.0, 0.3),
    )
    claims = [
        *[c for c in _claims(reddit=True) if c.product_mention == NOVA],
        claim(NOVA, SHOPPER_CRITERION, quote=hinge),
        claim(NOVA, SHOPPER_CRITERION, 3, quote=VIDEO_COMMENT, url=VIDEO),
    ]
    inp = C.ExplainInput(ranked=[product], claims=claims, user_priorities=[SHOPPER_CRITERION, *PRIORITIES])
    service = Service()
    llm = ByProduct()
    out = ExplainStage(llm, settings=remote(), nli=RemoteHolder(remote(), service.client())).run(inp, _ctx())
    assert out.explanations[0].method == "llm_checked"
    pairs = [p for check in service.checks() for p in check["pairs"]]
    public = {c.quote for c in claims if "reddit" not in str(c.source_url) and "youtube" not in str(c.source_url)}
    assert hinge in {p["premise"] for p in pairs}, "the check proves nothing unless the shopper's criterion crossed"
    assert {p["premise"] for p in pairs} <= public
    sent = json.dumps(service.checks())
    for text in (SHOPPER_WORD, SHOPPER_CRITERION, POST, VIDEO_COMMENT, *PRIORITIES):
        assert text not in sent, text
    assert all(set(c) == {"pairs"} for c in service.checks())
    assert all(set(p) == {"premise", "hypothesis"} for p in pairs)


def test_no_word_of_the_shoppers_request_reaches_the_service_in_a_whole_search() -> None:
    service = Service()
    explain = ExplainStage(ByProduct(), settings=remote(), nli=RemoteHolder(remote(), service.client()))
    stages = SearchStages(**{**vars(stub_stages()), "explain": explain})
    request = C.SearchRequest(
        session_id=examples.SESSION_ID, raw_query=f"a {SHOPPER_WORD} laptop for coding", rubric=examples.rubric()
    )
    result = PipelineRunner(stages, InMemoryResultStore()).run(request)
    assert service.checks(), "the check proves nothing without a call to the service"
    sent = json.dumps(service.checks())
    assert SHOPPER_WORD not in sent and request.raw_query not in sent
    reddit = [c.quote for c in examples.claims() if "reddit.com" in str(c.source_url)]
    assert reddit and all(quote not in sent for quote in reddit)
    # the shopper's criteria by name (a one-word key such as "weight" is also an ordinary word a public quote may hold)
    assert all(w.key not in sent for w in request.rubric.weights if "_" in w.key)
    assert result.explanations


def test_a_call_still_waiting_for_a_worker_when_its_time_runs_out_is_never_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    gate = threading.Event()
    busy = ThreadPoolExecutor(max_workers=1)
    busy.submit(gate.wait, 5)  # the one worker is taken
    monkeypatch.setattr(nli_remote, "_calls", busy)
    service = Service()
    with pytest.raises(NliUnavailable, match="took longer than"):
        RemoteNli(remote(), service.client(), timeout_s=0.1).entailment([("a quote", "a sentence")])
    gate.set()
    busy.shutdown(wait=True)
    assert service.requests == []  # cancelled before it started
