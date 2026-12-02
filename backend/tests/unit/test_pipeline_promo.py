"""US-36 (S6-17): the pipeline down-weights claims from promotional or copied community comments in one place, before
verify, and never drops a claim. A failure there keeps the claims as they were (build rule 9). A stub's sample sources
are made up, so they keep their weights. Every thread and comment here is made up."""

from __future__ import annotations

import logging
from collections.abc import Sequence

import pytest

import app.contracts as C
import app.pipeline as pipeline_module
from app.api.evidence import ClaimRecorder, cited_claims, evidence_for
from app.contracts import examples as ex
from app.pipeline import InMemoryResultStore, PipelineRunner, default_search_stages
from app.verify import VerifyStage


class _Seen:
    name = C.StageName.VERIFY
    is_placeholder = True

    def __init__(self) -> None:
        self.claims: list[C.Claim] = []

    def run(self, inp: C.VerifyInput, ctx: C.StageContext) -> C.VerifyResult:
        self.claims = list(inp.claims)
        return VerifyStage().run(inp, ctx)

    def fallback(self, inp: C.VerifyInput, ctx: C.StageContext, error: Exception) -> C.VerifyResult:
        return VerifyStage().fallback(inp, ctx, error)


class _RealResearch:
    """The sample sources, handed over by a stage that is not a stub, as a live research stage would."""

    name = C.StageName.RESEARCH
    is_placeholder = False

    def run(self, inp: C.ResearchInput, ctx: C.StageContext) -> C.ResearchResult:
        return ex.research()

    def fallback(self, inp: C.ResearchInput, ctx: C.StageContext, error: Exception) -> C.ResearchResult:
        return ex.research()


def _run(real_research: bool = True) -> list[C.Claim]:
    stages = default_search_stages()
    seen = _Seen()
    stages.verify = seen
    if real_research:
        stages.research = _RealResearch()
    request = C.SearchRequest(session_id=ex.SESSION_ID, raw_query=ex.QUERY, rubric=ex.rubric())
    PipelineRunner(stages, InMemoryResultStore()).run(request)
    return seen.claims


def test_verify_gets_the_weighted_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def halved(claims: Sequence[C.Claim], sources: Sequence[C.Source], budget_s: float) -> list[C.Claim]:
        calls.append(len(sources))
        assert budget_s <= C.SEARCH_TIME_LIMIT_S - C.STAGE_TIME_LIMITS_S[C.StageName.VERIFY]  # verify's time is kept
        return [C.Claim.model_validate({**c.model_dump(), "weight": c.weight / 2}) for c in claims]

    monkeypatch.setattr(pipeline_module, "weigh_claims", halved)
    claims = _run()
    assert calls and claims and all(c.weight == 0.5 for c in claims)


def test_a_stubs_sample_sources_keep_their_weights(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(claims: Sequence[C.Claim], sources: Sequence[C.Source], budget_s: float) -> list[C.Claim]:
        raise AssertionError("sample sources were weighted")

    monkeypatch.setattr(pipeline_module, "weigh_claims", never)
    claims = _run(real_research=False)
    assert claims and all(c.weight == 1.0 for c in claims)


def test_a_failure_keeps_the_claims_as_they_were(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(claims: Sequence[C.Claim], sources: Sequence[C.Source], budget_s: float) -> list[C.Claim]:
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline_module, "weigh_claims", broken)
    claims = _run()
    assert claims and all(c.weight == 1.0 for c in claims)
    assert "promo: claims not weighted for promotional risk: RuntimeError" in caplog.text


def test_the_real_weighting_lowers_the_community_claims_and_drops_none(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    claims = _run()
    assert {c.id for c in claims} == {c.id for c in ex.claims()}  # every sample claim reaches verify
    reddit = {s.id for s in ex.research().sources if s.type is C.SourceType.REDDIT}
    weights = {round(c.weight, 4) for c in claims if c.source_id in reddit}
    # The sample thread is honest but long and rated ("9.0/10", read as a rating since the review): the shipped model
    # still puts its p at 0.90, so it stays labelled; moved to 5% prevalence (H1), its weight is 0.85, short of 0.9.
    assert weights and all(0.85 <= w <= 1.0 for w in weights) and min(weights) == pytest.approx(0.8502, abs=1e-3)
    assert all(c.weight == 1.0 for c in claims if c.source_id not in reddit)
    assert "community comments" in caplog.text


def _labelled(claims: Sequence[C.Claim], sources: Sequence[C.Source], budget_s: float) -> list[C.Claim]:
    """Every Reddit claim labelled for its links (S6-25), as weigh_claims labels a flagged comment's claims."""
    reddit = {s.id for s in sources if s.type is C.SourceType.REDDIT}
    return [
        C.Claim.model_validate({**c.model_dump(), "promotional": True, "promotional_reason": "links"})
        if c.source_id in reddit
        else c
        for c in claims
    ]


def test_a_labelled_claim_reaches_the_results_citations_and_the_source_drawer(monkeypatch: pytest.MonkeyPatch) -> None:
    """S6-25: the label travels from the weighted claim to the result's citations (saved and shared from there) and to
    the claims the evidence route serves while the run is in memory."""
    monkeypatch.setattr(pipeline_module, "weigh_claims", _labelled)
    stages = default_search_stages()
    stages.research = _RealResearch()
    recorder = ClaimRecorder(stages.extract)
    stages.extract = recorder
    request = C.SearchRequest(session_id=ex.SESSION_ID, raw_query=ex.QUERY, rubric=ex.rubric())
    result = PipelineRunner(stages, InMemoryResultStore()).run(request)
    reddit = {s.id for s in result.sources if s.type is C.SourceType.REDDIT}
    labels = {(c.source_id in reddit, c.promotional, c.promotional_reason) for c in result.citations}
    assert labels == {(True, True, "links"), (False, False, None)}  # a flagged and an honest source side by side
    claims = cited_claims(result, recorder.claims())
    product, key = next(
        (p.product.id, v.criterion_key)
        for p in result.products
        for v in p.values
        if any(claims[i].source_id in reddit for i in v.supporting_claim_ids if i in claims)
    )
    shown = evidence_for(result, claims, product, key).claims
    assert shown and all(c.promotional and c.promotional_reason == "links" for c in shown if c.source.id in reddit)
