"""Verify's rarer paths (US-16, US-40): claims with nothing to weigh, losing sides with no weight or nothing to show,
a claim that names its product inside a longer phrase, a bounded memory of searches, and a trust table that breaks a
rule. Every site, product and number here is made up.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.contracts import MatchResult, Product, SourceTier, SourceType, StageContext, ValueState
from app.verify import TrustVerifyStage
from app.verify import stage as stage_module
from app.verify.combine import Alternative, Evidence, resolve_all
from app.verify.resolve import FILTER_KEYS, unsourced
from app.verify.trust import TrustTable, load_trust_table
from tests.unit.verify.build import claim, source, verify_input

TABLE = TrustTable()  # the built-in thresholds: 40, 30%, 2 points, 5%
E = SourceTier.EDITORIAL
KEY = "battery_life"


def ev(cid: str, site: str, trust: float = 70, **kw: Any) -> Evidence:
    return Evidence.of(f"clm_{cid}", "p1", KEY, site, E, trust, **kw)


def _one(items: list[Evidence], method: str = "tier_order") -> Any:
    return resolve_all(items, TABLE, method).resolutions[("p1", KEY)]  # type: ignore[arg-type]


# --- combining ------------------------------------------------------------------------------------------------------


def test_a_claim_with_nothing_to_weigh_is_left_out() -> None:
    empty = ev("empty", "a.example", value=None)  # no value, no score
    assert not empty.usable
    found = _one([empty, ev("kept", "b.example", value=10, unit="h")])
    assert (found.state, found.value, found.supporting, found.conflicting) == (
        ValueState.KNOWN,
        "10 h",
        ["clm_kept"],
        [],
    )
    assert resolve_all([empty], TABLE, "tier_order").resolutions == {}


def test_values_given_no_weight_take_the_plain_median() -> None:
    # The criterion is trusted through its score, but every value claim has a weight of 0 (US-42): the value is the
    # middle one by count, never a crash or a value of zero.
    items = [
        ev("score", "a.example", score=8.0),
        ev("v1", "b.example", value=5, unit="h", weight=0.0),
        ev("v2", "c.example", value=8, unit="h", weight=0.0),
        ev("v3", "d.example", value=12, unit="h", weight=0.0),
    ]
    found = _one(items)
    assert (found.state, found.score, found.value) == (ValueState.KNOWN, 8.0, "8 h")


def test_scores_given_no_weight_take_the_plain_mean() -> None:
    items = [
        ev("value", "a.example", value=10, unit="h"),
        ev("s1", "b.example", score=4.0, weight=0.0),
        ev("s2", "c.example", score=8.0, weight=0.0),
    ]
    found = _one(items)
    assert (found.value, found.score) == ("10 h", 6.0)


def test_a_losing_side_with_no_weight_shows_its_plain_mean_score() -> None:
    items = [
        ev("w1", "a.example", score=9.0),
        ev("w2", "b.example", score=9.0),
        ev("low", "c.example", score=2.0),
        ev("mid", "d.example", score=5.0, weight=0.0),  # far from both the consensus and the other losing side
    ]
    found = _one(items)
    assert found.state is ValueState.DISPUTED
    assert found.conflicting == ["clm_low", "clm_mid"]
    assert found.alternatives == [Alternative(("clm_low",), score=2.0), Alternative(("clm_mid",), score=5.0)]


def test_losing_text_sides_group_by_their_words() -> None:
    items = [
        ev("ips1", "a.example", value="IPS"),
        ev("ips2", "b.example", value="IPS"),
        ev("ips3", "c.example", value="IPS"),
        ev("oled1", "d.example", value="OLED"),
        ev("oled2", "e.example", value="OLED"),
        ev("va", "f.example", trust=60, value="VA"),
    ]
    found = _one(items)
    assert (found.state, found.value) == (ValueState.DISPUTED, "IPS")
    assert found.alternatives == [
        Alternative(("clm_oled1", "clm_oled2"), value="OLED"),
        Alternative(("clm_va",), value="VA"),
    ]


def test_a_losing_side_with_nothing_to_show_has_no_alternative() -> None:
    # Built by hand, not by Evidence.of: a number with no shown value, no raw number and no unit
    def bare(cid: str, site: str, number: float) -> Evidence:
        return Evidence(f"clm_{cid}", "p1", KEY, site, E, 70.0, number=number, dimension="time")

    found = _one([bare("a", "a.example", 36000.0), bare("b", "b.example", 36000.0), bare("c", "c.example", 7200.0)])
    assert found.state is ValueState.DISPUTED
    assert found.conflicting == ["clm_c"]
    assert found.alternatives == []


# --- products named only inside a claim's phrase --------------------------------------------------------------------


def _product(name: str) -> Product:
    return Product(id="prd_" + "_".join(name.lower().split()), name=name, aliases=[])


def test_a_claim_naming_its_product_inside_a_longer_phrase_keeps_it() -> None:
    nova, zentrix = _product("Nova Book 14"), _product("Zentrix Pro 9")
    match = MatchResult(
        products=[nova, zentrix], alias_map={"Nova Book 14": nova.id, "Zentrix Pro 9": zentrix.id}, method="fuzzy"
    )
    page = source("https://reviews.example/a", text="I get about 9 hours on one charge, which is great.")
    phrase = claim(page, "my Nova Book 14 unit", KEY, score=8.0, quote="about 9 hours on one charge")
    vague = claim(page, "this laptop", KEY, score=7.0, quote="about 9 hours on one charge", n=1)
    keys = [KEY, "price_inr"]
    assert unsourced(verify_input(match, [phrase], [page], keys)) == [zentrix.id]
    assert unsourced(verify_input(match, [vague], [page], keys)) == [nova.id, zentrix.id]


# --- the stage's memory of searches ---------------------------------------------------------------------------------


def test_the_stage_remembers_a_bounded_number_of_searches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stage_module, "MAX_SEARCHES_KEPT", 2)
    stage = TrustVerifyStage()
    nova, zentrix = _product("Nova Book 14"), _product("Zentrix Pro 9")
    match = MatchResult(
        products=[nova, zentrix], alias_map={"Nova Book 14": nova.id, "Zentrix Pro 9": zentrix.id}, method="fuzzy"
    )
    page = source("https://reviews.example/a", text="Nova Book 14 is my pick.")
    inp = verify_input(match, [], [page], [KEY, "price_inr"])
    ids = ["srch_bounded001", "srch_bounded002", "srch_bounded003"]
    for search_id in ids:
        stage.use_filter_keys(search_id, ["ram_gb"])
        stage.run(inp, StageContext(search_id=search_id))
    assert stage.filter_keys(ids[0]) == FILTER_KEYS  # forgotten: the price alone
    assert stage.report_notes(ids[0]) == []
    for search_id in ids[1:]:
        assert stage.filter_keys(search_id) == FILTER_KEYS | {"ram_gb"}
        assert stage.report_notes(search_id) == ["dropped 1 product no source names"]


# --- the trust table ------------------------------------------------------------------------------------------------


def test_a_site_that_is_not_a_plain_lowercase_domain_is_refused() -> None:
    with pytest.raises(ValidationError, match=r"Reviews.Example is not a plain lowercase domain"):
        TrustTable.model_validate({"sites": {"Reviews.Example": {"score": 70, "tier": "editorial"}}})


def test_every_source_type_needs_a_default_score_within_0_to_100() -> None:
    defaults = {t: 50.0 for t in SourceType}
    missing = {t: s for t, s in defaults.items() if t is not SourceType.RETAILER}
    with pytest.raises(ValidationError, match="defaults has no score for"):
        TrustTable.model_validate({"defaults": missing})
    with pytest.raises(ValidationError, match="a default score is outside 0 to 100"):
        TrustTable.model_validate({"defaults": {**defaults, SourceType.RETAILER: 101.0}})


def test_a_table_that_is_not_a_mapping_falls_back_to_the_defaults(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    listed = tmp_path / "trust.yaml"
    listed.write_text("- just\n- a list\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="app.verify.trust"):
        assert load_trust_table(listed) == TrustTable()
    assert "trust.yaml is not usable (ValueError); using the built-in trust defaults" in caplog.text


def test_a_weighted_median_whose_weights_never_reach_half_falls_back_to_the_last_claim() -> None:
    """Real weights are finite and at least 0, so this is never reached; a NaN weight shows the last claim is kept."""
    from app.verify.combine import _weighted_median

    claims: list[Any] = ["first", "second", "third"]
    assert _weighted_median(claims, lambda claim: float("nan")) == "third"
