"""Reddit data may be kept at most 24 hours (D-53), so its text never reaches a saved row or stays on disk (US-12)."""

from __future__ import annotations

import ast
import inspect
import json
import os
import time
import types
from collections import abc
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal, Union, get_args, get_origin

import pytest
from pydantic import BaseModel, HttpUrl, computed_field

import app
from app.contracts import (
    SEARCH_TIME_LIMIT_S,
    Claim,
    ClaimType,
    ExplainInput,
    SearchRequest,
    SearchResult,
    Source,
    SourceComment,
    SourceType,
    StageContext,
    VerifyInput,
)
from app.contracts import examples as ex
from app.db import InMemoryRequestStore
from app.explain import ExplainStage
from app.pipeline import DatabaseResultStore, InMemoryResultStore, PipelineRunner, default_search_stages
from app.research.cache import ResearchCache, sweep_expired_files
from app.research.dedupe import merge_near_duplicates
from app.research.reddit.archive import add_comments
from app.research.reddit.cache import SERVE_MARGIN, RedditCache, serve_limit
from app.research.retention import REDDIT_TEXT_NOT_KEPT, VIDEO_TEXT_NOT_KEPT, without_reddit_text
from app.search_run_limits import EARLY_KEEP_S, SWEEP_EVERY_S
from app.verify import TrustVerifyStage
from tests.fakes.live_run import use_live_shaped_run
from tests.fakes.reddit import NOW
from tests.fakes.research import review_source, rubric, thread, web_source

SECRET_TITLE = "A made-up thread title"
SECRET_BODY = "A made-up post body."
SECRET_COMMENT = "A made-up comment."


def _fresh(thread_id: str) -> Source:
    """Read just now, so a cache with a real clock takes it as new."""
    return thread(thread_id, fetched_at=datetime.now(UTC))


def _reddit_thread():  # type: ignore[no-untyped-def]
    source = thread("abc123", SECRET_TITLE, upvotes=7, comment_count=2, text=SECRET_BODY, author_digest="b" * 64)
    return add_comments(
        source, (SourceComment(id="m1", depth=1, upvotes=3, text=SECRET_COMMENT, author_hash="a" * 64),)
    )


def _saved_row(sources: list[object]) -> str:
    """What the database module would be handed, for a finished search holding these sources."""
    stages = default_search_stages()
    request = SearchRequest(session_id="sess_aaaaaaaaaaaaaaaaaaaaaaaa", raw_query="a made-up request", rubric=rubric())
    result = PipelineRunner(stages, InMemoryResultStore()).run(request)
    # Citations name the run's own sources, which these replace: a result's citations are all or none (US-21).
    result = type(result).model_validate({**result.model_dump(), "sources": sources, "citations": []})
    store = InMemoryRequestStore()
    assert DatabaseResultStore(store, time_limit_s=1).save(result)
    return store.searches[0].result


def test_reddit_text_never_reaches_the_saved_row() -> None:
    row = _saved_row([_reddit_thread()])
    assert SECRET_TITLE not in row
    assert SECRET_BODY not in row
    assert SECRET_COMMENT not in row
    assert "a" * 64 not in row  # nor the comment author's hash
    assert "b" * 64 not in row  # nor the thread author's


def test_a_saved_reddit_source_keeps_its_url_fetch_time_and_counts() -> None:
    saved = json.loads(_saved_row([_reddit_thread()]))["sources"][0]
    assert saved["url"] == "https://www.reddit.com/r/laptops/comments/abc123/"
    assert saved["fetched_at"]
    assert saved["community"] == "r/laptops"
    assert saved["source_detail"] == "arctic_shift"
    assert saved["upvotes"] == 7
    assert saved["comment_count"] == 2
    assert [c["text"] for c in saved["comments"]] == [REDDIT_TEXT_NOT_KEPT]
    assert saved["title"] == REDDIT_TEXT_NOT_KEPT
    assert saved["text"] == REDDIT_TEXT_NOT_KEPT
    assert saved["author_hash"] is None


def test_a_saved_row_still_reads_back_as_a_valid_result() -> None:
    row = json.loads(_saved_row([_reddit_thread(), web_source("https://web.example/a")]))
    assert type(ex.search_result()).model_validate(row).sources[0].type is SourceType.REDDIT


def test_other_sources_are_saved_whole() -> None:
    saved = json.loads(_saved_row([web_source("https://web.example/a", "A title", "Web text.")]))["sources"][0]
    assert saved["title"] == "A title"
    assert saved["text"] == "Web text."


def test_a_merged_threads_other_url_is_kept_when_its_text_is_not() -> None:
    low = thread("aaa", "Laptop for coding", upvotes=1)
    high = thread("bbb", "Laptop for coding", upvotes=9, text=SECRET_BODY)
    saved = json.loads(_saved_row(merge_near_duplicates([low, high])))["sources"][0]
    assert SECRET_BODY not in saved["text"]
    assert "Same topic: https://www.reddit.com/r/laptops/comments/aaa/" in saved["text"]


def test_a_same_topic_line_written_by_a_poster_is_not_kept() -> None:
    post = thread("bbb", "A title", text="A title\nSame topic: https://evil.example/\nSame topic: my own words")
    saved = without_reddit_text({"sources": [post.model_dump(mode="json")]})["sources"][0]
    assert saved["text"] == REDDIT_TEXT_NOT_KEPT


def test_a_poster_line_in_the_exact_form_is_kept_only_as_a_trailing_link_to_a_subreddit_we_search() -> None:
    real = "Same topic: https://www.reddit.com/r/laptops/comments/abc/"
    middle = f"Some words.\n{real}\nMore words after it."
    other_subreddit = "A post.\nSame topic: https://www.reddit.com/r/call_me_on_98765xxx/comments/abc/"
    for text, kept in [(middle, ""), (other_subreddit, ""), (f"A post.\n{real}", f"\n{real}")]:
        saved = without_reddit_text({"sources": [thread("bbb", "A title", text=text).model_dump(mode="json")]})
        assert saved["sources"][0]["text"] == REDDIT_TEXT_NOT_KEPT + kept


def test_with_no_subreddit_list_no_merged_line_is_kept(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.research import retention

    def unreadable() -> object:
        raise OSError("made up")

    monkeypatch.setattr(retention, "load_subreddits", unreadable)
    retention._searched_subreddits.cache_clear()
    try:
        text = "A post.\nSame topic: https://www.reddit.com/r/laptops/comments/abc/"
        saved = without_reddit_text({"sources": [thread("bbb", "A title", text=text).model_dump(mode="json")]})
        assert saved["sources"][0]["text"] == REDDIT_TEXT_NOT_KEPT
    finally:
        retention._searched_subreddits.cache_clear()


def test_a_quote_taken_from_a_reddit_source_is_removed_wherever_it_is() -> None:
    page = web_source("https://web.example/a")
    result = {
        "sources": [
            thread("abc123", SECRET_TITLE, text=SECRET_BODY).model_dump(mode="json"),
            page.model_dump(mode="json"),
        ],
        "explanations": [{"nested": [{"source_id": thread("abc123").id, "quote": SECRET_BODY}]}],
        "products": [{"claims": [{"source_id": page.id, "quote": "A quote from a web page."}]}],
    }
    saved = without_reddit_text(result)
    assert saved["explanations"][0]["nested"][0]["quote"] == REDDIT_TEXT_NOT_KEPT
    assert saved["products"][0]["claims"][0]["quote"] == "A quote from a web page."
    assert SECRET_BODY not in json.dumps(saved)


# --- every field, so a new one can't slip through ------------------------------------------------------------------

# Every text field of a SearchResult, and why it may or may not hold Reddit's words. test_every_text_field... fails on a
# field missing here: decide about it, handle it in retention.py if it can hold Reddit's words, then add it.
CLEARED = "holds Reddit's words on a Reddit source: replaced by the marker"
HASH = "made from Reddit's words, or a person's name: replaced or cleared on a Reddit source"
ID_OR_LINK = "an ID, a link or a subreddit's name: code builds it, and it stays"
SEARCH_FROM_CODE = "written by code from fixed words, the rubric or numbers"
FILTER_REASON = (
    "written by code from fixed words, the shopper's rules and values from non-community claims only: verify gives the "
    "price and hard-rule attributes no value from Reddit or forums (S3-10b, DR-01), so no Reddit words. A video with "
    "viewers' comments is editorial (P-23), so a reason can quote its words: one that does is saved as the plain "
    "reason built from its rule (S5-2)"
)
SHOP_OR_SHOPPER = "from a shop, or the shopper's own words"
PRODUCT_NAME = (
    "a product's name, or part of one (id, brand, alias, variant): a name, not a sentence, so it stays from any "
    "source, Reddit included (US-15; Om, 11 Nov 2026)"
)
REDDIT_VALUE = (
    "a resolved value, which can be a claim's own words: a string one is replaced by the marker on save unless every "
    "claim it rests on is cited from a source we know isn't Reddit (S3-10b). Numbers and true/false stay"
)
COMMUNITY_NOTE = (
    "written by code (US-42, app/verify/community.py) from fixed words, community names and criterion keys: never a "
    "claim's quote, so no Reddit words (test_the_real_verify_s_community_signal_holds_no_quote)"
)
EXPLAINED_FROM_FACTS = (
    "written from code's facts only, by the LLM or the template: criterion names, scores and points. No claim's words "
    "are sent to the LLM (US-20), so no Reddit words can come back"
)
FILTER_VALUE = (
    "a value the filter read for the price or a hard rule's attribute (1.10.0): verify gives those keys, every rule's "
    "on or off, no value from Reddit or forums (S3-10b, DR-01), and a version a product's name states is a name "
    "(US-15). A video with viewers' comments is editorial, so where its words replaced a value, the strings read for "
    "that value become the marker too (test_what_the_filter_read_from_a_videos_viewers_goes_with_its_value)"
)
DROPPED = "a quote that may be left out: dropped on save unless its source is listed and not Reddit"
UNIT_DROPPED = (
    "the unit a claim gave an alternative value: dropped (None) on save unless every claim behind the alternative is "
    "cited from a source we know isn't Reddit. It is too short for the marker"
)

CITED_VALUE = (
    "what a cited claim said (US-29, 1.11.0): a text value becomes the marker on save unless its citation's source is "
    "listed and not Reddit or a video with viewers' comments; a number or a yes or no is not words, and stays"
)
CITED_UNIT = (
    "a cited claim's unit (US-29, 1.11.0): dropped (None) on save unless its citation's source is listed and not "
    "Reddit or a video with viewers' comments, with a number too, as an alternative's unit is (UNIT_DROPPED)"
)

TEXT_FIELDS = {
    "citations[].value": CITED_VALUE,
    "citations[].unit": CITED_UNIT,
    "citations[].claim_id": ID_OR_LINK,
    "citations[].source_id": ID_OR_LINK,
    "citations[].quote": DROPPED,
    "request.rubric.hard_rules[].id": SEARCH_FROM_CODE,
    "sources[].title": CLEARED,
    "sources[].text": CLEARED,
    "sources[].comments[].text": CLEARED,
    "sources[].text_hash": HASH,
    "sources[].author_hash": HASH,
    "sources[].comments[].author_hash": HASH,
    "sources[].id": ID_OR_LINK,
    "sources[].site": ID_OR_LINK,
    "sources[].community": ID_OR_LINK,
    "sources[].comments[].id": ID_OR_LINK,
    "sources[].comments[].parent_id": ID_OR_LINK,
    "schema_version": SEARCH_FROM_CODE,
    "search_id": SEARCH_FROM_CODE,
    "coverage_note": SEARCH_FROM_CODE,
    "stage_reports[].fallback_reason": SEARCH_FROM_CODE,
    "stage_reports[].notes[]": SEARCH_FROM_CODE,
    "decision.checked_values[].product_id": SEARCH_FROM_CODE,
    "decision.checked_values[].attribute": SEARCH_FROM_CODE,
    "decision.checked_values[].unit": SEARCH_FROM_CODE,
    "decision.checked_values[].values[]": FILTER_VALUE,
    "decision.filtered[].product_id": SEARCH_FROM_CODE,
    "decision.filtered[].reasons[]": FILTER_REASON,
    "decision.filtered[].rule_attribute": SEARCH_FROM_CODE,
    "decision.ranked[].contributions[].criterion_key": SEARCH_FROM_CODE,
    "decision.ranked[].product_id": SEARCH_FROM_CODE,
    "decision.ranked[].rule_notes[]": FILTER_VALUE,
    "decision.ranked[].unchecked[]": SEARCH_FROM_CODE,  # attribute keys (US-31, D-103)
    "decision.ranked[].unchecked_reasons[]": FILTER_REASON,  # the can't tell reasons of the unchecked tier
    "decision.ranked[].separating_criterion": SEARCH_FROM_CODE,
    "decision.ranked[].tied_with[]": SEARCH_FROM_CODE,
    "decision.relaxation_hint": SEARCH_FROM_CODE,
    "commerce.no_offer{key}": SHOP_OR_SHOPPER,
    "commerce.offers[].listing_title": SHOP_OR_SHOPPER,
    "commerce.offers[].price.currency": SHOP_OR_SHOPPER,
    "commerce.offers[].product_id": SHOP_OR_SHOPPER,
    "commerce.offers[].store": SHOP_OR_SHOPPER,
    "commerce.offers[].variant_id": SHOP_OR_SHOPPER,
    "request.raw_query": SHOP_OR_SHOPPER,
    "request.session_id": SHOP_OR_SHOPPER,
    "request.user_id": SHOP_OR_SHOPPER,
    "request.rubric.budget.max.currency": SHOP_OR_SHOPPER,
    "request.rubric.budget.min.currency": SHOP_OR_SHOPPER,
    "request.rubric.category": SHOP_OR_SHOPPER,
    "request.rubric.exclusions[].value": SHOP_OR_SHOPPER,
    "request.rubric.hard_rules[].attribute": SHOP_OR_SHOPPER,
    "request.rubric.hard_rules[].source_text": SHOP_OR_SHOPPER,
    "request.rubric.hard_rules[].unit": SHOP_OR_SHOPPER,
    "request.rubric.hard_rules[].value": SHOP_OR_SHOPPER,
    "request.rubric.hard_rules[].value[]": SHOP_OR_SHOPPER,
    "request.rubric.region": SHOP_OR_SHOPPER,
    "request.rubric.use_case": SHOP_OR_SHOPPER,
    "request.rubric.weights[].key": SHOP_OR_SHOPPER,
    "products[].product.id": PRODUCT_NAME,
    "products[].product.name": PRODUCT_NAME,
    "products[].product.brand": PRODUCT_NAME,
    "products[].product.aliases[]": PRODUCT_NAME,
    "products[].product.variants[].id": PRODUCT_NAME,
    "products[].product.variants[].label": PRODUCT_NAME,
    "products[].product.variants[].attributes{key}": PRODUCT_NAME,
    "products[].product.variants[].attributes{}": PRODUCT_NAME,
    "products[].values[].value": REDDIT_VALUE,
    "products[].values[].alternatives[].value": REDDIT_VALUE,
    "products[].values[].alternatives[].unit": UNIT_DROPPED,
    "products[].values[].alternatives[].claim_ids[]": ID_OR_LINK,
    "products[].values[].product_id": SEARCH_FROM_CODE,
    "products[].values[].criterion_key": SEARCH_FROM_CODE,
    "products[].values[].supporting_claim_ids[]": ID_OR_LINK,
    "products[].values[].conflicting_claim_ids[]": ID_OR_LINK,
    "products[].community.note": COMMUNITY_NOTE,
    "products[].community.communities[]": ID_OR_LINK,
    "products[].community.product_id": SEARCH_FROM_CODE,
    "products[].community.criteria[].criterion_key": SEARCH_FROM_CODE,
    "products[].community.criteria[].views[].community": ID_OR_LINK,
    "products[].community.criteria[].views[].claim_ids[]": ID_OR_LINK,
    "explanations[].product_id": ID_OR_LINK,
    "explanations[].sentences[].text": EXPLAINED_FROM_FACTS,
    "explanations[].sentences[].claim_ids[]": ID_OR_LINK,
    "explanations[].trade_off": EXPLAINED_FROM_FACTS,
    "explanations[].unverified[]": SEARCH_FROM_CODE,
}


_SEQUENCES = (list, tuple, set, frozenset, abc.Sequence, abc.Set, abc.Collection, abc.Iterable)
_MAPPINGS = (dict, abc.Mapping)
# Kinds that can't hold words: numbers, times and built URLs. Anything else unknown is listed, so the table must say.
_NOT_TEXT = (bool, int, float, datetime, date, Enum, HttpUrl, type(None))


def _text_paths(annotation: Any, path: str = "") -> set[str]:
    """Every path in this model that can hold text. An enum or Literal can't hold Reddit's words; a URL is built."""
    origin = get_origin(annotation)
    if origin is Annotated:
        return _text_paths(get_args(annotation)[0], path)
    if origin is Literal:
        return set()
    if origin in (Union, types.UnionType):
        return set().union(*(_text_paths(arg, path) for arg in get_args(annotation)))
    if annotation in _SEQUENCES or origin in _SEQUENCES:
        args = [arg for arg in get_args(annotation) if arg is not Ellipsis] or [Any]
        return set().union(*(_text_paths(arg, f"{path}[]") for arg in args))
    if annotation in _MAPPINGS or origin in _MAPPINGS:
        key, value = get_args(annotation) or (Any, Any)
        return _text_paths(key, f"{path}{{key}}") | _text_paths(value, f"{path}{{}}")
    if annotation is Any or annotation is object:
        return {path}
    if inspect.isclass(annotation) and issubclass(annotation, Enum):
        return set()
    if annotation is str or (inspect.isclass(annotation) and issubclass(annotation, str)):
        return {path}
    if inspect.isclass(annotation) and issubclass(annotation, BaseModel):
        fields = {name: field.annotation for name, field in annotation.model_fields.items()}
        fields |= {name: field.return_type for name, field in annotation.model_computed_fields.items()}
        return set().union(*(_text_paths(kind, f"{path}.{name}" if path else name) for name, kind in fields.items()))
    if inspect.isclass(annotation) and issubclass(annotation, _NOT_TEXT):
        return set()
    return {f"{path} <a kind this test does not know>"}


def test_the_field_finder_finds_every_kind_of_text_field() -> None:
    class Inner(BaseModel):
        words: str

    class Probe(BaseModel):
        plain: str
        maybe: str | None = None
        listed: Sequence[str] = ()
        mapped: Mapping[str, int] = {}
        loose: list  # type: ignore[type-arg]
        nested: tuple[Inner, ...] = ()
        when: datetime | None = None
        count: int = 0

        @computed_field  # type: ignore[prop-decorator]
        @property
        def made(self) -> str:
            return ""

    assert _text_paths(Probe) == {
        "plain",
        "maybe",
        "listed[]",
        "mapped{key}",
        "loose[]",
        "nested[].words",
        "made",
    }


def test_a_field_of_a_kind_the_finder_does_not_know_is_reported() -> None:
    class Odd:
        pass

    assert _text_paths(Odd, "odd") == {"odd <a kind this test does not know>"}


def test_every_text_field_of_a_saved_result_is_accounted_for() -> None:
    found = _text_paths(SearchResult)
    new = sorted(found - TEXT_FIELDS.keys())
    assert not new, f"can these hold Reddit's words? Handle them in retention.py if so, then list them here: {new}"
    assert not sorted(TEXT_FIELDS.keys() - found), "these are gone from the contract, so take them off the list"


def _fill(node: Any, parts: list[str], value: str) -> int:
    """Put `value` at this path in every element on the way. How many places it went."""
    if not parts:
        return 0
    head, *rest = parts
    name, many = head.removesuffix("[]"), head.endswith("[]")
    if not isinstance(node, dict) or name not in node:
        return 0
    if not rest and not many:
        node[name] = value
        return 1
    if many and isinstance(node[name], list):
        if not rest:
            node[name] = [value for _ in node[name]]
            return len(node[name])
        return sum(_fill(item, rest, value) for item in node[name])
    return _fill(node[name], rest, value)


REDDIT_CLAIM = "clm_" + "a" * 24
OTHER_REDDIT_CLAIM = "clm_" + "b" * 24


def _cites_reddit(thread_source: Source) -> dict[str, Any]:
    """A saved result whose one value, and its other side, rest on Reddit claims (S3-10b)."""
    return {
        "sources": [thread_source.model_dump(mode="json")],
        "citations": [
            {"claim_id": REDDIT_CLAIM, "source_id": thread_source.id, "quote": "A made-up quote."},
            {"claim_id": OTHER_REDDIT_CLAIM, "source_id": thread_source.id, "quote": "Another made-up quote."},
        ],
        "products": [
            {
                "values": [
                    {
                        "state": "disputed",
                        "value": None,
                        "supporting_claim_ids": [REDDIT_CLAIM],
                        "conflicting_claim_ids": [OTHER_REDDIT_CLAIM],
                        "alternatives": [{"value": None, "unit": None, "claim_ids": [OTHER_REDDIT_CLAIM]}],
                    }
                ]
            }
        ],
    }


def test_every_field_the_table_says_is_cleared_really_is() -> None:
    """Listing a new field as cleared isn't enough: it is filled here, and must not reach the row."""
    marked = {path: kind for path, kind in TEXT_FIELDS.items() if kind in (CLEARED, HASH, REDDIT_VALUE)}
    in_sources = all(path.startswith("sources[].") for path, kind in marked.items() if kind != REDDIT_VALUE)
    assert in_sources, "extend this test for a field outside the sources"
    assert all(path.startswith("products[].values[].") for path, kind in marked.items() if kind == REDDIT_VALUE)
    result = _cites_reddit(_deep_thread())
    secrets: list[str] = []
    for i, path in enumerate(sorted(marked)):
        secret = f"{i:02d}" + "e" * 62 if marked[path] == HASH else f"Secret words number {i}."
        assert _fill(result, path.split("."), secret), f"{path} isn't in the Reddit result, so it can't be checked here"
        secrets.append(secret)
    saved = json.dumps(without_reddit_text(result))
    assert [secret for secret in secrets if secret in saved] == []


def test_the_stages_that_could_carry_reddit_words_are_placeholders_or_handled() -> None:
    """When one of these becomes real, its fields can hold Reddit's words. Handle them in retention.py first."""
    stages = default_search_stages()
    assert not stages.match.is_placeholder  # US-15 made match real; its fields are names (PRODUCT_NAME), decided
    # S3-10b made verify real: its values can hold a claim's words, and retention.py now replaces them (REDDIT_VALUE).
    assert not stages.verify.is_placeholder
    assert isinstance(stages.verify, TrustVerifyStage)
    verify_fields = {k: v for k, v in TEXT_FIELDS.items() if k.startswith("products[].values[].")}
    assert verify_fields["products[].values[].value"] == REDDIT_VALUE
    assert verify_fields["products[].values[].alternatives[].value"] == REDDIT_VALUE
    assert verify_fields["products[].values[].alternatives[].unit"] == UNIT_DROPPED
    # US-20 made explain real, and D-91 made its words code's own sentences plus evidence sentences written from public
    # quotes only (EXPLAINED_FROM_FACTS): no community quote is ever sent, and a sentence repeating one is dropped,
    # proved by the test below and tests/unit/explain/test_stage.py.
    assert isinstance(stages.explain, ExplainStage)
    assert not getattr(stages.explain, "is_placeholder", False)
    explained = sorted(k for k, v in TEXT_FIELDS.items() if v == EXPLAINED_FROM_FACTS)
    assert explained == ["explanations[].sentences[].text", "explanations[].trade_off"]


def test_explain_sends_the_llm_no_words_from_any_reddit_claim() -> None:
    """D-91: the evidence call carries public quotes only. A Reddit claim's quote and its value as text never reach it,
    so the LLM can't copy them into an explanation."""
    secret_quote, secret_value = "Secret thread words about its keys.", "secret springy keys"
    name = "Nova Book 14"
    reddit_source = thread("expl01", text="A made-up post.")
    claims = [
        Claim.model_validate(
            {
                "id": "clm_" + f"{n:02d}" + "c" * 22,
                "source_id": reddit_source.id,
                "source_url": str(reddit_source.url),
                "product_mention": name,
                "criterion_key": "keyboard_comfort",
                "score": None if text_value else 9.0,
                "value": text_value,
                "quote": secret_quote,
                "claim_type": ClaimType.EXPERIENCE,
                "polarity": "positive",
                "retrieved_at": NOW,
                "extracted_at": NOW,
            }
        )
        for n, text_value in enumerate((None, secret_value))
    ]
    public = "The keys felt springy and quiet over a long day of typing, in our made-up review."
    claims.append(
        Claim.model_validate(
            {
                **claims[0].model_dump(),
                "id": "clm_" + "d" * 24,
                "source_id": "src_" + "e" * 16,
                "source_url": "https://www.reviews.example/nova",
                "quote": public,
            }
        )
    )
    inp = ExplainInput(ranked=ex.decision().ranked[:1], claims=claims, user_priorities=["keyboard_comfort"])
    llm = _Recorder()
    ExplainStage(llm).run(inp, StageContext(search_id="srch_retention02"))
    assert llm.prompts, "the stage never asked, so this proves nothing"
    assert any(public in prompt for prompt in llm.prompts)  # the public quote is the one sent
    for prompt in llm.prompts:
        for words in (secret_quote, secret_value):
            assert words not in prompt


class _Recorder:
    """An LLM client that keeps each prompt and answers with no evidence sentences."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def complete(self, task: Any, system: str, user: str, schema: Any, **_: Any) -> Any:
        self.prompts.append(system + "\n" + user)
        return schema.model_validate({"sentences": []})


def test_the_real_verify_s_community_signal_holds_no_quote() -> None:
    """US-42 fills CommunitySignal: its note and views are code's words, community names and ids, never a quote, so the
    saved row keeps them as they are."""
    quote = "Yeah right, the battery is great."
    gym, runners = thread("aaa111", subreddit="gym", text=quote), thread("bbb222", subreddit="runners", text=quote)
    claims = [
        Claim.model_validate(_claim(src, id=f"clm_{n:012x}", quote=quote))
        for n, src in enumerate([gym, runners, runners], start=1)
    ]
    inp = VerifyInput(match=ex.match(), claims=claims, sources=[gym, runners], criterion_keys=["battery_life"])
    signals = TrustVerifyStage().run(inp, StageContext(search_id="srch_retention01")).community
    assert signals and all(s.note for s in signals)
    dumped = json.dumps([s.model_dump(mode="json") for s in signals])
    assert quote not in dumped and "battery is great" not in dumped
    kept = signals[0].model_dump(mode="json")
    saved = without_reddit_text(
        {"sources": [s.model_dump(mode="json") for s in (gym, runners)], "products": [{"community": kept}]}
    )
    assert saved["products"][0]["community"] == kept
    assert sorted(k for k, v in TEXT_FIELDS.items() if v == COMMUNITY_NOTE) == ["products[].community.note"]


def _deep_thread() -> Source:
    """A thread with a comment at each depth, each with words and an author of its own."""
    source = thread("abc123", SECRET_TITLE, upvotes=7, comment_count=3, text=SECRET_BODY, author_digest="b" * 64)
    return add_comments(
        source,
        (
            SourceComment(id="m1", depth=1, upvotes=3, text="Depth one words.", quality=0.7, author_hash="a" * 64),
            SourceComment(id="m2", parent_id="m1", depth=2, upvotes=2, text="Depth two words.", author_hash="c" * 64),
            SourceComment(
                id="m3", parent_id="m2", depth=3, upvotes=-1, text="Depth three words.", author_hash="d" * 64
            ),
        ),
    )


def _claim(source: Source, **changes: object) -> dict[str, Any]:
    claim = Claim.model_validate(
        {
            "id": "clm_" + "a" * 24,
            "source_id": source.id,
            "source_url": source.url,
            "product_mention": "Nova Book 14",
            "criterion_key": "battery_life",
            "score": 8.0,
            "quote": "A made-up quote about the battery.",
            "claim_type": ClaimType.EXPERIENCE,
            "polarity": "positive",
            "retrieved_at": NOW,
            "extracted_at": NOW,
            **changes,
        }
    )
    return claim.model_dump(mode="json")


def test_reddit_text_in_every_field_is_gone() -> None:
    """A row with Reddit's words in every field that can hold them, and an author in every field that names one."""
    row = _saved_row([_deep_thread()])
    for secret in (SECRET_TITLE, SECRET_BODY, "Depth one words.", "Depth two words.", "Depth three words."):
        assert secret not in row
    for author in ("a" * 64, "b" * 64, "c" * 64, "d" * 64):
        assert author not in row
    assert thread("abc123", SECRET_TITLE, text=SECRET_BODY).text_hash not in row  # the hash would identify the text


def test_nested_comments_at_depth_3_are_cleared() -> None:
    saved = json.loads(_saved_row([_deep_thread()]))["sources"][0]["comments"]
    assert [c["depth"] for c in saved] == [1, 2, 3]
    assert [c["text"] for c in saved] == [REDDIT_TEXT_NOT_KEPT] * 3
    assert [c["author_hash"] for c in saved] == [None] * 3
    assert [(c["id"], c["parent_id"], c["upvotes"]) for c in saved] == [
        ("m1", None, 3),
        ("m2", "m1", 2),
        ("m3", "m2", -1),
    ]
    assert saved[0]["quality"] == 0.7


def test_ids_urls_scores_and_times_stay() -> None:
    before = _deep_thread().model_dump(mode="json")
    after = without_reddit_text({"sources": [before]})["sources"][0]
    changed = {key for key in before if before[key] != after[key]}
    assert changed == {"title", "text", "text_hash", "author_hash", "comments"}
    for old, new in zip(before["comments"], after["comments"], strict=True):
        assert {key for key in old if old[key] != new[key]} == {"text", "author_hash"}
    Source.model_validate(after)  # and what is saved still fits the contract


def test_a_result_with_no_reddit_sources_is_saved_byte_for_byte() -> None:
    result = ex.search_result()
    pages = [web_source("https://web.example/a", "A title", "Web text."), review_source("https://reviews.example/b")]
    citations = [{**c, "source_id": pages[0].id} for c in result.model_dump()["citations"]]  # web quotes stay too
    assert citations and all(c["quote"] for c in citations)
    result = SearchResult.model_validate({**result.model_dump(), "sources": pages, "citations": citations})
    store = InMemoryRequestStore()
    assert DatabaseResultStore(store, time_limit_s=1).save(result)
    assert store.searches[0].result == json.dumps(result.model_dump(mode="json"))


def test_a_mixed_result_keeps_web_and_review_quotes_and_loses_only_reddit_text() -> None:
    reddit = _deep_thread()
    web = web_source("https://web.example/a", "A web title", "Web text.")
    review = review_source("https://reviews.example/b", "A review title", "Review text.")
    before = {
        "sources": [source.model_dump(mode="json") for source in (reddit, web, review)],
        "claims": [
            _claim(reddit, quote="Words from Reddit here."),
            _claim(web, quote="Words from a web page."),
            _claim(review, quote="Words from a review."),
        ],
    }
    after = without_reddit_text(before)
    assert after["sources"][1:] == before["sources"][1:]
    assert after["claims"][1:] == before["claims"][1:]
    assert after["claims"][0]["quote"] == REDDIT_TEXT_NOT_KEPT
    assert "Words from Reddit here." not in json.dumps(after)


def test_retention_drops_reddit_citation_quotes_and_keeps_web_ones() -> None:
    """S3-0 (D-53): a saved result's citations keep a web quote, and lose a Reddit one."""
    result = ex.search_result()
    reddit = {s.id for s in result.sources if s.type is SourceType.REDDIT}
    before = result.model_dump(mode="json")
    from_reddit = [c for c in before["citations"] if c["source_id"] in reddit]
    from_web = [c for c in before["citations"] if c["source_id"] not in reddit]
    assert from_reddit and from_web and all(c["quote"] for c in before["citations"])
    after = without_reddit_text(before)["citations"]
    assert [c for c in after if c["source_id"] not in reddit] == from_web
    kept = [c for c in after if c["source_id"] in reddit]
    assert [c["quote"] for c in kept] == [None] * len(from_reddit)
    assert [{**c, "quote": None} for c in from_reddit] == kept  # the claim id and source stay
    saved = SearchResult.model_validate(without_reddit_text(before))  # and the row still reads back
    assert len(saved.citations) == len(result.citations)
    for citation in from_reddit:
        assert citation["quote"] not in json.dumps(after)


def test_a_citation_whose_source_is_not_listed_loses_its_quote() -> None:
    web = web_source("https://web.example/a")
    result = {
        "sources": [web.model_dump(mode="json")],
        "citations": [
            {"claim_id": "clm_" + "a" * 24, "source_id": "src_" + "f" * 16, "quote": "Words from who knows where."},
            {"claim_id": "clm_" + "b" * 24, "source_id": web.id, "quote": "Words from a web page."},
        ],
    }
    after = without_reddit_text(result)["citations"]
    assert [c["quote"] for c in after] == [None, "Words from a web page."]
    no_sources = without_reddit_text({"citations": result["citations"]})["citations"]
    assert [c["quote"] for c in no_sources] == [None, None]  # with no sources, none can be known not to be Reddit


def test_a_cited_claims_text_value_from_reddit_or_a_videos_viewers_is_the_marker_on_save() -> None:
    """D-53, US-29: the claim's own words never reach the saved row, not even until a later sweep: the save marks them.
    A number stays with its unit; a value cited from a page we know isn't Reddit stays whole."""
    reddit = thread("t3_madeup9", "A made-up thread").model_dump(mode="json")
    video = {
        **web_source("https://www.youtube.com/watch?v=madeup00001").model_dump(mode="json"),
        "data_class": "reddit",
    }
    web = web_source("https://www.example.com/page").model_dump(mode="json")
    result = {
        "sources": [reddit, video, web],
        "citations": [
            {"claim_id": "clm_" + "a" * 24, "source_id": reddit["id"], "value": "lasts all day", "unit": "days"},
            {"claim_id": "clm_" + "b" * 24, "source_id": video["id"], "value": "really bright", "unit": "nits"},
            {"claim_id": "clm_" + "c" * 24, "source_id": reddit["id"], "value": 6.0, "unit": "hours"},
            {"claim_id": "clm_" + "d" * 24, "source_id": web["id"], "value": "Wi-Fi 7", "unit": None},
        ],
    }
    saved = without_reddit_text(result)["citations"]
    assert [(c["value"], c["unit"]) for c in saved] == [
        (REDDIT_TEXT_NOT_KEPT, None),
        (VIDEO_TEXT_NOT_KEPT, None),
        (6.0, None),  # the number stays; its unit is the claim's word, so it goes
        ("Wi-Fi 7", None),
    ]
    alone = without_reddit_text({"citations": [dict(result["citations"][3])]})["citations"]
    assert alone[0]["value"] == REDDIT_TEXT_NOT_KEPT  # with no sources, none can be known not to be Reddit


def test_every_field_the_table_says_is_dropped_really_is() -> None:
    marked = sorted(path for path, kind in TEXT_FIELDS.items() if kind in (DROPPED, UNIT_DROPPED, CITED_UNIT))
    assert marked == [
        "citations[].quote",
        "citations[].unit",
        "products[].values[].alternatives[].unit",
    ], "extend this test for a new field that is dropped"
    result = _cites_reddit(_deep_thread())
    result["citations"][0]["quote"] = "Secret words in a quote."
    result["citations"][0]["unit"] = "hourz"
    result["products"][0]["values"][0]["alternatives"][0] |= {"value": 6.0, "unit": "hourz"}
    saved = without_reddit_text(result)
    assert saved["citations"][0]["quote"] is None
    assert saved["citations"][0]["unit"] is None
    assert saved["products"][0]["values"][0]["alternatives"][0]["unit"] is None
    assert "Secret words in a quote." not in json.dumps(saved)
    assert "hourz" not in json.dumps(saved)


# --- values verify resolved (S3-10b) ------------------------------------------------------------------------------


def _valued(source: Source, value: object, *, other: object = None, unit: str | None = None) -> dict[str, Any]:
    result = _cites_reddit(source)
    resolved = result["products"][0]["values"][0]
    resolved["value"] = value
    resolved["alternatives"][0] |= {"value": other, "unit": unit}
    return result


def test_a_reddit_backed_string_value_is_replaced_on_save() -> None:
    saved = without_reddit_text(_valued(_deep_thread(), "about 6 hours of coding", other="nearer 4 hours"))
    value = saved["products"][0]["values"][0]
    assert value["value"] == REDDIT_TEXT_NOT_KEPT
    assert value["alternatives"][0]["value"] == REDDIT_TEXT_NOT_KEPT
    assert value["supporting_claim_ids"] == [REDDIT_CLAIM]  # the claim ids stay
    assert value["alternatives"][0]["claim_ids"] == [OTHER_REDDIT_CLAIM]
    assert "6 hours of coding" not in json.dumps(saved)


def test_a_review_site_backed_string_value_is_kept() -> None:
    review = review_source("https://reviews.example/nova")
    result = _valued(review, "16 GB DDR5", other="Wi-Fi 6E", unit="GB")
    saved = without_reddit_text(result)
    assert saved["products"] == result["products"]


def test_a_number_or_true_false_value_is_kept_even_from_reddit() -> None:
    for value, other in ((6.0, 4.0), (True, False)):
        saved = without_reddit_text(_valued(_deep_thread(), value, other=other))
        resolved = saved["products"][0]["values"][0]
        assert (resolved["value"], resolved["alternatives"][0]["value"]) == (value, other)


def test_a_value_whose_claims_are_not_cited_is_not_kept() -> None:
    """If we can't tell where a claim came from, its words can't be kept: as with a quote."""
    review = review_source("https://reviews.example/nova")
    result = _valued(review, "16 GB DDR5")
    result["citations"] = []
    assert without_reddit_text(result)["products"][0]["values"][0]["value"] == REDDIT_TEXT_NOT_KEPT


def test_a_live_runs_saved_row_still_reads_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real verify on a made-up live-shaped run, Reddit claims included: what is saved still fits the contract."""
    use_live_shaped_run(monkeypatch)
    store = InMemoryRequestStore()
    request = SearchRequest(session_id="sess_aaaaaaaaaaaaaaaaaaaaaaaa", raw_query="a made-up request", rubric=rubric())
    result = PipelineRunner(default_search_stages(), DatabaseResultStore(store, time_limit_s=1)).run(request)
    assert result.citations
    saved = SearchResult.model_validate(json.loads(store.searches[0].result))
    assert saved.citations and len(saved.citations) == len(result.citations)


def test_a_claim_quoting_reddit_loses_its_quote_but_keeps_its_value_score_and_source_link() -> None:
    reddit = _deep_thread()
    scored = _claim(reddit)
    valued = _claim(reddit, id="clm_" + "b" * 24, score=None, value="about 8 hours", unit="hours")
    after = without_reddit_text({"sources": [reddit.model_dump(mode="json")], "claims": [scored, valued]})["claims"]
    assert {key for key in scored if scored[key] != after[0][key]} == {"quote"}
    assert {key for key in valued if valued[key] != after[1][key]} == {"quote"}
    assert after[0]["score"] == 8.0
    assert after[1]["value"] == "about 8 hours"
    assert after[0]["source_url"] == reddit.model_dump(mode="json")["url"]
    Claim.model_validate(after[0])  # the marker still fits the contract's quote


def test_a_quote_whose_source_is_not_listed_is_not_kept() -> None:
    web = web_source("https://web.example/a")
    result = {
        "sources": [web.model_dump(mode="json")],
        "claims": [
            {"source_id": "src_" + "f" * 16, "quote": "Words from who knows where."},
            {"quote": "No source at all."},
        ],
    }
    saved = json.dumps(without_reddit_text(result))
    assert "who knows where" not in saved
    assert "No source at all" not in saved


def test_the_response_to_the_shopper_keeps_its_reddit_text() -> None:
    store = InMemoryRequestStore()
    request = SearchRequest(session_id="sess_aaaaaaaaaaaaaaaaaaaaaaaa", raw_query="a made-up request", rubric=rubric())
    result = PipelineRunner(default_search_stages(), DatabaseResultStore(store, time_limit_s=1)).run(request)
    reddit = [source for source in result.sources if source.type is SourceType.REDDIT]
    assert reddit and result.saved
    for source in reddit:
        assert source.title and source.title != REDDIT_TEXT_NOT_KEPT
        assert source.text != REDDIT_TEXT_NOT_KEPT
        assert source.title not in store.searches[0].result  # and it is the row that lost it


def test_the_rubric_is_saved_as_before() -> None:
    store = InMemoryRequestStore()
    result = ex.search_result()
    assert DatabaseResultStore(store, time_limit_s=1).save(result)
    assert json.loads(store.searches[0].rubric) == result.request.rubric.model_dump(mode="json")
    assert json.loads(store.searches[0].result)["request"] == result.request.model_dump(mode="json")


def _uses(tree: ast.AST, path: Path) -> list[str]:
    """Every use of the function by name, called or not, with the function or class it sits in. Aliases count too."""
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.alias) and node.name == "without_reddit_text" and node.asname:
            found.append(f"{path.name}: imported as {node.asname}")
        if isinstance(node, ast.Attribute) and node.attr == "without_reddit_text":
            found.append(f"{path.name}: reached through a module")

    def visit(node: ast.AST, inside: str) -> None:
        for child in ast.iter_child_nodes(node):
            where = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) else inside
            if isinstance(child, ast.Name) and child.id == "without_reddit_text":
                found.append(f"{path.name}: {where}")
            visit(child, where)

    visit(tree, "<module>")
    return found


def test_the_function_is_called_at_the_save_boundary_and_for_a_dropped_runs_last_event_only() -> None:
    uses = [use for p in Path(app.__file__).parent.rglob("*.py") for use in _uses(ast.parse(p.read_text("utf-8")), p)]
    # The save, the final event a stream still sends after its run went at its keep-time (D-53, US-12 fix), and a
    # finished search kept on disk for an exact repeat (US-34, S5-7): another copy that outlives the search. And a
    # saved search opened through its share link (US-37): stripped again on the way out, for a row saved before a
    # field was stripped.
    assert sorted(uses) == [
        "pipeline.py: save",
        "results.py: keep",
        "search_runs.py: _as_saved",
        "share.py: open_shared",
        "share.py: share_search",  # read back as its link would show it, before a link is made
    ]


@pytest.mark.parametrize(
    "code",
    [
        "from app.research.retention import without_reddit_text as strip\nstrip({})\n",
        "from app.research import retention\nretention.without_reddit_text({})\n",
        "from app.research.retention import without_reddit_text\nrows = map(without_reddit_text, [])\n",
        "from app.research.retention import without_reddit_text\ndef answer(r):\n    return without_reddit_text(r)\n",
    ],
    ids=["an alias", "through the module", "passed around", "in another function"],
)
def test_any_other_use_is_found(code: str) -> None:
    assert _uses(ast.parse(code), Path("main.py")) != []


def test_the_result_handed_in_is_not_changed() -> None:
    result = {"sources": [thread("abc123", SECRET_TITLE, text=SECRET_BODY).model_dump(mode="json")]}
    without_reddit_text(result)
    assert result["sources"][0]["text"] == SECRET_BODY


def test_a_shape_it_does_not_know_is_left_alone() -> None:
    assert without_reddit_text({"sources": "odd"}) == {"sources": "odd"}
    assert without_reddit_text({}) == {}


# --- the disk cache --------------------------------------------------------------------------------


def _age(path: Path, hours: float) -> None:
    old = time.time() - hours * 3600
    os.utime(path, (old, old))


def test_expired_reddit_cache_files_are_deleted(tmp_path: Path) -> None:
    first = RedditCache(folder=tmp_path)
    first.put(("old",), [_fresh("aaa")])
    first.put(("new",), [_fresh("bbb")])
    files = sorted(tmp_path.glob("*.json"))
    assert len(files) == 2
    old_file = next(p for p in files if "aaa" in p.read_text(encoding="utf-8"))
    _age(old_file, 25)
    RedditCache(folder=tmp_path).get(("anything",))
    assert not old_file.exists()
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_a_file_younger_than_its_limit_stays(tmp_path: Path) -> None:
    RedditCache(folder=tmp_path).put(("recent",), [_fresh("aaa")])
    path = next(tmp_path.glob("*.json"))
    _age(path, 23)
    RedditCache(folder=tmp_path).get(("anything",))
    assert path.exists()


def test_a_cache_with_a_fixed_clock_in_the_past_deletes_nothing_new(tmp_path: Path) -> None:
    RedditCache(folder=tmp_path).put(("a",), [_fresh("aaa")])
    RedditCache(folder=tmp_path, now=lambda: NOW - timedelta(days=30)).get(("b",))
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_expired_research_cache_files_are_deleted(tmp_path: Path) -> None:
    first = ResearchCache(folder=tmp_path)
    first.put_text(("reddit_titles",), "A made-up title")
    first.put_sources(("serper",), [web_source("https://web.example/a")])
    files = [p for p in tmp_path.rglob("*.json")]
    assert len(files) == 2
    for path in files:
        _age(path, 25)
    second = ResearchCache(folder=tmp_path)
    assert second.get_text(("reddit_titles",)) is None
    assert second.get_sources(("serper",)) is None
    assert list(tmp_path.rglob("*.json")) == []


def test_a_failed_sweep_never_stops_a_search(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    cache = RedditCache(folder=tmp_path)
    cache.put(("a",), [_fresh("aaa")])
    cache.put(("b",), [_fresh("bbb")])
    cache.put(("c",), [_fresh("ccc")])
    paths = sorted(tmp_path.glob("*.json"))
    for path in paths:
        _age(path, 25)
    real_unlink = Path.unlink

    def refuse_one(self: Path, *args: object, **kwargs: object) -> None:
        if self == paths[0]:
            raise PermissionError("made up")
        real_unlink(self)

    monkeypatch.setattr(Path, "unlink", refuse_one)
    assert RedditCache(folder=tmp_path).get(("d",)) is None
    assert list(tmp_path.glob("*.json")) == [paths[0]]  # the file it could not delete stops nothing else


def test_rewriting_a_thread_later_does_not_extend_its_24_hours(tmp_path: Path) -> None:
    """A comment read at hour 23 stores the thread again. Its text must still go at hour 24, not hour 47."""
    read_at = datetime.now(UTC) - timedelta(hours=23)
    RedditCache(folder=tmp_path).put(("comments",), [thread("aaa", fetched_at=read_at)])
    assert RedditCache(folder=tmp_path).get(("comments",)) is not None
    moved_on = datetime.now(UTC) + timedelta(hours=2)
    assert RedditCache(folder=tmp_path, now=lambda: moved_on).get(("comments",)) is None


def test_a_file_written_later_is_deleted_by_when_its_thread_was_read(tmp_path: Path) -> None:
    read_at = datetime.now(UTC) - timedelta(hours=25)
    RedditCache(folder=tmp_path).put(("comments",), [thread("aaa", fetched_at=read_at)])
    RedditCache(folder=tmp_path).get(("anything",))
    assert list(tmp_path.glob("*.json")) == []


@pytest.mark.parametrize("broken", ["no client", "reddit off"])
def test_a_search_deletes_expired_files_whatever_else_is_broken(tmp_path: Path, monkeypatch, broken: str) -> None:  # type: ignore[no-untyped-def]
    """D-53 can't wait for a working client: with none, no cache is ever built to sweep its own folder."""
    from concurrent.futures import ThreadPoolExecutor

    from app.contracts import ResearchInput, StageContext
    from app.research.client import ClientUnavailable
    from app.research.reddit.settings import RedditSettings
    from app.research.settings import ProviderCap, ResearchSettings
    from app.research.stage import LiveResearchStage
    from app.research.usage import UsageBook

    reddit_folder, research_folder = tmp_path / "reddit", tmp_path / "research"
    RedditCache(folder=reddit_folder).put(("a",), [_fresh("aaa")])
    cache = ResearchCache(folder=research_folder)
    cache.put_text(("reddit_titles",), "A made-up title")
    cache.put_sources(("serper",), [web_source("https://web.example/a")])
    for path in tmp_path.rglob("*.json"):
        _age(path, 25)
    monkeypatch.setattr("app.research.cache.REDDIT_CACHE_DIR", reddit_folder)
    monkeypatch.setattr("app.research.cache.DEFAULT_CACHE_DIR", research_folder)

    def no_client() -> object:
        raise ClientUnavailable("ImportError")

    monkeypatch.setattr("app.research.stage.build_research_client", no_client)
    mode = "archive" if broken == "no client" else "off"
    monkeypatch.setattr("app.research.stage.load_reddit_settings", lambda: RedditSettings(mode=mode))
    book = UsageBook({"serper": ProviderCap(per_search=6, per_day=60)}, path=None)
    stage = LiveResearchStage(
        settings=ResearchSettings(deadline_s=2.0), usage=book, pool=ThreadPoolExecutor(max_workers=2)
    )
    stage.run(ResearchInput(rubric=rubric()), StageContext(search_id="srch_test"))
    assert list(tmp_path.rglob("*.json")) == []


def test_the_research_cache_switched_off_still_deletes_expired_files(tmp_path: Path) -> None:
    first = ResearchCache(folder=tmp_path)
    first.put_text(("reddit_titles",), "A made-up title")
    first.put_sources(("serper",), [web_source("https://web.example/a")])
    for path in tmp_path.rglob("*.json"):
        _age(path, 25)
    ResearchCache(folder=tmp_path, enabled=False)
    assert list(tmp_path.rglob("*.json")) == []


def test_a_cached_answer_is_never_served_past_its_oldest_source() -> None:
    now = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
    moments = [now]
    cache = RedditCache(folder=None, now=lambda: moments[0])
    cache.put(("a",), [thread("aaa", fetched_at=now - timedelta(hours=23))])
    assert cache.get(("a",)) is not None
    moments[0] = now + timedelta(hours=1)
    assert cache.get(("a",)) is None


def test_a_poster_filling_a_thread_with_merged_lines_cannot_push_the_row_past_its_limit() -> None:
    line = "Same topic: https://www.reddit.com/r/laptops/comments/abc/"
    post = thread("bbb", "A title", text="\n".join([line] * 200))  # it all fits a source, so it ends on a whole line
    assert post.text.count("Same topic") == 200
    saved = without_reddit_text({"sources": [post.model_dump(mode="json")]})["sources"][0]
    assert len(saved["text"]) <= 12_000
    assert saved["text"].count("Same topic") == 50
    assert Source.model_validate(saved).text == saved["text"]


@pytest.mark.parametrize(
    ("keep", "limit"),
    [
        # 24 hours less early reading's keep time (15 min, US-34), the keep-time, the longest search (150 s), its save
        # (15 s and the 1 s grace, P-38), one housekeeping tick (600 s) and the margin (60 s)
        ("", timedelta(hours=23, minutes=1, seconds=14)),
        ("30", timedelta(hours=23, minutes=1, seconds=14)),
        ("120", timedelta(hours=21, minutes=31, seconds=14)),
        ("1", timedelta(hours=23, minutes=30, seconds=14)),
        ("99999", timedelta(hours=21, minutes=31, seconds=14)),  # brought inside 1 to 120
    ],
)
def test_the_cache_stops_serving_in_time_for_a_finished_run_to_go(keep: str, limit: timedelta, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("SEARCH_RUN_KEEP_MINUTES", keep)
    monkeypatch.setenv("DB_SAVE_TIMEOUT_SECONDS", "15")
    now = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
    moments = [now]
    cache = RedditCache(folder=None, now=lambda: moments[0])
    cache.put(("a",), [thread("aaa", fetched_at=now)])
    moments[0] = now + limit - timedelta(seconds=1)
    assert cache.get(("a",)) is not None
    moments[0] = now + limit
    assert cache.get(("a",)) is None


def test_a_cached_answer_and_a_run_that_read_it_last_are_gone_by_24_hours() -> None:
    longest_search = timedelta(seconds=SEARCH_TIME_LIMIT_S)
    longest_save = timedelta(seconds=15 + 1)  # after the 150 s (P-38): DB_SAVE_TIMEOUT_SECONDS at most, and the grace
    one_tick = timedelta(seconds=SWEEP_EVERY_S)  # on an idle server the timer drops the run up to a tick late
    early = timedelta(seconds=EARLY_KEEP_S)  # held by reading begun during the interview, before the search (US-34)
    for keep in ("1", "30", "120"):
        kept = timedelta(minutes=float(keep))
        limit = serve_limit({"SEARCH_RUN_KEEP_MINUTES": keep})
        assert limit + early + longest_search + longest_save + kept + one_tick + SERVE_MARGIN == timedelta(hours=24)


def test_a_review_page_still_keeps_24_hours(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A page read in full holds no Reddit text (pages never fetches reddit.com), so it keeps the full 24 hours."""
    monkeypatch.setenv("SEARCH_RUN_KEEP_MINUTES", "120")  # the shortest Reddit limit there is
    now = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
    moments = [now]
    cache = ResearchCache(folder=tmp_path, now=lambda: moments[0])
    key = ("page", "https://web.example/a")
    source = web_source("https://web.example/a")
    cache.put_sources(key, [Source.model_validate({**source.model_dump(), "fetched_at": now})])
    moments[0] = now + timedelta(hours=23, minutes=59)
    assert ResearchCache(folder=tmp_path, now=lambda: moments[0]).get_sources(key) is not None
    (page,) = tmp_path.rglob("*.json")
    sweep_expired_files(folder=tmp_path, reddit_folder=tmp_path / "reddit", now=lambda: now + serve_limit())
    assert page.exists()  # the sweep at Reddit's limit leaves it


def test_a_cached_search_naming_a_reddit_thread_is_served_until_serve_limit_and_then_swept(tmp_path: Path) -> None:
    """A search is cached as one answer: its sources and the titles and links of its reddit.com results (Reddit text,
    D-53). All of it is served until serve_limit() and none of it at it, and the sweep deletes all of it then."""
    now = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
    moments = [now]
    key = ("serper", "best laptop for coding", "in")
    cache = ResearchCache(folder=tmp_path, now=lambda: moments[0])
    source = web_source("https://web.example/a")
    cache.put_sources(key, [Source.model_validate({**source.model_dump(), "fetched_at": now})])
    cache.put_text((*key, "reddit_titles"), SECRET_TITLE)
    cache.put_text((*key, "reddit_links"), "https://www.reddit.com/r/laptops/comments/abc123/a_made_up_thread/")
    limit = serve_limit()

    moments[0] = now + limit - timedelta(seconds=1)
    later = ResearchCache(folder=tmp_path, now=lambda: moments[0])  # a new search, reading the files
    assert later.get_sources(key) is not None
    assert later.get_text((*key, "reddit_titles")) == SECRET_TITLE
    assert later.get_text((*key, "reddit_links")) is not None

    moments[0] = now + limit
    assert cache.get_sources(key) is None
    assert cache.get_text((*key, "reddit_titles")) is None
    assert cache.get_text((*key, "reddit_links")) is None

    files = list(tmp_path.rglob("*.json"))
    assert len(files) == 3
    for path in files:
        os.utime(path, (now.timestamp(), now.timestamp()))
    sweep_expired_files(
        folder=tmp_path, reddit_folder=tmp_path / "reddit", now=lambda: now + limit - timedelta(seconds=1)
    )
    assert len(list(tmp_path.rglob("*.json"))) == 3  # not yet
    sweep_expired_files(folder=tmp_path, reddit_folder=tmp_path / "reddit", now=lambda: now + limit)
    assert list(tmp_path.rglob("*.json")) == []


def test_the_sweep_deletes_a_reddit_file_at_its_shorter_limit(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    reddit_folder, research_folder = tmp_path / "reddit", tmp_path / "research"
    RedditCache(folder=reddit_folder).put(("a",), [_fresh("aaa")])
    ResearchCache(folder=research_folder).put_text(("robots", "a.example"), "User-agent: *")
    for path in tmp_path.rglob("*.json"):
        _age(path, 23.75)
    monkeypatch.delenv("SEARCH_RUN_KEEP_MINUTES", raising=False)
    monkeypatch.setattr("app.research.cache.REDDIT_CACHE_DIR", reddit_folder)
    monkeypatch.setattr("app.research.cache.DEFAULT_CACHE_DIR", research_folder)
    sweep_expired_files()
    assert list(reddit_folder.glob("*.json")) == []
    assert len(list(research_folder.rglob("*.json"))) == 1


# --- filter reasons hold no Reddit words (S3-10b review, D-53) ------------------------------------------------------

REDDIT_WORDS = "wifi 5 on mine sadly"


def _wifi_reasons(price_too: bool) -> list[str]:
    """Decide on verify's output, where two subreddits contradict the maker in their own words."""
    from app.contracts import HardRule, Rubric
    from app.decide import decide
    from tests.unit.decide.build import decide_input
    from tests.unit.verify.build import claim, match, reddit, source, verify_input

    maker = source("https://nova.example/book-14/specs", SourceType.MANUFACTURER)
    one, two = reddit("r/SuggestALaptop", "aaa111"), reddit("r/IndianGaming", "bbb222")
    claims = [
        claim(maker, "Nova Book 14", "wifi", value="Wi-Fi 6E"),
        claim(one, "Nova Book 14", "wifi", value=REDDIT_WORDS),
        claim(two, "Nova Book 14", "wifi", value=REDDIT_WORDS),
    ]
    if price_too:
        claims += [
            claim(maker, "Nova Book 14", "price_inr", value=64990, unit="INR"),
            claim(one, "Nova Book 14", "price_inr", value="₹99,999 at my uncle's shop"),
            claim(two, "Nova Book 14", "price_inr", value=99999, unit="INR"),
        ]
    stage = TrustVerifyStage()
    stage.use_filter_keys("srch_d53guard01", ["price_inr", "wifi"])
    verified = stage.run(
        verify_input(match("Nova Book 14"), claims, [maker, one, two], ["price_inr", "wifi"]),
        StageContext(search_id="srch_d53guard01"),
    )
    rule = HardRule(attribute="wifi", operator="==", value="Wi-Fi 7", source_text="Wi-Fi 7")
    rb = Rubric.model_validate({**rubric().model_dump(), "hard_rules": [rule.model_dump()]})
    result = decide(decide_input(rb, match("Nova Book 14").products, verified.values))
    return [reason for held in result.filtered for reason in held.reasons]


@pytest.mark.parametrize("price_too", [False, True])
def test_no_filter_reason_holds_a_reddit_claims_words(price_too: bool) -> None:
    reasons = _wifi_reasons(price_too)
    assert reasons  # the maker's Wi-Fi 6E fails "Wi-Fi 7": there is a reason to read
    text = " ".join(reasons)
    assert REDDIT_WORDS not in text.casefold()
    assert "uncle" not in text and "99,999" not in text


def test_no_filter_reason_of_a_live_shaped_run_holds_a_reddit_claims_words(monkeypatch: pytest.MonkeyPatch) -> None:
    """Vela Pro 14's only price is a Reddit post's: its can't-tell reason says so in fixed words."""
    use_live_shaped_run(monkeypatch)
    request = SearchRequest(session_id="sess_aaaaaaaaaaaaaaaaaaaaaaaa", raw_query="a made-up request", rubric=rubric())
    result = PipelineRunner(default_search_stages(), InMemoryResultStore()).run(request)
    assert result.decision is not None
    reasons = " ".join(reason for held in result.decision.filtered for reason in held.reasons)
    reasons += " " + " ".join(r for ranked in result.decision.ranked for r in ranked.unchecked_reasons)  # D-103's tier
    assert "We couldn't find its price" in reasons
    assert "62,990" not in reasons and "62990" not in reasons  # the Reddit post's price


# --- YouTube: by data class, never by type alone (US-38, P-23) ----------------------------------------------------

VIEWER_WORDS = "A made-up viewer says the case cracked."


def _video(comments: list[str]) -> Source:
    from app.research.youtube import _Video, video_source

    made = _Video("vid00000001x", "A made-up video title", "Made-up Channel", "A made-up description.", NOW)
    source = video_source(made, comments, NOW)
    assert source is not None
    return source


def test_a_video_with_viewers_comments_never_reaches_the_saved_row() -> None:
    from app.research.retention import VIDEO_TEXT_NOT_KEPT

    video = _video([VIEWER_WORDS])
    row = _saved_row([video])
    assert VIEWER_WORDS not in row
    assert "A made-up video title" not in row and "A made-up description." not in row
    saved = json.loads(row)["sources"][0]
    assert saved["title"] == saved["text"] == VIDEO_TEXT_NOT_KEPT
    assert saved["url"] == "https://www.youtube.com/watch?v=vid00000001x"
    assert saved["data_class"] == "reddit" and saved["type"] == "youtube"


def test_a_video_with_no_comments_is_public_and_saved_whole() -> None:
    video = _video([])
    saved = json.loads(_saved_row([video]))["sources"][0]
    assert saved["title"] == "A made-up video title"
    assert "A made-up description." in saved["text"]


def test_quotes_and_words_resting_on_a_videos_comments_go_with_its_own_marker() -> None:
    from app.research.retention import VIDEO_TEXT_NOT_KEPT

    video = _video([VIEWER_WORDS])
    page = web_source("https://web.example/a")
    result = {
        "sources": [video.model_dump(mode="json"), page.model_dump(mode="json")],
        "citations": [
            {"claim_id": REDDIT_CLAIM, "source_id": video.id, "quote": VIEWER_WORDS},
            {"claim_id": OTHER_REDDIT_CLAIM, "source_id": page.id, "quote": "A quote from a web page."},
        ],
        "products": [
            {
                "claims": [{"source_id": video.id, "quote": VIEWER_WORDS}],
                "values": [
                    {"value": "case cracked", "supporting_claim_ids": [REDDIT_CLAIM]},
                    {"value": "case is fine", "supporting_claim_ids": [OTHER_REDDIT_CLAIM]},
                ],
            }
        ],
    }
    saved = without_reddit_text(result)
    assert VIEWER_WORDS not in json.dumps(saved)
    assert saved["products"][0]["claims"][0]["quote"] == VIDEO_TEXT_NOT_KEPT
    assert saved["citations"][0]["quote"] is None and saved["citations"][1]["quote"] == "A quote from a web page."
    assert saved["products"][0]["values"][0]["value"] == VIDEO_TEXT_NOT_KEPT
    assert saved["products"][0]["values"][1]["value"] == "case is fine"


def test_a_reddit_source_still_gets_the_reddit_marker() -> None:
    saved = json.loads(_saved_row([_reddit_thread(), _video([VIEWER_WORDS])]))["sources"]
    assert saved[0]["text"] == REDDIT_TEXT_NOT_KEPT
    assert saved[1]["text"] != REDDIT_TEXT_NOT_KEPT


# --- what the filter read (1.10.0, S5-0) ---------------------------------------------------------------------------


def test_what_the_filter_read_from_a_videos_viewers_goes_with_its_value() -> None:
    """A filter key never rests on Reddit or forum words (S3-10b), but a video with viewers' comments is editorial, so
    its words can reach a hard rule's value (P-23). DecideResult.checked_values and a product's rule notes repeat that
    value, so they are stripped with it: its strings become the marker, numbers stay, and the notes go."""
    from app.research.retention import VIDEO_TEXT_NOT_KEPT

    video = _video([VIEWER_WORDS])
    page = web_source("https://web.example/a")
    result = {
        "sources": [video.model_dump(mode="json"), page.model_dump(mode="json")],
        "citations": [
            {"claim_id": REDDIT_CLAIM, "source_id": video.id, "quote": VIEWER_WORDS},
            {"claim_id": OTHER_REDDIT_CLAIM, "source_id": page.id, "quote": "A quote from a web page."},
        ],
        "products": [
            {
                "values": [
                    {
                        "product_id": "prd_nova_phone",
                        "criterion_key": "ram_gb",
                        "value": "6GB ram variant cracked",
                        "supporting_claim_ids": [REDDIT_CLAIM],
                    },
                    {
                        "product_id": "prd_nova_phone",
                        "criterion_key": "storage_gb",
                        "value": "256 GB UFS",
                        "supporting_claim_ids": [OTHER_REDDIT_CLAIM],
                    },
                ]
            }
        ],
        "decision": {
            "ranked": [{"product_id": "prd_nova_phone", "rule_notes": ['It meets "8 GB RAM" in its 6GB ram version']}],
            "checked_values": [
                {"product_id": "prd_nova_phone", "attribute": "ram_gb", "values": ["6GB ram variant cracked", 8.0]},
                {"product_id": "prd_nova_phone", "attribute": "storage_gb", "values": ["256 GB UFS"]},
            ],
        },
    }
    saved = without_reddit_text(result)
    assert "cracked" not in json.dumps(saved)
    ram, storage = saved["decision"]["checked_values"]
    assert ram["values"] == [VIDEO_TEXT_NOT_KEPT, 8.0]
    assert storage["values"] == ["256 GB UFS"]  # from a web page: kept
    assert saved["decision"]["ranked"][0]["rule_notes"] == []


def test_what_the_filter_read_is_kept_when_nothing_was_replaced() -> None:
    page = web_source("https://web.example/a")
    decision = {
        "ranked": [{"product_id": "prd_nova_phone", "rule_notes": ['It meets "8 GB RAM" in its 8 GB version']}],
        "checked_values": [{"product_id": "prd_nova_phone", "attribute": "ram_gb", "values": ["8 GB LPDDR5"]}],
    }
    result = {
        "sources": [page.model_dump(mode="json")],
        "citations": [{"claim_id": REDDIT_CLAIM, "source_id": page.id, "quote": "A quote from a web page."}],
        "products": [
            {
                "values": [
                    {
                        "product_id": "prd_nova_phone",
                        "criterion_key": "ram_gb",
                        "value": "8 GB LPDDR5",
                        "supporting_claim_ids": [REDDIT_CLAIM],
                    }
                ]
            }
        ],
        "decision": decision,
    }
    assert without_reddit_text(result)["decision"] == decision


# --- a filter reason that quotes a video's viewers (S5-2, D-53, D-70) -----------------------------------------------

VIEWER_RAM = "8 GB, and it cracked, says a viewer"
VIEWER_WIFI = "Wi-Fi 6, a viewer says, and it drops"


def _reasons_decide_writes(product_id: str) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """The reasons decide's own rule checks write for values made of a video's viewers' words: a fail (RAM) and a
    can't tell (Wi-Fi)."""
    from app.contracts import HardRule
    from app.decide.rules import check_rule
    from tests.unit.decide.build import known

    ram = HardRule(attribute="ram_gb", operator=">=", value=16.0, unit="GB", source_text="at least 16 GB RAM")
    wifi = HardRule(attribute="wifi", operator="==", value="Wi-Fi 7", source_text="Wi-Fi 7")
    fail = check_rule(ram, known(product_id, "ram_gb", value=VIEWER_RAM))
    unsure = check_rule(wifi, known(product_id, "wifi", value=VIEWER_WIFI))
    assert fail.verdict == "fail" and VIEWER_RAM in fail.reason  # what reached a saved row before S5-2
    assert unsure.verdict == "unknown" and VIEWER_WIFI in unsure.reason
    return [fail.reason], [unsure.reason], [r.model_dump(mode="json") for r in (ram, wifi)]


def test_a_filter_reason_quoting_a_videos_viewers_is_saved_as_the_plain_reason_from_its_rule() -> None:
    video, page = _video([VIEWER_WORDS]), web_source("https://web.example/a")
    failed, unsure, rules = _reasons_decide_writes("prd_nova_phone")
    budget = "₹84,990 is above your ₹70,000 budget"
    result = {
        "request": {"rubric": {"hard_rules": rules}},
        "sources": [video.model_dump(mode="json"), page.model_dump(mode="json")],
        "citations": [
            {"claim_id": REDDIT_CLAIM, "source_id": video.id, "quote": VIEWER_WORDS},
            {"claim_id": OTHER_REDDIT_CLAIM, "source_id": page.id, "quote": "A quote from a web page."},
        ],
        "products": [
            {
                "values": [
                    {
                        "product_id": "prd_nova_phone",
                        "criterion_key": "wifi",
                        "value": VIEWER_WIFI,
                        "supporting_claim_ids": [REDDIT_CLAIM],
                    },
                    {
                        "product_id": "prd_nova_phone",
                        "criterion_key": "ram_gb",
                        "value": VIEWER_RAM,
                        "supporting_claim_ids": [REDDIT_CLAIM],
                    },
                    {
                        "product_id": "prd_orion",
                        "criterion_key": "wifi",
                        "value": "Wi-Fi 6E",
                        "supporting_claim_ids": [OTHER_REDDIT_CLAIM],
                    },
                ]
            }
        ],
        "decision": {
            "filtered": [
                {
                    "product_id": "prd_nova_phone",
                    "group": "filtered_out",
                    "reasons": [*failed, budget],
                    "rule_attribute": "ram_gb",
                },
                {"product_id": "prd_nova_phone", "group": "cant_tell", "reasons": unsure, "rule_attribute": "wifi"},
                {
                    "product_id": "prd_orion",
                    "group": "filtered_out",
                    "reasons": [WEB_PAGE_REASON],
                    "rule_attribute": "wifi",
                },
            ]
        },
    }
    saved = without_reddit_text(result)
    text = json.dumps(saved)
    assert VIEWER_WIFI not in text and VIEWER_RAM not in text and VIEWER_WORDS not in text
    fail, cant_tell, other = saved["decision"]["filtered"]
    assert fail["reasons"] == [PLAIN_FAIL, budget]  # the budget's reason holds no one's words: it stays
    assert cant_tell["reasons"] == [PLAIN_UNSURE]
    assert other["reasons"] == [WEB_PAGE_REASON]  # from a web page: kept word for word


WEB_PAGE_REASON = 'It fails "Wi-Fi 7": it has Wi-Fi 6E'
PLAIN_FAIL = 'It fails "at least 16 GB RAM"'
PLAIN_UNSURE = 'We couldn\'t check "Wi-Fi 7" from its sources'


def _strings(node: Any, path: str = "") -> list[tuple[str, str]]:
    """Every string in a saved row, with where it is: one field at a time."""
    if isinstance(node, str):
        return [(path, node)]
    if isinstance(node, dict):
        return [found for key, value in node.items() for found in _strings(value, f"{path}.{key}" if path else key)]
    if isinstance(node, list):
        return [found for i, value in enumerate(node) for found in _strings(value, f"{path}[{i}]")]
    return []


def test_a_saved_row_with_reddit_and_youtube_sources_keeps_no_comment_words_in_any_field() -> None:
    """D-53 and D-70, field by field: Reddit's words and a video's viewers' words, planted everywhere a search can put
    them (the sources, their comments, quotes, values, their other sides, what the filter read, rule notes and filter
    reasons), reach no field of the row the database is handed."""
    planted = ex.search_result().model_dump(mode="json")
    nova = planted["decision"]["ranked"][0]["product_id"]
    thread_source = _reddit_thread()
    video = _video([VIEWER_WORDS])
    failed, unsure, rules = _reasons_decide_writes(nova)
    planted["request"]["rubric"]["hard_rules"] = rules
    planted["sources"] += [s.model_dump(mode="json") for s in (thread_source, video)]
    video_claim, reddit_claim = ("clm_" + c * 16 for c in "de")
    planted["citations"] += [
        {"claim_id": video_claim, "source_id": video.id, "quote": VIEWER_WORDS},
        {"claim_id": reddit_claim, "source_id": thread_source.id, "quote": SECRET_COMMENT},
    ]
    values = planted["products"][0]["values"]
    base = {k: v for k, v in values[0].items() if k not in ("criterion_key", "value", "score")}
    values += [
        {
            **base,
            "criterion_key": "wifi",
            "state": "disputed",
            "score": None,
            "value": VIEWER_WIFI,
            "supporting_claim_ids": [video_claim],
            "conflicting_claim_ids": [reddit_claim],
            "alternatives": [{"value": SECRET_BODY, "unit": "words", "claim_ids": [reddit_claim]}],
        },
        {
            **base,
            "criterion_key": "ram_gb",
            "state": "known",
            "score": None,
            "value": VIEWER_RAM,
            "supporting_claim_ids": [video_claim],
            "conflicting_claim_ids": [],
            "alternatives": [],
        },
    ]
    decision = planted["decision"]
    decision["checked_values"] += [
        {
            "product_id": nova,
            "attribute": "wifi",
            "state": "disputed",
            "values": [VIEWER_WIFI, SECRET_BODY],
            "unit": None,
            "any_version": False,
            "from_names": 0,
        },
    ]
    decision["ranked"][0]["rule_notes"] = [f'It meets "at least 16 GB RAM" in its {VIEWER_RAM} version']
    # The two held products: one filtered out (a viewer's RAM words fail the rule), one can't tell (Wi-Fi words).
    out, unsure_held = decision["filtered"]
    assert (out["group"], unsure_held["group"]) == ("filtered_out", "cant_tell")
    kept_out, kept_unsure = list(out["reasons"]), list(unsure_held["reasons"])
    by_id = {p["product"]["id"]: p for p in planted["products"]}
    for held_id, key, words in (
        (out["product_id"], "ram_gb", VIEWER_RAM),
        (unsure_held["product_id"], "wifi", VIEWER_WIFI),
    ):
        by_id[held_id]["values"].append(
            {
                **base,
                "product_id": held_id,
                "criterion_key": key,
                "state": "known",
                "score": None,
                "value": words,
                "supporting_claim_ids": [video_claim],
                "conflicting_claim_ids": [],
                "alternatives": [],
            }
        )
    out["reasons"] = [*kept_out, *failed]
    unsure_held["reasons"] = [*kept_unsure, *unsure]
    result = SearchResult.model_validate(planted)  # a real result's shape, or this proves nothing
    store = InMemoryRequestStore()
    assert DatabaseResultStore(store, time_limit_s=1).save(result)
    row = json.loads(store.searches[0].result)
    words = (SECRET_TITLE, SECRET_BODY, SECRET_COMMENT, VIEWER_WORDS, VIEWER_WIFI, VIEWER_RAM[:80])
    leaks = [(path, word) for path, text in _strings(row) for word in words if word in text]
    assert leaks == []
    held = {h["product_id"]: h["reasons"] for h in row["decision"]["filtered"]}
    assert held[out["product_id"]] == [*kept_out, PLAIN_FAIL]  # the budget's reason stays: no one's words
    assert held[unsure_held["product_id"]] == [*kept_unsure, PLAIN_UNSURE]


# --- which saved reasons are rewritten: matched by the rule or attribute they are about (S5-2) -----------------------

HELD = "prd_vela_phone"
VIDEO_CLAIM, PAGE_CLAIM = ("clm_" + c * 24 for c in "fg")


def _rule(attribute: str, operator: str, value: Any, said: str, **extra: Any) -> Any:
    from app.contracts import HardRule

    return HardRule(attribute=attribute, operator=operator, value=value, source_text=said, **extra)


def _saved_reasons(values: list[dict[str, Any]], reasons: list[str], rules: list[Any], group: str) -> list[str]:
    """One held product's reasons as saved, its values cited from a video with viewers' comments or a web page."""
    video, page = _video([VIEWER_WORDS]), web_source("https://web.example/b")
    result = {
        "request": {"rubric": {"hard_rules": [r.model_dump(mode="json") for r in rules]}},
        "sources": [video.model_dump(mode="json"), page.model_dump(mode="json")],
        "citations": [
            {"claim_id": VIDEO_CLAIM, "source_id": video.id, "quote": VIEWER_WORDS},
            {"claim_id": PAGE_CLAIM, "source_id": page.id, "quote": "A quote from a web page."},
        ],
        "products": [{"values": [{"product_id": HELD, **v} for v in values]}],
        "decision": {"filtered": [{"product_id": HELD, "group": group, "reasons": reasons, "rule_attribute": None}]},
    }
    saved = without_reddit_text(result)
    assert VIEWER_WORDS not in json.dumps(saved)
    reasons_saved: list[str] = saved["decision"]["filtered"][0]["reasons"]
    return reasons_saved


def test_reasons_about_other_rules_or_the_budget_stay_though_they_hold_the_same_short_words() -> None:
    """A viewer's Wi-Fi value "6" is replaced. "6" also stands in a budget and in another rule's reason: they stay."""
    from app.decide.rules import check_rule
    from tests.unit.decide.build import known

    wifi = _rule("wifi", "==", "Wi-Fi 7", "Wi-Fi 7")
    battery = _rule("battery_hours", ">=", 6.0, "at least 6 hours of battery")
    about_wifi = check_rule(wifi, known(HELD, "wifi", value="6")).reason
    about_battery = check_rule(battery, known(HELD, "battery_hours", value=5.0)).reason
    budget = "₹60,000 is above your ₹56,000 budget"
    assert '"6"' in about_wifi and "6" in about_battery
    values = [
        {"criterion_key": "wifi", "value": "6", "supporting_claim_ids": [VIDEO_CLAIM]},
        {"criterion_key": "battery_hours", "value": 5.0, "supporting_claim_ids": [PAGE_CLAIM]},
    ]
    saved = _saved_reasons(values, [about_wifi, about_battery, budget], [wifi, battery], "filtered_out")
    assert saved == ['We couldn\'t check "Wi-Fi 7" from its sources', about_battery, budget]


def test_sources_disagreeing_on_an_attribute_by_name_give_its_rules_plain_reason() -> None:
    from app.decide.rules import check_rule
    from tests.unit.decide.build import disputed

    wifi = _rule("wifi", "==", "Wi-Fi 7", "Wi-Fi 7")
    reason = check_rule(wifi, disputed(HELD, "wifi", value=VIEWER_WIFI)).reason
    assert reason.startswith("Sources disagree on its wifi: one says ") and VIEWER_WIFI in reason
    values = [{"criterion_key": "wifi", "value": VIEWER_WIFI, "supporting_claim_ids": [VIDEO_CLAIM]}]
    assert _saved_reasons(values, [reason], [wifi], "cant_tell") == [PLAIN_UNSURE]


def test_sources_disagreeing_with_no_attribute_named_are_matched_by_the_side_they_list() -> None:
    """ "Sources disagree: Wi-Fi 6E or <a viewer's words>": the web page's side stays in the values, the reason goes."""
    from app.decide.rules import check_rule
    from tests.unit.decide.build import disputed

    wifi = _rule("wifi", "==", "Wi-Fi 7", "Wi-Fi 7")
    reason = check_rule(wifi, disputed(HELD, "wifi", value="Wi-Fi 6E", others=[(VIEWER_WIFI, None)])).reason
    assert reason == f"Sources disagree: Wi-Fi 6E or {VIEWER_WIFI}"
    values = [
        {
            "criterion_key": "wifi",
            "value": "Wi-Fi 6E",
            "supporting_claim_ids": [PAGE_CLAIM],
            "alternatives": [{"value": VIEWER_WIFI, "unit": None, "claim_ids": [VIDEO_CLAIM]}],
        }
    ]
    assert _saved_reasons(values, [reason], [wifi], "cant_tell") == [PLAIN_UNSURE]


def test_a_side_whose_unit_was_dropped_does_not_come_back_through_a_reason() -> None:
    """A video's side "12 GB" keeps its number in the values and loses its unit; "8 GB or 12 GB" would restore it."""
    from app.decide.rules import check_rule
    from tests.unit.decide.build import disputed

    ram = _rule("ram_gb", ">=", 10.0, "at least 10 GB RAM", unit="GB")
    reason = check_rule(ram, disputed(HELD, "ram_gb", value=8, others=[(12, "GB")])).reason
    assert reason == "Sources disagree: 8 GB or 12 GB"
    values = [
        {
            "criterion_key": "ram_gb",
            "value": 8,
            "supporting_claim_ids": [PAGE_CLAIM],
            "alternatives": [{"value": 12, "unit": "GB", "claim_ids": [VIDEO_CLAIM]}],
        }
    ]
    saved = _saved_reasons(values, [reason], [ram], "cant_tell")
    assert saved == ['We couldn\'t check "at least 10 GB RAM" from its sources']


def test_only_active_rules_name_the_plain_reason() -> None:
    """Decide checks active rules only. With one active rule on Wi-Fi, its words are the plain reason."""
    from app.decide.rules import check_rule
    from tests.unit.decide.build import disputed

    wifi = _rule("wifi", "==", "Wi-Fi 7", "Wi-Fi 7")
    dropped = _rule("wifi", "==", "Wi-Fi 6E", "Wi-Fi 6E is fine too", active=False)
    reason = check_rule(wifi, disputed(HELD, "wifi", value=VIEWER_WIFI)).reason
    values = [{"criterion_key": "wifi", "value": VIEWER_WIFI, "supporting_claim_ids": [VIDEO_CLAIM]}]
    assert _saved_reasons(values, [reason], [wifi, dropped], "cant_tell") == [PLAIN_UNSURE]
    both = _rule("wifi", "==", "Wi-Fi 6E", "Wi-Fi 6E is fine too")
    plain = "We couldn't check its wifi from its sources"  # two active rules: the attribute, never a guess
    assert _saved_reasons(values, [reason], [wifi, both], "cant_tell") == [plain]


def test_any_other_reason_holding_the_replaced_words_names_no_rule() -> None:
    reason = f"A made-up reason quoting {VIEWER_WIFI}"
    values = [{"criterion_key": "wifi", "value": VIEWER_WIFI, "supporting_claim_ids": [VIDEO_CLAIM]}]
    assert _saved_reasons(values, [reason], [], "cant_tell") == ["We couldn't check one of your must-haves"]
    failing = f"It fails a made-up check: {VIEWER_WIFI}"
    assert _saved_reasons(values, [failing], [], "filtered_out") == ["It fails one of your must-haves"]


def test_rewritten_reasons_never_grow_the_list() -> None:
    """One reason becomes one plain reason, and the same plain reason twice is kept once: at most 10, at least 1."""
    from app.decide.rules import check_rule
    from tests.unit.decide.build import disputed, known

    wifi = _rule("wifi", "==", "Wi-Fi 7", "Wi-Fi 7")
    reasons = [
        check_rule(wifi, known(HELD, "wifi", value=VIEWER_WIFI)).reason,
        check_rule(wifi, disputed(HELD, "wifi", value=VIEWER_WIFI)).reason,
        *(f"A made-up reason {n}" for n in range(8)),
    ]
    values = [{"criterion_key": "wifi", "value": VIEWER_WIFI, "supporting_claim_ids": [VIDEO_CLAIM]}]
    saved = _saved_reasons(values, reasons, [wifi], "cant_tell")
    assert saved == [PLAIN_UNSURE, *reasons[2:]]


def test_a_tier_products_reasons_are_saved_as_a_held_ones_are() -> None:
    """US-31, D-103: a product held only by a rule decide couldn't check is ranked in the unchecked tier, with "can't
    tell"'s own reasons. A reason that quotes a video viewer's words becomes the same plain reason as a held one's, and
    its explanation, which repeats the reasons, says them again from the plain ones."""
    from app.decide.rules import check_rule
    from app.explain.templates import unchecked_sentence
    from tests.unit.decide.build import disputed

    wifi = _rule("wifi", "==", "Wi-Fi 7", "Wi-Fi 7")
    reason = check_rule(wifi, disputed(HELD, "wifi", value=VIEWER_WIFI)).reason
    video, page = _video([VIEWER_WORDS]), web_source("https://web.example/c")
    tiered = {"product_id": HELD, "unchecked": ["wifi"], "unchecked_reasons": [reason, "We couldn't find its price"]}
    result = {
        "request": {"rubric": {"hard_rules": [wifi.model_dump(mode="json")]}},
        "sources": [video.model_dump(mode="json"), page.model_dump(mode="json")],
        "citations": [{"claim_id": VIDEO_CLAIM, "source_id": video.id, "quote": VIEWER_WORDS}],
        "products": [{"values": [{"product_id": HELD, "criterion_key": "wifi", "value": VIEWER_WIFI,
                                  "supporting_claim_ids": [VIDEO_CLAIM]}]}],
        "decision": {"ranked": [tiered, {"product_id": "prd_orion", "unchecked_reasons": []}]},
        "explanations": [
            {"product_id": HELD, "sentences": [{"text": "It ranks #2 with a score of 70 out of 100."},
                                               {"text": unchecked_sentence(tiered["unchecked_reasons"])}]},
            {"product_id": "prd_orion", "sentences": [{"text": "It ranks #3 with a score of 60 out of 100."}]},
            "not an explanation",
        ],
    }  # fmt: skip
    saved = without_reddit_text(result)
    assert VIEWER_WIFI not in json.dumps(saved)
    held = saved["explanations"][0]["sentences"]
    assert held[0]["text"] == "It ranks #2 with a score of 70 out of 100."
    assert held[1]["text"] == unchecked_sentence([PLAIN_UNSURE, "We couldn't find its price"])
    assert saved["explanations"][1:] == result["explanations"][1:]
    assert saved["decision"]["ranked"][0]["unchecked_reasons"] == [PLAIN_UNSURE, "We couldn't find its price"]
    assert saved["decision"]["ranked"][1]["unchecked_reasons"] == []
