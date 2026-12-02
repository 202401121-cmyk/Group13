"""Fault test (US-26): every provider is down. The wrapper raises LLMUnavailable quickly, never hangs or guesses."""

from __future__ import annotations

from time import monotonic

import pytest
from pydantic import BaseModel

from app.contracts import DataClass, Difficulty, LLMTask, LLMUnavailable, Provider
from app.llm import InMemoryCallLog, WrapperLLMClient
from app.llm import load_llm_config as decided_llm_config
from app.llm.config import LLMConfig
from app.llm.errors import ProviderTimeout, RateLimited, ServerError
from app.llm.pool import ModelPool
from app.llm.providers import Adapter
from app.llm.retry import RETRY_JITTER_S
from tests.fakes.llm import FakeAdapter, with_lane_share, with_public_route


def load_llm_config() -> LLMConfig:
    """S4-31: these tests predate D-76. They check rules that didn't change, on the public route DeepSeek and
    OpenRouter were on, with the Reddit lane at a whole minute (test_reddit_lane.py and test_routing.py cover D-76)."""
    return with_lane_share(with_public_route(decided_llm_config()))


class Claims(BaseModel):
    claims: list[str]


@pytest.mark.timing
def test_all_providers_down_raises_llm_unavailable_and_logs_every_attempt() -> None:
    adapters: dict[Provider, Adapter] = {
        Provider.GROQ: FakeAdapter(Provider.GROQ, replies=(RateLimited(Provider.GROQ, "HTTP 429"),)),
        Provider.GEMINI: FakeAdapter(Provider.GEMINI, replies=(ServerError(Provider.GEMINI, "HTTP 503"),)),
        Provider.OPENROUTER: FakeAdapter(Provider.OPENROUTER, replies=(ProviderTimeout(Provider.OPENROUTER, "30s"),)),
        Provider.CEREBRAS: FakeAdapter(Provider.CEREBRAS, replies=(ServerError(Provider.CEREBRAS, "HTTP 500"),)),
        Provider.MISTRAL: FakeAdapter(Provider.MISTRAL, replies=(ServerError(Provider.MISTRAL, "HTTP 502"),)),
    }
    log = InMemoryCallLog()
    config = load_llm_config()
    slept: list[float] = []
    client = WrapperLLMClient(config, adapters, log, limiters={}, pool=ModelPool(config.pool, sleep=slept.append))

    started = monotonic()
    with pytest.raises(LLMUnavailable, match="extract_claims"):
        client.complete(
            LLMTask.EXTRACT_CLAIMS,
            "Extract claims.",
            "Nova Book 14 has a great keyboard.",
            Claims,
            data_class=DataClass.PUBLIC,
            difficulty=Difficulty.LONG,
        )
    assert monotonic() - started < 1
    # US-31: the one retry after a 5xx or a timeout waits a short jitter each, and never more than that
    assert len(slept) == 3 and all(RETRY_JITTER_S[0] <= s <= RETRY_JITTER_S[1] for s in slept)

    # Every provider on the public/long route, in route order: Groq's three models as the last resort, then OpenRouter.
    # Cerebras is not on it. A 5xx or a timeout is tried once more on the same model; a 429 with more models after it
    # is not (the next model is quicker than any wait).
    assert [(r.provider, r.outcome) for r in log.records] == [
        (Provider.GEMINI, "error"),
        (Provider.GEMINI, "error"),
        (Provider.MISTRAL, "error"),
        (Provider.MISTRAL, "error"),
        (Provider.GROQ, "rate_limited"),
        (Provider.GROQ, "rate_limited"),
        (Provider.GROQ, "rate_limited"),
        (Provider.OPENROUTER, "timeout"),
        (Provider.OPENROUTER, "timeout"),
    ]
