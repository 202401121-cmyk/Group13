"""The all-services smoke command's other answers (scripts/smoke_apis.py), offline: httpx.MockTransport stands in for
every service, every key is fake, and .env is never read."""

from __future__ import annotations

import io
import runpy
import sys
from collections.abc import Callable

import dotenv
import httpx
import pytest

from scripts import smoke_apis
from tests.unit.test_smoke_apis import ALL_KEYS, chat, healthy

Handler = Callable[[httpx.Request], httpx.Response]


def _run(argv: list[str], handler: Handler, env: dict[str, str] | None = None) -> tuple[int, str, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    stream = io.StringIO()
    real = sys.stdout
    sys.stdout = stream
    try:
        code = smoke_apis.main(
            argv, env=ALL_KEYS if env is None else env, http=httpx.Client(transport=httpx.MockTransport(record))
        )
    finally:
        sys.stdout = real
    return code, stream.getvalue(), seen


def _row(out: str, service: str) -> str:
    return next(line for line in out.splitlines() if line.split() and line.split()[0] == service)


def _except(host: str, response: httpx.Response) -> Handler:
    """Every service healthy but the one at `host`."""
    return lambda request: response if request.url.host == host else healthy(request)


def test_a_pool_model_whose_reply_lacks_ok_fails_on_its_own_row() -> None:
    code, out, seen = _run(["--only", "groq"], lambda request: chat("Sure thing"))
    assert code == 1 and seen
    assert "openai/gpt-oss-120b: the reply did not contain OK" in out


def test_a_search_with_no_results_fails() -> None:
    no_results = httpx.Response(200, json={"organic": [], "credits": 1})
    code, out, _ = _run(["--only", "serper", "--include", "serper"], _except("google.serper.dev", no_results))
    assert code == 1
    assert _row(out, "serper").endswith("answered, but with no search results")


def test_reddit_without_an_access_token_fails() -> None:
    code, out, seen = _run(["--only", "reddit"], _except("www.reddit.com", httpx.Response(200, json={})))
    assert code == 1 and [r.url.host for r in seen] == ["www.reddit.com"]
    assert _row(out, "reddit").endswith("no access token in Reddit's answer")


def test_a_refused_reddit_listing_gives_its_status_only() -> None:
    refused = httpx.Response(403, text="made-up body that must not be shown", headers={"retry-after": "60"})
    code, out, _ = _run(["--only", "reddit"], _except("oauth.reddit.com", refused))
    assert code == 1
    assert _row(out, "reddit").endswith("HTTP 403 (key not allowed, or quota used up)")
    assert "made-up body" not in out and "retry-after: 60" in out


def test_youtube_without_the_test_video_fails() -> None:
    empty = httpx.Response(200, json={"items": []})
    code, out, _ = _run(["--only", "youtube"], _except("www.googleapis.com", empty))
    assert code == 1
    assert _row(out, "youtube").endswith("answered, but the public test video was not found")


def test_jina_answering_with_other_text_fails() -> None:
    other = httpx.Response(200, text="Title: Something else")
    code, out, _ = _run(["--only", "jina"], _except("r.jina.ai", other))
    assert code == 1
    assert _row(out, "jina").endswith("answered, but not with the test page's text")


def test_jina_without_a_key_uses_the_free_limit() -> None:
    code, out, seen = _run(["--only", "jina"], healthy, env={})
    assert code == 0 and "Authorization" not in seen[0].headers
    assert _row(out, "jina").endswith("read example.com without a key (the lower free limit)")


def test_an_unusable_recorded_thread_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke_apis, "make_source", lambda **fields: None)
    with pytest.raises(ValueError, match="the recorded thread is not a usable source"):
        smoke_apis.extraction_message({})


def test_with_no_env_given_it_loads_dotenv_and_reads_the_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in smoke_apis.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("JINA_API_KEY", "fake-jina-key-DO-NOT-LEAK")
    loaded: list[bool] = []
    monkeypatch.setattr(smoke_apis, "load_dotenv", lambda: loaded.append(True))
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return healthy(request)

    assert smoke_apis.main(["--only", "jina"], http=httpx.Client(transport=httpx.MockTransport(record))) == 0
    assert loaded == [True]
    assert seen[0].headers["Authorization"] == "Bearer fake-jina-key-DO-NOT-LEAK"
    out = capsys.readouterr().out
    assert _row(out, "jina").endswith("read example.com with JINA_API_KEY") and "DO-NOT-LEAK" not in out


def test_running_the_module_refuses_an_unknown_service_before_any_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.smoke_apis", "--only", "made_up_service"])
    monkeypatch.delitem(sys.modules, "scripts.smoke_apis", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.smoke_apis", run_name="__main__")
    assert stop.value.code == 2
    assert "unknown service(s): made_up_service" in stream.getvalue()
