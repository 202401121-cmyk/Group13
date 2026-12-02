"""Limits on how often each person can search, so one person can't use up the free quota (US-47, NFR-16, D-110).

Two sliding windows, kept in the server's memory only (never the database: build rule 10, D-28), with their numbers in
config/rate_limits.yaml:
- search starts: `searches_per_window` a window (10 a minute) per signed-in user, or per client address for a guest.
  POST /api/search/runs and POST /api/search share it, through the `search_allowed` dependency. Every attempt counts,
  one refused for being over the limit apart;
- every API request together: `requests_per_window` a window (200 a minute), through the `RequestLimit` middleware.
  GET /api/health is never counted, so Render's health check always gets its answer.

Over a limit the answer is 429, with `Retry-After` (whole seconds, at least 1: when the oldest counted request leaves
the window) and the API's usual {"detail": "<one plain sentence>"}. The frontend counts down from `Retry-After`.

A guest's address is the socket's own address, unless the socket's address is in TRUSTED_PROXIES (comma-separated
networks, such as Render's private network: docs/deploy.md). Only then is X-Forwarded-For read, and from the right:
the nearest address that isn't a trusted proxy is the shopper. Anyone can send that header, and a proxy may add to one
the browser sent instead of replacing it, so its first entry may be anyone's choice; the entries a trusted proxy added,
on the right, can't be. Unset, TRUSTED_PROXIES trusts no proxy and the header is never read; but on Render (where
RENDER is set) it is Render's private networks, with a warning at start-up. Once per process, the first search start
that carries the header logs its shape (how many entries, and whether each is trusted, private or public), never an
address, for a one-time check on staging (docs/deploy.md).

An IPv6 guest is counted by their /64 network: one connection usually holds a whole /64, so each of its addresses is
the same guest. An IPv4 address inside IPv6 counts as that IPv4 address.

No address and no user id is kept or logged in plain text: each counter's key is an HMAC-SHA256 of it, with a random
key made when the app starts, and a log line names only the start of that hash. A counter forgets each entry once it
is older than the window: at the next request, and at the app's housekeeping (app/main.py) when nobody asks.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import math
import secrets
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth import OptionalUser
from app.search_run_limits import environment

log = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "rate_limits.yaml"
EXEMPT_PATHS = frozenset({"/api/health"})
TOO_MANY_SEARCHES = "You've started a lot of searches in the last minute. Please wait a little, then try again."
TOO_MANY_REQUESTS = "ShopSense is getting a lot of requests right now. Please try again in a moment."
HASH_SHOWN = 12  # hex characters of a counter's key a log line may show
# Trusted on Render when TRUSTED_PROXIES is unset: its proxy reaches the service from its private network.
RENDER_PRIVATE_NETWORKS = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
IPV6_GUEST_PREFIX = 64

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


class _Numbers(BaseModel):
    """config/rate_limits.yaml, checked."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    window_seconds: float = Field(default=60.0, gt=0, le=3600)
    searches_per_window: int = Field(default=10, ge=1, le=10_000)
    requests_per_window: int = Field(default=200, ge=1, le=1_000_000)


@dataclass(frozen=True)
class RateLimitSettings:
    window_s: float = 60.0
    searches: int = 10  # search starts a window, per signed-in user or per guest's address
    requests: int = 200  # every API request a window, health checks apart
    trusted_proxies: tuple[Network, ...] = ()  # only these may say who the client is, in X-Forwarded-For


def load_rate_limit_settings(env: Mapping[str, str] | None = None, path: Path | None = None) -> RateLimitSettings:
    """The numbers from config/rate_limits.yaml, and TRUSTED_PROXIES from the environment.

    A file that can't be read, or holds a number out of range, gives the defaults with a warning (build rule 9). With no
    `env`, the root .env is read (without changing os.environ), and real environment variables win. TRUSTED_PROXIES
    unset on Render (RENDER set) means Render's private networks, with a warning; never anywhere else.
    """
    values = environment() if env is None else env
    proxies = values.get("TRUSTED_PROXIES", "").strip()
    if not proxies and values.get("RENDER", "").strip():
        log.warning(
            "TRUSTED_PROXIES is not set: on Render, its private networks %s are trusted",
            RENDER_PRIVATE_NETWORKS,
        )
        proxies = RENDER_PRIVATE_NETWORKS
    where = path or CONFIG_PATH
    try:
        numbers = _Numbers.model_validate(yaml.safe_load(where.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        log.warning("rate limits: %s could not be read (%s); the defaults are used", where.name, type(exc).__name__)
        numbers = _Numbers()
    return RateLimitSettings(
        window_s=numbers.window_seconds,
        searches=numbers.searches_per_window,
        requests=numbers.requests_per_window,
        trusted_proxies=trusted_networks(proxies),
    )


def trusted_networks(raw: str) -> tuple[Network, ...]:
    """TRUSTED_PROXIES: networks such as 10.0.0.0/8, comma-separated. An entry that isn't a network is ignored, and so
    is one that covers every address (0.0.0.0/0, ::/0), which would let anyone choose their own address."""
    networks: list[Network] = []
    for part in raw.split(","):
        entry = part.strip()
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            log.warning("TRUSTED_PROXIES: an entry is not a network, so it was ignored")
            continue
        if network.prefixlen == 0:
            log.warning("TRUSTED_PROXIES: an entry covers every address, so it was ignored")
            continue
        networks.append(network)
    return tuple(networks)


Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def _is_trusted(address: Address, trusted: Sequence[Network]) -> bool:
    return any(address.version == network.version and address in network for network in trusted)


def _entries(forwarded_for: Sequence[str]) -> list[str]:
    """Every X-Forwarded-For entry, in order, across every header line."""
    return [entry.strip() for line in forwarded_for for entry in line.split(",")]


def client_address(peer: str | None, forwarded_for: Sequence[str], trusted: Sequence[Network]) -> str:
    """Who a guest is. When the socket's address is a trusted proxy's, X-Forwarded-For is read from the right, past
    every trusted proxy, and the first address that isn't one is the shopper. Otherwise, or when an entry on the way
    isn't an address, or every entry is a trusted proxy, it is the socket's own address. Entries left of the shopper's
    are never read: whoever sent the request could have written them."""
    if peer is None:
        return "unknown"
    if not forwarded_for or not trusted:
        return peer
    try:
        sender = ipaddress.ip_address(peer)
    except ValueError:  # such as a test client's name
        return peer
    if not _is_trusted(sender, trusted):
        return peer
    for entry in reversed(_entries(forwarded_for)):
        try:
            address = ipaddress.ip_address(entry)
        except ValueError:
            return peer
        if not _is_trusted(address, trusted):
            return str(address)
    return peer


def forwarding_shape(peer: str | None, forwarded_for: Sequence[str], trusted: Sequence[Network]) -> str:
    """The header's shape for the one-time staging check: how many entries, and the kind of each. Never an address."""

    def kind(text: str) -> str:
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            return "not an address"
        if _is_trusted(address, trusted):
            return "trusted"
        return "private" if address.is_private else "public"

    entries = _entries(forwarded_for)
    return (
        f"the socket is {kind(peer or '')}; X-Forwarded-For has {len(entries)} "
        f"{'entry' if len(entries) == 1 else 'entries'}: {', '.join(kind(e) for e in entries)}"
    )


def guest_id(address: str) -> str:
    """What a guest is counted by: an IPv6 address's /64 network, an IPv4 address inside IPv6 as itself, else the
    address as it came."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return str(ipaddress.ip_network(f"{parsed}/{IPV6_GUEST_PREFIX}", strict=False))
    return str(parsed)


class SlidingWindow:
    """At most `limit` hits a key in any `window_s` seconds. Thread-safe: the search routes run in FastAPI's threads.

    An entry is forgotten once it is older than the window, and a key with no entry left goes with it.
    """

    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = monotonic) -> None:
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def take(self, key: str) -> int | None:
        """Count a hit and give None; or, over the limit, count nothing and give the whole seconds to wait."""
        with self._lock:
            now = self.clock()
            self._forget(now)
            hits = self._hits.setdefault(key, deque())
            if len(hits) >= self.limit:
                return max(1, math.ceil(hits[0] + self.window_s - now))
            hits.append(now)
            return None

    def forget_expired(self) -> None:
        with self._lock:
            self._forget(self.clock())

    def __len__(self) -> int:
        """The keys it remembers now."""
        with self._lock:
            return len(self._hits)

    def _forget(self, now: float) -> None:
        cutoff = now - self.window_s
        for key in list(self._hits):
            hits = self._hits[key]
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if not hits:
                del self._hits[key]


class RateLimits:
    """The app's two windows (app.state.rate_limits), and the salted keys that stand for who is asking."""

    def __init__(self, settings: RateLimitSettings, clock: Callable[[], float] = monotonic) -> None:
        self.settings = settings
        self.requests = SlidingWindow(settings.requests, settings.window_s, clock)
        self.searches = SlidingWindow(settings.searches, settings.window_s, clock)
        self._salt = secrets.token_bytes(32)  # made at start-up, never stored: a key can't be traced back
        self.shape_told = False  # the header's shape is logged once per process

    def key_for(self, user_id: str | None, address: str) -> str:
        who = f"user:{user_id}" if user_id is not None else f"guest:{guest_id(address)}"
        return hmac.new(self._salt, who.encode("utf-8"), hashlib.sha256).hexdigest()

    def tell_shape_once(self, peer: str | None, forwarded_for: Sequence[str]) -> None:
        if forwarded_for and not self.shape_told:
            self.shape_told = True
            shape = forwarding_shape(peer, forwarded_for, self.settings.trusted_proxies)
            log.warning("rate limits, one-time check: %s", shape)

    def forget_expired(self) -> None:
        self.requests.forget_expired()
        self.searches.forget_expired()


def too_many(detail: str, wait_s: int) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=429, headers={"Retry-After": str(wait_s)})


def search_allowed(request: Request, user: OptionalUser) -> None:
    """A route dependency: counts a search start for the signed-in user, or for the guest's address, or refuses it.

    A plain `def`, so the lock is taken in FastAPI's thread pool, never on the event loop.
    """
    limits: RateLimits = request.app.state.rate_limits
    peer = getattr(request.client, "host", None)
    forwarded_for = request.headers.getlist("x-forwarded-for")
    limits.tell_shape_once(peer, forwarded_for)
    address = client_address(peer, forwarded_for, limits.settings.trusted_proxies)
    key = limits.key_for(str(user.id) if user is not None else None, address)
    wait = limits.searches.take(key)
    if wait is not None:
        who = "a signed-in user" if user is not None else "a guest"
        log.info("rate limit: a search start was refused for %s (%s)", who, key[:HASH_SHOWN])
        raise HTTPException(429, TOO_MANY_SEARCHES, headers={"Retry-After": str(wait)})


class RequestLimit:
    """Middleware: every API request together, health checks apart. Plain ASGI, so a progress stream passes through
    untouched. It sits inside CORS (app/main.py), so a browser can read a refusal and its Retry-After."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] not in EXEMPT_PATHS:
            limits: RateLimits = scope["app"].state.rate_limits
            wait = limits.requests.take("all")
            if wait is not None:
                log.info("rate limit: a request was refused: over the limit for all requests")
                await too_many(TOO_MANY_REQUESTS, wait)(scope, receive, send)
                return
        await self.app(scope, receive, send)
