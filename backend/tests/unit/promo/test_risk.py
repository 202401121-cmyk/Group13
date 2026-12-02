"""Promotional comment risk (US-36, S6-17): flagged comments are down-weighted and labelled, never deleted.

The edge cases DECIDED lists: an honest recommendation with one product link, the same comment pasted 5 times, an empty
comment, only links, non-English text, the model file missing or corrupt, the embedder missing, and scores identical
on reload. Made-up comments only.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from pathlib import Path

import pytest

from app.promo import LABEL, Verdict, score_comments, weigh_claims, weight_for
from app.promo import risk as risk_module
from app.promo.model import PromoModel, read_model
from app.promo.risk import community_parts, current_model, part_of, promotional_reason
from app.promo.settings import PromoSettings, load_promo_settings

from .build import claim, member, model_data, reddit, web, with_checks, write_model, youtube

RULES = PromoSettings(promo_phrases=("promo code", "subscribe", "check out my"))
HONEST_LINK = "I got the Nova Book 14 from https://www.example-store.in/nova-book-14 and the battery lasts all day."
PASTED = "Best laptop ever, buy it now from my link, you won't regret it!!!"


class FakeEmbedder:
    def __init__(self) -> None:
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        return [[0.01] * 384 for _ in texts]


class Clock:
    def __init__(self, step: float) -> None:
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def _model(**changes: object) -> PromoModel:
    return PromoModel(model_data(**changes))


# --- the weight ------------------------------------------------------------------------------------------------------


def test_the_weight_is_the_decided_formula_with_its_floor() -> None:
    assert weight_for(0.0, 1, 0.1) == 1.0
    assert weight_for(1.0, 1, 0.1) == 0.5
    assert weight_for(0.4, 4, 0.1) == pytest.approx(0.8 / 2)
    assert weight_for(1.0, 400, 0.1) == 0.1  # never below the floor
    assert weight_for(0.0, 0, 0.1) == 1.0  # a count under 1 is read as the comment alone


# --- the edge cases --------------------------------------------------------------------------------------------------


def test_an_honest_recommendation_with_one_product_link_stays_and_keeps_at_least_half_its_weight() -> None:
    (by_rules,) = score_comments([HONEST_LINK], RULES, None)
    assert by_rules.flagged and by_rules.weight == 0.5 and by_rules.reasons == ("it has a link",)
    settings = load_promo_settings()
    (shipped,) = score_comments([HONEST_LINK], settings, current_model(settings))
    assert shipped.method == "model" and shipped.copies == 1
    # Still labelled at the model's own p (0.93), but the weight reads p moved to 5% prevalence (H1): about 0.81, where
    # it was 0.54 before the review. The label is in memory only.
    assert shipped.flagged and shipped.label == LABEL and shipped.reasons == ("it has a link",)
    assert shipped.p == pytest.approx(0.9275, abs=1e-3) and shipped.weight == pytest.approx(0.806, abs=2e-3)


def test_the_same_comment_pasted_five_times_is_one_cluster_and_counts_like_about_two() -> None:
    texts = [PASTED] * 5 + ["The keyboard is soft and the screen is dim."]
    verdicts = score_comments(texts, RULES, None)
    assert [v.copies for v in verdicts] == [5, 5, 5, 5, 5, 1]
    assert all(v.flagged and v.method == "rules" for v in verdicts[:5])
    assert verdicts[0].weight == pytest.approx(max(0.1, 0.5 / math.sqrt(5)))
    assert "the same words appear 5 times in this search" in verdicts[0].reasons
    assert sum(v.weight for v in verdicts[:5]) < 2.0  # five pastes weigh less than two honest comments
    assert not verdicts[5].flagged and verdicts[5].weight == 1.0


def test_pasted_copies_are_down_weighted_by_the_model_too() -> None:
    verdicts = score_comments([PASTED] * 5, RULES, _model())
    assert {v.copies for v in verdicts} == {5}
    assert all(v.weight <= 1 / math.sqrt(5) for v in verdicts)


def test_an_empty_comment_is_not_a_copy_and_is_not_flagged_by_the_rules() -> None:
    verdicts = score_comments(["", "", "Fine laptop."], RULES, None)
    assert [v.copies for v in verdicts] == [1, 1, 1]  # two blanks are not copies of each other
    assert [v.flagged for v in verdicts] == [False, False, False]
    first, second = score_comments(["", ""], RULES, _model())
    assert first == second and first.copies == 1 and first.method == "model" and not first.flagged


def test_a_comment_of_only_links_is_flagged_by_the_rules_with_its_reason() -> None:
    (verdict,) = score_comments(["https://example.com/a https://example.com/b"], RULES, None)
    assert verdict.flagged and verdict.p == 1.0 and verdict.weight == 0.5
    assert verdict.reasons == ("it has a link",)
    (by_model,) = score_comments(["https://example.com/a https://example.com/b"], RULES, _model())
    assert by_model.method == "model" and by_model.p > 0.5  # links push the made-up model's score up


def test_non_english_text_is_scored_and_never_crashes() -> None:
    texts = ["Muy buen portátil, la batería dura todo el día.", "बैटरी पूरे दिन चलती है", "電池は一日持ちます"]
    by_rules = score_comments(texts, RULES, None)
    assert [(v.flagged, v.copies, v.weight) for v in by_rules] == [(False, 1, 1.0)] * 3
    by_model = score_comments(texts, RULES, _model())
    assert [v.method for v in by_model] == ["model"] * 3 and not any(v.flagged for v in by_model)


def test_a_missing_model_file_gives_the_rules(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    assert current_model(RULES, tmp_path) is None
    assert "there is no model file" in caplog.text


def test_a_corrupt_model_file_gives_the_rules(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    (tmp_path / "promo_risk_model.json").write_text("{not json", encoding="utf-8")
    assert current_model(RULES, tmp_path) is None
    assert "can't be read" in caplog.text
    source = reddit("src_aaaaaaaaaaaaaaa1", "Which laptop?", ["Use promo code SAVE at checkout"])
    kept = weigh_claims([claim(source, "Use promo code SAVE")], [source], RULES, model=current_model(RULES, tmp_path))
    assert kept[0].weight == 0.5  # the rules flagged it: p = 1


def test_the_embedder_missing_gives_the_rules_for_a_model_that_needs_it(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    needs = _model(members=[member(embedding=[0.5] * 384)])
    verdicts = score_comments(["check out my channel", "nice laptop"], RULES, needs, embedder=None)
    assert [v.method for v in verdicts] == ["rules", "rules"]
    assert [v.flagged for v in verdicts] == [True, False]
    assert "the embedder isn't loaded" in caplog.text


def test_a_model_that_needs_the_embedder_uses_it_once_for_all_comments() -> None:
    embedder = FakeEmbedder()
    needs = _model(members=[member(embedding=[0.5] * 384)])
    verdicts = score_comments(["one", "two", "three"], RULES, needs, embedder=embedder)
    assert embedder.calls == 1 and {v.method for v in verdicts} == {"model"}


def test_scores_are_identical_on_reload(tmp_path: Path) -> None:
    write_model(tmp_path, with_checks(model_data()))
    texts = [HONEST_LINK, PASTED, PASTED, "", "subscribe now"]
    first = score_comments(texts, RULES, read_model(tmp_path / "promo_risk_model.json"))
    second = score_comments(texts, RULES, read_model(tmp_path / "promo_risk_model.json"))
    assert first == second


# --- the model and its fallbacks -------------------------------------------------------------------------------------


def test_the_model_labels_at_its_threshold_with_a_plain_reason() -> None:
    verdicts = score_comments(["subscribe deal deal", "battery is great"], RULES, _model())
    assert verdicts[0].flagged and verdicts[0].label == LABEL and verdicts[0].method == "model"
    assert "it uses sales words" in verdicts[0].reasons
    assert not verdicts[1].flagged and verdicts[1].label is None and verdicts[1].reasons == ()


def test_a_flag_the_rules_cannot_explain_says_the_wording_reads_like_an_ad() -> None:
    (verdict,) = score_comments(["deal deal deal"], PromoSettings(), _model(phrases=[], threshold=0.05))
    assert verdict.flagged and verdict.reasons == ("its wording reads like an ad",)


def test_past_the_time_share_the_rules_score_the_rest(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    settings = PromoSettings(time_share_s=2.5, promo_phrases=("subscribe",))  # 1 look for near-copies, then 1 more
    verdicts = score_comments(["a", "b", "subscribe", "d"], settings, _model(), clock=Clock(1.0))
    assert [v.method for v in verdicts] == ["model", "rules", "rules", "rules"]
    assert verdicts[2].flagged
    assert "1 of 4 comments scored by the model in time" in caplog.text


def test_past_max_comments_the_rules_score_the_rest() -> None:
    verdicts = score_comments(["a", "b", "c"], PromoSettings(max_comments=2), _model())
    assert [v.method for v in verdicts] == ["model", "model", "rules"]


def test_a_model_that_fails_while_scoring_gives_the_rules(caplog: pytest.LogCaptureFixture) -> None:
    broken = _model(members=[{**member(), "dense": {**member()["dense"], "coef": [1.0]}}])  # one coefficient short
    verdicts = score_comments(["subscribe", "fine"], RULES, broken)
    assert [v.method for v in verdicts] == ["rules", "rules"]
    assert "the model failed (ValueError)" in caplog.text


# --- comments in sources, and the claims -----------------------------------------------------------------------------


def test_a_reddit_threads_post_and_comments_are_its_parts_without_our_same_topic_lines() -> None:
    post = "Which laptop for coding?\n\nSame topic: https://www.reddit.com/r/SuggestALaptop/comments/abc123/"
    source = reddit("src_aaaaaaaaaaaaaaa2", post, ["first", "second"])
    assert community_parts(source) == ["Which laptop for coding?", "first", "second"]


def test_a_videos_viewer_comments_are_its_parts_and_its_description_is_not() -> None:
    assert community_parts(youtube("src_aaaaaaaaaaaaaaa3", "From the maker.", ["one", "two"])) == ["one", "two"]
    assert community_parts(youtube("src_aaaaaaaaaaaaaaa4", "From the maker.", [])) == []
    assert community_parts(web("src_aaaaaaaaaaaaaaa5", "A review page.")) == []


def test_a_quote_is_found_in_its_part_whatever_its_case_or_spacing() -> None:
    parts = ["The battery   lasts all day.", "Use promo code SAVE"]
    assert part_of("battery lasts ALL day", parts) == 0
    assert part_of("promo code", parts) == 1
    assert part_of("not there", parts) is None
    assert part_of("   ", parts) is None


def test_claims_are_down_weighted_never_deleted_and_other_sources_are_untouched() -> None:
    thread = reddit("src_aaaaaaaaaaaaaaa6", "Which laptop?", [PASTED, PASTED, "Battery lasts all day for me."])
    page = web("src_aaaaaaaaaaaaaaa7", "Battery lasts 12 hours in our test.")
    claims = [
        claim(thread, "buy it now from my link", weight=0.8),
        claim(thread, "Battery lasts all day for me"),
        claim(page, "Battery lasts 12 hours"),
        claim(thread, "a quote from nowhere"),
    ]
    out = weigh_claims(claims, [thread, page], RULES, model=None)
    assert [c.id for c in out] == [c.id for c in claims]  # every claim stays, in order
    assert out[0].weight == pytest.approx(0.8 * max(0.1, 0.5 / math.sqrt(2)))  # a near-copy: the rules flag it
    assert out[1:] == claims[1:]


def test_a_flagged_youtube_comment_lowers_its_claim() -> None:
    video = youtube("src_aaaaaaaaaaaaaaa8", "Our review.", ["Check out my channel for deals", "Battery is fine."])
    claims = [claim(video, "Check out my channel"), claim(video, "Battery is fine")]
    out = weigh_claims(claims, [video], RULES, model=None)
    assert out[0].weight == 0.5 and out[1].weight == 1.0


def test_with_no_community_comments_the_claims_come_back_as_they_were() -> None:
    page = web("src_aaaaaaaaaaaaaaa9", "Battery lasts 12 hours in our test.")
    claims = [claim(page, "Battery lasts 12 hours")]
    assert weigh_claims(claims, [page], RULES, model=None) == claims


def test_the_log_gets_counts_never_comment_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    thread = reddit("src_aaaaaaaaaaaaab0", "Which laptop?", ["Use promo code SECRETWORD now"])
    weigh_claims([claim(thread, "Use promo code SECRETWORD")], [thread], RULES, model=None)
    assert "1 quoted community comments of 2 (rules 1), 1 labelled 'may be promotional', 1 claims down-weighted" in (
        caplog.text
    )
    assert "SECRETWORD" not in caplog.text


def test_the_current_model_and_the_loaded_embedder_are_looked_up_when_not_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_model(tmp_path, model_data(members=[member(embedding=[0.5] * 384)]))
    embedder = FakeEmbedder()
    monkeypatch.setattr(risk_module, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(risk_module, "current_model", lambda settings: current_model(settings, tmp_path))
    monkeypatch.setattr(risk_module, "loaded_embedder", lambda: embedder)
    monkeypatch.setattr(risk_module, "load_promo_settings", lambda: RULES)
    thread = reddit("src_aaaaaaaaaaaaab1", "Which laptop?", ["subscribe deal"])
    out = weigh_claims([claim(thread, "subscribe deal")], [thread])
    assert embedder.calls == 1 and out[0].weight < 1.0


def test_a_model_without_embeddings_never_asks_for_the_embedder(monkeypatch: pytest.MonkeyPatch) -> None:
    def no(*_: object) -> None:
        raise AssertionError("the embedder was asked for")

    monkeypatch.setattr(risk_module, "loaded_embedder", no)
    thread = reddit("src_aaaaaaaaaaaaab2", "Which laptop?", ["fine"])
    weigh_claims([claim(thread, "fine")], [thread], RULES, model=_model())


# --- the memory embedder, reused, never loaded for this ---------------------------------------------------------


def test_the_holder_hands_over_a_loaded_embedder_and_never_starts_a_load() -> None:
    from app.memory.embedder import EmbedderHolder
    from app.memory.settings import MemorySettings

    started: list[int] = []
    embedder = FakeEmbedder()

    def load(_: MemorySettings) -> FakeEmbedder:
        started.append(1)
        return embedder

    holder = EmbedderHolder(MemorySettings(), load)
    assert holder.ready() is None and started == []  # asking never loads
    assert holder.get(5) is embedder
    assert holder.ready() is embedder


def test_loaded_embedder_asks_memorys_holder_only_when_memory_is_on(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.memory.embedder as embedder_module
    import app.memory.settings as settings_module
    from app.memory.settings import MemorySettings

    embedder = FakeEmbedder()

    class Holder:
        def ready(self) -> FakeEmbedder:
            return embedder

    monkeypatch.setattr(embedder_module, "shared_embedder", lambda settings: Holder())
    monkeypatch.setattr(settings_module, "load_memory_settings", lambda: MemorySettings(enabled=True))
    assert risk_module.loaded_embedder() is embedder
    monkeypatch.setattr(settings_module, "load_memory_settings", lambda: MemorySettings(enabled=False))
    assert risk_module.loaded_embedder() is None


def test_an_embedder_given_is_used_as_it_is() -> None:
    embedder = FakeEmbedder()
    needs = _model(members=[member(embedding=[0.5] * 384)])
    thread = reddit("src_aaaaaaaaaaaaab3", "Which laptop?", ["subscribe deal"])
    weigh_claims([claim(thread, "subscribe deal")], [thread], RULES, model=needs, embedder=embedder)
    assert embedder.calls == 1


# --- the label a claim carries (S6-25, D-112) ------------------------------------------------------------------------


def test_a_flagged_and_an_honest_comment_side_by_side_one_labelled_one_not() -> None:
    thread = reddit(
        "src_aaaaaaaaaaaaac1", "Which laptop?", ["Use promo code SAVE at checkout", "Battery lasts all day."]
    )
    claims = [claim(thread, "Use promo code SAVE"), claim(thread, "Battery lasts all day")]
    flagged, honest = weigh_claims(claims, [thread], RULES, model=None)
    assert (flagged.promotional, flagged.promotional_reason, flagged.weight) == (True, "promotional_wording", 0.5)
    assert flagged.id == claims[0].id and flagged.quote == claims[0].quote  # labelled, never deleted or changed
    assert honest == claims[1] and (honest.promotional, honest.promotional_reason) == (False, None)


@pytest.mark.parametrize(
    ("comments", "quote", "reason"),
    [
        ([HONEST_LINK], "the battery lasts all day", "links"),
        ([PASTED, PASTED], "buy it now from my link", "repeated_text"),
        ([f"{PASTED} https://example.com/x"] * 2, "buy it now from my link", "links"),  # a link comes first
        (["Use promo code SAVE at checkout"], "Use promo code SAVE", "promotional_wording"),
    ],
)
def test_the_reason_is_the_first_one_found(comments: list[str], quote: str, reason: str) -> None:
    thread = reddit("src_aaaaaaaaaaaaac2", "Which laptop?", comments)
    (out,) = weigh_claims([claim(thread, quote)], [thread], RULES, model=None)
    assert out.promotional and out.promotional_reason == reason


def test_the_models_own_ad_wording_is_promotional_wording() -> None:
    thread = reddit("src_aaaaaaaaaaaaac3", "Which laptop?", ["deal deal deal"])
    model = _model(phrases=[], threshold=0.05)
    (out,) = weigh_claims([claim(thread, "deal deal deal")], [thread], PromoSettings(), model=model)
    assert (out.promotional, out.promotional_reason) == (True, "promotional_wording")


def test_a_comment_the_model_down_weights_without_flagging_is_not_labelled() -> None:
    thread = reddit("src_aaaaaaaaaaaaac4", "Which laptop?", ["subscribe deal"])
    (out,) = weigh_claims([claim(thread, "subscribe deal")], [thread], RULES, model=_model(threshold=0.999))
    assert out.weight < 1.0 and (out.promotional, out.promotional_reason) == (False, None)


def test_a_flagged_comment_whose_weight_did_not_drop_is_not_labelled(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """D-112: labelled where the weight is lowered. A comment past the model's training range keeps its whole weight
    (H1), so the shopper is not told it may be promotional."""
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    kept = Verdict(0.9, 1, 1.0, True, ("it has a link",), "model", 0.0)  # past the training range: p' is 0 (H1)

    def scored(texts: Sequence[str], *_: object, **__: object) -> list[Verdict]:
        return [kept for _ in texts]

    monkeypatch.setattr(risk_module, "score_comments", scored)
    thread = reddit("src_aaaaaaaaaaaaac5", "Which laptop?", ["A long honest comment."])
    (out,) = weigh_claims([claim(thread, "A long honest comment")], [thread], RULES, model=None)
    assert (out.weight, out.promotional, out.promotional_reason) == (1.0, False, None)
    assert "1 labelled 'may be promotional', 0 claims down-weighted, 0 of them labelled" in caplog.text


def test_the_reason_key_of_a_verdict() -> None:
    def verdict(flagged: bool, *reasons: str) -> Verdict:
        return Verdict(1.0 if flagged else 0.0, 1, 1.0, flagged, reasons, "rules", 0.0)

    assert promotional_reason(verdict(False)) is None
    assert promotional_reason(verdict(True, "it has a link", "it uses sales words")) == "links"
    assert promotional_reason(verdict(True, "the same words appear 3 times in this search")) == "repeated_text"
    assert promotional_reason(verdict(True, "it uses sales words")) == "promotional_wording"
    assert promotional_reason(verdict(True, "its wording reads like an ad")) == "promotional_wording"
    assert promotional_reason(verdict(True)) == "promotional_wording"  # a label always has a reason


def test_with_the_model_file_missing_the_rules_still_flag_and_give_the_same_reasons(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.promo.risk")
    settings = PromoSettings(model_file="no_such_promo_model.json", promo_phrases=RULES.promo_phrases)
    thread = reddit("src_aaaaaaaaaaaaac6", "Which laptop?", [HONEST_LINK, PASTED, PASTED, "Battery is fine."])
    claims = [claim(thread, "the battery lasts all day"), claim(thread, "buy it now"), claim(thread, "Battery is fine")]
    out = weigh_claims(claims, [thread], settings)  # the current model: none, so the rules
    assert "there is no model file" in caplog.text and "(rules " in caplog.text
    assert [(c.promotional, c.promotional_reason) for c in out] == [
        (True, "links"),
        (True, "repeated_text"),
        (False, None),
    ]
