"""US-36 (S6-25, D-112): schema 1.15.0. A claim, a citation and a claim's evidence say whether the community comment
quoted may be promotional, and why: `promotional` and `promotional_reason`. Additive (D-23): both have defaults, so a
result saved before 1.15.0 reads as not flagged. A reason is set exactly when the label is."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import app.contracts as C
from app.api.share import share_of
from app.contracts import examples as ex
from app.research.retention import without_reddit_text
from tests.contract.schema_check import schema_errors

SHARED = Path(__file__).resolve().parents[3] / "shared" / "contracts"
REASONS = ("links", "repeated_text", "promotional_wording")
FIELDS = {"promotional", "promotional_reason"}
LABELLED = ("Claim", "Citation", "ClaimEvidence")


def _citation(**fields: Any) -> dict[str, Any]:
    return {"claim_id": "clm_" + "a" * 24, "source_id": "src_" + "b" * 16, "quote": None, **fields}


def _evidence(**fields: Any) -> dict[str, Any]:
    run = ex.evidence_disputed()
    return {**run.claims[0].model_dump(), **fields}


def _claim(**fields: Any) -> dict[str, Any]:
    return {**ex.claims()[0].model_dump(), **fields}


BUILDERS = {
    "Claim": (C.Claim, _claim),
    "Citation": (C.Citation, _citation),
    "ClaimEvidence": (C.ClaimEvidence, _evidence),
}


def test_the_schema_is_1_15_0_everywhere() -> None:
    assert C.SCHEMA_VERSION == "1.15.0"
    assert ex.search_result().schema_version == "1.15.0"
    assert (SHARED / "VERSION").read_text(encoding="utf-8").strip() == "1.15.0"


@pytest.mark.parametrize("name", LABELLED)
def test_one_saved_before_1_15_0_reads_as_not_promotional(name: str) -> None:
    model, build = BUILDERS[name]
    old = {k: v for k, v in build().items() if k not in FIELDS}
    read = model.model_validate(old)
    assert (read.promotional, read.promotional_reason) == (False, None)


def test_an_old_saved_citation_dict_opens_unflagged() -> None:
    """A citation exactly as a 1.14.0 row holds it: every 1.11.0 field, and nothing about promotion."""
    row = ex.search_result().model_dump(mode="json")
    for citation in row["citations"]:
        for field in FIELDS:
            citation.pop(field)
    reopened = C.SearchResult.model_validate(row)
    assert reopened.citations and not any(c.promotional or c.promotional_reason for c in reopened.citations)


@pytest.mark.parametrize("name", LABELLED)
@pytest.mark.parametrize("reason", REASONS)
def test_a_label_carries_one_of_three_reasons(name: str, reason: str) -> None:
    model, build = BUILDERS[name]
    labelled = model.model_validate(build(promotional=True, promotional_reason=reason))
    assert labelled.promotional and labelled.promotional_reason == reason


@pytest.mark.parametrize("name", LABELLED)
@pytest.mark.parametrize(
    "fields",
    [
        {"promotional": True},  # a label with no reason
        {"promotional": True, "promotional_reason": None},
        {"promotional_reason": "links"},  # a reason with no label
        {"promotional": False, "promotional_reason": "repeated_text"},
        {"promotional": True, "promotional_reason": "spam"},  # not one of the three
    ],
)
def test_a_reason_is_set_exactly_when_the_label_is(name: str, fields: dict[str, Any]) -> None:
    model, build = BUILDERS[name]
    with pytest.raises(ValidationError):
        model.model_validate(build(**fields))


def test_a_label_survives_validation_when_another_field_changes() -> None:
    claim = C.Claim.model_validate(_claim(promotional=True, promotional_reason="links"))
    changed = C.Claim.model_validate({**claim.model_dump(), "weight": 0.5})
    assert (changed.promotional, changed.promotional_reason, changed.weight) == (True, "links", 0.5)


@pytest.mark.parametrize("name", [*LABELLED, "SearchResult", "SharedResult", "EvidenceResponse"])
def test_the_exported_schema_has_both_fields_with_the_three_reasons(name: str) -> None:
    text = (SHARED / "schema" / f"{name}.json").read_text(encoding="utf-8")
    assert '"promotional"' in text and '"promotional_reason"' in text
    for reason in REASONS:
        assert f'"{reason}"' in text


def test_a_flagged_citation_as_json_meets_the_exported_schemas() -> None:
    result = _flagged_result()
    schema = json.loads((SHARED / "schema" / "SearchResult.json").read_text(encoding="utf-8"))
    assert schema_errors(result.model_dump(mode="json"), schema) == []
    citation = json.loads((SHARED / "schema" / "Citation.json").read_text(encoding="utf-8"))
    flagged = next(c for c in result.citations if c.promotional)
    assert schema_errors(flagged.model_dump(mode="json"), citation) == []


def _flagged_result() -> C.SearchResult:
    """The example result with its one Reddit claim on a disputed value labelled: the made-up honest maker's claim and
    that comment side by side."""
    data = ex.search_result().model_dump()
    for citation in data["citations"]:
        if citation["claim_id"] == "clm_46feb890769b8225":
            citation.update(promotional=True, promotional_reason="repeated_text")
    return C.SearchResult.model_validate(data)


def test_a_shared_result_keeps_the_label_when_the_quote_is_withheld() -> None:
    """The saved row holds no Reddit words (D-53, D-70), and a shared link shows it signed out: the label stays."""
    saved = C.SearchResult.model_validate(without_reddit_text(_flagged_result().model_dump(mode="json")))
    shared = share_of(saved, ex.search_result().finished_at + timedelta(days=C.SHARE_DAYS))
    flagged = [c for c in shared.citations if c.promotional]
    assert [(c.claim_id, c.promotional_reason, c.quote) for c in flagged] == [
        ("clm_46feb890769b8225", "repeated_text", None)
    ]
    honest = next(c for c in shared.citations if c.claim_id == "clm_2c31271c5c981d18")
    assert honest.quote and (honest.promotional, honest.promotional_reason) == (False, None)
