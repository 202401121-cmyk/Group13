"""US-16 and S3-10b: how verify combines claims, pinned down edge by edge (S6-6, the mutation survivors).

Every site, product and number here is made up. Trust scores are written out, so each test reads on its own. Unless a
test says otherwise it uses "tier_order", where a site's weight is its trust over 100, so the sums can be checked by
hand.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pytest

from app.contracts import SourceTier, ValueState
from app.verify.combine import Alternative, Evidence, Measured, Outcome, Resolution, Tolerance, measure, resolve_all
from app.verify.trust import TrustTable

TABLE = TrustTable()  # the built-in thresholds: trust line 40, dispute at 30%, 2 score points, 5% for values
M, E = SourceTier.MANUFACTURER, SourceTier.EDITORIAL
PAIR = ("p1", "battery_life")


def ev(cid: str, site: str, trust: float = 80, tier: SourceTier = E, product: str = "p1", **kw: Any) -> Evidence:
    """One claim about battery_life (unless `key` is given), from `site`, with id clm_<cid>."""
    key = kw.pop("key", "battery_life")
    return Evidence.of(f"clm_{cid}", product, key, site, tier, trust, **kw)


def run(
    items: list[Evidence], method: str = "tier_order", table: TrustTable = TABLE, tolerance_for: Any = None
) -> Outcome:
    return resolve_all(items, table, method, tolerance_for)  # type: ignore[arg-type]


def one(items: list[Evidence], method: str = "tier_order", table: TrustTable = TABLE) -> Resolution:
    return run(items, method, table).resolutions[PAIR]


def table(**changes: Any) -> TrustTable:
    return TrustTable.model_validate({**TABLE.model_dump(), **changes})


def _nearest(start: float, ok: Callable[[float], bool]) -> float:
    """The float within 300 steps of `start` for which `ok` holds: to put a sum exactly on a line."""
    x = start
    for _ in range(300):
        x = math.nextafter(x, -math.inf)
    for _ in range(600):
        if ok(x):
            return x
        x = math.nextafter(x, math.inf)
    raise AssertionError(f"no float near {start} fits")


# --- reading one claim -----------------------------------------------------------------------------------------------


def test_a_true_or_false_value_is_not_read_as_a_number() -> None:
    assert measure(True, "h", "battery_life") == Measured()
    assert measure(False, None, "ram_gb") == Measured()


def test_text_with_words_round_a_known_unit_is_still_that_number() -> None:
    read = measure("up to 10 hours", None, "battery_life")
    assert (read.number, read.unit, read.dimension, read.text) == (10.0, "h", "time", None)


def test_a_bare_number_in_text_takes_the_claims_unit_then_the_keys() -> None:
    claimed = measure("10", "h", "battery_life")  # battery_life names no unit, so the claim's own unit counts
    assert (claimed.raw, claimed.unit, claimed.number, claimed.dimension) == (10.0, "h", 10.0, "time")
    from_key = measure("16", None, "ram_gb")  # no unit on the claim: the key's "gb" is used
    assert (from_key.unit, from_key.dimension) == ("gb", "data")


def test_a_claim_has_full_weight_and_no_given_unit_unless_it_says_so() -> None:
    number = Evidence.of("clm_n", "p1", "battery_life", "a.example", E, 80, value=10, unit="h")
    text = Evidence.of("clm_t", "p1", "battery_life", "a.example", E, 80, value="10 h")
    score = Evidence.of("clm_s", "p1", "battery_life", "a.example", E, 80, score=7.0)
    assert (number.weight, text.weight, score.weight) == (1.0, 1.0, 1.0)
    assert number.given_unit == "h"
    assert text.given_unit is None  # text keeps its unit in what it shows, not as a given unit
    assert text.shown == "10 h"


def test_a_claim_with_no_value_shows_nothing_and_is_not_usable() -> None:
    empty = Evidence.of("clm_x", "p1", "battery_life", "a.example", E, 80, value=None)
    assert empty.shown is None
    assert not empty.usable


# --- one site counts once --------------------------------------------------------------------------------------------


def test_a_site_speaks_in_the_form_most_of_its_claims_use() -> None:
    """One number and two texts from one site: the site's claim is the text."""
    site = [
        ev("a", "a.example", value=10, unit="h"),
        ev("b", "a.example", value="long"),
        ev("c", "a.example", value="long"),
    ]
    resolved = one(site)
    assert resolved.value == "long"
    assert resolved.supporting == ["clm_b", "clm_c"]


def test_a_sites_value_is_the_median_of_its_numbers_not_of_its_claim_ids() -> None:
    site = [ev("a", "a.example", value=20, unit="h"), ev("b", "a.example", value=30, unit="h")]
    site.append(ev("c", "a.example", value=10, unit="h"))
    assert one(site).value == "20 h"


def test_a_zero_sorts_below_every_other_number_in_a_sites_median() -> None:
    site = [ev("a", "a.example", value=0.5, unit="h"), ev("b", "a.example", value=2, unit="h")]
    site.append(ev("z", "a.example", value=0, unit="h"))
    assert one(site).value == "0.5 h"


def test_a_sites_text_is_the_one_it_says_most_often() -> None:
    site = [ev("a", "a.example", value="zoom"), ev("b", "a.example", value="zoom"), ev("c", "a.example", value="alpha")]
    assert one(site).value == "zoom"


# --- a bare number takes the unit its group uses ---------------------------------------------------------------------


def test_a_bare_number_takes_the_unit_most_claims_use_not_the_first_or_the_shortest() -> None:
    items = [
        ev("a", "a.example", value=10, unit="h"),  # the first unit seen, and the shorter name
        ev("b", "b.example", value=30, unit="min"),
        ev("c", "c.example", value=30, unit="min"),
        ev("w", "w.example", value=30),  # 30 what? The group says minutes most often
    ]
    resolved = one(items)
    assert resolved.value == "30 min"
    assert resolved.supporting == ["clm_b", "clm_c", "clm_w"]
    assert resolved.conflicting == ["clm_a"]


def test_only_a_bare_number_takes_the_groups_unit() -> None:
    """60 min is 1 h: it agrees. It must not be read as 60 of the group's most common unit."""
    items = [
        ev("a", "a.example", value=1, unit="h"),
        ev("b", "b.example", value=1, unit="h"),
        ev("c", "c.example", value=60, unit="min"),
        ev("w", "w.example", value=1),
    ]
    resolved = one(items)
    assert resolved.state is ValueState.KNOWN
    assert resolved.conflicting == []
    assert resolved.confidence == 1.0


# --- the weighted median and the weighted vote -----------------------------------------------------------------------


def _trusted_by_a_score(*values: Evidence) -> list[Evidence]:
    """The values, with one trustworthy score claim on the same product and criterion, so the pair is trusted."""
    return [ev("s", "s.example", 80, score=7.0), *values]


def test_values_with_no_weight_at_all_take_their_plain_median() -> None:
    items = _trusted_by_a_score(
        ev("a", "a.example", value=5, unit="h", weight=0.0),
        ev("b", "b.example", value=8, unit="h", weight=0.0),
        ev("c", "c.example", value=10, unit="h", weight=0.0),
    )
    resolved = one(items)
    assert resolved.value == "8 h"
    assert resolved.state is ValueState.KNOWN  # no weight was lost, so no dispute, and no division by zero
    assert resolved.conflicting == ["clm_a", "clm_c"]


def test_a_little_weight_still_decides_the_median() -> None:
    """Weights that sum to under 1 are still weights: the 0.35 site outweighs the two 0.15 sites."""
    items = _trusted_by_a_score(
        ev("a", "a.example", 15, value=5, unit="h"),
        ev("b", "b.example", 15, value=8, unit="h"),
        ev("c", "c.example", 35, value=10, unit="h"),
    )
    assert one(items).value == "10 h"


def test_a_claim_holding_half_the_weight_to_within_a_rounding_error_is_the_median() -> None:
    heavy = _nearest(1.0 + 2e-12, lambda w: (1.0 + w) / 2 - 1e-12 == 1.0)  # puts the first claim exactly on the line
    items = [ev("a", "a.example", 100, value=5, unit="h", weight=1.0)]
    items.append(ev("b", "b.example", 100, value=10, unit="h", weight=heavy))
    assert one(items).value == "5 h"


def test_text_votes_add_up_across_sites() -> None:
    items = [
        ev("a", "a.example", 50, key="colour", value="silver"),
        ev("b", "b.example", 50, key="colour", value="silver"),
        ev("c", "c.example", 70, key="colour", value="black"),
    ]
    resolved = run(items).resolutions[("p1", "colour")]
    assert resolved.value == "silver"  # 0.5 + 0.5 beats 0.7
    assert resolved.supporting == ["clm_a", "clm_b"]


def test_a_zero_value_sorts_below_every_other_value_across_sites() -> None:
    items = [
        ev("z", "z.example", value=0, unit="h"),
        ev("a", "a.example", value=0.5, unit="h"),
        ev("b", "b.example", value=2, unit="h"),
    ]
    assert one(items).value == "0.5 h"


def test_a_value_of_zero_is_compared_as_zero() -> None:
    """Two sites say 1 h, one says 0 h: it disagrees, so a third of the weight is lost."""
    items = [
        ev("x", "x.example", value=1, unit="h"),
        ev("y", "y.example", value=1, unit="h"),
        ev("z", "z.example", value=0, unit="h"),
    ]
    resolved = one(items)
    assert resolved.state is ValueState.DISPUTED
    assert resolved.confidence == 0.667


def test_a_consensus_of_zero_is_compared_as_zero() -> None:
    items = [
        ev("x", "x.example", value=0, unit="h"),
        ev("y", "y.example", value=0, unit="h"),
        ev("z", "z.example", value=1, unit="h"),
    ]
    resolved = one(items)
    assert resolved.value == "0 h"
    assert (resolved.supporting, resolved.conflicting) == (["clm_x", "clm_y"], ["clm_z"])
    assert resolved.confidence == 0.667


# --- scores ----------------------------------------------------------------------------------------------------------


def _trusted_by_a_value(*scores: Evidence) -> list[Evidence]:
    return [ev("v", "v.example", 80, value=10, unit="h"), *scores]


def test_scores_with_no_weight_at_all_take_their_plain_mean() -> None:
    items = _trusted_by_a_value(
        ev("a", "a.example", score=2.0, weight=0.0), ev("b", "b.example", score=8.0, weight=0.0)
    )
    assert one(items).score == 5.0


def test_a_little_weight_still_weighs_the_mean_score() -> None:
    items = _trusted_by_a_value(ev("a", "a.example", 10, score=2.0), ev("b", "b.example", 30, score=8.0))
    assert one(items).score == 6.5  # (2 x 0.1 + 8 x 0.3) / 0.4


def test_a_score_of_zero_counts_as_zero_in_the_mean() -> None:
    assert one([ev("a", "a.example", score=0.0), ev("b", "b.example", score=10.0)]).score == 5.0


def test_the_agreeing_side_is_near_the_median_score_not_the_median_site() -> None:
    items = [ev("a", "a.example", score=9.0), ev("b", "b.example", score=1.0), ev("c", "c.example", score=5.0)]
    resolved = one(items)
    assert (resolved.supporting, resolved.conflicting) == (["clm_c"], ["clm_a", "clm_b"])


def test_a_zero_score_sorts_below_every_other_score() -> None:
    items = [ev("z", "z.example", score=0.0), ev("a", "a.example", score=0.5), ev("b", "b.example", score=2.4)]
    resolved = one(items)
    assert resolved.supporting == ["clm_a", "clm_b", "clm_z"]  # all within 2 points of the median, 0.5
    assert resolved.conflicting == []


def test_a_median_score_of_zero_is_zero_and_two_and_a_half_points_is_too_far() -> None:
    items = [ev("x", "x.example", score=0.0), ev("y", "y.example", score=0.0), ev("z", "z.example", score=2.5)]
    resolved = one(items)
    assert (resolved.supporting, resolved.conflicting) == (["clm_x", "clm_y"], ["clm_z"])


def test_a_zero_score_is_two_and_a_half_points_from_the_median() -> None:
    items = [ev("x", "x.example", score=0.0), ev("y", "y.example", score=2.5), ev("z", "z.example", score=2.5)]
    resolved = one(items)
    assert (resolved.supporting, resolved.conflicting) == (["clm_y", "clm_z"], ["clm_x"])


@pytest.mark.parametrize("apart", [2.0, TABLE.score_tolerance + 1e-9])
def test_a_score_exactly_two_points_from_the_median_agrees(apart: float) -> None:
    items = [ev("x", "x.example", score=0.0), ev("y", "y.example", score=0.0), ev("z", "z.example", score=apart)]
    resolved = one(items)
    assert resolved.supporting == ["clm_x", "clm_y", "clm_z"]
    assert resolved.conflicting == []


def test_scores_are_held_between_zero_and_ten_and_kept_to_two_places() -> None:
    assert one([ev("a", "a.example", score=10.5)]).score == 10.0
    assert one([ev("a", "a.example", score=0.5)]).score == 0.5
    assert one([ev("a", "a.example", score=0.0)]).score == 0.0
    mixed = [ev("a", "a.example", 50, score=2.0), ev("b", "b.example", 90, score=3.0)]
    assert one(mixed).score == 2.64  # 3.7 / 1.4 = 2.642857...


# --- how much each site weighs ---------------------------------------------------------------------------------------


def test_a_site_with_no_trust_weighs_nothing() -> None:
    resolved = one([ev("a", "a.example", 80, value=10, unit="h"), ev("z", "z.example", 0, value=20, unit="h")])
    assert resolved.state is ValueState.KNOWN
    assert resolved.confidence == 1.0
    assert resolved.conflicting == ["clm_z"]


def test_a_barely_trusted_site_still_weighs_a_little() -> None:
    resolved = one([ev("a", "a.example", 80, value=10, unit="h"), ev("l", "l.example", 1, value=20, unit="h")])
    assert resolved.confidence == 0.988  # 0.8 of 0.81


def test_a_claims_own_weight_scales_its_sites_weight_down() -> None:
    items = [ev("a", "a.example", 80, value=10, unit="h"), ev("b", "b.example", 80, value=20, unit="h", weight=0.5)]
    resolved = one(items)
    assert resolved.value == "10 h"  # 0.8 against 0.4
    assert resolved.confidence == 0.667


def test_a_site_whose_pages_differ_in_trust_weighs_each_by_its_own_trust() -> None:
    """a.example is trusted 80 on one product and 40 on another (mean 60): on p1 it weighs 0.6 x 80/60 = 0.8."""
    items = [
        ev("a1", "a.example", 80, value=10, unit="h"),
        ev("b1", "b.example", 70, value=20, unit="h"),
        ev("a2", "a.example", 40, product="p2", value=10, unit="h"),
    ]
    resolved = one(items)
    assert resolved.value == "10 h"
    assert resolved.confidence == 0.533  # 0.8 of 1.5


def test_learning_never_gives_weight_to_a_site_with_no_trust() -> None:
    """z.example starts at trust 0 and agrees once, so it learns some reliability; its claims still weigh nothing."""
    items = [
        ev("a1", "a.example", value=10, unit="h"),
        ev("b1", "b.example", value=10, unit="h"),
        ev("z1", "z.example", 0, value=10, unit="h"),
        ev("a2", "a.example", product="p2", value=10, unit="h"),
        ev("b2", "b.example", product="p2", value=10, unit="h"),
        ev("z2", "z.example", 0, product="p2", value=20, unit="h"),
    ]
    outcome = run(items, "learned")
    assert outcome.weights["z.example"] > 0
    second = outcome.resolutions[("p2", "battery_life")]
    assert (second.state, second.confidence, second.conflicting) == (ValueState.KNOWN, 1.0, ["clm_z2"])


# --- learning --------------------------------------------------------------------------------------------------------


def test_two_sites_alone_learn_nothing_and_stop_after_one_round() -> None:
    items = [ev("a", "a.example", 80, value=10, unit="h"), ev("b", "b.example", 60, value=20, unit="h")]
    outcome = run(items, "learned")
    assert outcome.rounds == 1
    assert outcome.weights == {"a.example": pytest.approx(0.8), "b.example": pytest.approx(0.6)}
    fine = run(items, "learned", table(min_weight_change=0.001))
    assert fine.rounds == 1  # nothing moved at all, however fine the stopping line


def test_learning_from_no_claims_stops_after_one_round() -> None:
    outcome = run([], "learned")
    assert (outcome.rounds, outcome.weights, outcome.resolutions) == (1, {}, {})


def test_learning_counts_every_agreement_and_disagreement_once() -> None:
    """One round, two products: a and b agree twice, c disagrees twice. Beta prior of 10 claims at trust 80."""
    items: list[Evidence] = []
    for product in ("p1", "p2"):
        items.append(ev(f"a{product}", "a.example", product=product, value=10, unit="h"))
        items.append(ev(f"b{product}", "b.example", product=product, value=10, unit="h"))
        items.append(ev(f"c{product}", "c.example", product=product, value=20, unit="h"))
    weights = run(items, "learned", table(max_rounds=1)).weights
    assert weights["a.example"] == pytest.approx((8 + 2) / (10 + 2))
    assert weights["b.example"] == pytest.approx((8 + 2) / (10 + 2))
    assert weights["c.example"] == pytest.approx(8 / (10 + 2))


def test_learning_uses_the_tolerance_for_each_product_and_criterion() -> None:
    """12 h is within 50% of 10 h, the tolerance given for p1's battery life only, so c agrees while learning."""
    wide, narrow = Tolerance(relative=0.5), Tolerance()

    def tolerance_for(product: str, key: str) -> Tolerance:
        return wide if (product, key) == PAIR else narrow

    items = [
        ev("a", "a.example", value=10, unit="h"),
        ev("b", "b.example", value=10, unit="h"),
        ev("c", "c.example", value=12, unit="h"),
    ]
    weights = run(items, "learned", table(max_rounds=1), tolerance_for).weights
    assert weights == {site: pytest.approx(9 / 11) for site in ("a.example", "b.example", "c.example")}


def test_the_learned_method_lets_every_tier_speak_by_its_weight() -> None:
    """Two trusted reviews outweigh a less trusted maker page when weights are learned; tier order would pick the
    maker."""
    items = [
        ev("m", "maker.example", 45, M, value=10, unit="h"),
        ev("e1", "e1.example", 90, value=8, unit="h"),
        ev("e2", "e2.example", 90, value=8, unit="h"),
    ]
    assert one(items, "learned").value == "8 h"
    assert one(items, "tier_order").value == "10 h"


# --- tier order ------------------------------------------------------------------------------------------------------


def test_tier_order_reports_each_sites_trust_as_its_weight_and_no_rounds() -> None:
    items = [ev("a", "a.example", 80, value=10, unit="h"), ev("b", "b.example", 60, value=20, unit="h")]
    outcome = run(items)
    assert outcome.rounds == 0
    assert outcome.weights == {"a.example": pytest.approx(0.8), "b.example": pytest.approx(0.6)}


def test_the_default_tolerance_is_the_one_set_for_the_key() -> None:
    items = [ev("a", "a.example", value=10, unit="h"), ev("b", "b.example", value=12, unit="h")]
    assert one(items, table=table(value_tolerance_by_key={"battery_life": 0.5})).state is ValueState.KNOWN
    assert one(items).state is ValueState.DISPUTED  # 20% apart, outside the default 5%


# --- disputes and confidence -----------------------------------------------------------------------------------------


def test_a_resolution_names_its_product_and_criterion() -> None:
    known = one([ev("a", "a.example", value=10, unit="h")])
    unknown = one([ev("a", "a.example", 20, value=10, unit="h")])  # below the trust line
    assert (known.product_id, known.key, known.state) == ("p1", "battery_life", ValueState.KNOWN)
    assert (unknown.product_id, unknown.key, unknown.state) == ("p1", "battery_life", ValueState.UNKNOWN)


def test_confidence_is_the_agreeing_share_of_the_weight_to_three_places() -> None:
    items = [ev("a", "a.example", value=10, unit="h"), ev("b", "b.example", value=10, unit="h")]
    items.append(ev("c", "c.example", value=20, unit="h"))
    resolved = one(items)
    assert resolved.confidence == 0.667
    assert resolved.state is ValueState.DISPUTED


def test_two_light_sites_disagreeing_are_still_a_dispute() -> None:
    """0.5 and 0.4: under 1 in all, and the 0.4 side is over 30% of it."""
    resolved = one([ev("a", "a.example", 50, value=10, unit="h"), ev("b", "b.example", 40, value=20, unit="h")])
    assert resolved.state is ValueState.DISPUTED
    assert resolved.confidence == 0.556


def test_a_pair_whose_weighed_claims_all_weigh_nothing_has_confidence_zero() -> None:
    """a.example's one weighted claim (10 h) is outvoted inside its own site by two weightless texts, so the pair is
    trusted, yet every site claim weighs nothing. No dispute and no division by zero."""
    items = [
        ev("n", "a.example", value=10, unit="h"),
        ev("t1", "a.example", value="long", weight=0.0),
        ev("t2", "a.example", value="long", weight=0.0),
        ev("u", "b.example", value="short", weight=0.0),
    ]
    resolved = one(items)
    assert (resolved.state, resolved.confidence) == (ValueState.KNOWN, 0.0)
    assert resolved.value == "long"


@pytest.mark.parametrize("line", [0.4, _nearest(0.4 + 1e-9, lambda line: line - 1e-9 == 0.4)])
def test_a_losing_side_exactly_on_the_dispute_line_is_a_dispute(line: float) -> None:
    """0.4 of the weight (0.6 against 0.4) is lost: on a line of 0.4, or one whose 1e-9 allowance lands on 0.4."""
    items = [ev("a", "a.example", 60, value=10, unit="h"), ev("b", "b.example", 40, value=20, unit="h")]
    assert one(items, table=table(dispute_share=line)).state is ValueState.DISPUTED


# --- alternatives ----------------------------------------------------------------------------------------------------


def _scores_against_eight(d: float, e: float) -> list[Alternative]:
    """Three sites score 8; d.example and e.example are outvoted with the scores given."""
    items = [ev(c, f"{c}.example", 50, score=8.0) for c in "abc"]
    items += [ev("d", "d.example", 50, score=d), ev("e", "e.example", 50, score=e)]
    resolved = one(items)
    assert resolved.state is ValueState.DISPUTED
    return resolved.alternatives


def test_losing_scores_three_points_apart_are_two_alternatives() -> None:
    assert _scores_against_eight(2.0, 5.0) == [Alternative(("clm_d",), score=2.0), Alternative(("clm_e",), score=5.0)]


def test_losing_scores_one_point_apart_are_one_alternative() -> None:
    assert _scores_against_eight(4.0, 5.0) == [Alternative(("clm_d", "clm_e"), score=4.5)]


@pytest.mark.parametrize("apart", [2.0, TABLE.score_tolerance + 1e-9])
def test_losing_scores_exactly_two_points_apart_are_one_alternative(apart: float) -> None:
    [side] = _scores_against_eight(0.0, apart)
    assert side.claim_ids == ("clm_d", "clm_e")


@pytest.mark.parametrize(("d", "e"), [(2.5, 0.0), (0.0, 2.5)])
def test_a_losing_score_of_zero_is_two_and_a_half_points_from_one_of_two_and_a_half(d: float, e: float) -> None:
    assert _scores_against_eight(d, e) == [Alternative(("clm_d",), score=d), Alternative(("clm_e",), score=e)]


def _values_against_ten(d: Any, e: Any, unit: str | None = "h") -> list[Alternative]:
    """Three sites say 10 h; d.example and e.example are outvoted with the values given."""
    items = [ev(c, f"{c}.example", 50, value=10, unit="h") for c in "abc"]
    items += [ev("d", "d.example", 50, value=d, unit=unit), ev("e", "e.example", 50, value=e, unit=unit)]
    resolved = one(items)
    assert resolved.state is ValueState.DISPUTED
    return resolved.alternatives


def test_losing_values_that_agree_are_one_alternative() -> None:
    assert _values_against_ten(20, 20) == [Alternative(("clm_d", "clm_e"), value=20.0, unit="h")]


@pytest.mark.parametrize(("d", "e"), [(1, 0), (0, 1)])
def test_a_losing_zero_and_a_losing_one_are_two_alternatives(d: float, e: float) -> None:
    assert _values_against_ten(d, e) == [
        Alternative(("clm_d",), value=float(d), unit="h"),
        Alternative(("clm_e",), value=float(e), unit="h"),
    ]


def test_a_losing_value_given_as_text_is_shown_as_its_text() -> None:
    assert _values_against_ten("20 h", "20 h", unit=None) == [Alternative(("clm_d", "clm_e"), value="20 h")]


def test_losing_texts_that_match_are_one_alternative() -> None:
    items = [ev(c, f"{c}.example", 50, key="colour", value="black") for c in "abc"]
    items += [ev(c, f"{c}.example", 50, key="colour", value="silver") for c in "de"]
    resolved = run(items).resolutions[("p1", "colour")]
    assert resolved.alternatives == [Alternative(("clm_d", "clm_e"), value="silver")]


def test_alternatives_come_heaviest_first() -> None:
    items = [ev(c, f"{c}.example", 60, value=10, unit="h") for c in "abc"]
    items += [ev("d", "d.example", 45, value=30, unit="h"), ev("e", "e.example", 60, value=20, unit="h")]
    resolved = one(items)
    assert [alt.value for alt in resolved.alternatives] == [20.0, 30.0]


def test_a_light_losing_side_has_its_weighted_mean_score_to_two_places() -> None:
    """d (0.5, score 2) and e (0.2, score 3) lose to two 8s together: (1.0 + 0.6) / 0.7 = 2.2857..."""
    items = [ev("a", "a.example", 60, score=8.0), ev("b", "b.example", 60, score=8.0)]
    items += [ev("d", "d.example", 50, score=2.0), ev("e", "e.example", 20, score=3.0)]
    assert one(items).alternatives == [Alternative(("clm_d", "clm_e"), score=2.29)]


def test_a_losing_side_with_no_weight_has_its_plain_mean_score() -> None:
    items = [ev("a", "a.example", 60, score=9.0), ev("b", "b.example", 60, score=9.0)]
    items += [ev("d", "d.example", 60, score=2.0), ev("e", "e.example", 60, score=5.0, weight=0.0)]
    resolved = one(items)
    assert resolved.state is ValueState.DISPUTED
    assert resolved.alternatives == [Alternative(("clm_d",), score=2.0), Alternative(("clm_e",), score=5.0)]


def test_a_losing_score_is_held_between_zero_and_ten() -> None:
    low = [
        ev("a", "a.example", 60, score=8.0),
        ev("b", "b.example", 60, score=8.0),
        ev("d", "d.example", 60, score=0.0),
    ]
    assert one(low).alternatives == [Alternative(("clm_d",), score=0.0)]
    high = [ev("a", "a.example", 60, score=2.0), ev("b", "b.example", 60, score=2.0)]
    high.append(ev("d", "d.example", 60, score=10.6))
    assert one(high).alternatives == [Alternative(("clm_d",), score=10.0)]


def test_a_pair_disputed_in_score_and_in_value_keeps_both_alternatives_score_first() -> None:
    items: list[Evidence] = []
    for c in "ab":
        items += [ev(f"{c}s", f"{c}.example", score=8.0), ev(f"{c}v", f"{c}.example", value=10, unit="h")]
    items += [ev("ds", "d.example", score=2.0), ev("dv", "d.example", value=20, unit="h")]
    resolved = one(items)
    assert resolved.state is ValueState.DISPUTED
    assert resolved.alternatives == [
        Alternative(("clm_ds",), score=2.0),
        Alternative(("clm_dv",), value=20.0, unit="h"),
    ]


def test_learning_judges_scores_by_the_tables_score_tolerance() -> None:
    """Scores 7, 7 and 2 from three sites: c is 5 points off the median, past the 2-point tolerance, so it disagrees
    once while a and b agree once. One round, Beta prior of 10 claims at trust 80."""
    items = [ev("a", "a.example", score=7.0), ev("b", "b.example", score=7.0), ev("c", "c.example", score=2.0)]
    weights = run(items, "learned", table(max_rounds=1)).weights
    assert weights == {
        "a.example": pytest.approx(9 / 11),
        "b.example": pytest.approx(9 / 11),
        "c.example": pytest.approx(8 / 11),
    }
    wide = run(items, "learned", table(max_rounds=1, score_tolerance=5.0)).weights
    assert wide["c.example"] == pytest.approx(9 / 11)  # within a 5-point tolerance, c agrees too
