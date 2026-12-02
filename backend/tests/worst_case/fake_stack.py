"""The backend the merge browser test runs against (US-50, DECIDED 2): the real app and its API, with fake LLM
providers, the search's stub stages and the database off. No key is read and no call leaves the machine.

- **Fake providers:** the same fake LLM client the test suite uses (tests/fakes/llm.py). With no canned answer it
  answers as every provider down would, so intake takes its keyword rules, criteria their fixed family set, and the
  interview its fixed questions: what the shopper sees when the providers are down, never a made-up answer.
- **The search:** every stage as its Sprint 1 stub (research's example sources, extract's example claims, decide's
  example ranking), so a result always comes back, labelled a sample. Two stubs show a little more, for the final
  journeys (US-50): the first claim read from the example Reddit thread "may be promotional" (US-36), and decide ranks
  its "can't tell" product in the unchecked tier (US-31), so the results show both tiers.
- **The database is off:** nothing is saved.
- **`--stage-seconds`:** each stage first waits this long (0 by default), so a search lasts long enough for a browser
  test to cut its progress stream while it is still going (US-53).
- **`--accounts`:** for the signed-in journeys (US-50): a database kept in this process's memory instead (saved
  searches, share links), memory with a stand-in embedding model, and sign-in checked against a local test key
  (tests/fakes/auth.py). Routes for the browser test only, never in the app: POST /fake/session signs a made-up
  shopper in, shaped as supabase-js keeps a session; PUT /fake/database turns that database down or back up
  (docs/drills.md section 3), and GET /api/health reports it.

    python -m tests.worst_case.fake_stack --port 8100 --frontend-origin http://localhost:3200   (from backend/)
"""

from __future__ import annotations

import argparse
import os
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

import app.main as app_main
import app.presearch as presearch_flow
from app.api import SearchRuns, load_run_settings
from app.api.account import get_account_store, get_memory_controls
from app.api.presearch import get_llm, get_memory, get_request_store
from app.auth import get_token_verifier
from app.commerce import CommerceStage
from app.contracts import (
    SCHEMA_VERSION,
    Claim,
    DecideInput,
    DecideResult,
    ExtractInput,
    ExtractionResult,
    SourceType,
    StageContext,
    examples,
)
from app.db import DbHealth, InMemoryRequestStore, NullRequestStore
from app.decide import DecideStage
from app.enrich import EnrichStage
from app.entities import MatchStage
from app.explain import TemplateExplainStage
from app.extract import ExtractStage
from app.main import Housekeeping, create_app
from app.memory import InMemoryPreferenceStore, MemoryService, load_memory_settings
from app.pipeline import DatabaseResultStore, PipelineRunner, SearchStages
from app.research import ResearchStage
from app.verify import VerifyStage
from tests.fakes.auth import TestSigner, verifier_for
from tests.fakes.llm import FakeLLMClient
from tests.unit.memory.fakes import WordEmbedder, ready_holder

# Process settings for the launcher only (never set by the tests that build the app): no database, no model downloads,
# no Reddit archive, whatever a developer's .env holds. An empty value wins over the .env file.
OFFLINE = {"DATABASE_URL": "", "MEMORY": "off", "MATCHER": "fuzzy", "NLI": "off", "REDDIT_SOURCE": "off"}


class FlaggedExtract(ExtractStage):
    """Extract's stub, with the first claim it reads from the example Reddit thread labelled "may be promotional", as it
    reads like an advert (US-36). That claim backs the best match's keyboard comfort, the first main reason on its card.
    """

    def run(self, inp: ExtractInput, ctx: StageContext) -> ExtractionResult:
        out = super().run(inp, ctx)
        if inp.source.type is not SourceType.REDDIT or not out.claims:
            return out
        first, *rest = out.claims
        flagged = Claim.model_validate(
            {**first.model_dump(), "promotional": True, "promotional_reason": "promotional_wording"}
        )
        return ExtractionResult.model_validate({**out.model_dump(), "claims": [flagged, *rest]})


class TieredDecide(DecideStage):
    """Decide's stub, with its "can't tell" product ranked in the unchecked tier (US-31): both tiers on the page."""

    def run(self, inp: DecideInput, ctx: StageContext) -> DecideResult:
        return examples.decision_with_unchecked_tier()

    def fallback(self, inp: DecideInput, ctx: StageContext, error: Exception) -> DecideResult:
        return examples.decision_with_unchecked_tier()


def stub_stages() -> SearchStages:
    """Every search stage as its Sprint 1 stub, extract's and decide's as above; explain's template, which has no stub
    left (US-20)."""
    return SearchStages(
        research=ResearchStage(),
        extract=FlaggedExtract(),
        match=MatchStage(),
        verify=VerifyStage(),
        enrich=EnrichStage(),
        decide=TieredDecide(),
        explain=TemplateExplainStage(),
        commerce=CommerceStage(),
    )


class Slowed:
    """A stage that waits `seconds` before it runs, never holding a lock; its fallback is the stage's own."""

    def __init__(self, real: Any, seconds: float) -> None:
        self.real = real
        self.name = real.name
        self.is_placeholder = getattr(real, "is_placeholder", False)
        self.seconds = seconds

    def run(self, inp: Any, ctx: StageContext) -> Any:
        threading.Event().wait(self.seconds)
        return self.real.run(inp, ctx)

    def fallback(self, inp: Any, ctx: StageContext, error: Exception) -> Any:
        return self.real.fallback(inp, ctx, error)


def slowed(stages: Callable[[], SearchStages], seconds: float) -> Callable[[], SearchStages]:
    """`stages`, each made to wait `seconds` first; unchanged for 0."""
    if seconds <= 0:
        return stages

    def build() -> SearchStages:
        built = stages()
        for stage in fields(built):
            setattr(built, stage.name, Slowed(getattr(built, stage.name), seconds))
        return built

    return build


@dataclass
class Accounts:
    """--accounts: a database in this process's memory (down while `requests.fail` is set), memory with a stand-in
    embedding model, and a local key that signs made-up shoppers in. Nothing leaves the machine."""

    requests: InMemoryRequestStore = field(default_factory=InMemoryRequestStore)
    signer: TestSigner = field(default_factory=TestSigner)
    memory: MemoryService = field(
        default_factory=lambda: MemoryService(
            load_memory_settings(env={"MEMORY": "on"}), ready_holder(WordEmbedder()), InMemoryPreferenceStore()
        )
    )

    def session(self) -> dict[str, Any]:
        """A new made-up shopper, signed in: the session as supabase-js keeps it in the browser after sign-in."""
        user = uuid.uuid4()
        now = int(time.time())
        expires_at = now + 3600
        return {
            "access_token": self.signer.token(user, exp=expires_at, iat=now),
            "token_type": "bearer",
            "expires_in": 3600,
            "expires_at": expires_at,
            "refresh_token": uuid.uuid4().hex,  # never used: the token outlives a test
            "user": {
                "id": str(user),
                "aud": "authenticated",
                "role": "authenticated",
                "app_metadata": {"provider": "google", "providers": ["google"]},
                "user_metadata": {"full_name": "Test Shopper"},
                "created_at": datetime.now(UTC).isoformat(),
            },
        }


class DatabaseSwitch(BaseModel):
    """PUT /fake/database's body: true turns the database down, false brings it back."""

    model_config = ConfigDict(extra="forbid")

    down: bool


def _with_accounts(app: FastAPI, accounts: Accounts) -> None:
    """The signed-in routes on `accounts`, health from its database, and the browser test's own routes."""
    verifier, _ = verifier_for(accounts.signer)
    app.dependency_overrides[get_token_verifier] = lambda: verifier
    app.dependency_overrides[get_account_store] = lambda: accounts.requests
    app.dependency_overrides[get_memory] = lambda: accounts.memory
    app.dependency_overrides[get_memory_controls] = lambda: accounts.memory
    app.router.routes[:] = [r for r in app.router.routes if not (isinstance(r, APIRoute) and r.path == "/api/health")]

    def health() -> dict[str, str]:
        database: DbHealth = accounts.requests.health()
        return {"status": "ok", "schema_version": SCHEMA_VERSION, "database": database}

    def database(switch: DatabaseSwitch) -> dict[str, str]:
        accounts.requests.fail = switch.down
        return {"database": accounts.requests.health()}

    routes = APIRouter()
    routes.get("/api/health")(health)
    routes.post("/fake/session")(accounts.session)
    routes.put("/fake/database")(database)
    app.include_router(routes)


def build_app(
    frontend_origin: str = "",
    stages: Callable[[], SearchStages] = stub_stages,
    accounts: Accounts | None = None,
) -> FastAPI:
    """The app with fake providers, `stages` for every search and the database off, or `accounts` in its place."""
    app = create_app(env={"FRONTEND_ORIGINS": frontend_origin} if frontend_origin else {})
    llm = FakeLLMClient()
    requests = accounts.requests if accounts is not None else NullRequestStore()
    app.dependency_overrides[get_llm] = lambda: llm
    app.dependency_overrides[get_request_store] = lambda: requests
    if accounts is not None:
        _with_accounts(app, accounts)
    app.state.search_runs.close()
    saves = DatabaseResultStore(requests)  # the database off: nothing is saved, and the result says so
    app.state.search_runs = SearchRuns(lambda: PipelineRunner(stages(), saves), load_run_settings({}))
    app.state.housekeeping = Housekeeping(app.state.search_runs)
    return app


def main(argv: Sequence[str] | None = None) -> int:
    import uvicorn

    parser = argparse.ArgumentParser(prog="python -m tests.worst_case.fake_stack")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--frontend-origin", default="http://localhost:3200")
    parser.add_argument("--stage-seconds", type=float, default=0.0, help="each stage waits this long first")
    parser.add_argument("--accounts", action="store_true", help="a database in memory, sign-in and memory")
    args = parser.parse_args(argv)
    os.environ.update(OFFLINE)
    # This process only: the interview's shared client (asked for when a typed reply needs it) is the fake one too, and
    # the plain POST /api/search route runs the stubs as the run routes do, so no typed reply or search reaches a
    # real provider, whatever keys the machine holds.
    fake = FakeLLMClient()
    presearch_flow.default_llm = lambda: fake
    app_main.default_search_stages = stub_stages
    accounts = Accounts() if args.accounts else None
    app = build_app(args.frontend_origin, slowed(stub_stages, args.stage_seconds), accounts)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
