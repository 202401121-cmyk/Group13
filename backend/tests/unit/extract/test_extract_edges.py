"""Extract's rarer paths: a mention the contract refuses, settings tables that break a rule, and the stage's memory
of searches staying bounded. Every page and name here is made up.
"""

from __future__ import annotations

import logging

import pytest
from pydantic import ValidationError

from app.extract.parsing import RawExtraction, RawMention, to_extraction_result
from app.extract.settings import ExtractSettings
from app.extract.stage import MAX_TRACKED_SEARCHES, GuardedExtractStage
from tests.fakes.llm import FakeLLMClient
from tests.fakes.reddit import NOW
from tests.fakes.research import review_source


def test_a_mention_the_contract_refuses_is_left_out(caplog: pytest.LogCaptureFixture) -> None:
    text = "The Nova Book 14 and the Zenith Pad 11 both last a full day."
    raw = RawExtraction(
        mentions=[
            RawMention(raw_name="Nova Book 14", is_product=True, brand="N" * 61),  # a brand over 60 characters
            RawMention(raw_name="Zenith Pad 11", is_product=True, brand="Zenith"),
        ],
        claims=[],
    )
    source = review_source("https://www.reviews.example/day", title="A made-up page", text=text)
    with caplog.at_level(logging.INFO, logger="app.extract.parsing"):
        result = to_extraction_result(raw, source, ["battery_life"], NOW, category="laptop")
    assert [(m.raw_name, m.brand) for m in result.mentions] == [("Zenith Pad 11", "Zenith")]
    assert "extract: a mention did not fit the contract (1 errors)" in [r.getMessage() for r in caplog.records]


@pytest.mark.parametrize("table", [{"battery": []}, {"battery": ["Battery Life"]}, {"X": ["battery_life"]}])
def test_a_public_synonym_needs_lowercase_keys(table: dict[str, list[str]]) -> None:
    with pytest.raises(ValidationError, match=r"public_synonyms: .* needs one or more lowercase keys"):
        ExtractSettings(public_synonyms=table)


@pytest.mark.parametrize("table", [{"Weight": "How heavy it is, in kilograms."}, {"weight_kg": "too short"}])
def test_a_public_spec_key_needs_a_lowercase_key_and_a_definition(table: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match=r"public_spec_keys: .* needs a lowercase key and a definition"):
        ExtractSettings(public_spec_keys=table)


def test_the_stage_remembers_a_bounded_number_of_searches() -> None:
    stage = GuardedExtractStage(FakeLLMClient(), ExtractSettings())
    ids = [f"srch_bound{i:06d}" for i in range(MAX_TRACKED_SEARCHES + 1)]
    for at, search_id in enumerate(ids):
        stage.ask_for_specs(search_id, ["ram_gb"], has_budget=True)
        stage.open_window(search_id, float(at))
    assert stage._ask_for(ids[0]) is None  # the oldest search is forgotten first
    assert stage._window_for(ids[0]) is None
    newest = stage._ask_for(ids[-1])
    assert newest is not None and newest.attributes == ("ram_gb",) and newest.has_budget
    assert stage._window_for(ids[-1]) == float(MAX_TRACKED_SEARCHES)
    assert stage._ask_for(ids[1]) is not None and stage._window_for(ids[1]) == 1.0
