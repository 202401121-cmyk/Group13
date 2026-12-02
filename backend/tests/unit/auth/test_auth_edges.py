"""Sign-in's edges (US-30, US-32 R4): the key set fetched over https, a malformed entry, one fetch at a time, the
settings read from the environment, a token refused for any other reason, and an id never shown. Fake keys and a fake
key server only: no real Supabase project is called."""

from __future__ import annotations

import contextlib
import json
import threading
import time
import uuid
from typing import Any

import httpx
import jwt
import pytest

from app.auth import SignedInUser, TokenVerifier
from app.auth import http as auth_http
from app.auth import keys as auth_keys
from app.auth import settings as auth_settings
from app.auth.keys import UNKNOWN_KEY_GAP_S, KeySet, UnknownKey, http_key_fetch, usable_keys
from app.auth.verify import InvalidToken
from tests.fakes.auth import ISSUER, PROJECT_URL, SETTINGS, Clock, FakeKeyFetch, TestSigner, jwks, verifier_for

USER = uuid.UUID("0b8f4c1e-6a2d-4e3f-9b7c-5d1a2e3f4a5b")


class _Reply:
    def __init__(self, document: Any, status: int = 200) -> None:
        self.document, self.status = document, status

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise httpx.HTTPStatusError("made up", request=httpx.Request("GET", "https://x.test"), response=None)  # type: ignore[arg-type]

    def json(self) -> Any:
        return self.document


def test_the_key_set_is_fetched_over_https_with_no_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[dict[str, Any]] = []
    signer = TestSigner()

    def get(url: str, **options: Any) -> _Reply:
        asked.append({"url": url, **options})
        return _Reply(jwks(signer))

    monkeypatch.setattr(auth_keys.httpx, "get", get)
    document = http_key_fetch(f"{ISSUER}/.well-known/jwks.json", timeout_s=2.5)()
    assert document == jwks(signer)
    assert asked == [
        {
            "url": f"{ISSUER}/.well-known/jwks.json",
            "timeout": 2.5,
            "follow_redirects": False,
            "headers": {"Accept": "application/json"},
        }
    ]


def test_a_key_set_that_is_not_a_json_object_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_keys.httpx, "get", lambda url, **o: _Reply(["not", "an", "object"]))
    with pytest.raises(ValueError, match="not a JSON object"):
        http_key_fetch(f"{ISSUER}/jwks")()


def test_a_refused_key_fetch_raises_its_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_keys.httpx, "get", lambda url, **o: _Reply({}, status=503))
    with pytest.raises(httpx.HTTPStatusError):
        http_key_fetch(f"{ISSUER}/jwks")()


def test_an_entry_that_is_not_an_object_is_left_out() -> None:
    signer = TestSigner()
    document = {"keys": ["a string, not a key", 42, *jwks(signer)["keys"]]}
    assert list(usable_keys(document)) == [signer.kid]


def test_a_private_key_in_the_key_set_is_never_used() -> None:
    signer = TestSigner()
    private = json.loads(jwt.get_algorithm_by_name(signer.algorithm).to_jwk(signer.private_key))
    leaked = {**private, "kid": "leaked-private", "alg": signer.algorithm, "use": "sig"}
    assert "d" in leaked  # a key PyJWT would read: only the guard keeps it out
    assert list(usable_keys({"keys": [leaked, *jwks(signer)["keys"]]})) == [signer.kid]


def test_while_another_request_fetches_a_request_with_keys_never_waits() -> None:
    signer = TestSigner()
    calls: list[int] = []
    entered, release = threading.Event(), threading.Event()

    def fetch() -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 2:  # the second fetch is slow
            entered.set()
            release.wait(5)
        return jwks(signer)

    clock = Clock()
    keys = KeySet(fetch, clock=clock)
    keys.key_for(signer.kid)  # the first fetch
    clock.now += UNKNOWN_KEY_GAP_S + 1
    other = threading.Thread(target=lambda: _quietly(keys, "another-key-id"))
    other.start()  # an unknown id: it fetches again
    assert entered.wait(5)
    try:
        # Meanwhile a request for a third unknown id has keys to go on: it answers at once, and fetches nothing more
        with pytest.raises(UnknownKey):
            keys.key_for("a-third-key-id")
        assert keys.key_for(signer.kid).key_id == signer.kid
    finally:
        release.set()
        other.join(5)
    assert len(calls) == 2


def _quietly(keys: KeySet, kid: str) -> None:
    with contextlib.suppress(UnknownKey):  # an unknown id: refused, as it should be
        keys.key_for(kid)


# The two paths below happen only in a race between requests, which no test can time without sleeping: _refresh,
# the step key_for takes when it wants a fetch, is called directly, on a fake clock.


def test_a_refresh_while_another_request_is_fetching_uses_the_keys_there_are() -> None:
    signer = TestSigner()
    fetch = FakeKeyFetch(jwks(signer))
    keys = KeySet(fetch, clock=Clock())
    keys.key_for(signer.kid)
    keys._fetching.acquire()  # another request is fetching now
    try:
        assert list(keys._refresh("a-new-key-id", wait=False)) == [signer.kid]
    finally:
        keys._fetching.release()
    assert fetch.calls == 1  # nothing more was fetched


def test_a_refresh_no_longer_wanted_once_it_has_the_lock_fetches_nothing() -> None:
    signer = TestSigner()
    fetch = FakeKeyFetch(jwks(signer))
    keys = KeySet(fetch, clock=Clock())
    keys.key_for(signer.kid)
    # Another request fetched while this one waited: the keys are fresh and hold the id, so there is nothing to do
    assert list(keys._refresh(signer.kid, wait=True)) == [signer.kid]
    assert fetch.calls == 1


def test_the_verifier_is_built_from_the_project_url_once(monkeypatch: pytest.MonkeyPatch) -> None:
    auth_http.get_token_verifier.cache_clear()
    monkeypatch.setattr(auth_http, "load_auth_settings", lambda: SETTINGS)
    try:
        verifier = auth_http.get_token_verifier()
        assert isinstance(verifier, TokenVerifier) and verifier.settings == SETTINGS
        assert auth_http.get_token_verifier() is verifier
    finally:
        auth_http.get_token_verifier.cache_clear()


def test_admin_settings_come_from_the_environment_when_none_are_given(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_settings, "load_dotenv", lambda: None)  # never the real .env
    monkeypatch.setenv("SUPABASE_URL", PROJECT_URL)
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_made_up_for_a_test")
    found = auth_settings.load_admin_settings()
    assert found is not None and found.project_url == PROJECT_URL
    assert "sb_secret_made_up_for_a_test" not in str(found)
    monkeypatch.delenv("SUPABASE_SECRET_KEY")
    assert auth_settings.load_admin_settings() is None


def test_a_token_refused_for_any_other_reason_says_so_in_plain_words() -> None:
    signer = TestSigner()
    verifier, _ = verifier_for(signer)
    later = int(time.time()) + 3600
    token = signer.token(USER, nbf=later)  # not valid yet: none of the named refusals
    with pytest.raises(InvalidToken) as refused:
        verifier.verify(token)
    assert str(refused.value) == "the token was not accepted"


def test_a_signed_in_user_never_shows_its_id() -> None:
    user = SignedInUser(id=USER)
    assert repr(user) == "SignedInUser(id=<hidden>)" and str(USER) not in repr(user)


def test_a_request_during_the_first_fetch_waits_for_it_instead_of_being_refused() -> None:
    """The race behind CI's failure on main (f7c0432): the first fetch had set its time but had no keys yet, so a second
    request saw no keys and no fetch allowed, and was refused "no signing key could be had". It now waits for that
    fetch, and only one fetch is made."""
    signer = TestSigner()
    fetch = FakeKeyFetch(jwks(signer))
    started, gate = threading.Event(), threading.Event()

    def slow() -> Any:
        started.set()
        gate.wait(5)  # the project's key set, slow to answer
        return fetch()

    keys = KeySet(slow, clock=Clock())
    first: list[str] = []
    worker = threading.Thread(target=lambda: first.append(keys.key_for(signer.kid).key_id or ""))
    worker.start()
    assert started.wait(5)
    threading.Timer(0.2, gate.set).start()
    assert keys.key_for(signer.kid).key_id == signer.kid  # waited, never refused
    worker.join(5)
    assert first == [signer.kid] and fetch.calls == 1


def test_a_request_waiting_on_a_first_fetch_that_fails_is_refused_with_no_second_fetch() -> None:
    signer = TestSigner()
    fetch = FakeKeyFetch(jwks(signer))
    fetch.fail = True
    started, gate = threading.Event(), threading.Event()

    def slow() -> Any:
        started.set()
        gate.wait(5)
        return fetch()

    keys = KeySet(slow, clock=Clock())
    refused: list[str] = []

    def first() -> None:
        with contextlib.suppress(auth_keys.AuthUnavailable):
            keys.key_for(signer.kid)
        refused.append("first")

    worker = threading.Thread(target=first)
    worker.start()
    assert started.wait(5)
    threading.Timer(0.2, gate.set).start()
    with pytest.raises(auth_keys.AuthUnavailable):
        keys.key_for(signer.kid)  # waited for the first fetch, which failed: refused, and no fetch of its own
    worker.join(5)
    assert refused == ["first"] and fetch.calls == 1


@pytest.mark.timing
def test_the_wait_for_a_fetch_under_way_is_bounded() -> None:
    signer = TestSigner()
    fetch = FakeKeyFetch(jwks(signer))
    keys = KeySet(fetch, clock=Clock(), deadline_s=0.1)
    assert keys._fetching.acquire()  # a fetch that never ends, as far as this request can tell
    try:
        began = time.monotonic()
        with pytest.raises(auth_keys.AuthUnavailable):
            keys.key_for(signer.kid)
        assert time.monotonic() - began < 3.0  # its deadline and a second, never forever
    finally:
        keys._fetching.release()
    assert fetch.calls == 0


def test_with_no_keys_and_no_fetch_allowed_a_request_is_refused_at_once() -> None:
    signer = TestSigner()
    fetch = FakeKeyFetch(jwks(signer))
    fetch.fail = True
    keys = KeySet(fetch, clock=Clock())
    for _ in range(2):  # the second comes inside the gap: no fetch, refused straight away
        with pytest.raises(auth_keys.AuthUnavailable):
            keys.key_for(signer.kid)
    assert fetch.calls == 1


def test_threads_share_one_key_set_safely() -> None:
    signer = TestSigner()
    fetch = FakeKeyFetch(jwks(signer))
    keys = KeySet(fetch, clock=Clock())
    found: list[str] = []
    workers = [threading.Thread(target=lambda: found.append(keys.key_for(signer.kid).key_id or "")) for _ in range(4)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(5)
    assert found == [signer.kid] * 4 and fetch.calls == 1  # one fetch for all of them
