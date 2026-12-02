"""US-47 (NFR-16, D-110): 10 searches a minute per signed-in user or per guest's address, 200 requests a minute
overall, and a refusal that says when to try again (429 with Retry-After and the usual {"detail"}).

A fake clock moves time; nothing sleeps. The search registry is a fake that starts nothing, so no test runs a search.
Tokens are signed locally (tests/fakes/auth.py).
"""

from __future__ import annotations

import ipaddress
import logging
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.contracts as C
from app.api.rate_limits import (
    CONFIG_PATH,
    RENDER_PRIVATE_NETWORKS,
    TOO_MANY_REQUESTS,
    TOO_MANY_SEARCHES,
    RateLimits,
    RateLimitSettings,
    SlidingWindow,
    client_address,
    forwarding_shape,
    guest_id,
    load_rate_limit_settings,
    trusted_networks,
)
from app.auth import get_token_verifier
from app.contracts import examples as ex
from app.main import Housekeeping, create_app
from app.pipeline import new_search_id
from tests.fakes.auth import TestSigner, bearer, verifier_for

SIGNER = TestSigner()
A = uuid.UUID("a0000000-0000-4000-8000-00000000000a")
B = uuid.UUID("b0000000-0000-4000-8000-00000000000b")
RENDER_PROXY = ("10.20.30.40", 41000)  # a socket address inside the trusted network below
TRUSTED = {"TRUSTED_PROXIES": "10.0.0.0/8"}
RUNS = "/api/search/runs"
UNKNOWN_SESSION = "/api/presearch/sess_unknown1"  # any route but a search start: answers 404


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeRuns:
    """Stands in for the search registry: every start gets an ID, and nothing runs."""

    def __init__(self) -> None:
        self.started = 0

    def start(self, request: C.SearchRequest) -> str:
        self.started += 1
        return new_search_id()

    def drop_expired(self) -> None:
        pass

    def close(self) -> None:
        pass


def body() -> dict[str, Any]:
    return C.SearchRequest(session_id=ex.SESSION_ID, raw_query=ex.QUERY, rubric=ex.rubric()).model_dump(mode="json")


class World:
    def __init__(self, env: dict[str, str] | None = None, settings: RateLimitSettings | None = None) -> None:
        self.clock = Clock()
        self.app: FastAPI = create_app(env=env or {})
        verifier, _ = verifier_for(SIGNER)
        self.app.dependency_overrides[get_token_verifier] = lambda: verifier
        chosen = settings or load_rate_limit_settings(env=env or {})
        self.limits = RateLimits(chosen, clock=self.clock)
        self.app.state.rate_limits = self.limits
        self.runs = FakeRuns()
        self.app.state.search_runs = self.runs

    def client(self, peer: tuple[str, int] = ("203.0.113.7", 50000)) -> TestClient:
        return TestClient(self.app, client=peer)

    def start(self, client: TestClient, user: uuid.UUID | None = None, **headers: str) -> Any:
        sent = {**(bearer(SIGNER.token(user)) if user else {}), **headers}
        return client.post(RUNS, json=body(), headers=sent)


@pytest.fixture
def world() -> World:
    return World()


# --- the search limit ---------------------------------------------------------------------------


def test_the_eleventh_search_in_a_minute_is_refused_with_the_right_wait(world: World) -> None:
    guest = world.client()
    for _ in range(10):
        assert world.start(guest).status_code == 202
        world.clock.now += 1  # the first came at 1000, the tenth at 1009
    refused = world.start(guest)  # at 1010: the first leaves the window at 1060
    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "50"
    assert refused.json() == {"detail": TOO_MANY_SEARCHES}  # the API's usual error shape
    assert world.runs.started == 10


def test_the_window_slides_a_search_is_allowed_again_as_the_oldest_leaves(world: World) -> None:
    guest = world.client()
    for _ in range(5):
        assert world.start(guest).status_code == 202
    world.clock.now += 30
    for _ in range(5):
        assert world.start(guest).status_code == 202
    world.clock.now += 29.5  # 59.5 s after the first five
    assert world.start(guest).headers["Retry-After"] == "1"  # 0.5 s, rounded up: never 0
    world.clock.now += 0.5  # the first five have left the window; the last five haven't
    for _ in range(5):
        assert world.start(guest).status_code == 202
    refused = world.start(guest)
    assert refused.status_code == 429 and refused.headers["Retry-After"] == "30"


def test_a_refused_start_is_not_counted_so_the_wait_never_grows(world: World) -> None:
    guest = world.client()
    for _ in range(10):
        world.start(guest)
    for _ in range(5):
        world.clock.now += 10
        assert world.start(guest).status_code == 429
    world.clock.now += 10  # 60 s after the ten
    assert world.start(guest).status_code == 202


def test_a_guest_and_signed_in_users_are_counted_apart(world: World) -> None:
    same_address = world.client()
    for _ in range(10):
        assert world.start(same_address).status_code == 202
    assert world.start(same_address).status_code == 429  # the guest is over
    for _ in range(10):
        assert world.start(same_address, user=A).status_code == 202  # A, from the same address, is not
    assert world.start(same_address, user=A).status_code == 429
    assert world.start(world.client(("198.51.100.9", 50000)), user=A).status_code == 429  # A, anywhere
    assert world.start(same_address, user=B).status_code == 202  # B has their own ten
    assert world.start(world.client(("198.51.100.9", 50000))).status_code == 202  # another guest too


def test_a_bad_token_counts_as_the_guest_at_that_address(world: World) -> None:
    guest = world.client()
    for _ in range(10):
        world.start(guest)
    assert world.start(guest, Authorization="Bearer not-a-token").status_code == 429


def test_post_api_search_shares_the_same_limit(world: World) -> None:
    guest = world.client()
    for _ in range(10):
        world.start(guest)
    refused = guest.post("/api/search", json=body())  # refused before any search runs
    assert refused.status_code == 429 and refused.json() == {"detail": TOO_MANY_SEARCHES}
    assert refused.headers["Retry-After"] == "60"


def test_other_routes_are_not_search_starts(world: World) -> None:
    guest = world.client()
    for _ in range(10):
        world.start(guest)
    assert guest.get(UNKNOWN_SESSION).status_code == 404  # reading a session is fine
    assert guest.post("/api/presearch/exclusions/parse", json={"text": "no Xiaomi"}).status_code == 200


# --- the client's address -----------------------------------------------------------------------


def test_a_forwarding_header_from_outside_the_trusted_proxies_is_ignored() -> None:
    world = World(env=TRUSTED)
    spoofer = world.client(("203.0.113.7", 50000))  # straight to the socket, not through Render's proxy
    for n in range(10):
        assert world.start(spoofer, **{"X-Forwarded-For": f"192.0.2.{n}"}).status_code == 202
    assert world.start(spoofer, **{"X-Forwarded-For": "192.0.2.200"}).status_code == 429


def test_with_no_trusted_proxy_set_the_header_is_never_read(world: World) -> None:
    proxy = world.client(RENDER_PROXY)
    for n in range(10):
        world.start(proxy, **{"X-Forwarded-For": f"192.0.2.{n}"})
    assert world.start(proxy, **{"X-Forwarded-For": "192.0.2.200"}).status_code == 429


def test_through_the_trusted_proxy_each_shopper_is_the_address_the_proxy_saw() -> None:
    world = World(env=TRUSTED)
    proxy = world.client(RENDER_PROXY)
    first = {"X-Forwarded-For": "192.0.2.1, 10.1.1.1"}
    for _ in range(10):
        assert world.start(proxy, **first).status_code == 202
    assert world.start(proxy, **first).status_code == 429
    assert world.start(proxy, **{"X-Forwarded-For": "192.0.2.2, 10.1.1.1"}).status_code == 202  # another shopper


def test_an_address_the_client_wrote_before_the_proxys_is_never_used() -> None:
    """A proxy that adds to the browser's own header: "198.51.100.9" is the client's claim, 192.0.2.1 what the proxy
    saw. The shopper is the nearest address that isn't a trusted proxy, read from the right."""
    world = World(env=TRUSTED)
    proxy = world.client(RENDER_PROXY)
    for n in range(10):
        claimed = {"X-Forwarded-For": f"198.51.100.{n}, 192.0.2.1, 10.1.1.1"}  # a new claim each time
        assert world.start(proxy, **claimed).status_code == 202
    assert world.start(proxy, **{"X-Forwarded-For": "198.51.100.99, 192.0.2.1, 10.1.1.1"}).status_code == 429
    assert world.start(proxy, **{"X-Forwarded-For": "192.0.2.1"}).status_code == 429  # the same shopper


def test_naming_a_victims_address_never_locks_the_victim_out() -> None:
    world = World(env=TRUSTED)
    proxy = world.client(RENDER_PROXY)
    victim = {"X-Forwarded-For": "192.0.2.50, 10.1.1.1"}
    for _ in range(10):  # the attacker, at 203.0.113.66, writes the victim's address first
        world.start(proxy, **{"X-Forwarded-For": "192.0.2.50, 203.0.113.66, 10.1.1.1"})
    assert world.start(proxy, **{"X-Forwarded-For": "192.0.2.50, 203.0.113.66, 10.1.1.1"}).status_code == 429
    assert world.start(proxy, **victim).status_code == 202  # the victim still has their own ten


@pytest.mark.parametrize(
    ("peer", "forwarded", "expected"),
    [
        ("10.0.0.5", ["192.0.2.1, 10.0.0.9"], "192.0.2.1"),
        ("10.0.0.5", ["198.51.100.9, 192.0.2.1, 10.1.1.1"], "192.0.2.1"),  # read from the right, past the proxies
        ("10.0.0.5", [" 2001:db8::1 ", "192.0.2.9"], "192.0.2.9"),  # every header line, as one list
        ("10.0.0.5", ["198.51.100.9, 2001:db8::1 , 10.0.0.7"], "2001:db8::1"),
        ("10.0.0.5", ["192.0.2.1, not-an-address, 10.0.0.9"], "10.0.0.5"),  # unreadable on the way: the socket
        ("10.0.0.5", ["192.0.2.1,"], "10.0.0.5"),  # an empty last entry
        ("10.0.0.5", ["10.0.0.8, 10.0.0.9"], "10.0.0.5"),  # only proxies: the socket
        ("10.0.0.5", ["not-an-address"], "10.0.0.5"),  # nothing usable: the proxy's own address
        ("10.0.0.5", [], "10.0.0.5"),
        ("192.0.2.50", ["192.0.2.1"], "192.0.2.50"),  # not a trusted proxy
        ("2001:db8::5", ["192.0.2.1"], "2001:db8::5"),  # another IP version than the trusted network
        ("testclient", ["192.0.2.1"], "testclient"),  # no address at all
        (None, ["192.0.2.1"], "unknown"),
    ],
)
def test_client_address(peer: str | None, forwarded: list[str], expected: str) -> None:
    trusted = (ipaddress.ip_network("10.0.0.0/8"),)
    assert client_address(peer, forwarded, trusted) == expected
    if peer is not None:
        assert client_address(peer, forwarded, ()) == peer  # no trusted proxy: always the socket


@pytest.mark.parametrize(
    ("address", "counted_as"),
    [
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:1:2:3", "2001:db8:1:2::/64"),
        ("::ffff:192.0.2.7", "192.0.2.7"),  # IPv4 inside IPv6: that IPv4 address
        ("192.0.2.7", "192.0.2.7"),
        ("testclient", "testclient"),
    ],
)
def test_an_ipv6_guest_is_counted_by_their_64_network(address: str, counted_as: str) -> None:
    assert guest_id(address) == counted_as


def test_every_address_in_an_ipv6_guests_64_shares_one_count() -> None:
    world = World()
    for n in range(10):
        assert world.start(world.client((f"2001:db8:1:2::{n + 1:x}", 50000))).status_code == 202
    assert world.start(world.client(("2001:db8:1:2:ffff::1", 50000))).status_code == 429  # same /64
    assert world.start(world.client(("2001:db8:1:3::1", 50000))).status_code == 202  # the next /64


def test_trusted_proxies_skip_bad_entries_and_any_that_covers_everyone(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.api.rate_limits"):
        networks = trusted_networks(" 10.0.0.0/8 , ,fd00::/8, nonsense, 0.0.0.0/0, ::/0, 172.16.5.4/12")
    assert networks == (
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("fd00::/8"),
        ipaddress.ip_network("172.16.0.0/12"),
    )
    assert caplog.text.count("not a network") == 1 and caplog.text.count("covers every address") == 2
    assert "nonsense" not in caplog.text
    assert trusted_networks("") == ()


# --- the overall limit --------------------------------------------------------------------------


def test_two_hundred_requests_a_minute_overall_then_429_with_the_wait() -> None:
    world = World()
    clients = [world.client((f"198.51.100.{n}", 50000)) for n in range(20)]  # many people
    for n in range(200):
        assert clients[n % 20].get(UNKNOWN_SESSION).status_code == 404
        if n == 99:
            world.clock.now += 20  # the second hundred came 20 s after the first
    refused = clients[0].get(UNKNOWN_SESSION)
    assert refused.status_code == 429
    assert refused.json() == {"detail": TOO_MANY_REQUESTS}
    assert refused.headers["Retry-After"] == "40"
    assert world.start(clients[5]).status_code == 429  # a search start is a request too
    assert world.runs.started == 0
    world.clock.now += 40  # the first hundred have left the window
    assert clients[0].get(UNKNOWN_SESSION).status_code == 404


def test_health_checks_are_never_counted_or_refused() -> None:
    world = World(settings=RateLimitSettings(requests=2))
    client = world.client()
    for _ in range(5):
        assert client.get("/api/health").status_code == 200
    assert client.get(UNKNOWN_SESSION).status_code == 404
    assert client.get(UNKNOWN_SESSION).status_code == 404
    assert client.get(UNKNOWN_SESSION).status_code == 429
    assert client.get("/api/health").status_code == 200  # Render's health check still gets its answer


def test_a_browser_can_read_a_refusal_and_its_retry_after() -> None:
    origin = "http://localhost:3000"
    world = World(settings=RateLimitSettings(requests=1))
    client = world.client()
    client.get(UNKNOWN_SESSION, headers={"Origin": origin})
    refused = client.get(UNKNOWN_SESSION, headers={"Origin": origin})
    assert refused.status_code == 429
    assert refused.headers["access-control-allow-origin"] == origin
    assert "retry-after" in refused.headers["access-control-expose-headers"].lower()


# --- what is kept and logged --------------------------------------------------------------------


def test_counters_forget_entries_after_the_window() -> None:
    clock = Clock()
    window = SlidingWindow(limit=2, window_s=60, clock=clock)
    assert window.take("a") is None and window.take("b") is None
    assert len(window) == 2
    clock.now += 59.9
    window.forget_expired()
    assert len(window) == 2
    clock.now += 0.1  # exactly the window: gone
    window.forget_expired()
    assert len(window) == 0
    assert window.take("c") is None and len(window) == 1  # each hit also forgets what has expired


def test_the_apps_housekeeping_forgets_expired_counters_when_nobody_asks(world: World) -> None:
    world.start(world.client())
    world.client().get("/api/health")
    assert len(world.limits.searches) == 1 and len(world.limits.requests) == 1
    world.clock.now += 60
    with TestClient(world.app):  # the app's start-up runs housekeeping's first tick
        world.app.state.housekeeping.ticked.wait(5)
    assert len(world.limits.searches) == 0 and len(world.limits.requests) == 0


def test_housekeeping_works_without_limits_to_forget() -> None:
    class Runs:
        def drop_expired(self) -> None:
            pass

    house = Housekeeping(Runs(), sweep=lambda: None, sweep_results=lambda: None)  # type: ignore[arg-type]
    house.tick()
    assert house.ticks == 1


def test_housekeeping_forgets_through_the_limits_it_was_given() -> None:
    class Runs:
        def drop_expired(self) -> None:
            pass

    clock = Clock()
    limits = RateLimits(RateLimitSettings(), clock=clock)
    limits.searches.take("someone")
    limits.requests.take("all")
    house = Housekeeping(
        Runs(),  # type: ignore[arg-type]
        sweep=lambda: None,
        sweep_results=lambda: None,
        forget_limits=limits.forget_expired,
    )
    house.tick()
    assert (len(limits.searches), len(limits.requests)) == (1, 1)  # still inside the window
    clock.now += 60
    house.tick()
    assert (len(limits.searches), len(limits.requests)) == (0, 0)


def test_keys_are_salted_hashes_never_the_address_or_user_id() -> None:
    first, second = RateLimits(RateLimitSettings()), RateLimits(RateLimitSettings())
    key = first.key_for(None, "203.0.113.7")
    assert "203.0.113.7" not in key and len(key) == 64
    assert key == first.key_for(None, "203.0.113.7")
    assert key != second.key_for(None, "203.0.113.7")  # another start-up, another salt
    assert first.key_for(str(A), "203.0.113.7") != key


def test_logs_never_show_an_address_or_a_user_id(world: World, caplog: pytest.LogCaptureFixture) -> None:
    guest = world.client()
    with caplog.at_level(logging.DEBUG):
        for _ in range(11):
            world.start(guest)
            world.start(guest, user=A, **{"X-Forwarded-For": "192.0.2.77"})
    assert "a search start was refused for a guest" in caplog.text
    assert "a search start was refused for a signed-in user" in caplog.text
    for secret in ("203.0.113.7", "192.0.2.77", str(A), A.hex):
        assert secret not in caplog.text


# --- settings -----------------------------------------------------------------------------------


def test_the_one_time_check_logs_the_headers_shape_never_an_address(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World(env=TRUSTED)
    proxy = world.client(RENDER_PROXY)
    world.start(proxy)  # no header: nothing to tell yet
    with caplog.at_level(logging.WARNING, logger="app.api.rate_limits"):
        # Public addresses: the documentation ranges (192.0.2.0/24 and the like) count as private.
        world.start(proxy, **{"X-Forwarded-For": "8.8.8.8, 1.1.1.1, 10.1.1.1"})
        world.start(proxy, **{"X-Forwarded-For": "1.1.1.1"})  # once per process
    lines = [r.getMessage() for r in caplog.records if "one-time check" in r.getMessage()]
    assert lines == [
        "rate limits, one-time check: the socket is trusted; X-Forwarded-For has 3 entries: public, public, trusted"
    ]
    for secret in ("8.8.8.8", "1.1.1.1", "10.1.1.1", "10.20.30.40"):
        assert secret not in caplog.text


def test_the_shape_names_each_kind_of_entry() -> None:
    trusted = (ipaddress.ip_network("10.0.0.0/8"),)
    assert forwarding_shape(None, ["192.168.1.1, junk"], trusted) == (
        "the socket is not an address; X-Forwarded-For has 2 entries: private, not an address"
    )
    assert forwarding_shape("8.8.8.8", ["2001:db8::1"], trusted) == (
        "the socket is public; X-Forwarded-For has 1 entry: private"  # 2001:db8::/32 is documentation space
    )


def test_on_render_with_trusted_proxies_unset_its_private_networks_are_trusted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="app.api.rate_limits"):
        settings = load_rate_limit_settings(env={"RENDER": "true"})
    assert settings.trusted_proxies == trusted_networks(RENDER_PRIVATE_NETWORKS)
    assert len(settings.trusted_proxies) == 3
    assert "TRUSTED_PROXIES is not set: on Render" in caplog.text


def test_a_set_value_wins_on_render_and_nothing_is_trusted_off_render(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.api.rate_limits"):
        on_render = load_rate_limit_settings(env={"RENDER": "true", "TRUSTED_PROXIES": "10.0.0.0/8"})
        local = load_rate_limit_settings(env={"RENDER": " ", "TRUSTED_PROXIES": " "})
    assert on_render.trusted_proxies == (ipaddress.ip_network("10.0.0.0/8"),)
    assert local.trusted_proxies == ()  # never private ranges by default away from Render
    assert "TRUSTED_PROXIES is not set" not in caplog.text


def test_the_numbers_come_from_config(caplog: pytest.LogCaptureFixture) -> None:
    assert CONFIG_PATH.is_file()
    with caplog.at_level(logging.WARNING, logger="app.api.rate_limits"):
        settings = load_rate_limit_settings(env={})
    assert "could not be read" not in caplog.text
    assert (settings.window_s, settings.searches, settings.requests, settings.trusted_proxies) == (60, 10, 200, ())
    assert load_rate_limit_settings(env=TRUSTED).trusted_proxies == (ipaddress.ip_network("10.0.0.0/8"),)


def test_settings_read_the_environment_when_none_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.0/8")
    assert load_rate_limit_settings().trusted_proxies == (ipaddress.ip_network("10.0.0.0/8"),)


@pytest.mark.parametrize(
    "text",
    ["searches_per_window: 0\n", "window_seconds: [1\n", "just words\n", "requests_per_window: 5\nother: 1\n"],
)
def test_a_bad_config_file_gives_the_defaults_with_a_warning(
    text: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "rate_limits.yaml"
    path.write_text(text, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="app.api.rate_limits"):
        settings = load_rate_limit_settings(env={}, path=path)
    assert (settings.window_s, settings.searches, settings.requests) == (60, 10, 200)
    assert "rate_limits.yaml could not be read" in caplog.text


def test_a_missing_config_file_gives_the_defaults(tmp_path: Path) -> None:
    settings = load_rate_limit_settings(env={}, path=tmp_path / "gone.yaml")
    assert (settings.searches, settings.requests) == (10, 200)


def test_a_config_file_may_set_other_numbers(tmp_path: Path) -> None:
    path = tmp_path / "rate_limits.yaml"
    path.write_text("window_seconds: 30\nsearches_per_window: 3\nrequests_per_window: 50\n", encoding="utf-8")
    settings = load_rate_limit_settings(env={}, path=path)
    assert (settings.window_s, settings.searches, settings.requests) == (30, 3, 50)
