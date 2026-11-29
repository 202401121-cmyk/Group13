"""A made-up world for a category the app has never seen, a pressure washer (US-35 #80, DECIDED 2 and 5).

Every module in it is the real one. Fakes stand only at the outside edges, where a live search would leave the
machine: the LLM providers (ScriptedLLM, in place of the provider calls) and the internet (FakeWeb, an HTTP
transport that answers Serper's web search and shopping, the review sites and the Reddit archive). Research,
extraction, enrichment and commerce build their own clients, parse the replies and make their own sources.
The database is off (an in-memory store). Nothing here is in any config file: "pressure_washer" is a category intake
names from the shopper's own words, the criteria stage writes its criteria, and everything after reads the rubric.

- ScriptedLLM answers each task the way a provider would, from what it is sent: intake names the category it reads,
  criteria come back as seven made-up ones, and extraction reads "X scored N out of 10 for key." lines from the
  source it is given, so every quote is the source's own text. A task it has no script for is unavailable, as a
  provider that is down: that stage uses its own fallback, as it would live.
- Spy wraps a real stage and keeps what crossed into it and out of it, so a boundary test can check that what one
  module gave is what the next one read. Everything else on the stage (its hooks, `baseline`, `is_placeholder`) is
  the real stage's.

Every product, site, price, quote and request here is made up.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import httpx
import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from pydantic import BaseModel

from app.commerce import ShoppingCommerceStage
from app.contracts import (
    CriteriaSet,
    DataClass,
    Difficulty,
    Intent,
    InterviewState,
    InterviewStep,
    InterviewTurn,
    LLMTask,
    LLMUnavailable,
    SearchRequest,
    SearchResult,
    StageContext,
)
from app.criteria.store import InMemoryCriteriaStore
from app.decide import WeightedDecideStage
from app.enrich import PriceLookupStage
from app.entities import ModelMatchStage
from app.explain import ExplainStage
from app.extract import GuardedExtractStage
from app.intake import lexicon
from app.interview import AdaptiveInterviewStage
from app.pipeline import InMemoryResultStore, PipelineRunner, ResultStore, SearchStages
from app.presearch import make_criteria, start_request
from app.research import LiveResearchStage
from app.research.cache import ResearchCache
from app.research.reddit import subreddits
from app.research.reddit.base import IntervalLimiter
from app.research.reddit.settings import RedditSettings
from app.research.settings import ProviderCap, ResearchSettings
from app.research.shopping import SerperShopping
from app.research.usage import UsageBook
from app.verify import TrustVerifyStage

T = TypeVar("T", bound=BaseModel)

SLUG = "pressure_washer"
LABEL = "Pressure washer"
QUERY = "best pressure washer for washing my car and bike at home under 15000"
SITES = ("washerworld.example", "cleanreviews.example")

# The criteria the made-up provider writes for it: seven, one of them value for money, in plain words.
CRITERIA: list[dict[str, Any]] = [
    {
        "key": "cleaning_power",
        "label": "Cleaning power",
        "definition": "How well the water jet lifts mud and dirt off a car or a floor.",
        "default_weight": 9,
    },
    {
        "key": "water_use",
        "label": "Water use",
        "definition": "How little water it needs to clean the same area.",
        "default_weight": 6,
    },
    {
        "key": "ease_of_use",
        "label": "Ease of use",
        "definition": "How simple it is to set up, hold and put away after washing.",
        "default_weight": 6,
    },
    {
        "key": "build_durability",
        "label": "Build durability",
        "definition": "How well it keeps working after many washes without leaks.",
        "default_weight": 7,
    },
    {
        "key": "noise_level",
        "label": "Noise level",
        "definition": "How quiet the motor is while it runs, so neighbours are not bothered.",
        "default_weight": 4,
    },
    {
        "key": "hose_length",
        "label": "Hose length",
        "definition": "How far the hose reaches, so you can walk round the car without moving it.",
        "default_weight": 5,
    },
    {
        "key": "value_for_money",
        "label": "Value for money",
        "definition": "How much you get for the price you pay, compared with other choices.",
        "is_value_for_money": True,
        "default_weight": 6,
    },
]
KEYS = [c["key"] for c in CRITERIA]

# name -> (brand, score on every criterion on the first site, on the second site, on Reddit)
PRODUCTS: dict[str, tuple[str, int, int, int]] = {
    "AquaJet 140": ("AquaJet", 9, 9, 8),
    "Torrent Pro 2000": ("Torrent", 7, 8, 7),
    "Splash Mini 110": ("Splash", 5, 6, 5),
}
TOP = "AquaJet 140"
SHOWN = ["AquaJet 140", "Splash Mini 110"]  # in that order
OVER_BUDGET = "Torrent Pro 2000"  # its store price is above the request's 15,000
REPLIES = ["High", "Medium", "Low", "Skip", "High", "Medium", "Skip", "Skip"]  # buttons: read in code, no LLM call

_LINE = re.compile(r"(?P<product>[A-Z][\w ]*?) scored (?P<score>\d+) out of 10 for (?P<key>[a-z_]+)\.")


def page_text(column: int, keys: Sequence[str] = KEYS) -> str:
    """A review page or thread: one line per product and criterion, as a reviewer would rate them."""
    lines = [f"We tested {len(PRODUCTS)} pressure washers on a muddy car and a garden path."]
    for name, row in PRODUCTS.items():
        lines += [f"{name} scored {row[column]} out of 10 for {key}." for key in keys]
    return "\n".join(lines)


def page_url(site: str) -> str:
    return f"https://www.{site}/best-pressure-washers"


def extraction_reply(user: str) -> dict[str, Any]:
    """What a provider would read from one source: its own lines, word for word, as claims."""
    claims = [
        {
            "product_mention": found["product"],
            "criterion_key": found["key"],
            "score": float(found["score"]),
            "quote": found[0],
            "polarity": "positive" if int(found["score"]) >= 6 else "negative",
        }
        for found in _LINE.finditer(user)
    ]
    names = sorted({c["product_mention"] for c in claims})
    mentions = [{"raw_name": n, "is_product": True, "brand": PRODUCTS[n][0] if n in PRODUCTS else None} for n in names]
    return {"mentions": mentions, "claims": claims}


@dataclass
class SentCall:
    task: LLMTask
    data_class: DataClass
    user: str


class ScriptedLLM:
    """Implements LLMClient: the made-up providers. `down` lists the tasks no provider answers."""

    def __init__(self, down: frozenset[LLMTask] = frozenset()) -> None:
        self.down = down
        self.calls: list[SentCall] = []
        self._lock = threading.Lock()
        self.scripts: dict[LLMTask, Callable[[str], dict[str, Any]]] = {
            LLMTask.DETECT_INTENT: lambda _: {"category": "pressure washer", "use_case": "washing a car and a bike"},
            LLMTask.GENERATE_CRITERIA: lambda _: {"criteria": CRITERIA},
            LLMTask.EXTRACT_CLAIMS: extraction_reply,
        }

    def complete(
        self,
        task: LLMTask,
        system: str,
        user: str,
        schema: type[T],
        *,
        data_class: DataClass,
        difficulty: Difficulty,
        search_id: str | None = None,
        max_output_tokens: int = 1024,
    ) -> T:
        with self._lock:
            self.calls.append(SentCall(task, data_class, user))
        script = self.scripts.get(task)
        if script is None or task in self.down:
            raise LLMUnavailable(f"made-up providers: none answers {task.value}")
        return schema.model_validate_json(json.dumps(script(user)))

    def tasks(self) -> list[LLMTask]:
        return [call.task for call in self.calls]


class Spy:
    """A real stage, with what crossed into it and out of it kept. Hooks and attributes are the stage's own."""

    def __init__(self, stage: Any) -> None:
        self.stage = stage
        self.inputs: list[Any] = []
        self.outputs: list[Any] = []
        self.fallbacks = 0
        self._lock = threading.Lock()

    @property
    def name(self) -> Any:
        return self.stage.name

    @property
    def is_placeholder(self) -> bool:
        return bool(self.stage.is_placeholder)

    def __getattr__(self, attr: str) -> Any:
        return getattr(self.stage, attr)

    def run(self, inp: Any, ctx: StageContext) -> Any:
        with self._lock:
            self.inputs.append(inp)
        out = self.stage.run(inp, ctx)
        with self._lock:
            self.outputs.append(out)
        return out

    def fallback(self, inp: Any, ctx: StageContext, error: Exception) -> Any:
        with self._lock:
            self.fallbacks += 1
        return self.stage.fallback(inp, ctx, error)


PRICES: dict[str, str] = {"AquaJet 140": "₹12,990", "Torrent Pro 2000": "₹16,490", "Splash Mini 110": "₹5,990"}
SUBREDDIT = "PressureWashing"  # made up for this world: only a copy of reddit_subreddits.yaml ever names it
THREAD_TITLE = "Which pressure washer for a car?"
KEY = "not-a-real-key"
ARCHIVE = "arctic-shift.photon-reddit.com"


class FakeWeb:
    """The internet, as the real clients reach it: an httpx transport that answers Serper's web search and shopping,
    the two review sites (with no robots.txt) and the Arctic Shift archive, and refuses everything else (404). Every
    request is kept, so a test can see where the app sent what."""

    def __init__(self, keys: Sequence[str] = KEYS) -> None:
        self.keys = list(keys)
        self.requests: list[httpx.Request] = []
        self._lock = threading.Lock()
        self.posted = datetime.now(UTC) - timedelta(days=5)  # recent: the archive is asked for the last months

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._answer))

    def asked(self, host: str, path: str = "") -> list[httpx.Request]:
        with self._lock:
            return [r for r in self.requests if r.url.host == host and r.url.path.startswith(path)]

    def shopping_queries(self) -> list[str]:
        return [str(json.loads(r.content)["q"]) for r in self.asked("google.serper.dev", "/shopping")]

    def _answer(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            self.requests.append(request)
        host, path = request.url.host, request.url.path
        if host == "google.serper.dev" and path == "/search":
            organic = [{"title": "Best pressure washers", "link": page_url(s), "snippet": "Our picks."} for s in SITES]
            return httpx.Response(200, json={"organic": organic})
        if host == "google.serper.dev" and path == "/shopping":
            return httpx.Response(200, json={"shopping": self._listings(json.loads(request.content)["q"])})
        for i, site in enumerate(SITES):
            if host == f"www.{site}" and path == "/best-pressure-washers":
                return _html(page_text(i + 1, self.keys))
        if host == ARCHIVE and path == "/api/posts/search":
            wanted = request.url.params.get("subreddit") == SUBREDDIT
            return httpx.Response(200, json={"data": [self._post()] if wanted else []})
        if host == ARCHIVE and path == "/api/comments/search":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404)

    def _post(self) -> dict[str, Any]:
        return {
            "id": "1pw0001",
            "name": "t3_1pw0001",
            "subreddit": SUBREDDIT,
            "title": THREAD_TITLE,
            "selftext": page_text(3, self.keys),
            "author": "made_up_washer_owner",
            "created_utc": int(self.posted.timestamp()),
            "over_18": False,
            "num_comments": 12,
            "score": 40,
            "permalink": f"/r/{SUBREDDIT}/comments/1pw0001/which_pressure_washer_for_a_car/",
        }

    def _listings(self, query: str) -> list[dict[str, Any]]:
        return [
            {
                "title": f"{name} High Pressure Washer for Car and Bike, 1600 W",
                "source": "Made-up Store",
                "link": f"https://madeupstore.example/{name.lower().replace(' ', '-')}",
                "price": price,
                "position": 1,
            }
            for name, price in PRICES.items()
            if name.casefold() in query.casefold()
        ]


def _html(text: str) -> httpx.Response:
    lines = "".join(f"<p>{line}</p>" for line in text.split("\n"))
    body = f"<!doctype html><html><head><title>Best pressure washers</title></head><body>{lines}</body></html>"
    return httpx.Response(200, text=body, headers={"content-type": "text/html; charset=utf-8"})


def _book() -> UsageBook:
    caps = {
        "serper": ProviderCap(per_search=6, per_day=60),
        "reddit_archive": ProviderCap(per_search=14, per_day=100),
        "pages": ProviderCap(per_search=24, per_day=100),
    }
    return UsageBook(caps, path=None)


def wire(monkeypatch: Any, web: FakeWeb, tmp_path: Path, *, reddit: bool = False) -> None:
    """Where a live run would build its clients, build them on the fake internet. Only keys that are not real are set;
    Firecrawl, Jina and YouTube have none, as on a machine without them.

    `reddit`: the category added to copies of categories.yaml and reddit_subreddits.yaml, a few lines of config and no
    code (the subreddit list takes only a category categories.yaml names). Without them, as config stands, the new
    category has no subreddit, so the archive is never asked."""
    for module in ("app.research.stage", "app.enrich.stage"):  # enrich's fact look-up builds its own (D-101)
        monkeypatch.setattr(f"{module}.build_research_client", web.client)
        monkeypatch.setattr(f"{module}.load_dotenv", lambda: None)
    monkeypatch.setattr(
        "app.research.stage.load_reddit_settings",
        lambda: RedditSettings(mode="archive", archives=("arctic_shift",), user_salt="made-up-salt"),
    )
    monkeypatch.setenv("SERPER_API_KEY", KEY)
    for name in ("FIRECRAWL_API_KEY", "JINA_API_KEY", "YOUTUBE_API_KEY"):
        monkeypatch.setenv(name, "")
    if reddit:
        known = yaml.safe_load(lexicon.DEFAULT_LEXICON_PATH.read_text(encoding="utf-8"))
        known["categories"].append({"slug": SLUG, "label": LABEL, "family": "generic", "synonyms": ["pressure washer"]})
        lexicon_copy = tmp_path / "categories.yaml"
        lexicon_copy.write_text(yaml.safe_dump(known, sort_keys=False), encoding="utf-8")
        monkeypatch.setattr(lexicon, "DEFAULT_LEXICON_PATH", lexicon_copy)
        raw = yaml.safe_load(subreddits.DEFAULT_SUBREDDITS_PATH.read_text(encoding="utf-8"))
        raw["categories"][SLUG] = [SUBREDDIT]
        copy = tmp_path / "reddit_subreddits.yaml"
        copy.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        monkeypatch.setattr(subreddits, "DEFAULT_SUBREDDITS_PATH", copy)


@dataclass
class World:
    """The fake edges and a spy on every stage, for one search."""

    llm: ScriptedLLM
    web: FakeWeb
    spies: dict[str, Spy] = field(default_factory=dict)

    def stages(self) -> SearchStages:
        settings = ResearchSettings(review_domains=SITES, max_youtube_videos=0, min_page_chars=1, cache_on=False)
        http = self.web.client()

        def shopping() -> SerperShopping:
            return SerperShopping(http, KEY, cache=ResearchCache(enabled=False), limiter=IntervalLimiter(0.0))

        real: dict[str, Any] = {
            "research": LiveResearchStage(settings=settings, youtube=None, usage=_book()),
            "extract": GuardedExtractStage(self.llm),
            "match": ModelMatchStage(),
            "verify": TrustVerifyStage(),
            "enrich": PriceLookupStage(shopping(), usage=_book(), settings=settings),
            "decide": WeightedDecideStage(),
            "explain": ExplainStage(self.llm),
            "commerce": ShoppingCommerceStage(shopping(), usage=_book(), settings=settings),
        }
        self.spies = {name: Spy(stage) for name, stage in real.items()}
        return SearchStages(**self.spies)


def new_world(
    monkeypatch: Any,
    tmp_path: Path,
    down: frozenset[LLMTask] = frozenset(),
    keys: Sequence[str] = KEYS,
    *,
    reddit: bool = False,
) -> World:
    """Two review sites and a Reddit thread that rate the same three made-up pressure washers on `keys`."""
    web = FakeWeb(keys)
    wire(monkeypatch, web, tmp_path, reddit=reddit)
    world = World(ScriptedLLM(down), web)
    monkeypatch.setattr("app.presearch.default_llm", lambda: world.llm)  # what enrich's fact call is given
    return world


@dataclass
class Presearch:
    intent: Intent
    criteria: CriteriaSet
    step: InterviewStep


def presearch(llm: ScriptedLLM, query: str = QUERY, replies: list[str] = REPLIES) -> Presearch:
    """Intake, criteria and the interview, as the API runs them, answering with buttons until it finishes."""
    intent = start_request(query, llm=llm)
    criteria = make_criteria(intent, llm=llm, store=InMemoryCriteriaStore())
    state = InterviewState(session_id="sess_" + "a1" * 12, intent=intent, criteria=criteria)
    stage = AdaptiveInterviewStage()
    ctx = StageContext(search_id="presearch", time_limit_s=5)
    step = stage.run(InterviewTurn(state=state), ctx)
    for reply in replies:
        if step.kind == "finished":
            break
        step = stage.run(InterviewTurn(state=step.state, reply_text=reply), ctx)
    while step.kind != "finished":
        step = stage.run(InterviewTurn(state=step.state, reply_text="Skip"), ctx)
    return Presearch(intent, criteria, step)


def search(world: World, before: Presearch, store: ResultStore | None = None) -> SearchResult:
    """The search, from the interview's rubric, through all eight stages. The database is off unless `store` says."""
    assert before.step.rubric is not None
    request = SearchRequest(session_id=before.step.state.session_id, raw_query=QUERY, rubric=before.step.rubric)
    return PipelineRunner(world.stages(), store or InMemoryResultStore()).run(request)


def names(result: SearchResult) -> dict[str, str]:
    return {p.product.id: p.product.name for p in result.products}


def ranked_names(result: SearchResult) -> list[str]:
    assert result.decision is not None
    by_id: Mapping[str, str] = names(result)
    return [by_id[r.product_id] for r in result.decision.ranked]


__all__ = ["LABEL", "QUERY", "SLUG", "TOP", "Presearch", "ScriptedLLM", "Spy", "World", "new_world", "presearch"]
