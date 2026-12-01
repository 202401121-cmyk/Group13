"""The pre-search flow's defaults (US-52): the LLM client and the criteria store are each built once and reused.

tests/conftest.py replaces both for every test, so these call the originals, imported before that, with their
builders faked: no real client or file store is made."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.presearch import default_criteria_store, default_llm
from tests.fakes.llm import FakeLLMClient


@pytest.fixture(autouse=True)
def _fresh_caches() -> Iterator[None]:
    default_llm.cache_clear()
    default_criteria_store.cache_clear()
    yield
    default_llm.cache_clear()
    default_criteria_store.cache_clear()


def test_the_llm_client_is_built_once(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[FakeLLMClient] = []

    def build() -> FakeLLMClient:
        built.append(FakeLLMClient())
        return built[-1]

    monkeypatch.setattr("app.presearch.build_llm_client", build)
    first = default_llm()
    assert default_llm() is first
    assert built == [first]


def test_the_criteria_store_is_built_once(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeStore:
        made = 0

        def __init__(self) -> None:
            FakeStore.made += 1

    monkeypatch.setattr("app.presearch.FileCriteriaStore", FakeStore)
    first = default_criteria_store()
    assert isinstance(first, FakeStore)
    assert default_criteria_store() is first
    assert FakeStore.made == 1
