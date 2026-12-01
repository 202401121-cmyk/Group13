"""Verify's trust, sourcing, resolving and stage edges (US-16, US-40), pinned down where mutation testing found gaps.

Every site, product and claim here is made up.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path

import pytest

from app.contracts import (
    MatchResult,
    Product,
    SourceTier,
    SourceType,
    StageContext,
    ValueState,
    VerifyInput,
    VerifyResult,
    examples,
)
from app.verify import TrustVerifyStage
from app.verify import resolve as resolve_module
from app.verify import sourced as sourced_module
from app.verify import stage as stage_module
from app.verify.combine import Alternative, Resolution
from app.verify.resolve import FILTER_KEYS, all_unknown, verify
from app.verify.sourced import names_of, unsourced
from app.verify.stage import VerifyStage
from app.verify.trust import (
    SiteTrust,
    Tolerance,
    TrustTable,
    describe_sources,
    load_trust_table,
    main_domain,
    site_key,
    site_trust,
    source_trust,
)
from tests.unit.verify.build import claim, match, reddit, source, value_of, verify_input

NOVA = "prd_nova_book_14"
SEARCH = "srch_verify0001"
CLAIM_A = "clm_" + "a" * 16
CLAIM_B = "clm_" + "b" * 16


def _ctx() -> StageContext:
    return StageContext(search_id=SEARCH)


def _table(**sites: SiteTrust) -> TrustTable:
    return TrustTable(sites={domain.replace("_", "."): site for domain, site in sites.items()})


def _nova_input() -> VerifyInput:
    """One product, named by its maker's page, with a RAM claim."""
    maker = source("https://nova.example/book-14/specs", SourceType.MANUFACTURER, text="Nova Book 14 has 16 GB RAM.")
    return verify_input(match("Nova Book 14"), [claim(maker, "Nova Book 14", "ram_gb", value=16, unit="GB")], [maker])


# --- trust.py: tolerance, the table file, hosts and domains ----------------------------------------------------------


def test_a_value_exactly_at_the_tolerance_edge_agrees() -> None:
    assert Tolerance().allows(1e-9, 0.0)


def test_the_table_file_is_read_as_utf8_even_where_the_default_encoding_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Windows locale's encoding must not garble a category name."""
    path = tmp_path / "trust.yaml"
    path.write_text(
        "sites:\n  nova.example:\n    score: 80\n    tier: editorial\n    categories:\n      café: 5\n",
        encoding="utf-8",
    )
    real = io.text_encoding
    monkeypatch.setattr(io, "text_encoding", lambda encoding, stacklevel=2: encoding or real("cp1252"))
    assert load_trust_table(path).sites["nova.example"].categories == {"café": 5.0}


def test_a_missing_table_logs_its_name_and_the_error_type(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.verify.trust"):
        table = load_trust_table(tmp_path / "missing.yaml")
    assert table == TrustTable()
    assert [r.getMessage() for r in caplog.records] == [
        "missing.yaml is not usable (FileNotFoundError); using the built-in trust defaults"
    ]


@pytest.mark.parametrize(
    ("host", "main"),
    [
        ("store.nova.example", "nova.example"),
        ("shop.example.co.in", "example.co.in"),
        ("example.co.in", "example.co.in"),
        ("www.co.in", "co.in"),
        ("nova.example.", "nova.example"),
        ("NOVA.Example", "nova.example"),
        ("shop.example.org.info", "org.info"),
    ],
)
def test_the_main_domain_keeps_two_labels_or_three_under_a_country_code(host: str, main: str) -> None:
    assert main_domain(host) == main


def test_a_leading_www_is_never_part_of_the_site_key() -> None:
    table = _table(www_nova_example=SiteTrust(score=80, tier="editorial"))
    assert site_key(source("https://www.nova.example/review"), table) == "nova.example"


def test_a_listed_subdomain_is_the_site_key_even_with_a_trailing_dot() -> None:
    table = _table(store_nova_example=SiteTrust(score=80, tier="retailer"))
    assert site_key(source("https://store.nova.example/x"), table) == "store.nova.example"
    assert site_key(source("https://store.nova.example./x"), table) == "store.nova.example"


def test_the_site_key_comes_from_the_url_not_the_site_field() -> None:
    page = source("https://store.nova.example/x")
    page = type(page).model_validate({**page.model_dump(), "site": "other.example"})
    assert site_key(page, TrustTable()) == "nova.example"


def test_a_subdomain_takes_its_listed_parents_trust() -> None:
    table = _table(nova_example=SiteTrust(score=90, tier="editorial"))
    assert site_trust("store.nova.example", "/", SourceType.REVIEW_SITE, SourceTier.EDITORIAL, table) == 90


def test_a_listed_www_domain_is_not_matched_once_www_is_taken_off() -> None:
    table = _table(www_nova_example=SiteTrust(score=90, tier="editorial"))
    assert site_trust("www.nova.example", "/", SourceType.REVIEW_SITE, SourceTier.EDITORIAL, table) == 70


def test_a_listed_community_site_keeps_its_own_score() -> None:
    table = _table(forum_example=SiteTrust(score=60, tier="community"))
    assert site_trust("forum.example", "/", SourceType.WEB_SEARCH, SourceTier.COMMUNITY, table) == 60


def test_an_empty_category_adds_no_adjustment() -> None:
    table = _table(nova_example=SiteTrust(score=80, tier="editorial", categories={"": 5}))
    assert site_trust("nova.example", "/", SourceType.REVIEW_SITE, SourceTier.EDITORIAL, table, "") == 80


def test_trust_is_clamped_to_zero_and_a_hundred() -> None:
    low = _table(nova_example=SiteTrust(score=10, tier="editorial"))
    assert site_trust("nova.example", "/deals/x", SourceType.REVIEW_SITE, SourceTier.EDITORIAL, low) == 0.0
    high = _table(nova_example=SiteTrust(score=100, tier="editorial", categories={"laptop": 5}))
    assert site_trust("nova.example", "/", SourceType.REVIEW_SITE, SourceTier.EDITORIAL, high, "laptop") == 100.0


def test_a_reddit_thread_never_takes_the_affiliate_penalty_whatever_the_folders() -> None:
    table = TrustTable(affiliate_folders=["xxxx"])
    assert source_trust(reddit(), table) == table.defaults[SourceType.REDDIT]


def test_a_forum_on_a_makers_domain_starts_at_community_trust() -> None:
    table = _table(nova_example=SiteTrust(score=95, tier="manufacturer"))
    forum = source("https://forum.nova.example/t/1", SourceType.MANUFACTURER)
    assert source_trust(forum, table) == table.defaults[SourceType.REDDIT]


def test_a_page_in_its_listed_sites_tier_keeps_the_plain_site_key() -> None:
    """Research called it a review site, but the table lists the site as a maker: the table's tier is its usual one."""
    table = _table(nova_example=SiteTrust(score=95, tier="manufacturer"))
    page = source("https://nova.example/book-14", SourceType.REVIEW_SITE)
    assert describe_sources([page], table)[page.id] == ("nova.example", SourceTier.MANUFACTURER, 95)


# --- sourced.py: names and claims that quote their source ------------------------------------------------------------


def test_a_products_names_include_raw_names_and_two_letter_ones() -> None:
    matched = match("Nova Book 14", aliases={"NB14 Pro": "Nova Book 14", "Z5": "Nova Book 14"})
    assert names_of(verify_input(matched, [], [])) == {NOVA: ["Nova Book 14", "NB14 Pro", "Z5"]}


def test_a_product_with_no_raw_name_has_its_own_names() -> None:
    matched = MatchResult(products=[Product(id=NOVA, name="Nova Book 14")], alias_map={}, method="fuzzy")
    assert names_of(verify_input(matched, [], [])) == {NOVA: ["Nova Book 14"]}


def test_a_source_naming_only_a_raw_name_keeps_the_product() -> None:
    page = source("https://reviews.example/nb14", text="The NB14 Pro is light.")
    matched = match("Nova Book 14", aliases={"NB14 Pro": "Nova Book 14"})
    assert unsourced(verify_input(matched, [], [page])) == []


def _clash(*mentions: str) -> VerifyInput:
    """Two products whose raw names differ only in case: the matcher keeps "nova x" for prd_orion, so prd_nova_x is
    found only through a claim's own mention. The page names Orion 15 alone."""
    page = source("https://reviews.example/orion", text="Orion 15 review: the battery lasts ten hours.")
    matched = MatchResult(
        products=[Product(id="prd_nova_x", name="Nova X"), Product(id="prd_orion", name="Orion 15")],
        alias_map={"Nova X": "prd_nova_x", "NOVA X": "prd_orion", "Orion 15": "prd_orion"},
        method="fuzzy",
    )
    claims = [claim(page, mention, None, value="good", n=n) for n, mention in enumerate(mentions)]
    return verify_input(matched, claims, [page])


@pytest.mark.parametrize("mention", ["Nova X", "nova x"])
def test_a_claim_whose_mention_maps_to_the_product_keeps_it(mention: str) -> None:
    assert unsourced(_clash(mention)) == []


def test_a_claim_whose_exact_mention_maps_elsewhere_does_not_keep_the_product() -> None:
    assert [pid for pid, _ in unsourced(_clash("NOVA X"))] == ["prd_nova_x"]


def test_a_claim_about_nothing_known_is_skipped_and_later_claims_still_count() -> None:
    assert unsourced(_clash("Some Other Gadget", "Nova X")) == []


def test_an_unknown_mention_drops_the_unnamed_product_without_failing() -> None:
    assert [pid for pid, _ in unsourced(_clash("Some Other Gadget"))] == ["prd_nova_x"]


# --- resolve.py: evidence, resolved values and the last resort -------------------------------------------------------


def test_a_claim_reaches_its_product_whatever_the_case_of_its_mention() -> None:
    maker = source("https://nova.example/book-14/specs", SourceType.MANUFACTURER, text="Nova Book 14 has 16 GB RAM.")
    inp = verify_input(match("Nova Book 14"), [claim(maker, "nova book 14", "ram_gb", value=16, unit="GB")], [maker])
    ram = value_of(verify(inp, TrustTable(), "learned"), NOVA, "ram_gb")
    assert (ram.state, ram.value) == (ValueState.KNOWN, "16 GB")


def test_an_exact_mention_wins_over_a_case_folded_one() -> None:
    page = source("https://nova.example/specs", SourceType.MANUFACTURER, text="Orion 15 and Nova X specs.")
    matched = MatchResult(
        products=[Product(id="prd_nova_x", name="Nova X"), Product(id="prd_orion", name="Orion 15")],
        alias_map={"Nova X": "prd_nova_x", "NOVA X": "prd_orion", "Orion 15": "prd_orion"},
        method="fuzzy",
    )
    claims = [claim(page, "Nova X", None, value="good"), claim(page, "NOVA X", "ram_gb", value=16, unit="GB")]
    result = verify(verify_input(matched, claims, [page]), TrustTable(), "learned")
    assert value_of(result, "prd_orion", "ram_gb").state is ValueState.KNOWN
    assert value_of(result, "prd_nova_x", "ram_gb").state is ValueState.UNKNOWN


def test_a_claim_of_zero_weight_cannot_make_a_value_known() -> None:
    maker = source("https://nova.example/book-14/specs", SourceType.MANUFACTURER, text="Nova Book 14 has 16 GB RAM.")
    inp = verify_input(
        match("Nova Book 14"), [claim(maker, "Nova Book 14", "ram_gb", value=16, unit="GB", weight=0.0)], [maker]
    )
    assert value_of(verify(inp, TrustTable(), "learned"), NOVA, "ram_gb").state is ValueState.UNKNOWN


def test_an_unknown_value_has_no_confidence() -> None:
    battery = value_of(verify(_nova_input(), TrustTable(), "learned"), NOVA, "battery_life")
    assert (battery.state, battery.confidence) == (ValueState.UNKNOWN, 0.0)


def test_an_unknown_resolution_is_unknown_even_with_claims() -> None:
    found = Resolution(NOVA, "ram_gb", ValueState.UNKNOWN, value=16.0, confidence=0.7, supporting=[CLAIM_A])
    value = resolve_module._resolved(NOVA, "ram_gb", found)
    assert (value.state, value.value, value.confidence) == (ValueState.UNKNOWN, None, 0.0)


def test_a_resolution_with_no_conflict_is_known() -> None:
    found = Resolution(NOVA, "ram_gb", ValueState.DISPUTED, value=16.0, confidence=0.7, supporting=[CLAIM_A])
    value = resolve_module._resolved(NOVA, "ram_gb", found)
    assert (value.state, value.value, value.conflicting_claim_ids) == (ValueState.KNOWN, 16.0, [])


def test_a_known_value_keeps_its_minority_but_no_alternatives() -> None:
    found = Resolution(
        NOVA,
        "ram_gb",
        ValueState.KNOWN,
        value=16.0,
        confidence=0.9,
        supporting=[CLAIM_A],
        conflicting=[CLAIM_B],
        alternatives=[Alternative(claim_ids=(CLAIM_B,), value=8.0)],
    )
    value = resolve_module._resolved(NOVA, "ram_gb", found)
    assert (value.state, value.conflicting_claim_ids, value.alternatives) == (ValueState.KNOWN, [CLAIM_B], [])


def _broken_check(_inp: VerifyInput) -> list[tuple[str, str]]:
    raise RuntimeError("the made-up check broke")


def test_a_broken_source_check_keeps_every_product_unknown_and_logs_the_error_type(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(sourced_module, "unsourced", _broken_check)
    with caplog.at_level(logging.ERROR, logger="app.verify.resolve"):
        result = all_unknown(_nova_input())
    assert [(v.product_id, v.criterion_key, v.state, v.confidence) for v in result.values] == [
        (NOVA, key, ValueState.UNKNOWN, 0.0) for key in ["battery_life", "ram_gb", "price_inr"]
    ]
    assert result.dropped_unsourced == []
    assert [r.getMessage() for r in caplog.records] == [
        "verify's source check failed (RuntimeError); no product is dropped"
    ]


# --- stage.py: the stub's fallback, the table, filter keys, drops and the fallbacks ----------------------------------


def test_the_stubs_fallback_is_the_example_values_in_tier_order() -> None:
    result = VerifyStage().fallback(_nova_input(), _ctx(), RuntimeError("boom"))
    assert result.trust_method == "tier_order"
    assert result.values == examples.verify().values


def test_the_stage_uses_the_table_it_is_given() -> None:
    strict = TrustTable(unknown_below=100)
    stage = TrustVerifyStage(strict)
    assert stage.table is strict
    assert value_of(stage.run(_nova_input(), _ctx()), NOVA, "ram_gb").state is ValueState.UNKNOWN
    assert value_of(TrustVerifyStage().run(_nova_input(), _ctx()), NOVA, "ram_gb").state is ValueState.KNOWN


def test_filter_keys_are_kept_for_the_newest_searches_up_to_the_bound() -> None:
    stage = TrustVerifyStage(TrustTable())
    for n in range(stage_module.MAX_SEARCHES_KEPT):
        stage.use_filter_keys(f"srch_{n:08d}", ["ram_gb"])
    assert stage.filter_keys("srch_00000000") == FILTER_KEYS | {"ram_gb"}
    stage.use_filter_keys("srch_newest01", ["weight_kg"])
    assert stage.filter_keys("srch_00000000") == FILTER_KEYS
    assert stage.filter_keys("srch_00000001") == FILTER_KEYS | {"ram_gb"}
    assert stage.filter_keys("srch_newest01") == FILTER_KEYS | {"weight_kg"}


def _dropping_result() -> VerifyResult:
    return VerifyResult(values=[], dropped_unsourced=[NOVA], trust_method="learned")


def test_drop_counts_are_kept_for_the_newest_searches_up_to_the_bound() -> None:
    stage = TrustVerifyStage(TrustTable())
    inp = _nova_input()
    for n in range(stage_module.MAX_SEARCHES_KEPT):
        stage._counted(f"srch_{n:08d}", inp, _dropping_result())
    assert stage.report_notes("srch_00000000") == ["dropped 1 product no source names"]
    stage._counted("srch_newest01", inp, _dropping_result())
    assert stage.report_notes("srch_00000000") == []
    assert stage.report_notes("srch_00000001") == ["dropped 1 product no source names"]
    assert stage.report_notes("srch_newest01") == ["dropped 1 product no source names"]


def test_a_drop_is_logged_with_its_id_names_and_reason(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.verify.stage"):
        TrustVerifyStage(TrustTable())._counted(SEARCH, _nova_input(), _dropping_result())
    assert [r.getMessage() for r in caplog.records] == [
        f"verify: dropped {NOVA} ['Nova Book 14']: no source names it, and no claim about it quotes a source"
    ]


def test_the_fallback_keeps_this_searchs_filter_keys() -> None:
    """A Reddit value for a filter key is left out in tier order too, so the value is Unknown."""
    thread = reddit(text="My Nova Book 14 came with 16 GB of RAM.")
    inp = verify_input(match("Nova Book 14"), [claim(thread, "Nova Book 14", "ram_gb", value=16, unit="GB")], [thread])
    stage = TrustVerifyStage(TrustTable())
    assert value_of(stage.fallback(inp, _ctx(), RuntimeError("boom")), NOVA, "ram_gb").state is ValueState.KNOWN
    stage.use_filter_keys(SEARCH, ["ram_gb"])
    assert value_of(stage.fallback(inp, _ctx(), RuntimeError("boom")), NOVA, "ram_gb").state is ValueState.UNKNOWN


def test_the_fallback_logs_the_error_type(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.verify.stage"):
        result = TrustVerifyStage(TrustTable()).fallback(_nova_input(), _ctx(), RuntimeError("boom"))
    assert result.trust_method == "tier_order"
    assert [r.getMessage() for r in caplog.records] == ["verify fell back to tier order (RuntimeError)"]


def _broken_verify(*_args: object) -> VerifyResult:
    raise ValueError("the made-up tier order broke")


def test_when_tier_order_fails_too_every_value_is_unknown_and_both_errors_are_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(stage_module, "verify", _broken_verify)
    with caplog.at_level(logging.WARNING, logger="app.verify.stage"):
        result = TrustVerifyStage(TrustTable()).fallback(_nova_input(), _ctx(), RuntimeError("boom"))
    assert result.trust_method == "tier_order"
    assert [(v.criterion_key, v.state) for v in result.values] == [
        (key, ValueState.UNKNOWN) for key in ["battery_life", "ram_gb", "price_inr"]
    ]
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING, "verify fell back to tier order (RuntimeError)"),
        (logging.ERROR, "verify's tier order failed too (ValueError); every value is Unknown"),
    ]


def test_claims_quoting_their_source_keep_every_product_they_are_about() -> None:
    """The page names neither product; a claim about each quotes it, so both are kept, not only the last one."""
    page = source("https://reviews.example/two", text="Both laptops here last about ten hours on one charge.")
    matched = match("Nova Book 14", "Vega Pad 9")
    claims = [claim(page, "Nova Book 14", None, value="good"), claim(page, "Vega Pad 9", None, value="good", n=1)]
    assert unsourced(verify_input(matched, claims, [page])) == []
