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
from tests.unit.api.test_evidence_route import body, finished, start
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


def test_the_stubs_show_both_tiers_and_a_comment_that_may_be_promotional() -> None:
    """US-50's final journeys: a guest's sample result has an unchecked tier below the ranked products (US-31), and the
    claim behind the best match's keyboard comfort, from the example Reddit thread, may be promotional (US-36)."""
    with TestClient(fake_stack.build_app("http://localhost:3200")) as client:
        result = finished(client, start(client)).result
    assert result is not None and result.decision is not None
    ranked = result.decision.ranked
    assert [r.unchecked for r in ranked] == [[], [], [], ["ram_gb"]]
    sources = {source.id: source for source in result.sources}
    (flagged,) = [c for c in result.citations if c.promotional]
    assert flagged.promotional_reason == "promotional_wording"
    assert sources[flagged.source_id].type is C.SourceType.REDDIT
    best = next(p for p in result.products if p.product.id == ranked[0].product_id)
    keyboard = next(v for v in best.values if v.criterion_key == "keyboard_comfort")
    assert keyboard.supporting_claim_ids == [flagged.claim_id]
    assert len(result.citations) > 1  # one comment flagged, the rest not


def _signed_in(client: TestClient) -> dict[str, str]:
    session = client.post("/fake/session").json()
    assert session["token_type"] == "bearer" and session["expires_at"] > time.time() + 600
    return {"Authorization": f"Bearer {session['access_token']}"}


def _search(client: TestClient, auth: dict[str, str]) -> C.SearchResult:
    response = client.post("/api/search/runs", json=body(), headers=auth)
    assert response.status_code == 202, response.text
    address = f"/api/search/runs/{response.json()['search_id']}"
    deadline = time.monotonic() + 30
    while not client.get(address, headers=auth).json()["finished_at"]:
        assert time.monotonic() < deadline, "the search never ended"
        time.sleep(0.02)
    run = C.SearchRun.model_validate_json(client.get(address, headers=auth).text)
    assert run.result is not None
    return run.result


def test_accounts_sign_in_save_share_and_remember_then_the_database_goes_down_and_searching_still_works() -> None:
    accounts = fake_stack.Accounts()
    with TestClient(fake_stack.build_app("http://localhost:3200", accounts=accounts)) as client:
        assert client.get("/api/health").json()["database"] == "ok"
        auth, other = _signed_in(client), _signed_in(client)
        assert client.get("/api/me", headers=auth).json()["signed_in"] is True
        assert client.get("/api/me", headers={"Authorization": "Bearer made.up.token"}).status_code == 401

        # Saved under its owner only, and shared through a link that works signed out until it is turned off.
        assert _search(client, auth).saved is True
        (saved,) = client.get("/api/me/searches", headers=auth).json()["items"]
        assert client.get("/api/me/searches", headers=other).json()["items"] == []
        link = client.post(f"/api/me/searches/{saved['id']}/share", headers=auth)
        assert link.status_code == 201, link.text
        token = link.json()["path"].rsplit("/", 1)[-1]
        assert client.get(f"/api/share/{token}").status_code == 200
        assert client.delete(f"/api/me/searches/{saved['id']}/share", headers=auth).status_code == 204
        assert client.get(f"/api/share/{token}").status_code == 404

        # Memory is on, with the stand-in model: the controls answer, empty until an interview ends.
        assert accounts.memory.usable
        assert client.get("/api/me/preferences", headers=auth).json() == {"items": []}

        # The drill (docs/drills.md section 3): health says down, saved searches can't be reached, a search still ends.
        assert client.put("/fake/database", json={"down": True}).json() == {"database": "down"}
        assert client.get("/api/health").json()["database"] == "down"
        assert client.get("/api/me/searches", headers=auth).status_code == 503
        assert _search(client, auth).saved is False
        assert client.put("/fake/database", json={"down": False}).json() == {"database": "ok"}
        assert client.get("/api/me/searches", headers=auth).status_code == 200


def test_without_accounts_there_are_no_test_routes_and_health_reads_the_app_s_own_database() -> None:
    with TestClient(fake_stack.build_app("http://localhost:3200")) as client:
        assert client.post("/fake/session").status_code == 404
        assert client.put("/fake/database", json={"down": True}).status_code == 404
        assert client.get("/api/health").json()["database"] == "off"


def test_the_launcher_starts_with_accounts_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as app_main
    import app.presearch as presearch_flow

    monkeypatch.setattr(presearch_flow, "default_llm", presearch_flow.default_llm)
    monkeypatch.setattr(app_main, "default_search_stages", app_main.default_search_stages)
    for name in fake_stack.OFFLINE:
        monkeypatch.setenv(name, "on")
    served: list[Any] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: served.append(app))
    assert fake_stack.main(["--accounts", "--port", "8123"]) == 0
    with TestClient(served[0]) as client:
        assert client.get("/api/health").json()["database"] == "ok"
        assert client.post("/fake/session").status_code == 200
