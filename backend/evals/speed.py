"""US-34's speed on 20 briefs (S5-7, D-80 item 5): each interview turn's time, each stage's, and a repeat's.

Run from backend/:  python -m evals.speed            (adds to evals/results/speed.json; resumes where it stopped)
                    python -m evals.speed --report   (the summary from what is recorded; no call)

It calls real APIs: run it by hand, never in CI or pytest, after 05:30 IST (00:00 UTC, when the day's caps start
again). Each brief in evals/briefs/twenty.yaml (written by people, By-hand job 3; b01 to b20) goes through the app's
own API, in this process, as the frontend sends it: intake, criteria, the interview, then POST /api/search/runs, read
until it ends. A seeded shopper answers each question with a rough level (S4-3's simulator: the criterion's default
weight plus seeded noise, the nearest level), so a brief always gets the same answers. The same search is then sent
once more, and the time to its cached answer is kept (US-34: 3 s or less).

Before each brief it checks today's Serper count (usage.json, only read) against the day cap in config/research.yaml:
with less than SERPER_PER_BRIEF left it stops for the day, and the next run carries on. So the 20 briefs may take
several days (By-hand job 7 runs the rest). Every call through httpx is counted, and Serper past SERPER_PER_BRIEF a
brief is refused. The database is off for the run (DATABASE_URL empty), so no search or session is saved anywhere.

Typed turns (S6-8, US-34 criterion 1, US-39):  python -m evals.speed --typed
For b01 to b05, the interview's answers are typed instead of pressed: the team's own made-up reply samples (US-39's
70, tests/golden/interview/replies.json, written by people), in a seeded order per brief, each sent as the reply's text
with no level, through the real interview route, so the classifier (Groq only, private text) reads each one. Each
reply comes TYPED_GAP_S after the step before it, as a shopper types; only the reply's own request is timed. No
search runs and early research is off (EARLY_RESEARCH=off), so nothing goes to Serper; the run's guard allows
TYPED_LLM_BUDGET model requests and nothing else. Each turn records its time, the sample's id and type, the reply type
the interview read, who read it (code, the model, or the keyword fallback), the provider and model that answered, and
each attempt's outcome. The report: the share of typed turns within 5 s, the median, the 90th percentile, the slowest.

The record holds times, statuses, stage names and brief ids only: no request, answer, product or source text.
The report: the share of interview turns within 5 s, the share of searches within 120 s, the slowest stage by its
median time, every search past 150 s (there must be none), and each repeat's time with whether it was cached.
"""

from __future__ import annotations

import io
import json
import os
import random
import statistics
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Protocol

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs

from app.contracts import InterviewQuestion, ReplyType, RoughLevel
from app.interview.answers import understand_reply

from .interview_sim import FLIP_RATE, NOISE_SD, nearest_level, neighbour_level
from .run_baselines import BACKEND, RESULTS_DIR

TWENTY = BACKEND / "evals" / "briefs" / "twenty.yaml"
SPEED_OUT = RESULTS_DIR / "speed.json"
RUNNER = "python -m evals.speed (live)"
BRIEFS_USED = 20
REPLY_SAMPLES = BACKEND / "tests" / "golden" / "interview" / "replies.json"
TYPED_BRIEFS = 5  # S6-8: b01 to b05
TYPED_SEED = "typed"
# A shopper typing takes a while: this gap before each typed reply is never timed. It is live_briefs.py's ANSWER_GAP_S.
# With no gap (S6-8's first run, kept as "back_to_back"), 19 replies used Groq's minute and the rest went to the keyword
# fallback, which no shopper typing at that pace would ever meet.
TYPED_GAP_S = 10.0
TYPED_LLM_BUDGET = 120  # S6-8's live budget: model requests, Groq only (the replies are private)
CLASSIFY_TASK = "classify_reply"
TURN_ROOM = 3  # model requests a typed turn may need: a reading, its hedge, and an answer to the shopper's question
KIND_TYPES = {"answer_then_repeat": "question", "redirect": "off_topic", "rephrase": "unclear"}  # its next step's kind
CODE_QUESTION = InterviewQuestion(id="q_typed", criterion_key="typed", text="How much does this matter to you?")
SERPER_PER_BRIEF = 12  # a brief's most: research's 6 and enrich's 6 (D-78); commerce's shopping look-ups share them
TURN_TARGET_S = 5.0
SEARCH_TARGET_S = 120.0
SEARCH_LIMIT_S = 150.0
REPEAT_TARGET_S = 3.0
POLL_S = 0.5
MAX_TURNS = 40
SHOPPER_SEED = "speed"
LEVEL_WORDS = {RoughLevel.LOW: "Low", RoughLevel.MEDIUM: "Medium", RoughLevel.HIGH: "High"}
LEVEL_WORDS[RoughLevel.GOOD_ENOUGH] = "Good enough"
ENDED = ("done", "partial", "failed", "cancelled")
RAN = ("done", "partial", "failed")  # a search that ran; "within 120 s" counts only "done"


class Api(Protocol):
    """The app's API, as the speed run calls it: a status and a JSON body for each request."""

    def post(self, path: str, body: Mapping[str, Any]) -> tuple[int, Any]: ...

    def get(self, path: str) -> tuple[int, Any]: ...


@dataclass(frozen=True)
class Brief:
    id: str
    category: str
    request: str


def read_briefs(path: Path = TWENTY) -> list[Brief]:
    """b01 to b20, in file order: the first BRIEFS_USED. The rest are for Sprint 6's final study."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = data.get("briefs") if isinstance(data, dict) else None
    if not isinstance(entries, list) or len(entries) < BRIEFS_USED:
        raise ValueError(f"{path.name}: needs {BRIEFS_USED} briefs")
    return [Brief(str(e["id"]), str(e["category"]), str(e["request"])) for e in entries[:BRIEFS_USED]]


def shopper_level(brief_id: str, key: str, default_weight: float) -> RoughLevel:
    """The brief's seeded shopper's answer to one criterion: the same every time for the same brief and key."""
    rng = random.Random(f"{SHOPPER_SEED}:{brief_id}:{key}")
    weight = min(10.0, max(0.0, default_weight + rng.gauss(0.0, NOISE_SD)))
    level = nearest_level(weight)
    return neighbour_level(level, weight) if rng.random() < FLIP_RATE else level


def _timed(call: Callable[[], tuple[int, Any]], clock: Callable[[], float]) -> tuple[int, Any, float]:
    started = clock()
    status, body = call()
    return status, body, round(clock() - started, 3)


def run_brief(api: Api, brief: Brief, clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """One brief through the API. Numbers, statuses and stage names only."""
    record: dict[str, Any] = {"brief": brief.id, "category": brief.category, "turns": []}
    status, intake, seconds = _timed(lambda: api.post("/api/presearch/intake", {"text": brief.request}), clock)
    record["intake_seconds"] = seconds
    if status != 200 or not intake.get("ready_for_research"):
        return {
            **record,
            "finished": False,
            "why": "intake asked a clarification" if status == 200 else "intake failed",
        }
    session = intake["session_id"]
    status, criteria, seconds = _timed(lambda: api.post(f"/api/presearch/{session}/criteria", {}), clock)
    record["criteria_seconds"] = seconds
    if status != 200:
        return {**record, "finished": False, "why": "criteria failed"}
    defaults = {c["key"]: float(c["default_weight"]) for c in criteria["criteria"]}
    status, step, seconds = _timed(lambda: api.post(f"/api/presearch/{session}/interview/start", {}), clock)
    record["turns"].append(seconds)
    for _ in range(MAX_TURNS):
        if status != 200 or step.get("kind") == "finished" or not step.get("question"):
            break
        question = step["question"]
        key = question.get("criterion_key")
        level = shopper_level(brief.id, key, defaults[key]) if key in defaults else None
        body: dict[str, Any] = {"reply_text": "Skip", "question_id": question["id"]}
        if level is not None:
            body |= {"reply_text": LEVEL_WORDS[level], "level": level.value}
        status, step, seconds = _timed(partial(api.post, f"/api/presearch/{session}/interview/reply", body), clock)
        record["turns"].append(seconds)
    if status != 200 or step.get("rubric") is None:
        return {**record, "finished": False, "why": "the interview did not finish"}
    request = {"session_id": session, "raw_query": brief.request, "rubric": step["rubric"]}
    record["search"] = run_search(api, request, clock)
    record["repeat"] = run_search(api, request, clock, stages=False)
    return {**record, "finished": record["search"]["status"] in ("done", "partial")}


def run_search(api: Api, request: Mapping[str, Any], clock: Callable[[], float], stages: bool = True) -> dict[str, Any]:
    """POST /api/search/runs, then the run read until it ends: the time from the post to the end, the status, whether
    it came from the cache and, for a search, each stage's own time."""
    started = clock()
    status, started_run = api.post("/api/search/runs", request)
    if status != 202:
        return {"seconds": round(clock() - started, 3), "status": f"refused ({status})", "cached": False}
    path = f"/api/search/runs/{started_run['search_id']}"
    while True:
        status, state = api.get(path)
        if status != 200 or state.get("status") in ENDED:
            break
        time.sleep(POLL_S)
    seconds = round(clock() - started, 3)
    result = (state or {}).get("result") or {}
    out: dict[str, Any] = {
        "seconds": seconds,
        "status": state.get("status") if status == 200 else f"lost ({status})",
        "cached": bool(result.get("cached")),
    }
    if stages:
        out["stages"] = {r["stage"]: round(r["duration_ms"] / 1000, 3) for r in result.get("stage_reports", [])}
    return out


# --- typed turns (S6-8) ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sample:
    """One of US-39's written replies: its id, its type and its text. Only the id and the type are ever recorded."""

    id: str
    type: str
    reply: str


def read_samples(path: Path = REPLY_SAMPLES) -> list[Sample]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Sample(str(r["id"]), str(r["type"]), str(r["reply"])) for r in data["samples"]]


def typed_order(brief_id: str, samples: Sequence[Sample]) -> list[Sample]:
    """The samples in the brief's own seeded order: the same every run for the same brief."""
    order = list(samples)
    random.Random(f"{TYPED_SEED}:{brief_id}").shuffle(order)
    return order


def _classifications(step: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """Each asked question's reading so far, by question id, from the step's own state."""
    history = ((step.get("state") or {}).get("history")) or []
    out: dict[str, Mapping[str, Any]] = {}
    for asked in history:
        found = asked.get("classification")
        question_id = (asked.get("question") or {}).get("id")
        if isinstance(found, Mapping) and question_id:
            out[str(question_id)] = found
    return out


def read_by_code(text: str) -> bool:
    """Would the interview read this reply in code, before any model (a level, a number or "skip")? The route marks
    those "fallback" too, so only the text itself tells them apart from the keyword fallback."""
    return understand_reply(text, CODE_QUESTION).reply_type is not ReplyType.UNCLEAR


def typed_turn(
    seconds: float,
    sample: Sample,
    read: Mapping[str, Any] | None,
    calls: Sequence[Any],
    *,
    kind: str | None = None,
    corrected: bool = False,
    refused: bool = False,
) -> dict[str, Any]:
    """One typed turn as recorded: numbers and fixed labels only, never the reply's text.

    Who read it: "refused" when the route refused the reply (its time is never counted); "code" when the reply's text
    is one code reads; else "fallback" when the route's reading says so or no attempt answered; "llm" when one did;
    "unknown" when nothing says (no reading kept and no model call logged). Its reply type is the reading the route
    kept on the question, else the one its next step shows: a question answered then asked again, an off-topic reply
    redirected, an unclear one rephrased, or a correction of an earlier question."""
    attempts = [c for c in calls if str(getattr(c, "task", "")) == CLASSIFY_TASK]
    answered = next((c for c in reversed(attempts) if c.outcome == "ok"), None)
    if refused:
        by = "refused"
    elif read_by_code(sample.reply):
        by = "code"
    elif (read or {}).get("classified_by") == "fallback" or (attempts and answered is None):
        by = "fallback"
    elif answered is not None:
        by = "llm"
    else:
        by = "unknown"
    reply_type = (read or {}).get("reply_type") or ("correction" if corrected else KIND_TYPES.get(kind or ""))
    return {
        "seconds": seconds,
        "sample": sample.id,
        "sample_type": sample.type,
        "reply_type": reply_type,
        "step": kind,
        "read_by": by,
        "fallback": by == "fallback",
        "provider": str(answered.provider) if answered is not None else None,
        "model": answered.model if answered is not None else None,
        "attempts": [str(c.outcome) for c in attempts],
    }


def run_typed_brief(
    api: Api,
    brief: Brief,
    samples: Sequence[Sample],
    calls: Callable[[], Sequence[Any]],
    clock: Callable[[], float] = time.monotonic,
    pause: Callable[[float], None] | None = None,
    room: Callable[[], int] | None = None,
) -> dict[str, Any]:
    """One brief's interview with every reply typed, through the API. `calls` reads the model calls made so far; each
    reply comes TYPED_GAP_S after the step before it, as a shopper types, and that gap is never timed. A turn's model
    calls are those logged from its reply until the next reply, so an answer that lands late is still its own. `room`
    says how many model requests the run may still send: with less than TURN_ROOM, the brief stops there."""
    record: dict[str, Any] = {"brief": brief.id, "category": brief.category, "turns": []}
    status, intake, _ = _timed(lambda: api.post("/api/presearch/intake", {"text": brief.request}), clock)
    if status != 200 or not intake.get("ready_for_research"):
        return {
            **record,
            "finished": False,
            "why": "intake asked a clarification" if status == 200 else "intake failed",
        }
    session = intake["session_id"]
    status, _, _ = _timed(lambda: api.post(f"/api/presearch/{session}/criteria", {}), clock)
    if status != 200:
        return {**record, "finished": False, "why": "criteria failed"}
    status, step, _ = _timed(lambda: api.post(f"/api/presearch/{session}/interview/start", {}), clock)
    order = typed_order(brief.id, samples)
    last: tuple[int, dict[str, Any]] | None = None  # the last turn, until its model calls are all in
    why = "the interview did not finish"
    for turn in range(MAX_TURNS):
        if status != 200 or step.get("kind") == "finished" or not step.get("question"):
            break
        if room is not None and room() < TURN_ROOM:
            why = "the run's model budget is spent"
            break
        question_id = step["question"]["id"]
        sample = order[turn % len(order)]
        (pause or time.sleep)(TYPED_GAP_S)
        _settle(record["turns"], last, calls())
        last = None
        before_reads = _classifications(step)
        before = len(calls())
        body = {"reply_text": sample.reply, "question_id": question_id}
        status, step, seconds = _timed(partial(api.post, f"/api/presearch/{session}/interview/reply", body), clock)
        if status != 200:
            record["turns"].append(typed_turn(seconds, sample, None, [], refused=True))
            continue
        reads = _classifications(step)
        made = {
            "sample": sample,
            "read": reads.get(question_id),
            "kind": str(step.get("kind")),
            "corrected": any(reads.get(q) != r for q, r in before_reads.items() if q != question_id),
        }
        record["turns"].append(_made(seconds, made, list(calls())[before:]))
        last = (before, made)
    _settle(record["turns"], last, calls())
    finished = status == 200 and step.get("kind") == "finished"
    return {**record, "finished": finished, **({} if finished else {"why": why})}


def _made(seconds: float, made: Mapping[str, Any], calls: Sequence[Any]) -> dict[str, Any]:
    return typed_turn(seconds, made["sample"], made["read"], calls, kind=made["kind"], corrected=made["corrected"])


def _settle(turns: list[dict[str, Any]], last: tuple[int, dict[str, Any]] | None, calls: Sequence[Any]) -> None:
    """The last turn again, with every model call logged from its reply until now: one that landed late is its own."""
    if last is not None:
        before, made = last
        turns[-1] = _made(turns[-1]["seconds"], made, list(calls)[before:])


def p90(times: Sequence[float]) -> float | None:
    """The 90th percentile by nearest rank: the time 90% of turns were within."""
    if not times:
        return None
    ordered = sorted(times)
    return ordered[max(0, -(-9 * len(ordered) // 10) - 1)]


def typed_summary(typed: Mapping[str, Any]) -> dict[str, Any]:
    """The typed turns' report: the share within 5 s, the median, the 90th percentile and the slowest, with who read
    the replies and which providers answered."""
    turns = [t for b in typed.get("briefs", []) for t in b.get("turns", []) if _measured(t)]
    times = [t["seconds"] for t in turns]
    slowest = max(turns, key=lambda t: t["seconds"], default=None)
    return {
        "briefs": len(typed.get("briefs", [])),
        "turns": len(turns),
        "within_5s": _share(sum(t <= TURN_TARGET_S for t in times), len(times)),
        "median_seconds": round(statistics.median(times), 3) if times else None,
        "p90_seconds": p90(times),
        "slowest": None if slowest is None else {k: slowest[k] for k in ("seconds", "sample", "reply_type", "read_by")},
        "read_by": _counted(turns, "read_by"),
        "providers": _counted(turns, "provider"),
        "reply_types": _counted(turns, "reply_type"),
        "fallbacks": sum(t["fallback"] for t in turns),
        "not_measured": sum(1 for b in typed.get("briefs", []) for t in b.get("turns", []) if not _measured(t)),
    }


def _measured(turn: Mapping[str, Any]) -> bool:
    """A turn the classifier had its chance at: not one the route refused, nor one the run's own budget held back."""
    return turn.get("read_by") != "refused" and not turn.get("budget_refused")


def llm_left(typed: Mapping[str, Any], day: str) -> int:
    """TYPED_LLM_BUDGET less the model requests today's earlier typed runs used: the task's budget holds across runs."""
    runs = [*typed.get("runs", []), *(typed.get("back_to_back") or {}).get("runs", [])]
    used = sum(int((r.get("used") or {}).get("llm", 0)) for r in runs if r.get("date") == day)
    return max(0, TYPED_LLM_BUDGET - used)


def _summarise_typed(typed: dict[str, Any]) -> None:
    """The typed turns' report, and the first run's with no typing gap when it is kept."""
    typed["summary"] = typed_summary(typed)
    if typed.get("back_to_back"):
        typed["back_to_back"]["summary"] = typed_summary(typed["back_to_back"])


def _counted(turns: Sequence[Mapping[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for turn in turns:
        label = str(turn.get(key))
        out[label] = out.get(label, 0) + 1
    return dict(sorted(out.items()))


def run_typed(
    api: Api,
    typed: dict[str, Any],
    briefs: Sequence[Brief],
    samples: Sequence[Sample],
    calls: Callable[[], Sequence[Any]],
    save: Callable[[], None],
    room: Callable[[], int] | None = None,
) -> str:
    """b01 to b05's typed interviews, each not yet recorded, saved after each, while the run's model budget lasts. Why
    it stopped."""
    done = {b["brief"] for b in typed["briefs"]}
    for brief in briefs[:TYPED_BRIEFS]:
        if brief.id in done:
            continue
        if room is not None and room() < TURN_ROOM:
            return f"stopped before {brief.id}: the run's model budget is spent"
        print(f"== {brief.id} (typed)")
        typed["briefs"].append(run_typed_brief(api, brief, samples, calls, room=room))
        save()
    return "every typed brief has run"


# --- the record, the day's room, and the report -----------------------------------------------------------------------


def load_record(path: Path = SPEED_OUT) -> dict[str, Any]:
    if path.exists():
        record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return record
    return {"story": "US-34 (S5-7): speed on the 20 briefs", "runner": RUNNER, "runs": [], "briefs": []}


def write_record(record: Mapping[str, Any], path: Path = SPEED_OUT) -> None:
    copy = path.with_name(f"{path.name}.writing")
    copy.write_bytes((json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))  # LF only
    os.replace(copy, path)


def serper_room(today: Mapping[str, int], per_day: int | None) -> int | None:
    """Serper queries left today, or None with no day cap."""
    return None if per_day is None else per_day - today.get("serper", 0)


def measured(search: Mapping[str, Any]) -> str | None:
    """Why a search's time can't count toward the criteria (None when it can): it never ran (refused, lost) or it came
    from the cache (an earlier run of the same brief within the limit), so its time and stages are not a search's."""
    if search["status"] not in RAN:
        return f"not run: {search['status']}"
    if search.get("cached"):
        return "answered from the cache"
    return None


def summary(record: Mapping[str, Any]) -> dict[str, Any]:
    """The report's numbers from what is recorded. Only searches that ran count; "within 120 s" counts finished ones."""
    briefs = [b for b in record.get("briefs", []) if b.get("search")]
    ran = [b for b in briefs if measured(b["search"]) is None]
    turns = [t for b in record.get("briefs", []) for t in b.get("turns", [])]
    by_stage: dict[str, list[float]] = {}
    for b in ran:
        for stage, seconds in b["search"].get("stages", {}).items():
            by_stage.setdefault(stage, []).append(seconds)
    medians = {stage: round(statistics.median(times), 3) for stage, times in sorted(by_stage.items())}
    slowest = max(medians, key=lambda stage: medians[stage]) if medians else None
    within = sum(b["search"]["status"] == "done" and b["search"]["seconds"] <= SEARCH_TARGET_S for b in ran)
    repeats = [b["repeat"] for b in briefs if b.get("repeat")]
    return {
        "briefs_recorded": len(record.get("briefs", [])),
        "searches": len(ran),
        "turns": len(turns),
        "turns_within_5s": _share(sum(t <= TURN_TARGET_S for t in turns), len(turns)),
        "searches_within_120s": _share(within, len(ran)),
        "stage_median_seconds": medians,
        "slowest_stage": slowest,
        "past_150s": [b["brief"] for b in ran if b["search"]["seconds"] > SEARCH_LIMIT_S],
        "not_measured": {b["brief"]: measured(b["search"]) for b in briefs if measured(b["search"]) is not None},
        "repeats_cached": sum(r["cached"] for r in repeats),
        "repeats_within_3s": sum(r["cached"] and r["seconds"] <= REPEAT_TARGET_S for r in repeats),
        "repeats": len(repeats),
        "not_finished": {b["brief"]: b.get("why") for b in record.get("briefs", []) if not b.get("finished")},
    }


def _share(count: int, total: int) -> float | None:
    return round(count / total, 4) if total else None


def run(
    api: Api,
    record: dict[str, Any],
    briefs: Sequence[Brief],
    room: Callable[[], int | None],
    save: Callable[[Mapping[str, Any]], None],
    budget: Any = None,
) -> str:
    """Each brief not yet recorded, in order, until today's Serper room is short. Saved after each. Why it stopped."""
    done = {b["brief"] for b in record["briefs"]}
    for brief in briefs:
        if brief.id in done:
            continue
        left = room()
        if left is not None and left < SERPER_PER_BRIEF:
            return f"stopped for the day before {brief.id}: {left} Serper queries left, {SERPER_PER_BRIEF} needed"
        print(f"== {brief.id}")
        if budget is not None:
            with budget.share(serper=SERPER_PER_BRIEF):
                record["briefs"].append(run_brief(api, brief))
        else:
            record["briefs"].append(run_brief(api, brief))
        save(record)
    return "every brief has run"


class ClientApi:
    """The app in this process, through FastAPI's test client: the API exactly as the frontend calls it."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def post(self, path: str, body: Mapping[str, Any]) -> tuple[int, Any]:
        response = self.client.post(path, json=dict(body))
        return response.status_code, _json(response)

    def get(self, path: str) -> tuple[int, Any]:
        response = self.client.get(path)
        return response.status_code, _json(response)


def _json(response: Any) -> Any:
    try:
        return response.json()
    except ValueError:
        return {}


def main(argv: Sequence[str] | None = None, path: Path = SPEED_OUT) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in ([], ["--report"], ["--typed"]):
        print("usage: python -m evals.speed [--report | --typed]", file=sys.stderr)
        return 2
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    record = load_record(path)
    if args == ["--report"]:
        record["summary"] = summary(record)
        if record.get("typed"):
            _summarise_typed(record["typed"])
        write_record(record, path)
        print(json.dumps(record["summary"], indent=2))
        return 0
    if args == ["--typed"]:
        typed = record.setdefault("typed", {"story": "US-34 criterion 1 (S6-8): typed turns", "runs": [], "briefs": []})
        why = live_typed(record, path)
        _summarise_typed(typed)
        write_record(record, path)
        print(f"{why}\n{json.dumps(typed['summary'], indent=2)}")
        return 0
    why = live(record, path)
    record["summary"] = summary(record)
    write_record(record, path)
    print(f"{why}\n{json.dumps(record['summary'], indent=2)}")
    return 0


def live(record: dict[str, Any], path: Path) -> str:  # the real app and its real calls: by hand only
    from dotenv import load_dotenv
    from fastapi.testclient import TestClient

    os.environ["DATABASE_URL"] = ""  # no search, request or session is saved by a speed run
    load_dotenv()  # the keys stay in the environment; nothing here prints them
    from app.main import create_app
    from app.research.settings import load_research_settings
    from app.research.usage import UsageBook
    from scripts.eval_trust import current_commit

    from .live_briefs import LiveBudget

    caps = load_research_settings().caps
    book = UsageBook(caps)
    budget = LiveBudget({"serper": 10**6, "llm": 10**6, "reddit": 10**6, "jina": 10**6, "firecrawl": 10**6})
    budget.install()
    commit = current_commit()
    with TestClient(create_app()) as client:
        why = run(
            ClientApi(client),
            record,
            read_briefs(),
            lambda: serper_room(book.today(), caps["serper"].per_day),
            lambda r: write_record(r, path),
            budget,
        )
    record["runs"].append({"date": datetime.now(UTC).date().isoformat(), "commit": commit, "stopped": why})
    return why


def live_typed(record: dict[str, Any], path: Path) -> str:  # the real app and its real model: by hand only
    """The typed turns, live: the database and early research off, and only TYPED_LLM_BUDGET model requests let out."""
    from dotenv import load_dotenv
    from fastapi.testclient import TestClient

    os.environ["DATABASE_URL"] = ""
    os.environ["EARLY_RESEARCH"] = "off"  # no search starts from an answer: nothing goes to Serper
    load_dotenv()  # the keys stay in the environment; nothing here prints them
    from app.main import create_app
    from app.presearch import default_llm
    from scripts.eval_trust import current_commit

    from .live_briefs import LiveBudget

    today = datetime.now(UTC).date().isoformat()
    budget = LiveBudget({"serper": 0, "llm": llm_left(record["typed"], today), "reddit": 0, "jina": 0, "firecrawl": 0})
    budget.install()
    log = getattr(default_llm(), "call_log", None)
    typed = record["typed"]
    with TestClient(create_app()) as client:
        why = run_typed(
            ClientApi(client),
            typed,
            read_briefs(),
            read_samples(),
            lambda: list(getattr(log, "records", [])),
            lambda: write_record(record, path),
            lambda: budget.limits["llm"] - budget.used.get("llm", 0),
        )
    typed["runs"].append({"date": today, "commit": current_commit(), "stopped": why, "used": budget.used})
    return why


if __name__ == "__main__":
    raise SystemExit(main())
