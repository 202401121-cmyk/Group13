"""US-46: a provider marked `leads` is tried first for every task and data class, with the others behind it in their
own order. Fake adapters only: no real API is called."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from app.contracts import DataClass, Difficulty, LLMTask, Provider
from app.llm import InMemoryCallLog, WrapperLLMClient, load_llm_config
from app.llm.errors import ProviderError
from tests.fakes.llm import FakeAdapter

OK = '{"product": "Nova Book 14"}'


class Answer(BaseModel):
    product: str


def _client(**replies: object) -> WrapperLLMClient:
    adapters = {p: FakeAdapter(p, replies=(replies.get(p.value, OK),)) for p in Provider}  # type: ignore[arg-type]
    return WrapperLLMClient(load_llm_config(), dict(adapters), InMemoryCallLog(), limiters={})


@pytest.mark.parametrize(
    "task, data_class, difficulty",
    [
        (LLMTask.DETECT_INTENT, DataClass.PRIVATE, Difficulty.SHORT),
        (LLMTask.EXTRACT_CLAIMS, DataClass.REDDIT, Difficulty.LONG),
        (LLMTask.EXTRACT_CLAIMS, DataClass.PUBLIC, Difficulty.LONG),
        (LLMTask.ENRICH_EXTRACT, DataClass.PUBLIC, Difficulty.LONG),
    ],
)
def test_the_lead_provider_is_first_for_every_class(
    task: LLMTask, data_class: DataClass, difficulty: Difficulty
) -> None:
    order = [m.provider for m in _client().order(task, data_class, difficulty)]
    assert order[0] is Provider.XAI
    assert order.count(Provider.XAI) == 1
    assert len(order) > 1  # the fallbacks stay behind it


def test_another_provider_answers_when_the_lead_fails() -> None:
    client = _client(xai=ProviderError(Provider.XAI, "HTTP 500"))
    answer = client.complete(
        LLMTask.DETECT_INTENT,
        "Read the request.",
        "a made-up request",
        Answer,
        data_class=DataClass.PRIVATE,
        difficulty=Difficulty.SHORT,
    )
    assert answer.product == "Nova Book 14"
    assert isinstance(client.call_log, InMemoryCallLog)
    sent = [r.provider for r in client.call_log.records]
    assert sent[0] is Provider.XAI and sent[-1] is Provider.GROQ
