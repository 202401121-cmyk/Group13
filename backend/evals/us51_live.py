"""US-51's live runs (S5-13, D-55): the paraphrase pairs and the personas' shared brief, through the real pipeline.

Run from backend/:  python -m evals.us51_live           (adds to evals/results/us51-live.json.gz; resumes)
                    python -m evals.us51_live --final   (S6-11: a fresh record, evals/results/us51-live-final.json.gz)

It calls real APIs: run it by hand, never in CI or pytest, and only after 05:30 IST (00:00 UTC, when the day's caps
start again). What it runs:
- Personas: one search for the shared brief on the smartphone fixed criteria set (config/criteria_fallback.yaml),
  every question skipped. Its decide input is recorded, so evals/metrics_report.py can run decide once per persona on
  the same verified values: only the priorities differ.
- Paraphrases (pairs p01 to p10): both requests of a pair, back to back on the same day, as the CLI runs a search:
  intake, criteria, the interview, then the pipeline. One simulated shopper answers both interviews (S4-3's
  simulator: a hidden weight per criterion, the category's default plus seeded noise, answered with the nearest rough
  level and a seeded 15% chance of the neighbouring one). Its seed is the pair's id and the criterion's key, so the
  two requests of a pair get the same answers to the same questions and differ only in wording. The top pick of each
  is recorded.

Budget (D-55 item 4), across days: LLM 300 in all; each search at most Serper 12, Reddit archive 14, Jina 4 and
Firecrawl 2. Before each search (each pair: both of its searches) it checks today's counts in usage.json against the
day caps in config/research.yaml. Without room it stops for the day, and the next run resumes. usage.json is only read
here; the app counts every call itself, and this script never edits it.

The record holds each search's top pick (a product id and name) and its final decide input (Om, 27 Nov 2026). In
that input, every Reddit or video-comment word in a value is replaced by the marker as it is written, by the same
function a saved search uses (app/research/retention.py, D-53); numbers, product names and the rule's words stay, and
community signals are left out (decide never reads them). The picks the unmarked input gives (each persona's, and the
popularity scenario) are decided before the write and kept beside it, so the report can keep the live picks wherever
the marked input decides otherwise. No unmarked copy is written anywhere. The record never holds a quote, a source's
text or a link. A failed search is recorded as failed, with a fixed reason, and is not run again: a pair with one is
not matched (US-51). The personas' one search, if it fails, is tried once more on a later run.

S6-11 (US-51, #83; D-101, D-107): `--final` makes a fresh record beside the first, which is kept for before and after.
The inputs, the simulated shopper and every rule above are the same; only each search's share differs, fixed before
any result: Serper at most 6 a search (FINAL_PER_SEARCH), as the app's own research cap, with Firecrawl's share raised
to 7 credits, as D-101 sends what Serper can't serve to Firecrawl. The record keeps its share, and each run reads the
share from its record.
"""

from __future__ import annotations

import gzip
import io
import json
import os
import random
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from app.contracts import CriteriaSet, DecideInput, Intent, InterviewState, InterviewTurn, RoughLevel, SearchRequest
from app.pipeline import SAMPLE_NOTE
from app.research.retention import without_reddit_text

from .interview_sim import FLIP_RATE, NOISE_SD, nearest_level, neighbour_level
from .run_baselines import RESULTS_DIR
from .us51_decide import persona_pick, scenario
from .us51_inputs import Pair, Persona, read_all, shared_criteria

LIVE_RECORD = RESULTS_DIR / "us51-live.json.gz"  # gzip: 21 decide inputs are 6 MB of JSON, 0.15 MB packed
FINAL_RECORD = RESULTS_DIR / "us51-live-final.json.gz"  # S6-11: the fresh record; LIVE_RECORD stays as it was
FINAL_STORY = "US-51 (S6-11): paraphrase consistency and the personas' shared brief, live, on the final code"
RUNNER = "python -m evals.us51_live (live)"
FINAL_RUNNER = "python -m evals.us51_live --final (live)"
LLM_TOTAL = 300
PER_SEARCH = {"serper": 12, "reddit": 14, "jina": 4, "firecrawl": 2}  # the run budget's names (evals/live_briefs.py)
FINAL_PER_SEARCH = {"serper": 6, "reddit": 14, "jina": 4, "firecrawl": 7}  # S6-11 (D-107): Serper 6, the rest Firecrawl
DAY_NAMES = {"serper": "serper", "reddit": "reddit_archive", "jina": "jina", "firecrawl": "firecrawl"}  # usage.json's
UNLIMITED = 10**6  # the run budget's own ceiling for a per-search service: each search's share is what holds it
MAX_SOURCES = 8  # EXTRACT_MAX_SOURCES, as the live briefs: a search stays near 12 model calls
MAX_TURNS = 40
SKIP = "Skip"
SHOPPER_SEED = "us51"
IST = timedelta(hours=5, minutes=30)
DAY_STARTS_IST = 5 * 60 + 30  # 05:30 IST is 00:00 UTC, when the day's caps start again
FAILED = (
    "needs a clarification",
    "the interview did not finish",
    "the search failed",
    "no product ranked",
    "no product was scored",  # decide lists unscored products by name (S3-10b): no pick, never the first name
    "the result was sample data",  # a stage fell back to example data (S4-35): never a real pick
)
SHARED_TRIES = 2  # the personas' one search: a failed one is tried once more, on a later run
ALL_RUN = "every search has run"
PERSONAS = "personas"

Answer = Callable[[str, float], RoughLevel | None]  # a criterion's key and default weight -> a level, or None (skip)


@dataclass
class Outcome:
    """One search: whether it finished, its top pick, and its final decide input (for the personas and popularity)."""

    finished: bool
    why: str | None = None
    category: str | None = None
    top: dict[str, str] | None = None
    ranked: int = 0
    decide_input: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    live: dict[str, Any] = field(default_factory=dict)  # the picks decided on the unmarked input, before the write

    def as_record(self) -> dict[str, Any]:
        return {
            "finished": self.finished,
            "why": self.why,
            "category": self.category,
            "top": self.top,
            "ranked": self.ranked,
            **self.extra,
            **self.live,
            "decide_input": self.decide_input,
        }


def shopper_level(pair_id: str, key: str, default_weight: float) -> RoughLevel:
    """The pair's simulated shopper's answer to one criterion: the same for the same pair and key, whichever request."""
    rng = random.Random(f"{SHOPPER_SEED}:{pair_id}:{key}")
    weight = min(10.0, max(0.0, default_weight + rng.gauss(0.0, NOISE_SD)))
    level = nearest_level(weight)
    return neighbour_level(level, weight) if rng.random() < FLIP_RATE else level


def skip_all(key: str, default_weight: float) -> RoughLevel | None:
    """The personas' shared search: every question skipped, so its rubric is the set's default weights."""
    return None


def pair_shopper(pair_id: str) -> Answer:
    def answer(key: str, default_weight: float) -> RoughLevel | None:
        return shopper_level(pair_id, key, default_weight)

    return answer


def kept_input(inp: DecideInput, result: Any) -> tuple[dict[str, Any], int]:
    """The decide input as recorded, and how many of its values became the marker. Every Reddit or video-comment
    word in a value, or an alternative's, is replaced by the marker at the write, by the same function a saved search
    uses (app/research/retention.py, D-53), reading the result's own sources and citations: a value keeps its words
    only if every claim behind it is cited from a source known not to be Reddit. Numbers, product names and the
    rule's words stay. Community signals are left out (decide never reads them; their notes are text)."""
    data = inp.model_dump(mode="json")
    shell = {
        "sources": [source.model_dump(mode="json") for source in result.sources],
        "citations": [citation.model_dump(mode="json") for citation in result.citations],
        "products": [{"values": data["values"]}],
    }
    values = without_reddit_text(shell)["products"][0]["values"]
    marked = sum(before != after for before, after in zip(data["values"], values, strict=True))
    kept: dict[str, Any] = DecideInput.model_validate({**data, "values": values, "community": []}).model_dump(
        mode="json"
    )
    return kept, marked


@dataclass
class App:
    """The app's own calls, one search's worth. Tests pass fakes."""

    start_request: Callable[[str], Intent]
    make_criteria: Callable[[Intent], CriteriaSet]
    interview_turn: Callable[[InterviewTurn], Any]
    new_session_id: Callable[[], str]
    run_search: Callable[[SearchRequest], tuple[Any, DecideInput | None]]  # the result, and decide's last input


def real_app() -> App:
    """The live app's calls, with decide recorded so its last input can be kept."""
    from app.api.sessions import new_session_id
    from app.pipeline import InMemoryResultStore, PipelineRunner, default_search_stages
    from app.presearch import interview_turn, make_criteria, start_request

    from .enrich_coverage import Recorder

    def run_search(request: SearchRequest) -> tuple[Any, DecideInput | None]:
        stages = default_search_stages()
        decide = Recorder(stages.decide)
        stages.decide = decide  # the stage, recorded (evals/enrich_coverage.py)
        result = PipelineRunner(stages, InMemoryResultStore()).run(request)
        inputs = [inp for inp, _ in decide.calls if isinstance(inp, DecideInput)]
        return result, (inputs[-1] if inputs else None)

    return App(start_request, make_criteria, interview_turn, new_session_id, run_search)


def _turn(step: Any, level: RoughLevel | None) -> InterviewTurn:
    if level is None:
        return InterviewTurn(state=step.state, reply_text=SKIP)
    return InterviewTurn(state=step.state, level=level)


def search(
    app: App, query: str, answer: Answer, criteria: CriteriaSet | None, personas: Sequence[Persona] = ()
) -> Outcome:
    """One search as the CLI runs it. `answer` answers each question; `criteria`, when given, replaces the criteria
    stage's (the personas' fixed set). Any failure is recorded with a fixed reason, never its text."""
    category: str | None = None
    try:
        intent = app.start_request(query)
        category = intent.category
        if not intent.ready_for_research:
            return Outcome(False, FAILED[0], category)
        chosen = criteria if criteria is not None else app.make_criteria(intent)
        if chosen.category != intent.category:  # the fixed set's category (D-55 item 3): its keys are the personas'
            label = chosen.category.replace("_", " ").capitalize()
            intent = Intent.model_validate(
                {**intent.model_dump(), "category": chosen.category, "category_label": label}
            )
        defaults = {c.key: c.default_weight for c in chosen.criteria}
        state = InterviewState(session_id=app.new_session_id(), intent=intent, criteria=chosen)
        step = app.interview_turn(InterviewTurn(state=state))
        for _ in range(MAX_TURNS):
            if step.kind == "finished" or step.question is None:
                break
            key = step.question.criterion_key
            step = app.interview_turn(_turn(step, answer(key, defaults[key]) if key in defaults else None))
        if step.rubric is None:
            return Outcome(False, FAILED[1], category)
        result, decided = app.run_search(
            SearchRequest(session_id=state.session_id, raw_query=query, rubric=step.rubric)
        )
    except Exception as exc:  # the app failing is this search's failure, recorded; never the run's end
        print(f"   failed: {type(exc).__name__}")
        return Outcome(False, FAILED[2], category)
    return outcome_of(result, decided, category, personas)


def outcome_of(
    result: Any, decided: DecideInput | None, category: str | None, personas: Sequence[Persona] = ()
) -> Outcome:
    """The search's top pick, read by the contracts. Outside the app's try: a fault here is this script's own, so it
    stops the run before another search is spent, and nothing is recorded for this one. With a decide input, the
    picks it gives unmarked are kept beside it (Om, 27 Nov 2026): its popularity scenario, and for the shared brief
    each persona's pick. The report decides again on the marked input and keeps these where the two differ."""
    if SAMPLE_NOTE in (result.coverage_note or ""):
        return Outcome(False, FAILED[5], category)  # example data: its decide input is not what was shown
    kept: dict[str, Any] | None = None
    live: dict[str, Any] = {}
    if decided is not None:
        kept, marked = kept_input(decided, result)
        live = {"marked_values": marked, "live_scenario": scenario(decided)}
        if personas:
            live["live_picks"] = {persona.id: persona_pick(decided, persona)["top"] for persona in personas}
    ranked = list(result.decision.ranked) if result.decision is not None else []
    if not ranked:
        return Outcome(False, FAILED[3], category, decide_input=kept, live=live)
    first = ranked[0]
    if first.score is None:
        return Outcome(False, FAILED[4], category, decide_input=kept, live=live)
    names = {summary.product.id: summary.product.name for summary in result.products}
    top = first.product_id
    return Outcome(True, None, category, {"id": top, "name": names.get(top, top)}, len(ranked), kept, live=live)


# --- the day's room, and the run -------------------------------------------------------------------------------------


def after_day_start(now: datetime) -> bool:
    """True from 05:30 IST on (00:00 UTC): before then, a run would spend the end of the day's caps."""
    ist = now.astimezone(UTC) + IST
    return ist.hour * 60 + ist.minute >= DAY_STARTS_IST


def day_room(
    today: Mapping[str, int],
    per_day: Mapping[str, int | None],
    searches: int,
    per_search: Mapping[str, int] = PER_SEARCH,
) -> list[str]:
    """What today's caps can't fit for this many searches, each at its per-search share. Empty when all fit."""
    short: list[str] = []
    for service, need in per_search.items():
        name = DAY_NAMES[service]
        cap = per_day.get(name)
        left = None if cap is None else cap - today.get(name, 0)
        if left is not None and left < need * searches:
            short.append(f"{name} ({left} left today, {need * searches} needed)")
    return short


def new_record(final: bool = False) -> dict[str, Any]:
    per_search = FINAL_PER_SEARCH if final else PER_SEARCH
    return {
        "story": FINAL_STORY if final else "US-51 (S5-13): paraphrase consistency and the personas' shared brief, live",
        "runner": FINAL_RUNNER if final else RUNNER,
        "budget": {"llm_in_all": LLM_TOTAL, "per_search": dict(per_search), "extract_max_sources": MAX_SOURCES},
        "calls_used": {"llm": 0, **dict.fromkeys(per_search, 0)},
        "runs": [],
        "pairs": {},
        PERSONAS: None,
    }


def load_record(path: Path = LIVE_RECORD) -> dict[str, Any]:
    """The record so far (gzip-packed JSON), or a new one."""
    if not path.exists():
        return new_record()
    record: dict[str, Any] = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
    return record


def write_record(record: Mapping[str, Any], path: Path = LIVE_RECORD) -> None:
    """Written whole or not at all: a copy first, then moved over the record, so a stop mid-write never loses days."""
    copy = path.with_name(f"{path.name}.writing")
    text = (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8")  # LF only
    copy.write_bytes(gzip.compress(text, mtime=0))  # no time in the header: the same record, the same bytes
    os.replace(copy, path)


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Room:
    """Today's counts and caps (usage.json and research.yaml), the run budget's guard, and where the record goes."""

    today: Callable[[], Mapping[str, int]]
    per_day: Mapping[str, int | None]
    budget: Any  # evals.live_briefs.LiveBudget, installed
    commit: str
    save: Callable[[Mapping[str, Any]], None]
    now: Callable[[], datetime] = utc_now
    base: dict[str, int] = field(default_factory=dict)  # the record's counts when this process began


def todo(record: Mapping[str, Any], pairs: Sequence[Pair]) -> list[Pair]:
    """The pairs with a search still to run."""
    return [p for p in pairs if not {"a", "b"} <= set(record["pairs"].get(p.id, {}))]


def shared_due(record: Mapping[str, Any]) -> bool:
    """The personas' search still to run: never run, or failed and not yet tried SHARED_TRIES times."""
    shared = record[PERSONAS]
    return shared is None or (not shared["finished"] and shared.get("tries", 1) < SHARED_TRIES)


def searches_left(record: Mapping[str, Any], pairs: Sequence[Pair]) -> int:
    pending = sum(2 - len(set(record["pairs"].get(p.id, {})) & {"a", "b"}) for p in pairs)
    return pending + shared_due(record)


def counted(room: Room, record: dict[str, Any]) -> None:
    """The record's counts: what it held when this process began, and everything the guard counted since, a stage
    thread finishing after its search included."""
    record["calls_used"] = {s: room.base.get(s, 0) + room.budget.used.get(s, 0) for s in record["calls_used"]}


def shares(record: Mapping[str, Any]) -> dict[str, int]:
    """Each search's share of the per-search services, as the record was begun with."""
    return {service: int(need) for service, need in record["budget"]["per_search"].items()}


def one(room: Room, record: dict[str, Any], left: int, run_one: Callable[[], Outcome]) -> dict[str, Any]:
    """One search inside its share: an even part of the LLM budget left, and the record's per-search share. Its calls
    join the record's."""
    share = {"llm": max(0, (LLM_TOTAL - record["calls_used"]["llm"]) // max(1, left)), **shares(record)}
    before = dict(room.budget.used)
    started = time.monotonic()
    with room.budget.share(**share):
        outcome = run_one()
    calls = {service: room.budget.used.get(service, 0) - before.get(service, 0) for service in record["calls_used"]}
    counted(room, record)
    outcome.extra = {
        "calls": calls,
        "seconds": round(time.monotonic() - started, 1),
        "date": room.now().date().isoformat(),
        "commit": room.commit,
    }
    return outcome.as_record()


def run(
    app: App,
    room: Room,
    record: dict[str, Any],
    pairs: Sequence[Pair],
    shared_brief: str,
    personas: Sequence[Persona] = (),
) -> str:
    """Every search still to run, in order (the personas' brief, then each pair), until the day has no room or the
    LLM budget is spent. The record is saved after each search. Returns why it stopped."""
    if not room.base:  # this process's first run: the guard counts from here
        room.base = dict(record["calls_used"])
    if not after_day_start(room.now()):
        return "before 05:30 IST: run after the day's caps start again"
    if shared_due(record):
        short = day_room(room.today(), room.per_day, 1, shares(record))
        if short:
            return f"no room today for the personas' search: {'; '.join(short)}"
        criteria = shared_criteria()
        earlier = record[PERSONAS]
        print("\n== the personas' shared brief")
        asked = partial(search, app, shared_brief, skip_all, criteria, personas)
        done = one(room, record, searches_left(record, pairs), asked)
        tries = 1 if earlier is None else earlier.get("tries", 1) + 1
        record[PERSONAS] = {**done, "tries": tries, "criteria": criteria.model_dump(mode="json")}
        if earlier is not None:  # the failed try, kept as it was recorded
            record[PERSONAS]["earlier"] = {k: v for k, v in earlier.items() if k not in ("criteria", "earlier")}
        room.save(record)
    for pair in todo(record, pairs):
        short = day_room(room.today(), room.per_day, 2, shares(record))
        if short:
            return f"no room today for pair {pair.id}: {'; '.join(short)}"
        if record["calls_used"]["llm"] >= LLM_TOTAL:
            return f"the LLM budget of {LLM_TOTAL} is spent"
        sides = record["pairs"].setdefault(pair.id, {})
        for side, query in (("a", pair.a), ("b", pair.b)):
            if side in sides:
                continue
            print(f"\n== {pair.id} {side}")
            asked = partial(search, app, query, pair_shopper(pair.id), None)
            sides[side] = one(room, record, searches_left(record, pairs), asked)
            room.save(record)
    return ALL_RUN


def main(
    argv: Sequence[str] | None = None,
    app: App | None = None,
    room: Room | None = None,
    path: Path | None = None,
) -> int:
    """Run what's left; `app` and `room` are the live ones unless a test passes its own. With `--final`, the record is
    S6-11's (FINAL_RECORD, unless `path` is given)."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in ([], ["--final"]):
        print("usage: python -m evals.us51_live [--final]", file=sys.stderr)
        return 2
    final = args == ["--final"]
    path = path or (FINAL_RECORD if final else LIVE_RECORD)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    inputs = read_all()
    record = load_record(path) if path.exists() or not final else new_record(final=True)
    if room is None:
        room = live_room(record)
        room.save = partial(write_record, path=path)
    why = "stopped before it finished"  # an interrupt or this script's own fault: the counts are still saved
    try:
        why = run(app or real_app(), room, record, inputs.pairs, inputs.shared_brief, inputs.personas)
    finally:
        counted(room, record)
        record["runs"].append({"date": room.now().date().isoformat(), "commit": room.commit, "stopped": why})
        room.save(record)
    print(f"\n{why}. Calls used in all: {record['calls_used']}")
    return 0


def live_room(record: Mapping[str, Any]) -> Room:
    """The real counts, caps and guard: every httpx call in the process is counted and refused past its share."""
    from dotenv import load_dotenv

    from app.research.settings import load_research_settings
    from app.research.usage import UsageBook
    from scripts.eval_trust import current_commit

    from .live_briefs import LiveBudget

    load_dotenv()  # the keys stay in the environment; nothing here prints them
    os.environ["EXTRACT_MAX_SOURCES"] = str(MAX_SOURCES)
    os.environ["MATCHER"] = "fuzzy"  # the default (S3-15), stated so a developer's .env can't change it
    caps = load_research_settings().caps
    budget = LiveBudget({"llm": LLM_TOTAL - record["calls_used"]["llm"], **dict.fromkeys(shares(record), UNLIMITED)})
    budget.install()  # kept until the process ends: a stage thread still running after a search counts too
    per_day = {name: caps[name].per_day for name in DAY_NAMES.values() if name in caps}
    return Room(UsageBook(caps).today, per_day, budget, current_commit(), write_record)


if __name__ == "__main__":
    raise SystemExit(main())
