"""US-42 (S6-20): community claims read the way a person would, then compared across communities, inside verify
(app/verify/community.py, plugged in at app/verify/resolve.py's verify()).

Every product, community, site and sentence here is made up.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence

import pytest

from app.contracts import Claim, Source, SourceTier, SourceType, StageContext, VerifyInput
from app.verify import TrustVerifyStage
from app.verify import community as community_module
from app.verify.community import (
    Counts,
    community_names,
    compare,
    compare_one,
    product_finder,
    read_communities,
    reread,
)
from app.verify.reading import ReadingWords, load_words
from app.verify.resolve import verify
from app.verify.trust import default_trust_table

from .build import claim, match, reddit, source, value_of, verify_input

WORDS = load_words()
TABLE = default_trust_table()
BUDS = "Nova Buds"
_posts = 0


def post(sub: str, text: str) -> Source:
    """One Reddit thread per post, so each claim quotes its own source."""
    global _posts
    _posts += 1
    return reddit(sub, f"p{_posts}", text=text)


def said(src: Source, polarity: str, key: str | None = "comfort", score: float = 8.0, mention: str = BUDS) -> Claim:
    base = claim(src, mention, key, score=score if key is not None else None, value=None if key else "fine")
    return Claim.model_validate({**base.model_dump(), "polarity": polarity})


def run(claims: Sequence[Claim], sources: Sequence[Source], keys: Sequence[str] = ("comfort",)) -> VerifyInput:
    return verify_input(match(BUDS, "Kestrel Pods"), claims, sources, list(keys))


# --- who is a community -----------------------------------------------------------------------------------------------


def test_reddit_and_forums_are_communities_and_other_pages_are_not() -> None:
    thread = post("r/gym", "Comfortable enough.")
    forum = source("https://talk.example-forum.in/forum/t/1", text="Fine for runs.")
    review = source("https://reviews.example/buds", text="Good buds.")
    names = community_names(run([], [thread, forum, review]), TABLE)
    assert names == {thread.id: "r/gym", forum.id: "talk.example-forum.in"}


def test_a_mention_finds_its_product_exactly_or_in_any_case() -> None:
    find = product_finder(run([], []))
    assert find("Nova Buds") == find("nova buds") == "prd_nova_buds"
    assert find("Orion Phone") is None


# --- reading every community claim ------------------------------------------------------------------------------------


def test_only_community_claims_are_read_and_nothing_is_deleted() -> None:
    thread = post("r/gym", "Not good for gym use.")
    review = source("https://reviews.example/nova", text="Not good for gym use.")
    claims = [said(thread, "positive"), said(review, "positive")]
    out, counts = reread(
        run(claims, [thread, review]),
        community_names(run(claims, [thread, review]), TABLE),
        WORDS,
        product_finder(run(claims, [thread, review])),
    )
    assert [c.id for c in out] == [c.id for c in claims]
    assert (out[0].polarity, out[0].score) == ("negative", 2.0)
    assert out[1] is claims[1]  # an editorial page's claim is not ours to reread
    assert counts == Counts(community_claims=1, turned=1, doubted=0, sarcastic=0, vague_complaints=1)


def test_a_complaint_from_several_sources_is_backed_and_counts_more_than_a_lone_one() -> None:
    a, b = post("r/gym", "It is bad for lifting."), post("r/running", "Bad on long runs.")
    review = source("https://reviews.example/nova-buds", text="Bad fit.")
    lone = post("r/gym", "It is bad.")
    backed_in = run([said(a, "negative", score=2.0), said(review, "negative", score=2.0)], [a, review])
    lone_in = run([said(lone, "negative", score=2.0)], [lone])
    find = product_finder(backed_in)
    backed, _ = reread(backed_in, community_names(backed_in, TABLE), WORDS, find)
    single, counts = reread(lone_in, community_names(lone_in, TABLE), WORDS, find)
    assert backed[0].weight == 1.0  # another source (even a review page) makes the same complaint
    assert single[0].weight == 0.5 and counts.vague_complaints == 1
    two_threads = run([said(a, "negative", score=2.0), said(b, "negative", score=2.0)], [a, b])
    both, _ = reread(two_threads, community_names(two_threads, TABLE), WORDS, find)
    assert [c.weight for c in both] == [1.0, 1.0]


def test_praise_negation_turns_counts_as_a_complaint_for_backing() -> None:
    a, b = post("r/gym", "Not good for gym use."), post("r/running", "Not comfortable at all.")
    inp = run([said(a, "positive"), said(b, "positive")], [a, b])
    out, counts = reread(inp, community_names(inp, TABLE), WORDS, product_finder(inp))
    assert [(c.polarity, c.weight) for c in out] == [("negative", 1.0), ("negative", 1.0)]
    assert counts.turned == 2 and counts.vague_complaints == 0


def test_the_same_words_are_read_once() -> None:
    thread = post("r/gym", "Yeah right, comfortable.")
    claims = [said(thread, "positive"), said(thread, "positive", key="sound")]
    inp = run(claims, [thread], keys=("comfort", "sound"))
    out, counts = reread(inp, community_names(inp, TABLE), WORDS, product_finder(inp))
    assert [c.weight for c in out] == [0.4, 0.4] and counts.sarcastic == 2


# --- comparing communities --------------------------------------------------------------------------------------------


def _group(*items: tuple[str, str]) -> dict[str, list[Claim]]:
    grouped: dict[str, list[Claim]] = {}
    for sub, polarity in items:
        grouped.setdefault(sub, []).append(said(post(sub, "Made-up words."), polarity))
    return grouped


def test_one_community_alone_is_single_source_only_with_three_mentions() -> None:
    found = compare_one("comfort", _group(*[("r/gym", "positive")] * 3), WORDS)
    assert found is not None and found.label == "single_source" and found.views[0].stance == "positive"
    assert compare_one("comfort", _group(("r/gym", "positive")), WORDS) is None
    assert compare_one("comfort", _group(("r/gym", "positive"), ("r/gym", "positive")), WORDS) is None


def test_the_comparison_needs_two_communities_and_three_mentions() -> None:
    assert compare_one("comfort", _group(("r/gym", "positive"), ("r/running", "negative")), WORDS) is None
    three = _group(("r/gym", "positive"), ("r/gym", "positive"), ("r/running", "negative"))
    found = compare_one("comfort", three, WORDS)
    assert found is not None and found.label == "split"
    assert {(v.community, v.stance, v.mentions) for v in found.views} == {
        ("r/gym", "positive", 2),
        ("r/running", "negative", 1),
    }
    stricter = ReadingWords(min_communities=3)
    assert compare_one("comfort", three, stricter) is None


def test_agreeing_or_mixed_communities_are_consistent() -> None:
    agree = compare_one("comfort", _group(("r/gym", "positive"), ("r/running", "positive"), ("r/a", "neutral")), WORDS)
    mixed = _group(("r/gym", "positive"), ("r/gym", "negative"), ("r/running", "negative"))
    found = compare_one("comfort", mixed, WORDS)
    assert agree is not None and agree.label == "consistent"
    assert found is not None and found.label == "consistent"
    assert {v.stance for v in found.views} == {"mixed", "negative"}


def test_weights_move_a_community_s_stance() -> None:
    """A community with no weight at all is mixed, never a side; tiny weights still lean."""
    weighed = {
        "r/gym": [
            Claim.model_validate({**said(post("r/gym", "Some words."), "positive").model_dump(), "weight": 0.0}),
        ],
        "r/running": [
            Claim.model_validate({**said(post("r/running", "Some words."), "negative").model_dump(), "weight": 0.001}),
            said(post("r/running", "Some words."), "neutral"),
        ],
    }
    found = compare_one("comfort", weighed, WORDS)
    assert found is not None and [v.stance for v in found.views] == ["mixed", "mixed"]
    tiny = {
        "r/gym": [
            Claim.model_validate({**c.model_dump(), "weight": 0.0001})
            for c in _group(*[("r/gym", "negative")] * 3)["r/gym"]
        ]
    }
    found = compare_one("comfort", tiny, WORDS)
    assert found is not None and found.views[0].stance == "negative"


def test_a_split_product_names_both_sides_in_plain_words() -> None:
    a, b, c = post("r/gym", "Comfortable."), post("r/gym", "Comfortable."), post("r/running", "Painful on runs.")
    inp = run([said(a, "positive"), said(b, "positive"), said(c, "negative", score=2.0)], [a, b, c])
    (signal,) = compare(inp, inp.claims, community_names(inp, TABLE), WORDS, product_finder(inp))
    assert (signal.product_id, signal.label, signal.communities) == ("prd_nova_buds", "split", ["r/gym", "r/running"])
    assert signal.note == "Communities disagree on comfort: people in r/gym like it, but people in r/running do not."


def test_a_product_one_community_talked_about_three_times_is_single_source() -> None:
    a, b, c = post("r/gym", "Comfortable."), post("r/gym", "Comfortable."), post("r/gym", "Comfortable.")
    inp = run([said(a, "positive"), said(b, "positive", key=None), said(c, "positive")], [a, b, c])
    (signal,) = compare(inp, inp.claims, community_names(inp, TABLE), WORDS, product_finder(inp))
    assert signal.label == "single_source"
    assert signal.note == "Only one community (r/gym) talked about it, so we are a step less sure."
    assert [c.criterion_key for c in signal.criteria] == []  # no criterion has 3 mentions on its own
    once = run([said(a, "positive")], [a])
    assert compare(once, once.claims, community_names(once, TABLE), WORDS, product_finder(once)) == []


def test_only_the_criteria_asked_for_and_general_opinion_are_compared() -> None:
    posts = [post(sub, "Comfortable.") for sub in ("r/gym", "r/gym", "r/running")]
    claims = [said(posts[0], "positive", key="weight"), said(posts[1], "positive", key="weight")]
    claims.append(said(posts[2], "negative", key="weight", score=2.0))
    inp = run(claims, posts, keys=("comfort",))
    assert compare(inp, inp.claims, community_names(inp, TABLE), WORDS, product_finder(inp)) == []
    general = run([said(p, "positive", key=None) for p in posts], posts, keys=("comfort",))
    (signal,) = compare(general, general.claims, community_names(general, TABLE), WORDS, product_finder(general))
    assert [(c.criterion_key, c.label) for c in signal.criteria] == [(None, "consistent")]


def test_a_consistent_product_and_one_not_compared() -> None:
    a, b, c = post("r/gym", "Some words."), post("r/running", "Some words."), post("r/running", "Some words.")
    other = post("r/gym", "Some words.")
    claims = [
        said(a, "positive"),
        said(b, "positive"),
        said(c, "positive"),
        said(other, "positive", mention="Kestrel Pods"),
        said(c, "negative", mention="Kestrel Pods", key="sound"),
        said(a, "positive", mention="Unmatched Thing"),
    ]
    inp = run(claims, [a, b, c, other], keys=("comfort", "sound"))
    signals = compare(inp, inp.claims, community_names(inp, TABLE), WORDS, product_finder(inp))
    assert [(s.product_id, s.label) for s in signals] == [("prd_nova_buds", "consistent")]
    assert signals[0].note == "2 communities agree about it."


def test_a_long_note_is_cut_to_the_contract_s_length() -> None:
    names = [f"r/{'x' * 70}{n}" for n in range(4)]
    posts = [post(name, "Some words.") for name in names]
    claims = [
        said(posts[0], "positive"),
        said(posts[1], "positive"),
        said(posts[2], "negative"),
        said(posts[3], "negative"),
    ]
    inp = run(claims, posts)
    (signal,) = compare(inp, inp.claims, community_names(inp, TABLE), WORDS, product_finder(inp))
    assert signal.note is not None and len(signal.note) == 300 and signal.note.endswith("...")


# --- the one place it plugs in ----------------------------------------------------------------------------------------


def test_with_no_community_source_the_claims_come_back_as_they_were() -> None:
    page = source("https://reviews.example/nova", text="Not good for gym use.")
    inp = run([said(page, "positive")], [page])
    assert read_communities(inp, TABLE) == (list(inp.claims), [])


def test_when_nothing_moves_the_same_claims_come_back_with_the_signals() -> None:
    posts = [post("r/gym", "Comfortable.") for _ in range(3)]
    inp = run([said(p, "positive") for p in posts], posts)
    claims, signals = read_communities(inp, TABLE)
    assert all(new is old for new, old in zip(claims, inp.claims, strict=True))
    assert [s.label for s in signals] == ["single_source"]


def test_a_failure_leaves_the_claims_as_they_are(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    a = post("r/gym", "Not good for gym use.")
    inp = run([said(a, "positive")], [a])

    def broken(*_: object) -> None:
        raise RuntimeError("the words of a post must never reach the log")

    monkeypatch.setattr(community_module, "reread", broken)
    with caplog.at_level(logging.WARNING):
        assert read_communities(inp, TABLE, WORDS) == (list(inp.claims), [])
    assert "community reading failed (RuntimeError)" in caplog.text and "never reach" not in caplog.text


def test_the_log_counts_what_moved_and_never_holds_words(caplog: pytest.LogCaptureFixture) -> None:
    a = post("r/gym", "Not good for gym use.")
    with caplog.at_level(logging.INFO, logger="app.verify.community"):
        claims, _ = read_communities(run([said(a, "positive")], [a]), TABLE)
    assert claims[0].polarity == "negative"
    assert "turned 1, doubted 0, found sarcasm in 0 and 1 vague complaints, of 1 community claims" in caplog.text
    assert "gym use" not in caplog.text


def test_empty_words_change_nothing_but_still_compare() -> None:
    posts = [post("r/gym", "Not good for gym use. Yeah right.") for _ in range(3)]
    inp = run([said(p, "positive") for p in posts], posts)
    claims, signals = read_communities(inp, TABLE, ReadingWords())
    assert claims == list(inp.claims) and signals[0].label == "single_source"


# --- through verify ---------------------------------------------------------------------------------------------------


def test_not_good_for_gym_use_is_never_a_gym_recommendation_after_verify() -> None:
    thread = post("r/gym", "These are not good for gym use.")
    inp = run([said(thread, "positive", key="gym_use", score=8.0)], [thread], keys=("gym_use",))
    result = TrustVerifyStage().run(inp, StageContext(search_id="srch_us42gym01"))
    value = value_of(result, "prd_nova_buds", "gym_use")
    assert value.score == 2.0 and value.score < 5.0
    assert result.community == []  # one mention: too few for any label


def test_verify_leaves_out_the_signals_of_a_product_it_drops() -> None:
    posts = [post("r/gym", "Comfortable.") for _ in range(3)]
    named = [said(p, "positive") for p in posts]
    ghost = [
        Claim.model_validate({**said(p, "positive", mention="Kestrel Pods").model_dump(), "quote": "Not here."})
        for p in posts
    ]
    result = verify(run([*named, *ghost], posts), TABLE, "learned")
    assert result.dropped_unsourced == ["prd_kestrel_pods"]
    assert [s.product_id for s in result.community] == ["prd_nova_buds"]


def test_the_stage_reads_its_words_once_and_hands_them_to_verify() -> None:
    stage = TrustVerifyStage()
    assert stage.words is load_words()
    thread = post("r/gym", "Not good for gym use.")
    inp = run([said(thread, "positive", key="gym_use")], [thread], keys=("gym_use",))
    ctx = StageContext(search_id="srch_us42words1")
    assert stage.fallback(inp, ctx, RuntimeError("x")).values == verify(inp, TABLE, "tier_order").values


@pytest.mark.timing
def test_800_community_claims_with_distinct_negated_quotes_take_under_two_seconds() -> None:
    """A dense run of community text: 40 products, 20 communities, 800 quotes, each with its own words, a negation
    and a complaint, in 20 threads of 40 posts."""
    names = [f"Pods Model {n:03d}" for n in range(40)]
    words = ["comfortable", "loud", "reliable", "bad", "clear", "fragile", "great", "slow"]
    quotes = [
        f"Honestly not {words[n % 8]} after week {n}, and the case number {n} is never {words[(n + 3) % 8]}."
        for n in range(800)
    ]
    threads = [reddit(f"r/sub{t}", f"q{t}", text=" ".join(quotes[t::20])) for t in range(20)]
    claims = []
    for n, quote in enumerate(quotes):
        base = said(threads[n % 20], "positive" if n % 2 else "negative", mention=names[n % 40], score=6.0)
        claims.append(Claim.model_validate({**base.model_dump(), "id": f"clm_{n:012x}", "quote": quote}))
    inp = verify_input(match(*names), claims, threads, ["comfort"])
    started = time.perf_counter()
    result = verify(inp, TABLE, "learned")
    assert time.perf_counter() - started < 2.0
    assert len(result.values) == 40 and len(result.community) == 40


def test_a_forum_on_a_listed_site_keeps_its_site_as_the_community_name() -> None:
    forum = source(
        "https://community.example-maker.com/t/1", SourceType.MANUFACTURER, SourceTier.MANUFACTURER, text="Fine."
    )
    names = community_names(run([], [forum]), TABLE)
    assert names == {forum.id: "community.example-maker.com"}
