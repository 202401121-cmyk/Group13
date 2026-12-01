"""US-42 (S6-20): reading one quote, and one claim, the way a person would (app/verify/reading.py).

Every sentence here is made up for the test, in the style of a shopper's post.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.contracts import Claim
from app.verify.reading import (
    ReadingWords,
    has_negation,
    is_sarcastic,
    load_words,
    lowered,
    names_failure,
    read,
    tokens,
    turns_to_complaint,
    with_reading,
)

from .build import claim, reddit

WORDS = load_words()
THREAD = reddit("r/gym", "g1", text="Made-up thread for the reading tests.")


def scored(polarity: str, score: float | None = 8.0, weight: float = 1.0, value: str | None = None) -> Claim:
    base = claim(THREAD, "Nova Buds", "gym_use", score=score, value=value, weight=weight)
    return Claim.model_validate({**base.model_dump(), "polarity": polarity})


# --- the configured words ---------------------------------------------------------------------------------------------


def test_the_shipped_words_load_and_hold_the_story_s_examples() -> None:
    assert {"not", "never", "far from"} <= set(WORDS.negators) and "barely" in WORDS.weakeners
    assert {"yeah right", "sure if you say so"} <= set(WORDS.sarcasm_markers)
    assert not {"oh great", "thanks a lot", "gotta love", "just what i needed", "real smooth"} & set(
        WORDS.sarcasm_markers
    )
    assert not {"warranty", "replacement", "refund", "rma"} & set(WORDS.concrete_failures)
    assert {"complaints", "regrets", "disappoints"} <= set(WORDS.negative_words) and "and" in WORDS.contrast_words
    assert WORDS.negator_suffix == "n't"
    assert WORDS.min_communities == 2 and WORDS.min_mentions == 3


def test_a_missing_or_broken_file_leaves_every_list_empty(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    broken = tmp_path / "broken.yaml"
    broken.write_text("negators: [Not]\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert load_words(tmp_path / "missing.yaml") == ReadingWords()
        assert load_words(broken) == ReadingWords()
    assert "missing.yaml was not read (FileNotFoundError)" in caplog.text
    assert "broken.yaml was not read (ValidationError)" in caplog.text
    empty = read("This is not good at all, yeah right. It broke.", ReadingWords())
    assert (empty.polarity, empty.turn, empty.sarcastic, empty.concrete_failure) == ("neutral", None, False, False)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"negators": ["Not"]}, "lowercase words"),
        ({"positive_words": ["one two three four"]}, "one to 3"),
        ({"weakeners": [""]}, "lowercase words"),
        ({"contrast_words": ["but!"]}, "lowercase words"),
        ({"positive_words": ["good"], "negative_words": ["good"]}, "not both"),
        ({"sarcasm_markers": ["Yeah Right"]}, "sarcasm markers are lowercase"),
        ({"positive_idioms": ["great"]}, "two to 6"),
        ({"negative_idioms": ["one two three four five six seven"]}, "two to 6"),
        ({"neutral_idioms": ["No doubt"]}, "two to 6"),
        ({"positive_idioms": ["* enough"]}, "starts and ends with a word"),
        ({"positive_idioms": ["can't recommend *"]}, "starts and ends with a word"),
    ],
)
def test_the_words_are_checked(data: dict[str, list[str]], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ReadingWords.model_validate(data)


# --- negation ---------------------------------------------------------------------------------------------------------


def test_not_good_for_gym_use_reads_as_a_complaint() -> None:
    reading = read("Not good for gym use.", WORDS)
    assert (reading.polarity, reading.turn, reading.phrases) == ("negative", -1.0, 1)
    assert read("Not good for gym use.", WORDS, negation=False).polarity == "positive"


@pytest.mark.parametrize(
    ("text", "polarity", "turn"),
    [
        ("never comfortable on long runs", "negative", -1.0),
        ("far from perfect", "negative", -1.0),
        ("It isn't reliable", "negative", -1.0),  # a word ending in n't
        ("it doesnt feel sturdy", "negative", -1.0),  # the same, typed without the apostrophe
        ("barely good enough", "negative", -0.5),  # a weakener turns it at half strength
        ("hardly any lag", "positive", -0.5),
        ("no problems", "positive", -1.0),
        ("not without problems", "negative", None),  # two negators cancel out
        ("not great, but fine", "neutral", -1.0),  # the comma ends the phrase: "fine" is not turned
        ("not great but fine", "neutral", -1.0),  # so does a contrast word
        ("not loud - just great", "positive", -1.0),  # a dash on its own is punctuation
        ("well-made and sturdy", "positive", None),  # a hyphen inside a word is not
        ("It is not a phone", "neutral", None),
        ("not bad, it is great", "positive", -1.0),
        ("not loud great", "positive", -1.0),  # the negation turns the first sentiment word only: +1 +1
        ("not really sure about the case but great", "positive", None),  # past three words it ends
        ("not slow and clear", "positive", -1.0),  # "and" ends it
    ],
)
def test_negation_turns_one_sentiment_word_within_its_phrase(text: str, polarity: str, turn: float | None) -> None:
    reading = read(text, WORDS)
    assert (reading.polarity, reading.turn) == (polarity, turn)


def test_tokens_keep_apostrophes_and_split_on_punctuation() -> None:
    assert tokens("Don’t buy - it’s well-made!") == ["don't", "buy", "-", "it's", "well", "made", "!"]
    assert has_negation("It never fails", WORDS) and has_negation("barely works", WORDS)
    assert has_negation("No complaints at all", WORDS)  # for sampling, an idiom's negator still counts
    assert not has_negation("Works great", WORDS)


def test_a_longer_phrase_wins_over_its_first_word() -> None:
    assert read("It is not very comfortable", WORDS).turn == -0.5  # "not very" is a weakener, not "not"
    assert read("total waste of money", WORDS).total == -1.0  # one phrase, counted once


# --- idioms, read before any negation ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "No complaints and works great",
        "Couldn't be better",
        "Couldnt be better",
        "Can't recommend it enough",
        "Can't recommend this pair enough",
        "No doubt the best phone under 20k",
        "Never seen better sound",
        "Not only fast but cheap",
        "can't complain",
        "never had an issue",
        "no problems",
        "You can't go wrong with these",
    ],
)
def test_praise_said_with_a_negator_reads_as_praise(text: str) -> None:
    assert read(text, WORDS).polarity == "positive"


@pytest.mark.parametrize(
    "text",
    [
        "Don't buy this junk",
        "I wouldn't buy this garbage",
        "Never buying this crap again",
        "Don't waste your money on this crap",
    ],
)
def test_a_warning_said_with_a_negator_keeps_its_full_complaint(text: str) -> None:
    reading = read(text, WORDS)
    assert (reading.polarity, reading.total, reading.turn) == ("negative", -2.0, None)
    done = with_reading(scored("negative", 2.0), reading, backed=True, words=WORDS)
    assert done.claim.weight == 1.0 and not done.doubted


def test_an_idiom_s_wildcard_takes_one_to_three_words_and_never_crosses_punctuation() -> None:
    assert read("Can't recommend this little pair enough", WORDS).polarity == "positive"
    assert read("Can't recommend it, enough", WORDS).turn == -1.0  # no idiom: "recommend" is turned
    assert read("Can't recommend these four little pairs enough", WORDS).turn == -1.0  # four words: no idiom
    assert read("Can't recommend", WORDS).polarity == "negative"


# --- sarcasm and failures ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["Yeah right, best earbuds ever.", "Sure, if you say so.", "Great battery /s", "I love it \U0001f644"],
)
def test_clearly_sarcastic_markers_are_found(text: str) -> None:
    assert is_sarcastic(text, WORDS)
    assert read(text, WORDS).sarcastic
    assert not read(text, WORDS, sarcasm=False).sarcastic


@pytest.mark.parametrize(
    "text",
    [
        "Yeah, it fits right.",
        "See the docs/setup page",
        "Sure thing.",
        "Real smooth setup, it just works",  # sincere: no longer a marker
        "Oh great, it arrived a day early",
        "Thanks a lot to the seller",
    ],
)
def test_sincere_phrases_are_not_sarcasm(text: str) -> None:
    assert not is_sarcastic(text, WORDS)


def test_a_file_with_only_word_markers_has_no_sign_pattern() -> None:
    words = ReadingWords(sarcasm_markers=("yeah right",))
    assert words.marker_signs is None and not is_sarcastic("great /s", words)
    assert ReadingWords().marker_pattern is None


@pytest.mark.parametrize(
    ("text", "failure"),
    [
        ("It stopped working last week.", True),
        ("The case cracked.", True),
        ("Fine for a while, then gone after 3 months.", True),
        ("Battery went within two weeks.", True),
        ("The sound is just bad.", False),
        ("I asked for a refund under warranty.", False),
    ],
)
def test_a_concrete_failure_is_named(text: str, failure: bool) -> None:
    assert names_failure(text, WORDS) is failure


def test_time_spans_count_only_when_the_file_says_so() -> None:
    assert not names_failure("Gone after 3 months.", ReadingWords(failure_after_time=False))
    assert names_failure("Gone after 3 months.", ReadingWords(failure_after_time=True))
    assert names_failure("It cracked.", ReadingWords(concrete_failures=("cracked",)))


# --- one claim --------------------------------------------------------------------------------------------------------


def test_praise_that_negation_turns_becomes_a_complaint_never_a_recommendation() -> None:
    original = scored("positive", 8.0)
    done = with_reading(original, read("Not good for gym use.", WORDS), backed=False, words=WORDS)
    assert done.turned and not done.doubted
    assert (done.claim.polarity, done.claim.score) == ("negative", 2.0)
    assert done.claim.weight == 0.5  # and, unbacked, it is a vague complaint
    assert done.claim.id == original.id and done.claim.quote == original.quote


def test_a_quote_that_says_several_things_never_turns_the_claim() -> None:
    reading = read("Battery is great but the screen is bad and not bright", WORDS)
    assert reading.phrases == 3 and reading.polarity == "negative"
    done = with_reading(scored("positive", 8.0), reading, backed=False, words=WORDS)
    assert not done.turned and done.doubted
    assert (done.claim.polarity, done.claim.score, done.claim.weight) == ("positive", 8.0, 0.5)


def test_a_weakener_moves_the_score_half_as_far_and_a_low_score_stays() -> None:
    done = with_reading(scored("positive", 8.0), read("barely good enough", WORDS), backed=True, words=WORDS)
    assert (done.claim.polarity, done.claim.score, done.claim.weight) == ("negative", 3.5, 1.0)
    low = with_reading(scored("positive", 4.0), read("not good", WORDS), backed=True, words=WORDS)
    assert (low.claim.polarity, low.claim.score) == ("negative", 4.0)
    value = with_reading(scored("positive", None, value="20 kg"), read("not good", WORDS), backed=True, words=WORDS)
    assert (value.claim.polarity, value.claim.value, value.claim.score) == ("negative", "20 kg", None)


def test_a_complaint_negation_reads_as_praise_keeps_its_polarity_and_counts_for_less() -> None:
    reading = read("Not bad at all.", WORDS)
    assert reading.polarity == "positive"
    done = with_reading(scored("negative", 2.0), reading, backed=True, words=WORDS)
    assert done.doubted and not done.turned
    assert (done.claim.polarity, done.claim.score, done.claim.weight) == ("negative", 2.0, 0.5)
    assert not turns_to_complaint(scored("negative", 2.0), reading)


def test_sarcasm_lowers_praise_and_keeps_the_claim() -> None:
    done = with_reading(scored("positive"), read("Yeah right, great for the gym.", WORDS), backed=False, words=WORDS)
    assert done.sarcastic and done.claim.weight == 0.4
    assert (done.claim.polarity, done.claim.score) == ("positive", 8.0)


def test_a_sarcastic_complaint_keeps_its_weight() -> None:
    reading = read("Yeah right, it broke in a week.", WORDS)
    assert reading.sarcastic and reading.concrete_failure
    done = with_reading(scored("negative", 2.0), reading, backed=False, words=WORDS)
    assert not done.sarcastic and done.claim.weight == 1.0
    sincere = with_reading(
        scored("positive"), read("Real smooth setup, it just works", WORDS), backed=False, words=WORDS
    )
    assert sincere.claim.weight == 1.0 and not sincere.sarcastic


def test_a_backed_or_concrete_complaint_counts_more_than_a_vague_one() -> None:
    vague = with_reading(scored("negative", 2.0), read("It is bad.", WORDS), backed=False, words=WORDS)
    backed_claim = scored("negative", 2.0)
    backed = with_reading(backed_claim, read("It is bad.", WORDS), backed=True, words=WORDS)
    concrete = with_reading(scored("negative", 2.0), read("It broke in a week.", WORDS), backed=False, words=WORDS)
    assert vague.vague_complaint and vague.claim.weight == 0.5
    assert backed.claim.weight == concrete.claim.weight == 1.0 > vague.claim.weight
    assert backed.claim is backed_claim and not backed.vague_complaint


def test_the_weight_is_multiplied_never_below_the_floor_and_never_raised() -> None:
    doubled_down = read("Not bad at all. Yeah right.", WORDS)  # praise, doubted against a complaint
    lowered_claim = with_reading(scored("negative", 2.0, weight=0.3), doubled_down, backed=False, words=WORDS)
    assert lowered_claim.claim.weight == 0.1  # 0.3 x 0.5 x 0.5 = 0.075, held at the floor
    tiny = with_reading(scored("negative", 2.0, weight=0.05), doubled_down, backed=False, words=WORDS)
    assert tiny.claim.weight == 0.05  # already under the floor: never raised


def test_a_weight_is_rounded_down_and_never_to_zero() -> None:
    assert lowered(0.33333, 0.5, 0.1) == 0.1666  # 0.166665 rounds down, never up to 0.1667
    assert lowered(0.00004, 0.5, 0.1) == 0.00004  # under the floor: kept as it is, never rounded to 0
    assert lowered(1.0, 0.5, 0.12345) == 0.5
    assert lowered(0.2469, 0.5, 0.12345) == 0.12345  # rounding down never takes it under the floor


def test_a_claim_nothing_moves_is_given_back_as_it_was() -> None:
    original = scored("positive")
    done = with_reading(original, read("Great for the gym.", WORDS), backed=False, words=WORDS)
    assert done.claim is original
    assert (done.turned, done.doubted, done.sarcastic, done.vague_complaint) == (False, False, False, False)
