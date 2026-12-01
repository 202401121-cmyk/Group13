"""A read-only share link for a saved search (US-37, D-110).

- POST /api/me/searches/{search_id}/share: ShareLink, 201. Only the owner's search: another user's id, a guest's or a
  made-up one answers 404, never 403, as the saved search itself does. The link holds a random 128-bit token
  (secrets.token_urlsafe(16)); the row keeps only its sha256 hash, with when it was made and when it stops working (30
  days later). The token is in this answer and nowhere else, so it can't be read back: a new link replaces the old one.
- DELETE /api/me/searches/{search_id}/share: 204, and the link stops working at once. 404 as above.
- GET /api/share/{token}: SharedResult, with no sign-in. A token that is unknown, turned off or past its 30 days
  answers 404, all alike, so a link is never confirmed. The answer holds the shown products, their values, scores and
  confidence, the claims behind those values and their sources, the store prices and the coverage note: never what the
  shopper typed or answered, nothing remembered, no user id and no session (D-36). The saved row already holds no
  Reddit text (D-53, D-70); it is passed through the same strip again on the way out, so a row saved before a field was
  stripped can't show one either.

The database is optional (D-28): off, down, slow or skipped by the breaker, every route answers 503 as the saved-search
routes do, and searches still finish. This module never logs a token, its hash, a user id or a result's text, and the
server's access log shows a link's address as /api/share/<redacted> (RedactShareTokens, installed by create_app). The
frontend's own host still logs the page's address, /shared/<token>, in its request logs.
"""

from __future__ import annotations

import functools
import hashlib
import logging
import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import ValidationError

from app import db
from app.contracts import (
    SHARE_DAYS,
    SHARE_TOKEN_PATTERN,
    Offer,
    RankedProduct,
    SearchResult,
    SharedOffer,
    SharedProductSummary,
    SharedRankedProduct,
    SharedResult,
    SharedSource,
    ShareLink,
    Source,
)
from app.decide.rules import PRICE_KEY
from app.decide.units import attribute_words, load_criterion_units
from app.research.retention import without_reddit_text

from .account import _ERRORS, NOT_FOUND, Accounts, Asking, _account_errors, _signed_in

log = logging.getLogger(__name__)

SHARE_PATH = "/shared/"  # the frontend's page for a shared result: /shared/<token>
SIGN_IN_TO_SHARE = "Please sign in to share your saved searches."
SHARE_NOT_FOUND = "This shared link doesn't work. It may have been turned off, or it is more than 30 days old."
SHARE_UNAVAILABLE = "Shared results can't be opened right now. Please try again in a minute."
CANT_SHARE = "This saved search can't be shared: it was saved in a form we can no longer show. Run the search again."
# A must-have's attribute that is no spec or criterion we know may be the shopper's own words ("pacemaker_safe"): it is
# shared as this, never by its name.
OTHER_MUST_HAVE = "must_have"
OTHER_MUST_HAVE_REASON = "We couldn't check one of the must-haves"
REDACTED_PATH = "/api/share/<redacted>"
# A shared answer is never kept by a cache on the way, never indexed, and never sends its address on (US-37).
SHARED_HEADERS = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer"}

_TOKEN = re.compile(SHARE_TOKEN_PATTERN)
_SHARE_PATH_IN_LOGS = re.compile(r"/api/share/[^\s?\"/]+")

router = APIRouter(tags=["share"])


def _now() -> datetime:
    return datetime.now(UTC)


def get_clock() -> Callable[[], datetime]:
    """What time it is, for a link's 30 days. Tests override it."""
    return _now


Clock = Annotated[Callable[[], datetime], Depends(get_clock)]


def new_token() -> str:
    """128 random bits, as 22 URL-safe characters."""
    return secrets.token_urlsafe(16)


def token_hash(token: str) -> str:
    """What the row keeps instead of the token: its sha256, as 64 hex characters."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class RedactShareTokens(logging.Filter):
    """Keeps a link's token out of the server's access log: /api/share/<token> is logged as /api/share/<redacted>.
    Uvicorn writes each access line on the "uvicorn.access" logger, with the path in its arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_redact(a) if isinstance(a, str) else a for a in record.args)
        return True


def _redact(text: str) -> str:
    return _SHARE_PATH_IN_LOGS.sub(REDACTED_PATH, text)


def hide_share_tokens(logger: logging.Logger | None = None) -> None:
    """Installs RedactShareTokens on the access log once, however many apps are made."""
    target = logger or logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactShareTokens) for f in target.filters):
        target.addFilter(RedactShareTokens())


# --- the owner's routes -------------------------------------------------------------------------------------------


@router.post(
    "/api/me/searches/{search_id}/share",
    status_code=201,
    response_model=ShareLink,
    responses={**_ERRORS, 404: {"description": NOT_FOUND}, 422: {"description": CANT_SHARE}},
)
def share_search(search_id: str, caller: Asking, accounts: Accounts, clock: Clock, response: Response) -> ShareLink:
    """Make a read-only link to one of the owner's saved searches, for 30 days. A new link turns the old one off.
    The search is read back first, as its link would show it: one that can't be shown is refused (422), never shared."""
    user = _signed_in(caller, SIGN_IN_TO_SHARE)
    wanted = _search_id(search_id)
    with _account_errors():
        saved = accounts.saved_search(user.id, wanted)
    if saved is None:
        raise HTTPException(404, NOT_FOUND)
    token = new_token()
    created_at = clock()
    expires_at = created_at + timedelta(days=SHARE_DAYS)
    try:
        share_of(SearchResult.model_validate(without_reddit_text(saved)), expires_at)
    except ValidationError:
        log.warning("a saved search could not be shared: it can't be read back as a result")  # the type only
        raise HTTPException(422, CANT_SHARE) from None
    with _account_errors():
        made = accounts.share_search(user.id, wanted, token_hash(token), created_at, expires_at)
    if not made:
        raise HTTPException(404, NOT_FOUND)
    response.headers["Cache-Control"] = "no-store"  # the token is in this answer only
    return ShareLink(path=f"{SHARE_PATH}{token}", created_at=created_at, expires_at=expires_at)


@router.delete(
    "/api/me/searches/{search_id}/share", status_code=204, responses={**_ERRORS, 404: {"description": NOT_FOUND}}
)
def unshare_search(search_id: str, caller: Asking, accounts: Accounts) -> Response:
    """Turn the link off: it answers 404 from now on. A search with no link is left as it is."""
    user = _signed_in(caller, SIGN_IN_TO_SHARE)
    wanted = _search_id(search_id)
    with _account_errors():
        found = accounts.unshare_search(user.id, wanted)
    if not found:
        raise HTTPException(404, NOT_FOUND)
    return Response(status_code=204)


# --- anyone with the link -----------------------------------------------------------------------------------------


@router.get(
    "/api/share/{token}",
    response_model=SharedResult,
    responses={404: {"description": SHARE_NOT_FOUND}, 503: {"description": SHARE_UNAVAILABLE}},
)
def open_shared(token: str, accounts: Accounts, clock: Clock, response: Response) -> SharedResult:
    """A saved search as its link shows it, read-only, with no sign-in. Whoever asks is never looked at."""
    if not _TOKEN.fullmatch(token):
        raise HTTPException(404, SHARE_NOT_FOUND)  # never made by us: no need to ask the database
    try:
        found = accounts.shared_search(token_hash(token), clock())
    except db.AccountsUnavailable:
        raise HTTPException(503, SHARE_UNAVAILABLE) from None
    if found is None:
        raise HTTPException(404, SHARE_NOT_FOUND)
    try:
        shared = share_of(SearchResult.model_validate(without_reddit_text(found.result)), found.expires_at)
    except ValidationError:
        log.warning("a shared search could not be read back as a result")  # the type only: never its text
        raise HTTPException(404, SHARE_NOT_FOUND) from None
    response.headers.update(SHARED_HEADERS)
    return shared


# --- what a link shows --------------------------------------------------------------------------------------------


def share_of(result: SearchResult, expires_at: datetime) -> SharedResult:
    """The shared view of a saved result: only the shown products, their values on the search's criteria (and price),
    the claims those values cite, those claims' sources (address, kind, name and dates, never their text), the shown
    products' store prices and the coverage note. Left out: the request and its rubric's words, budget and must-haves,
    the explanations, what was held back and why, rule notes, community notes, listing titles, and every id that
    could lead back to the shopper (session, user, search)."""
    rubric = result.request.rubric
    criteria = [w.key for w in rubric.weights]
    keys = {*criteria, PRICE_KEY}
    ranked = sorted(result.decision.ranked, key=lambda r: r.rank) if result.decision else []
    shown = {r.product_id for r in ranked}
    products = [
        SharedProductSummary(product=s.product, values=[v for v in s.values if v.criterion_key in keys])
        for s in result.products
        if s.product.id in shown
    ]
    cited = {i for p in products for v in p.values for i in (*v.supporting_claim_ids, *v.conflicting_claim_ids)}
    citations = [c for c in result.citations if c.claim_id in cited]
    named = {c.source_id for c in citations}
    first = {s.id: s for s in reversed(result.sources)}  # a source id given twice: the first one stands
    in_order = dict.fromkeys(s.id for s in result.sources)
    commerce = result.commerce
    return SharedResult(
        category=rubric.category,
        criteria=criteria,
        finished_at=result.finished_at,
        expires_at=expires_at,
        partial=result.partial,
        coverage_note=result.coverage_note,
        products=products,
        ranked=[_ranked(r, {*keys, *_spec_keys()}) for r in ranked],
        offers=[_offer(o) for o in commerce.offers if o.product_id in shown] if commerce else [],
        no_offer={p: url for p, url in commerce.no_offer.items() if p in shown} if commerce else {},
        sources=[_source(first[i]) for i in in_order if i in named],
        citations=citations,
    )


def unchecked_reason(attribute: str) -> str:
    """What couldn't be checked, in words that name no must-have: decide's own reasons quote the shopper's words."""
    if attribute == PRICE_KEY:
        return "We couldn't find its price"
    return f"We couldn't check its {attribute_words(attribute)}"


@functools.cache
def _spec_keys() -> frozenset[str]:
    """The specs we know by name (config/criterion_units.yaml). Unreadable, none is named: each is a plain must-have."""
    try:
        return frozenset(load_criterion_units())
    except (ValueError, OSError):
        log.warning("share links: the known specs could not be read")
        return frozenset()


def _unchecked(attributes: list[str], known: set[str]) -> tuple[list[str], list[str]]:
    """What couldn't be checked, as shared: a price or a spec or criterion we know by its name; any other attribute,
    which may be the shopper's own words, as one plain "must-have", once."""
    names = list(dict.fromkeys(a if a in known else OTHER_MUST_HAVE for a in attributes))
    return names, [OTHER_MUST_HAVE_REASON if a == OTHER_MUST_HAVE else unchecked_reason(a) for a in names]


def _ranked(r: RankedProduct, known: set[str]) -> SharedRankedProduct:
    """A shown product's place and score. Rule notes and decide's reasons quote the shopper's must-haves: left out,
    and what couldn't be checked is said again in plain words."""
    unchecked, reasons = _unchecked(r.unchecked, known)
    return SharedRankedProduct(
        product_id=r.product_id,
        rank=r.rank,
        score=r.score,
        contributions=r.contributions,
        coverage=r.coverage,
        chance_first=r.chance_first,
        confidence=r.confidence,
        label=r.label,
        gap_to_leader=r.gap_to_leader,
        tied_with=r.tied_with,
        separating_criterion=r.separating_criterion,
        unchecked=unchecked,
        unchecked_reasons=reasons,
    )


def _offer(o: Offer) -> SharedOffer:
    """A store's price: never its listing's title, its variant or whether it is over the shopper's budget."""
    return SharedOffer(
        product_id=o.product_id, store=o.store, url=o.url, price=o.price, availability=o.availability, as_of=o.as_of
    )


def _source(s: Source) -> SharedSource:
    """Where a claim came from: never the page's text, its comments, its author's hash or its counts."""
    return SharedSource(
        id=s.id,
        url=s.url,
        type=s.type,
        tier=s.tier,
        title=s.title,
        site=s.site,
        community=s.community,
        fetched_at=s.fetched_at,
        published_at=s.published_at,
    )


def _search_id(text: str) -> UUID:
    try:
        return UUID(text)
    except ValueError:
        raise HTTPException(404, NOT_FOUND) from None
