"""US-50: the fake stack the merge browser test starts (tests/worst_case/fake_stack.py). Its intake answers by rules, a
search ends with a result, nothing is saved, and its launcher turns everything that could leave the machine off."""

from __future__ import annotations

import dataclasses
import os
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.contracts as C
from tests.fakes.llm import FakeLLMClient
from tests.unit.api.test_evidence_route import finished, start
from tests.worst_case import fake_stack


def test_the_fake_stack_answers_by_rules_and_a_search_ends_with_a_result_never_saved() -> None:
    with TestClient(fake_stack.build_app("http://localhost:3200")) as client:
        intake = client.post("/api/presearch/intake", json={"text": "Laptop for coding under 80k"})
        assert intake.status_code == 200
        assert intake.json()["intent"]["detected_by"] == "rules"  # the fake providers never answer
        run = finished(client, start(client))
        assert run.status is C.SearchRunStatus.DONE and run.result is not None
        assert run.result.saved is False  # the database is off
        assert client.get("/api/health").json()["database"] == "off"
        preflight = client.options(
            "/api/presearch/intake",
            headers={"Origin": "http://localhost:3200", "Access-Control-Request-Method": "POST"},
        )
        assert preflight.headers.get("access-control-allow-origin") == "http://localhost:3200"


def test_the_launcher_turns_off_what_could_leave_the_machine_and_serves_the_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.main as app_main
    import app.presearch as presearch_flow

    monkeypatch.setattr(presearch_flow, "default_llm", presearch_flow.default_llm)  # put back after the test
    monkeypatch.setattr(app_main, "default_search_stages", app_main.default_search_stages)
    served: list[dict[str, Any]] = []
    for name in fake_stack.OFFLINE:
        monkeypatch.setenv(name, "on")  # put back after the test, whatever the launcher sets
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: served.append({"app": app, **kw}))
    assert fake_stack.main(["--port", "8123", "--frontend-origin", "http://localhost:3123"]) == 0
    assert all(os.environ[name] == value for name, value in fake_stack.OFFLINE.items())
    (call,) = served
    assert (call["host"], call["port"]) == ("127.0.0.1", 8123)
    assert isinstance(presearch_flow.default_llm(), FakeLLMClient)  # a typed interview reply never reaches a provider
    assert app_main.default_search_stages is fake_stack.stub_stages  # nor does the plain search route


@pytest.mark.timing
def test_stage_seconds_slow_every_stage_so_a_browser_test_can_cut_a_running_stream() -> None:
    """US-53: with --stage-seconds each stage waits first, and the search still ends with its result."""
    assert fake_stack.slowed(fake_stack.stub_stages, 0) is fake_stack.stub_stages
    stages = fake_stack.slowed(fake_stack.stub_stages, 0.05)()
    assert all(isinstance(getattr(stages, f.name), fake_stack.Slowed) for f in dataclasses.fields(stages))
    app = fake_stack.build_app("http://localhost:3200", fake_stack.slowed(fake_stack.stub_stages, 0.05))
    with TestClient(app) as c:
        began = time.monotonic()
        run = finished(c, start(c))
        assert time.monotonic() - began >= 8 * 0.05
        assert run.status is C.SearchRunStatus.DONE and run.result is not None


def test_a_slowed_stage_runs_and_falls_back_as_its_own_stage_does() -> None:
    class Real:
        name = C.StageName.RESEARCH

        def run(self, inp: Any, ctx: Any) -> str:
            return f"ran {inp}"

        def fallback(self, inp: Any, ctx: Any, error: Exception) -> str:
            return f"fell back {inp} {error}"

    slow = fake_stack.Slowed(Real(), 0)
    assert (slow.name, slow.is_placeholder) == (C.StageName.RESEARCH, False)
    assert slow.run("a", None) == "ran a"  # type: ignore[arg-type]
    assert slow.fallback("b", None, RuntimeError("x")) == "fell back b x"  # type: ignore[arg-type]
