"""The LLM smoke script's other paths (scripts/smoke_llm.py), offline: every provider is an httpx.MockTransport, every
key is fake, and .env is never read."""

from __future__ import annotations

import io
import runpy
import sys
from types import SimpleNamespace

import dotenv
import httpx
import pytest

import app.llm.providers
from app.contracts import Provider
from app.llm import load_llm_config
from scripts import smoke_llm

FAKE_KEY = "sk-test-smoke-DO-NOT-LEAK"
REPLY = {"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {"prompt_tokens": 9, "completion_tokens": 4}}


def _client(response: httpx.Response, seen: list[httpx.Request] | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return response

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for settings in load_llm_config().providers:
        monkeypatch.delenv(settings.api_key_env, raising=False)
    monkeypatch.setattr(smoke_llm, "load_dotenv", lambda: None)


def test_a_reply_that_is_not_the_json_asked_for_is_a_failure() -> None:
    reply = {"choices": [{"message": {"content": "pong, not json"}}], "usage": {}}
    settings = load_llm_config().provider(Provider.GROQ)
    row = smoke_llm.check(settings, "openai/gpt-oss-20b", FAKE_KEY, _client(httpx.Response(200, json=reply)))
    assert (row.works, row.note) == ("no", "replied, but not with the expected JSON")


def test_a_provider_with_no_limits_of_its_own_has_no_line() -> None:
    groq = load_llm_config().provider(Provider.GROQ)
    unlimited = groq.model_validate(
        {
            **groq.model_dump(),
            "requests_per_second": None,
            "requests_per_minute": None,
            "tokens_per_minute": None,
            "daily_tokens": None,
            "requests_per_day": None,
        }
    )
    assert smoke_llm.our_limits(SimpleNamespace(providers=[unlimited])) == []  # type: ignore[arg-type]


def test_main_prints_rate_limit_headers_and_skips_the_limits_note_when_there_are_none(
    no_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(load_llm_config().provider(Provider.GROQ).api_key_env, FAKE_KEY)
    headers = {"x-ratelimit-remaining-requests": "29", "x-ratelimit-limit-requests": "30"}
    monkeypatch.setattr(
        smoke_llm, "build_http_client", lambda _: _client(httpx.Response(200, json=REPLY, headers=headers))
    )
    monkeypatch.setattr(smoke_llm, "our_limits", lambda config: [])
    stream = io.StringIO()  # a plain stream: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    assert smoke_llm.main() == 0
    out = stream.getvalue()
    assert "Our own limits" not in out
    assert "\ngroq rate-limit headers:\n  x-ratelimit-limit-requests: 30\n  x-ratelimit-remaining-requests: 29\n" in out
    assert FAKE_KEY not in out


def test_running_the_module_with_no_keys_calls_nothing(no_keys: None, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)  # the fresh module imports this one
    monkeypatch.setattr(app.llm.providers, "build_http_client", lambda _: _client(httpx.Response(599), seen))
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.smoke_llm"])
    monkeypatch.delitem(sys.modules, "scripts.smoke_llm", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.smoke_llm", run_name="__main__")
    assert stop.value.code == 0
    assert seen == []
    assert "skipped" in stream.getvalue() and "not set" in stream.getvalue()
