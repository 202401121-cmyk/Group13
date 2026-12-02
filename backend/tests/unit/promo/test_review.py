"""The S6-17 review's fixes to promotional comment risk (US-36): the weight's prior and range (H1), the time share and
quoted comments only (H2), YouTube's "a link" and ratings (M2), short texts are never copies (M3), the pinned and
checked file (M6), and the faster scoring that gives the same numbers (L5). Made-up comments only."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import random
import time
from pathlib import Path

import pytest

from app.promo import risk as risk_module
from app.promo import score_comments, weigh_claims
from app.promo.features import char_grams, normalise, word_grams
from app.promo.model import ModelUnavailable, PromoModel, fast_dot, fast_table, logit, read_model, sigmoid, tfidf_dot
from app.promo.risk import as_read, prior_shift, weight_p
from app.promo.settings import PromoSettings

from .build import claim, member, model_data, reddit, with_checks, write_model, youtube

RULES = PromoSettings(promo_phrases=("promo code", "subscribe"))


class Clock:
    def __init__(self, step: float) -> None:
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def _model(**changes: object) -> PromoModel:
    return PromoModel(model_data(**changes))


# --- H1: the weight's prior and the model's range ---------------------------------------------------------------------


def test_the_prior_shift_moves_p_to_the_new_prevalence() -> None:
    assert prior_shift(0.5, 0.5, 0.05) == pytest.approx(0.05)
    assert prior_shift(0.9, 0.515, 0.05) == pytest.approx(sigmoid(logit(0.9) + logit(0.05) - logit(0.515)))
    assert prior_shift(0.0, 0.5, 0.05) == 0.0 and prior_shift(1.0, 0.5, 0.05) == 1.0


def test_the_weight_reads_p_moved_and_the_label_keeps_p() -> None:
    model = _model(calibration_prevalence=0.515, threshold=0.5)
    (verdict,) = score_comments(["subscribe deal deal"], RULES, model)
    assert verdict.flagged and verdict.p >= 0.5  # the label: the model's own p and threshold
    assert verdict.weight_p == pytest.approx(prior_shift(verdict.p, 0.515, 0.05))
    assert verdict.weight == pytest.approx(1 - 0.5 * verdict.weight_p)
    off = PromoSettings(promo_phrases=RULES.promo_phrases, weight_prior=None)
    (unshifted,) = score_comments(["subscribe deal deal"], off, model)
    assert unshifted.weight_p == unshifted.p and unshifted.weight < verdict.weight


def test_a_comment_past_the_training_range_gets_no_promotional_cut_but_copies_still_count() -> None:
    model = _model(calibration_prevalence=0.515, length_p99=60.0)
    long_text = "subscribe deal " * 10  # 150 characters, past 60
    assert weight_p(0.99, long_text, model, RULES) == 0.0
    verdicts = score_comments([long_text, long_text], RULES, model)
    assert all(v.weight_p == 0.0 and v.copies == 2 for v in verdicts)
    assert verdicts[0].weight == pytest.approx(1 / math.sqrt(2))  # n still applies
    no_guard = PromoSettings(promo_phrases=RULES.promo_phrases, length_guard=False)
    assert weight_p(0.99, long_text, model, no_guard) > 0.0


def test_a_model_without_its_prevalence_keeps_p_for_the_weight() -> None:
    assert weight_p(0.7, "short", _model(), RULES) == 0.7


# --- H2: only quoted comments, within the share ---------------------------------------------------------------------


def test_only_the_comments_a_claim_quotes_are_scored_but_copies_count_among_all(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    pasted = "This laptop changed my life, everyone should buy one today from the shop."
    thread = reddit("src_aaaaaaaaaaaaac1", "Which laptop?", [pasted, pasted, pasted, "Nobody quotes this one at all."])
    out = weigh_claims([claim(thread, "changed my life")], [thread], RULES, model=None)
    assert out[0].weight == pytest.approx(max(0.1, 0.5 / math.sqrt(3)))  # its 2 unquoted copies count
    assert "1 quoted community comments of 5" in caplog.text


def test_no_time_left_means_nothing_is_scored(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    thread = reddit("src_aaaaaaaaaaaaac2", "Which laptop?", ["Use promo code SAVE now"])
    claims = [claim(thread, "Use promo code SAVE")]
    assert weigh_claims(claims, [thread], RULES, model=None, budget_s=0.0) == claims
    assert "no time left in the search" in caplog.text
    assert weigh_claims(claims, [thread], RULES, model=None, budget_s=5.0)[0].weight == 0.5


def test_the_budget_shortens_the_share() -> None:
    texts = ["a", "b", "c"]
    clock = Clock(1.0)  # each look at the clock is a second
    verdicts = score_comments(texts, PromoSettings(time_share_s=10.0), _model(), clock=clock, budget_s=2.5)
    assert [v.method for v in verdicts] == ["model", "rules", "rules"]  # 1 look for near-copies, then 1 score


def test_past_the_deadline_the_near_copy_step_stops_and_takes_the_rest_as_alone(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    monkeypatch.setattr(risk_module, "NEAR_CHUNK_CHARS", 1)  # one row between looks, as with long comments
    pasted = "Best laptop ever, buy it now from my link, you will not regret it at all."
    verdicts = score_comments([pasted] * 4, RULES, None, clock=Clock(1.0), budget_s=1.5)
    assert [v.copies for v in verdicts] == [4, 1, 1, 1]  # one row in time; the rest are never taken as copies
    assert "near-copies found for 1 of 4 quoted comments in time" in caplog.text


@pytest.mark.timing
def test_a_thousand_long_comments_finish_within_the_share() -> None:
    rng = random.Random(7)
    words = ["battery", "screen", "keyboard", "laptop", "price", "warranty", "speaker", "charger", "hinge", "display"]
    texts = [" ".join(rng.choice(words) for _ in range(250)) for _ in range(1000)]  # about 2,000 characters each
    settings = PromoSettings(time_share_s=1.0, promo_phrases=RULES.promo_phrases)
    started = time.monotonic()
    verdicts = score_comments(texts, settings, _model())
    elapsed = time.monotonic() - started
    assert len(verdicts) == 1000
    # The share is 1 s: one row of near-copies or one comment's score past it, then the cheap rules for the rest.
    assert elapsed < settings.time_share_s + 2.0
    assert {v.method for v in verdicts} >= {"rules"}


# --- M2: what research changed, read back in memory -------------------------------------------------------------------


def test_youtubes_a_link_reads_as_a_link_and_a_rating_never_does() -> None:
    assert as_read("Bought it from a link in the bio", youtube=True).startswith("Bought it from https://")
    assert as_read("Bought it from a link in the bio", youtube=False) == "Bought it from a link in the bio"
    assert as_read("Battery 9.0/10. Screen 7/10, keyboard 8.5/10", youtube=False) == (
        "Battery 9.0 out of 10. Screen 7 out of 10, keyboard 8.5 out of 10"
    )
    assert as_read("see www.example.com/10 and v1.2/3", youtube=False) == "see www.example.com/10 and v1.2/3"


def test_a_youtube_comments_link_counts_for_the_rules() -> None:
    video = youtube("src_aaaaaaaaaaaaac3", "Our review.", ["Get yours at a link today", "Battery is fine."])
    out = weigh_claims(
        [claim(video, "Get yours at a link today"), claim(video, "Battery is fine")], [video], RULES, model=None
    )
    assert [c.weight for c in out] == [0.5, 1.0]


# --- M3: short texts are never copies ---------------------------------------------------------------------------------


def test_two_short_recommendations_are_two_answers_not_one_pasted_twice() -> None:
    verdicts = score_comments(["sony wh-1000xm5", "sony wh-1000xm4"], RULES, None)
    assert [(v.copies, v.flagged, v.weight) for v in verdicts] == [(1, False, 1.0), (1, False, 1.0)]
    eight_words = "get the sony one it is the best"  # 31 characters, 8 words: long enough by words
    assert [v.copies for v in score_comments([eight_words, eight_words], RULES, None)] == [2, 2]


# --- M6: the pinned, checked file -------------------------------------------------------------------------------------


def test_a_file_that_is_not_the_pinned_one_is_refused(tmp_path: Path) -> None:
    path = write_model(tmp_path, with_checks(model_data()))
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    assert read_model(path, pin).threshold == 0.5
    with pytest.raises(ModelUnavailable, match="not the pinned one"):
        read_model(path, "0" * 64)


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_a_non_finite_number_is_refused(tmp_path: Path, constant: str) -> None:
    text = json.dumps(with_checks(model_data())).replace('"threshold": 0.5', f'"threshold": {constant}')
    (tmp_path / "m.json").write_text(text, encoding="utf-8")
    with pytest.raises(ModelUnavailable, match="can't be read"):
        read_model(tmp_path / "m.json")


def test_a_model_without_embeddings_must_carry_checks(tmp_path: Path) -> None:
    with pytest.raises(ModelUnavailable, match="no check sentences"):
        read_model(write_model(tmp_path, model_data()))
    assert read_model(write_model(tmp_path, model_data(members=[member(embedding=[0.1] * 384)]))).uses_embedding


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"calibration_prevalence": 0}, "calibration_prevalence is not a positive number"),
        ({"calibration_prevalence": "half"}, "calibration_prevalence is not a positive number"),
        ({"calibration_prevalence": 1.5}, "calibration_prevalence is not below 1"),
        ({"length_p99": -3}, "length_p99 is not a positive number"),
    ],
)
def test_the_facts_about_training_must_make_sense(tmp_path: Path, changes: dict[str, object], reason: str) -> None:
    with pytest.raises(ModelUnavailable, match=reason):
        read_model(write_model(tmp_path, with_checks(model_data(**changes))))


def test_the_settings_pin_reaches_the_file_check(tmp_path: Path) -> None:
    from app.promo.risk import current_model

    write_model(tmp_path, with_checks(model_data()))
    assert current_model(PromoSettings(model_sha256="0" * 64), tmp_path) is None
    assert current_model(PromoSettings(), tmp_path) is not None


# --- L5: faster, the same numbers -------------------------------------------------------------------------------------


def test_the_fast_dot_gives_the_plain_dots_value() -> None:
    rng = random.Random(3)
    words = ["deal", "subscribe", "battery", "screen", "linktoken", "great", "price"]
    table = {g: [rng.uniform(0.5, 3.0), rng.uniform(-2.0, 2.0)] for w in words for g in (w, *char_grams(w))}
    fast = fast_table(table)
    for _ in range(50):
        text = normalise(" ".join(rng.choice(words) for _ in range(rng.randint(0, 12))))
        for grams in (word_grams(text), char_grams(text)):
            assert fast_dot(grams, fast) == pytest.approx(tfidf_dot(grams, table), abs=1e-12)


def test_near_copies_among_others_with_no_place_of_its_own() -> None:
    among = ["This laptop changed my life, everyone should buy one today from the shop.", "unrelated words here"]
    (verdict,) = score_comments([among[0]], RULES, None, among=among)  # itself not in the list: its one copy counts
    assert verdict.copies == 2
