"""The LLM wrapper's rarer paths (US-26, US-31, US-39, US-46, S5-6a): room that can never be had, a hedged attempt
that raised, a bigger retry the model's window can't give, Groq's public share given back, a transport error of
another kind, headers that arrive past the attempt's time, and the real client built from the environment.

Every provider is a fake (FakeAdapter, CuttingAdapter or an httpx MockTransport): no real API is called, no key is
real, and .env is never read.
"""

from __future__ import annotations

import logging
from concurrent.futures import Future
from datetime import date

import httpx
import pytest

from app.contracts import DataClass, Difficulty, LLMTask, LLMUnavailable, Provider
from app.llm import InMemoryCallLog, WrapperLLMClient, load_llm_config
from app.llm import client as client_module
from app.llm.client import CUT_OFF_ROOM
from app.llm.config import ENV_OVERRIDES, LLMConfig
from app.llm.errors import ProviderError, ProviderTimeout
from app.llm.fitting import estimate_tokens, fit
from app.llm.limits import Booking, RateLimiter
from app.llm.output import build_system_prompt
from app.llm.pool import ModelPool
from app.llm.providers import Adapter, OpenAICompatibleAdapter
from tests.fakes.llm import FakeAdapter
from tests.faults.llm.test_cut_off_retry import PAGE, Answer, CuttingAdapter
from tests.faults.llm.test_cut_off_retry import _config as cut_off_config

from .test_client import SYSTEM, _client, _records

BULK = LLMTask.EXTRACT_CLAIMS  # chunkable bulk work: it waits for a provider's own pace
PUBLIC, PRIVATE, LONG = DataClass.PUBLIC, DataClass.PRIVATE, Difficulty.LONG


class _NeverRoom(RateLimiter):
    """A provider's limit with no room now and none ever (a call bigger than its minute)."""

    def try_book(self, tokens: int, keep_free: int = 0) -> Booking | None:
        return None

    def seconds_until_room(self, tokens: int, keep_free: int = 0) -> float | None:
        return None


# --- room ------------------------------------------------------------------------------------------------------------


def test_a_call_bigger_than_every_models_input_budget_has_no_room() -> None:
    client = _client({Provider.GROQ: FakeAdapter(Provider.GROQ)})
    assert client.room_in(BULK, PRIVATE, 100, 100) == 0.0  # a page of ordinary size fits now
    assert client.room_in(BULK, PRIVATE, 10**9, 100) is None  # no model could ever take this one


def test_a_providers_limit_that_can_never_fit_the_call_has_no_room() -> None:
    client = _client({Provider.MISTRAL: FakeAdapter(Provider.MISTRAL)}, limiters={Provider.MISTRAL: _NeverRoom()})
    assert client.room_in(BULK, PUBLIC, 100, 100) is None


def test_bulk_work_never_waits_on_a_limit_that_can_never_fit_it() -> None:
    mistral = FakeAdapter(Provider.MISTRAL)
    client = _client({Provider.MISTRAL: mistral}, limiters={Provider.MISTRAL: _NeverRoom()})
    with pytest.raises(LLMUnavailable):
        client.complete(BULK, SYSTEM, "A made-up page.", Answer, data_class=PUBLIC, difficulty=LONG)
    assert mistral.calls == []  # nothing was sent
    assert _records(client) == [(Provider.MISTRAL, "rate_limited", "as_is")]


# --- the hedge -------------------------------------------------------------------------------------------------------


def test_a_hedged_attempt_that_raised_gives_no_answer(caplog: pytest.LogCaptureFixture) -> None:
    raised: Future[tuple[Answer | None, str]] = Future()
    raised.set_exception(RuntimeError("a made-up bug in an adapter"))
    answered: Future[tuple[Answer | None, str]] = Future()
    answered.set_result((Answer(product="Nova Book 14"), "go"))
    with caplog.at_level(logging.WARNING, logger="app.llm.client"):
        assert WrapperLLMClient._answer_of(raised) is None  # type: ignore[arg-type]
    assert WrapperLLMClient._answer_of(answered) == Answer(product="Nova Book 14")  # type: ignore[arg-type]
    assert "llm hedge: an attempt raised RuntimeError" in caplog.text


# --- the bigger retry of a cut-off answer (S5-6a) --------------------------------------------------------------------


def _small_gemini(window: int) -> WrapperLLMClient:
    """Gemini alone on the public route, with a window of `window` tokens and a large answer limit."""
    raw = cut_off_config([Provider.GEMINI]).model_dump()
    for model in raw["models"]:
        if model["provider"] == Provider.GEMINI:
            model["context_window_tokens"], model["max_output_tokens"] = window, 100_000
    config = LLMConfig.model_validate(raw)
    gemini = CuttingAdapter(Provider.GEMINI, needs=2600)
    typed: dict[Provider, Adapter] = {Provider.GEMINI: gemini}
    return WrapperLLMClient(
        config, typed, InMemoryCallLog(), limiters={}, pool=ModelPool(config.pool, sleep=lambda _: None)
    )


def _rooms(client: WrapperLLMClient) -> list[int]:
    adapter = client.adapters[Provider.GEMINI]
    assert isinstance(adapter, CuttingAdapter)
    with pytest.raises(LLMUnavailable):
        client.complete(BULK, SYSTEM, PAGE, Answer, data_class=PUBLIC, difficulty=LONG, max_output_tokens=2000)
    return adapter.rooms


def test_a_window_too_small_for_the_bigger_room_retries_at_the_room_it_had() -> None:
    # 90% of 4,400 is 3,960: room for a 2,000-token answer beside the page, never for 4,000
    assert int(4400 * 0.9) < 2000 * CUT_OFF_ROOM
    assert _rooms(_small_gemini(4400)) == [2000, 2000]


def test_a_page_that_would_not_go_whole_beside_the_bigger_room_retries_at_the_room_it_had() -> None:
    page = estimate_tokens(build_system_prompt(SYSTEM, Answer)) + estimate_tokens(PAGE)
    window = int((2000 * CUT_OFF_ROOM + page // 2) / 0.9) + 1  # the bigger room leaves half the page's tokens
    assert int(window * 0.9) - 2000 >= page  # the first room takes the page whole
    assert _rooms(_small_gemini(window)) == [2000, 2000]


# --- the pool --------------------------------------------------------------------------------------------------------


def test_a_public_call_the_day_cannot_hold_gives_its_public_share_back() -> None:
    config = load_llm_config()
    member = config.pool.members[0]
    model = next(m for m in config.models if (m.provider, m.model) == (member.provider, member.model))
    pool = ModelPool(config.pool, today=lambda: date(2026, 11, 13))
    day, share = member.tokens_per_day, pool.public_tokens_left_today(model)
    assert day is not None and share is not None and share < day
    assert pool.reserve(model, day - 10, DataClass.PRIVATE)  # private work holds all but 10 tokens of the day
    assert not pool.reserve(model, 100, PUBLIC)  # within the public share, but not within the day
    assert pool.public_tokens_left_today(model) == share  # the public share it held is given back
    assert pool.reserve(model, 10, PUBLIC)


def test_a_pool_member_is_found_by_provider_and_model() -> None:
    pool = load_llm_config().pool
    first = pool.members[0]
    assert pool.member(first.provider, first.model) is first
    assert pool.member(first.provider, "no-such-model") is None


# --- the provider adapter --------------------------------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _adapter(handler: object, clock: _Clock) -> OpenAICompatibleAdapter:
    http = httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]
    return OpenAICompatibleAdapter(Provider.MISTRAL, "https://api.mistral.ai/v1", "made-up", http, clock=clock)


def test_a_transport_error_of_another_kind_is_a_provider_error_named_by_its_type() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ProxyError("a made-up proxy refused it: private-proxy-detail")

    with pytest.raises(ProviderError) as caught:
        _adapter(handler, _Clock()).call("mistral-small-latest", "Extract.", "A page.", 100, timeout_s=9)
    assert type(caught.value) is ProviderError
    assert "request failed (ProxyError)" in str(caught.value) and "private-proxy-detail" not in str(caught.value)


def test_headers_that_arrive_past_the_attempts_time_are_a_timeout() -> None:
    clock = _Clock()

    def handler(request: httpx.Request) -> httpx.Response:
        clock.now += 10  # the reply's headers come 10 s after the request, past its 9 s
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    with pytest.raises(ProviderTimeout, match=r"no reply within 9s"):
        _adapter(handler, clock).call("mistral-small-latest", "Extract.", "A page.", 100, timeout_s=9)


# --- fitting ---------------------------------------------------------------------------------------------------------


def test_trimming_drops_the_blank_space_between_blocks_before_any_block() -> None:
    text = "Nova Book 14 lasts nine hours." + "\n \n" * 400 + "Its keyboard is quiet."
    budget = estimate_tokens("You read pages.") + 40
    assert estimate_tokens(text) > budget  # as typed, it does not fit
    fitted = fit(text, "You read pages.", budget, chunkable=False)
    assert fitted.mode == "trimmed"
    assert fitted.texts == ("Nova Book 14 lasts nine hours.\n\nIts keyboard is quiet.",)  # every block kept


# --- the real client, built from the environment ---------------------------------------------------------------------


def test_with_no_env_given_the_client_loads_dotenv_then_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    loaded: list[int] = []
    monkeypatch.setattr(client_module, "load_dotenv", lambda: loaded.append(1))  # never the real .env
    for settings in load_llm_config().providers:
        monkeypatch.delenv(settings.api_key_env, raising=False)
    for variables in ENV_OVERRIDES.values():
        for var in variables:
            monkeypatch.delenv(var, raising=False)
    for proxy in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(proxy, raising=False)  # a runner's proxy must not change which clients are built
    monkeypatch.setenv("GROQ_API_KEY", "sk-made-up-groq")
    client = client_module.build_llm_client()
    assert loaded == [1]
    assert set(client.adapters) == {Provider.GROQ}
