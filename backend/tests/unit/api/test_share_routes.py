"""US-37 (D-110): a read-only share link for a saved search.

POST /api/me/searches/{id}/share makes a link to one of the owner's saved searches, DELETE turns it off, and
GET /api/share/{token} opens it with no sign-in. Only the token's hash is stored. Another user can't make or turn off a
link to my search; an unknown, turned-off or expired link answers 404; and a shared answer holds the products, evidence
and sources only: nothing the shopper typed or answered, no user id and no session. Reddit's words stay the marker.

No database and no network: the in-memory store and locally signed tokens, as tests/unit/api/test_account_routes.py.
tests/integration/test_shares_in_postgres.py runs the same routes on a real Postgres.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.api.account import NOT_FOUND, SIGN_IN_AGAIN, get_account_store
from app.api.share import (
    CANT_SHARE,
    OTHER_MUST_HAVE,
    OTHER_MUST_HAVE_REASON,
    REDACTED_PATH,
    SHARE_NOT_FOUND,
    SHARE_UNAVAILABLE,
    SIGN_IN_TO_SHARE,
    RedactShareTokens,
    _spec_keys,
    get_clock,
    hide_share_tokens,
    new_token,
    share_of,
    token_hash,
    unchecked_reason,
)
from app.contracts import SHARE_DAYS, SearchResult, SharedResult, ShareLink
from app.contracts import examples as ex
from app.db import NullAccountStore, search_row
from app.db.store import StoredSearch
from app.research.retention import REDDIT_TEXT_NOT_KEPT
from tests.fakes.auth import bearer
from tests.unit.api.test_account_routes import SIGNER, World

A = uuid.UUID("a0000000-0000-4000-8000-00000000000a")
B = uuid.UUID("b0000000-0000-4000-8000-00000000000b")
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
PATH = re.compile(r"^/shared/([A-Za-z0-9_-]{22})$")


class Shares(World):
    """The account routes' world with a clock this test moves."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__(monkeypatch)
        self.now = NOW
        self.app.dependency_overrides[get_clock] = lambda: lambda: self.now

    def share(self, search_id: uuid.UUID | str, user: uuid.UUID | None = A) -> Any:
        headers = bearer(SIGNER.token(user)) if user else {}
        return self.client.post(f"/api/me/searches/{search_id}/share", headers=headers)

    def unshare(self, search_id: uuid.UUID | str, user: uuid.UUID | None = A) -> Any:
        headers = bearer(SIGNER.token(user)) if user else {}
        return self.client.delete(f"/api/me/searches/{search_id}/share", headers=headers)

    def token(self, search_id: uuid.UUID) -> str:
        made = self.share(search_id)
        assert made.status_code == 201, made.text
        found = PATH.fullmatch(ShareLink.model_validate(made.json()).path)
        assert found is not None
        return found.group(1)

    def open(self, token: str, **headers: str) -> Any:
        return self.client.get(f"/api/share/{token}", headers=headers)


@pytest.fixture
def shares(monkeypatch: pytest.MonkeyPatch) -> Iterator[Shares]:
    built = Shares(monkeypatch)
    yield built
    built.close()


# --- making a link ------------------------------------------------------------------------------------------------


def test_the_owner_gets_a_random_128_bit_link_and_only_its_hash_is_stored(shares: Shares) -> None:
    mine = shares.save(A)
    made = shares.share(mine)
    assert made.status_code == 201 and made.headers["Cache-Control"] == "no-store"
    link = ShareLink.model_validate(made.json())
    found = PATH.fullmatch(link.path)
    assert found is not None
    token = found.group(1)
    assert link.created_at == NOW and link.expires_at == NOW + timedelta(days=SHARE_DAYS)
    stored = shares.store.shares[mine]
    assert stored.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert (stored.created_at, stored.expires_at) == (link.created_at, link.expires_at)
    # The token itself is kept nowhere: not with the link, not in the saved row.
    assert token not in repr(shares.store.shares) and token not in repr(shares.store.saved)


def test_tokens_are_22_url_safe_characters_and_never_repeat() -> None:
    made = {new_token() for _ in range(200)}
    assert len(made) == 200
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{22}", t) for t in made)  # 16 random bytes: 128 bits
    assert token_hash("abc") == hashlib.sha256(b"abc").hexdigest()


def test_a_new_link_turns_the_old_one_off(shares: Shares) -> None:
    mine = shares.save(A)
    first = shares.token(mine)
    second = shares.token(mine)
    assert first != second
    assert shares.open(first).status_code == 404
    assert shares.open(second).status_code == 200


def test_another_user_cant_make_or_turn_off_a_link_to_my_search(shares: Shares) -> None:
    mine = shares.save(A)
    token = shares.token(mine)
    for search_id in (mine, shares.save(None), uuid.uuid4(), "not-a-uuid"):
        made = shares.share(search_id, B)
        assert made.status_code == 404 and made.json() == {"detail": NOT_FOUND}, search_id  # never 403
        gone = shares.unshare(search_id, B)
        assert gone.status_code == 404 and gone.json() == {"detail": NOT_FOUND}, search_id
    assert shares.store.shares[mine].token_hash == token_hash(token)  # left as it was
    assert shares.open(token).status_code == 200


def test_making_or_turning_off_a_link_needs_a_signed_in_owner(shares: Shares) -> None:
    mine = shares.save(A)
    for answer in (shares.share(mine, None), shares.unshare(mine, None)):
        assert answer.status_code == 401 and answer.json() == {"detail": SIGN_IN_TO_SHARE}
    stale = bearer(SIGNER.token(A, exp=int(time.time()) - 600, iat=int(time.time()) - 4200))
    for method in ("post", "delete"):
        answer = getattr(shares.client, method)(f"/api/me/searches/{mine}/share", headers=stale)
        assert answer.status_code == 401 and answer.json() == {"detail": SIGN_IN_AGAIN}
    assert shares.store.shares == {}


# --- opening a link -----------------------------------------------------------------------------------------------


def test_anyone_opens_a_link_signed_out_and_sees_the_same_results(shares: Shares) -> None:
    mine = shares.save(A)
    token = shares.token(mine)
    opened = shares.open(token)  # no token: nobody is signed in
    assert opened.status_code == 200, opened.text
    assert opened.headers["Cache-Control"] == "no-store"
    assert opened.headers["X-Robots-Tag"] == "noindex" and opened.headers["Referrer-Policy"] == "no-referrer"
    shared = SharedResult.model_validate(opened.json())
    saved = ex.search_result()
    assert [r.product_id for r in shared.ranked] == [r.product_id for r in saved.decision.ranked]  # type: ignore[union-attr]
    assert [r.score for r in shared.ranked] == [r.score for r in saved.decision.ranked]  # type: ignore[union-attr]
    assert [r.confidence for r in shared.ranked] == [r.confidence for r in saved.decision.ranked]  # type: ignore[union-attr]
    assert shared.coverage_note == saved.coverage_note and shared.category == "laptop"
    assert shared.criteria == [w.key for w in saved.request.rubric.weights]
    assert shared.expires_at == NOW + timedelta(days=SHARE_DAYS)
    assert shared.citations and shared.sources  # the evidence and where it came from
    # Someone else signed in sees just the same: the link is read-only and asks nobody who they are.
    assert shares.open(token, **bearer(SIGNER.token(B))).json() == opened.json()


def test_a_shared_answer_holds_nothing_private(shares: Shares) -> None:
    mine = shares.save(A)
    body = shares.open(shares.token(mine)).json()
    keys: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            keys.update(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(body)
    private = {
        "request", "raw_query", "rubric", "session_id", "user_id", "search_id", "hard_rules", "budget", "exclusions",
        "explanations", "decision", "filtered", "reasons", "rule_notes", "relaxation_hint", "checked_values",
        "text", "comments", "author_hash", "listing_title", "over_budget", "stage_reports",
    }  # fmt: skip
    assert keys.isdisjoint(private), keys & private
    assert all("community" not in p for p in body["products"])  # no community notes; a source keeps its subreddit
    text = json.dumps(body, ensure_ascii=False)
    rubric = ex.rubric()
    words = [
        ex.QUERY, ex.SESSION_ID, ex.SEARCH_ID, str(A), str(mine),
        *(rule.source_text for rule in rubric.hard_rules),
        *(exclusion.value for exclusion in rubric.exclusions),
        "70,000", "70000",
    ]  # fmt: skip
    for word in words:
        assert word not in text, word
    held = {f.product_id for f in ex.search_result().decision.filtered}  # type: ignore[union-attr]
    assert not any(product_id in text for product_id in held)  # what was held back, and why, isn't shown


def test_reddit_text_stays_the_marker_even_from_a_row_saved_with_it(shares: Shares) -> None:
    raw = ex.search_result()  # never stripped: as if a field had been saved before the strip knew it
    reddit = next(s for s in raw.sources if s.type.value == "reddit")
    quotes = [c.quote for c in raw.citations if c.source_id == reddit.id and c.quote]
    assert quotes
    mine = shares.save(A, result=raw.model_dump(mode="json"))
    body = shares.open(shares.token(mine)).json()
    text = json.dumps(body, ensure_ascii=False)
    assert reddit.text not in text
    for quote in quotes:
        assert quote not in text
    shared = SharedResult.model_validate(body)
    [source] = [s for s in shared.sources if s.id == reddit.id]
    assert source.title == REDDIT_TEXT_NOT_KEPT
    assert all(c.quote is None for c in shared.citations if c.source_id == reddit.id)


def test_a_promotional_label_is_shared_signed_out_with_the_quote_withheld(shares: Shares) -> None:
    """S6-25: a saved Reddit claim keeps its label and reason in a shared result, though its words never do (D-53)."""
    raw = ex.search_result().model_dump(mode="json")  # saved with the words, so the way out strips them too
    flagged = "clm_46feb890769b8225"  # a made-up Reddit comment beside the maker's page on a disputed value
    for citation in raw["citations"]:
        if citation["claim_id"] == flagged:
            citation.update(promotional=True, promotional_reason="links")
    mine = shares.save(A, result=raw)
    shared = SharedResult.model_validate(shares.open(shares.token(mine)).json())  # nobody signed in
    labelled = [(c.claim_id, c.promotional_reason, c.quote) for c in shared.citations if c.promotional]
    assert labelled == [(flagged, "links", None)]
    assert all(c.promotional_reason is None for c in shared.citations if c.claim_id != flagged)


@pytest.mark.parametrize(
    "token",
    ["A" * 22, "short", "A" * 23, "a" * 21 + "!", "%20" * 8],
    ids=["unknown", "short", "long", "bad-character", "spaces"],
)
def test_an_unknown_or_malformed_link_answers_404(shares: Shares, token: str) -> None:
    shares.token(shares.save(A))
    opened = shares.open(token)
    assert opened.status_code == 404 and opened.json() == {"detail": SHARE_NOT_FOUND}


def test_a_malformed_link_never_asks_the_database(shares: Shares) -> None:
    shares.store.fail = True  # a down database would answer 503, so a 404 here was decided before asking it
    assert shares.open("not-a-token").status_code == 404


def test_a_turned_off_link_answers_404_and_turning_off_twice_is_fine(shares: Shares) -> None:
    mine = shares.save(A)
    token = shares.token(mine)
    assert shares.unshare(mine).status_code == 204
    assert shares.open(token).status_code == 404
    assert shares.unshare(mine).status_code == 204  # no link left: still the owner's search
    assert shares.unshare(shares.save(A)).status_code == 204  # never shared at all
    assert mine not in shares.store.shares


def test_a_link_works_for_30_days_then_answers_404(shares: Shares) -> None:
    token = shares.token(shares.save(A))
    shares.now = NOW + timedelta(days=SHARE_DAYS) - timedelta(seconds=1)
    assert shares.open(token).status_code == 200
    shares.now = NOW + timedelta(days=SHARE_DAYS)
    expired = shares.open(token)
    assert expired.status_code == 404 and expired.json() == {"detail": SHARE_NOT_FOUND}


def test_a_saved_row_that_isnt_a_result_answers_404_and_logs_no_text(
    shares: Shares, caplog: pytest.LogCaptureFixture
) -> None:
    mine = shares.save(A)
    token = shares.token(mine)  # shared while it could be shown; then its row stops reading as a result
    broken = ex.search_result().model_dump(mode="json")
    broken["finished_at"] = "2020-01-01T00:00:00Z"  # before it started: not a valid result
    [i] = [n for n, stored in enumerate(shares.store.saved) if stored.id == mine]
    row = search_row(ex.SESSION_ID, ex.rubric().model_dump(mode="json"), broken, A)
    shares.store.saved[i] = StoredSearch(row, id=mine)
    with caplog.at_level(logging.WARNING, logger="app.api.share"):
        opened = shares.open(token)
    assert opened.status_code == 404 and opened.json() == {"detail": SHARE_NOT_FOUND}
    assert caplog.messages == ["a shared search could not be read back as a result"]
    assert token not in caplog.text and ex.QUERY not in caplog.text


# --- the database is off or down (D-28) ---------------------------------------------------------------------------


@pytest.mark.parametrize("down", ["off", "down"])
def test_without_a_database_every_share_route_answers_503(shares: Shares, down: str) -> None:
    mine = shares.save(A)
    token = shares.token(mine)
    if down == "off":
        shares.app.dependency_overrides[get_account_store] = NullAccountStore
    else:
        shares.store.fail = True
    for answer in (shares.share(mine), shares.unshare(mine)):
        assert answer.status_code == 503 and answer.json()["detail"].startswith("Your account can't be reached")
    opened = shares.open(token)
    assert opened.status_code == 503 and opened.json() == {"detail": SHARE_UNAVAILABLE}


# --- what a link shows (share_of) ---------------------------------------------------------------------------------


def test_only_shown_products_and_the_searchs_own_criteria_are_shared() -> None:
    result = ex.search_result()
    shared = share_of(result, NOW)
    shown = [r.product_id for r in result.decision.ranked]  # type: ignore[union-attr]
    assert [p.product.id for p in shared.products] == shown
    keys = {*shared.criteria, "price_inr"}
    assert all(v.criterion_key in keys for p in shared.products for v in p.values)
    assert all(set(p.model_fields_set) <= {"product", "values"} for p in shared.products)
    assert {o.product_id for o in shared.offers} <= set(shown) and set(shared.no_offer) <= set(shown)
    assert {s.id for s in shared.sources} == {c.source_id for c in shared.citations}


def test_nothing_decided_and_no_prices_shares_an_empty_list() -> None:
    result = ex.search_result()
    bare = SearchResult.model_validate({**result.model_dump(), "decision": None, "commerce": None, "citations": []})
    shared = share_of(bare, NOW)
    assert (shared.products, shared.ranked, shared.offers, shared.no_offer) == ([], [], [], {})
    assert (shared.sources, shared.citations) == ([], [])


def _tiered(*attributes: str) -> SearchResult:
    result = ex.search_result()
    decision = ex.decision_with_unchecked_tier().model_dump()
    tier = next(r for r in decision["ranked"] if r["unchecked"])
    tier["unchecked"] = list(attributes)
    tier["unchecked_reasons"] = [f"We couldn't check {a}" for a in attributes]
    return SearchResult.model_validate({**result.model_dump(), "decision": decision})


def test_the_unchecked_tier_is_shared_in_words_that_name_no_must_have() -> None:
    result = ex.search_result()
    shared = share_of(_tiered("price_inr", "weight", "battery_life"), NOW)
    [tier] = [r for r in shared.ranked if r.unchecked]
    assert tier.label is None
    assert tier.unchecked == ["price_inr", "weight", "battery_life"]  # a price, a known spec, a criterion
    assert tier.unchecked_reasons == [unchecked_reason(a) for a in tier.unchecked]
    text = shared.model_dump_json()
    for rule in result.request.rubric.hard_rules:
        assert rule.source_text not in text
    assert unchecked_reason("price_inr") == "We couldn't find its price"
    assert unchecked_reason("ram_gb") == "We couldn't check its RAM"


def test_a_source_id_given_twice_is_shared_once() -> None:
    result = ex.search_result()
    first = result.sources[1]
    twice = SearchResult.model_validate(
        {**result.model_dump(), "sources": [s.model_dump() for s in (*result.sources, first)]}
    )
    shared = share_of(twice, NOW)
    assert [s.id for s in shared.sources].count(first.id) == 1


def test_the_routes_own_clock_is_now_in_utc() -> None:
    before = datetime.now(UTC)
    now = get_clock()()
    assert now.tzinfo is UTC and before <= now <= datetime.now(UTC)


def test_a_free_form_must_have_is_shared_as_one_plain_must_have_never_by_its_name() -> None:
    shared = share_of(_tiered("pacemaker_safe", "price_inr", "quiet_for_my_baby"), NOW)
    [tier] = [r for r in shared.ranked if r.unchecked]
    assert tier.unchecked == [OTHER_MUST_HAVE, "price_inr"]  # the two free-form ones become one
    assert tier.unchecked_reasons == [OTHER_MUST_HAVE_REASON, "We couldn't find its price"]
    text = shared.model_dump_json()
    for words in ("pacemaker", "quiet_for_my_baby", "baby"):
        assert words not in text


def test_an_unreadable_spec_list_names_no_attribute(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> dict[str, object]:
        raise ValueError("broken")

    _spec_keys.cache_clear()
    monkeypatch.setattr("app.api.share.load_criterion_units", broken)
    try:
        assert _spec_keys() == frozenset()
        [tier] = [r for r in share_of(_tiered("weight", "ram_gb"), NOW).ranked if r.unchecked]
        assert tier.unchecked == ["weight", OTHER_MUST_HAVE]  # weight is still one of the search's criteria
    finally:
        _spec_keys.cache_clear()


def test_a_saved_search_that_cant_be_shown_is_refused_and_never_shared(shares: Shares) -> None:
    broken = ex.search_result().model_dump(mode="json")
    broken["finished_at"] = "2020-01-01T00:00:00Z"  # before it started: not a valid result
    mine = shares.save(A, result=broken)
    refused = shares.share(mine)
    assert refused.status_code == 422 and refused.json() == {"detail": CANT_SHARE}
    assert shares.store.shares == {}


def test_a_search_gone_between_its_read_and_its_link_is_not_found_and_never_shared(
    shares: Shares, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleted by its owner in another tab after it was read back: the link's update finds no row to change."""
    mine = shares.save(A)
    monkeypatch.setattr(shares.store, "share_search", lambda *args: False)
    gone = shares.share(mine)
    assert gone.status_code == 404 and gone.json() == {"detail": NOT_FOUND}
    assert shares.store.shares == {}


def test_a_log_line_whose_message_is_not_text_still_has_its_token_hidden() -> None:
    """A record's message can be any object; the path in its arguments is hidden all the same."""
    token = new_token()

    class Message:
        def __str__(self) -> str:
            return "%s %s"

    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, Message(), ("GET", f"/api/share/{token}"), None
    )
    assert RedactShareTokens().filter(record) is True
    assert isinstance(record.msg, Message)  # left as it was
    assert record.getMessage() == f"GET {REDACTED_PATH}"


def _access_line(path: str) -> logging.LogRecord:
    """An access line as uvicorn writes it: the path is one of its arguments."""
    args = ("1.2.3.4:5", "GET", path, "1.1", 200)
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d', args, None)


def test_the_access_log_never_shows_a_links_token() -> None:
    token = new_token()
    record = _access_line(f"/api/share/{token}?x=1")
    assert RedactShareTokens().filter(record) is True
    assert token not in record.getMessage()
    assert f"{REDACTED_PATH}?x=1" in record.getMessage()
    plain = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, f"GET /api/share/{token}", None, None)
    RedactShareTokens().filter(plain)
    assert plain.getMessage() == f"GET {REDACTED_PATH}"
    other = _access_line("/api/me/searches")
    RedactShareTokens().filter(other)
    assert other.getMessage().endswith('"GET /api/me/searches HTTP/1.1" 200')


def test_the_app_installs_the_filter_on_uvicorns_access_log_once(
    shares: Shares, caplog: pytest.LogCaptureFixture
) -> None:
    access = logging.getLogger("uvicorn.access")
    hide_share_tokens()  # the app already did, as create_app does: still one
    assert sum(isinstance(f, RedactShareTokens) for f in access.filters) == 1
    token = new_token()
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        access.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", f"/api/share/{token}", "1.1", 404)
    assert token not in caplog.text and REDACTED_PATH in caplog.text
    own = logging.getLogger("test.share.own")
    hide_share_tokens(own)
    assert any(isinstance(f, RedactShareTokens) for f in own.filters)
