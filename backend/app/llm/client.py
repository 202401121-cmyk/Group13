"""The one LLM client every stage uses (US-26, US-46). Implements app.contracts.LLMClient.

complete() tries the providers that the routes table in models.yaml gives for the call's data class and
difficulty, skipping any that may not see that class or are unavailable, and re-fits the input to each model.
Bulk tasks rotate through those models (app/llm/pool.py). Before every call it checks the daily token budget,
health (cool-downs and dead keys) and the rate limit. A pool member with no room is left to come back to, so a
free member goes first; if all are busy the call waits for a slot, up to its stage's time limit. A public page that
reaches the pool (Groq, the last resort) never waits for one: the next provider is tried at once (F-6). It retries
invalid output once, moves on after any provider failure, and raises LLMUnavailable when no model answered. It
never invents an answer: the calling stage's fallback decides what happens next.
"""

from __future__ import annotations

import contextvars
import logging
import os
import random
from collections.abc import Collection, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Generic, Literal, Protocol, TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

from app.contracts import (
    PERSONAL_TASKS,
    DataClass,
    Difficulty,
    LLMCallRecord,
    LLMClient,
    LLMTask,
    LLMUnavailable,
    ModelLimits,
    Provider,
)

from .answer_times import AnswerTimes
from .config import LLMConfig, load_llm_config, with_env_overrides
from .errors import (
    AttemptOutcome,
    ConnectionFailed,
    InvalidOutput,
    ProviderFailure,
    ProviderTimeout,
    RateLimited,
    ServerError,
)
from .fitting import CHUNKABLE_TASKS, FitResult, estimate_tokens, fit, merge_chunk_results, reserve_output
from .health import ProviderHealth
from .limits import Booking, DailyTokenBudget, RateLimiter
from .output import RETRIEVED_TEXT_TASKS, build_system_prompt, parse_output
from .pool import ATTEMPT_SHARE, BULK_TASKS, CALL_MARGIN_S, RUNNING_CALL_LOOK_S, ModelPool, time_limit_s
from .providers import Adapter, OpenAICompatibleAdapter, build_http_client, note_no_client
from .retry import Kind, retry_after_of, retry_wait
from .usage import record_use, time_already_spent
from .window import window_until

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

MAX_INVALID_OUTPUT_RETRIES = 1  # retry the same model once, then move on
# S5-6a (US-14): an unusable answer this close to its output room was cut off at it. In the cold live runs of
# 24 Nov 2026, 12 of 13 unusable answers stopped at 1,996 of Gemini's 2,000 (its thinking counts against the room),
# and the one retry, asking for the same room, was cut off again. That retry asks for CUT_OFF_ROOM times the room.
CUT_OFF_SHARE = 0.95
CUT_OFF_ROOM = 2
# D-95 (a): a public page's first extraction attempt may use the call's whole time when no other model on its route
# has room for it at that moment, as the time the share leaves them could not be used. In S5-6a's live runs, 10 of
# Mistral's 12 extraction sends timed out at the 0.6 share's 9 s, while Groq, the only model after it, had no room.
WHOLE_WHEN_ALONE = frozenset({LLMTask.EXTRACT_CLAIMS})
WHOLE_MARGIN_S = 2.0  # one late chunk past an attempt's deadline (providers.py) and the runner's margin
MAX_FAILURE_RETRIES = 1  # US-31: one retry after a timeout, 5xx or connection error (or a 429), then move on

ModelState = Literal["go", "busy", "no"]  # send it; no room yet, come back; or leave this model for this call


# --- the call log -------------------------------------------------------------------------------


class CallLog(Protocol):
    """Where LLMCallRecords go. In memory for now; the llm_calls table comes with the database stories."""

    def record(self, rec: LLMCallRecord) -> None: ...


class InMemoryCallLog:
    """Keeps every record and logs one line per call. Prompt and reply text are never logged."""

    def __init__(self) -> None:
        self.records: list[LLMCallRecord] = []

    def record(self, rec: LLMCallRecord) -> None:
        self.records.append(rec)
        log.info(
            "llm call task=%s class=%s provider=%s model=%s outcome=%s fitted=%s in=%d out=%d ms=%d",
            rec.task.value,
            rec.data_class.value,
            rec.provider.value,
            rec.model,
            rec.outcome,
            rec.fitted,
            rec.input_tokens,
            rec.output_tokens,
            rec.duration_ms,
        )


# --- decisions -----------------------------------------------------------------------------------


def route_models(config: LLMConfig, data_class: DataClass, difficulty: Difficulty) -> list[ModelLimits]:
    """The models of each provider in the route, in route order (a provider's models in models.yaml order)."""
    return [m for provider in config.chain(data_class, difficulty) for m in config.models if m.provider is provider]


def check_data_class(task: LLMTask, data_class: DataClass) -> None:
    """A task whose prompt always carries the shopper's words can only be private. Anything else is a bug."""
    if task in PERSONAL_TASKS and data_class is not DataClass.PRIVATE:
        raise ValueError(f"{task.value} always carries the shopper's words, so its data class must be private")


def allowed_for_class(config: LLMConfig, models: Sequence[ModelLimits], data_class: DataClass) -> list[ModelLimits]:
    """Build rule 8: private and Reddit text never go to a provider that may train on what we send."""
    if data_class is DataClass.PUBLIC:
        return list(models)
    return [m for m in models if not m.trains_on_free_tier and not config.provider(m.provider).trains_on_inputs]


def should_retry(outcome: AttemptOutcome, retries_done: int) -> bool:
    """Only invalid output is retried on the same model, and only once."""
    return outcome == "invalid_output" and retries_done < MAX_INVALID_OUTPUT_RETRIES


def _real_use(error: Exception | None, reported: int, usage_reported: bool) -> int | None:
    """What a finished call counts for in this minute. None keeps what was held, because the real use isn't known."""
    if error is not None:
        return error.used_tokens if isinstance(error, ProviderFailure) else 0
    return reported if usage_reported else None


def planned_tokens(system: str, fitted: FitResult, reserve: int) -> int:
    """The most one attempt may use: every chunk's input plus the output kept free for its answer."""
    return sum(estimate_tokens(system) + estimate_tokens(text) + reserve for text in fitted.texts)


def default_limiters(config: LLMConfig) -> dict[Provider, RateLimiter]:
    """One rate limiter for each provider that has a limit of our own in models.yaml (or .env)."""
    return {
        p.name: RateLimiter(p.requests_per_second, p.tokens_per_minute, requests_per_minute=p.requests_per_minute)
        for p in config.providers
        if p.requests_per_second is not None or p.tokens_per_minute is not None or p.requests_per_minute is not None
    }


# --- the client ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Call(Generic[T]):
    """What stays the same for every model tried during one complete()."""

    task: LLMTask
    data_class: DataClass
    system: str
    schema: type[T]
    search_id: str | None
    limit_s: float
    stage_ends_at: float  # the pool's clock
    first_choice: ModelLimits | None  # whose turn this call claimed
    keep_free: int = 0  # tokens of a pool member's minute this call must leave for shoppers
    route: tuple[ModelLimits, ...] = ()  # every model this call may try, in order (D-95 a)

    @property
    def latest_start(self) -> float:
        return self.stage_ends_at - CALL_MARGIN_S


@dataclass(frozen=True)
class _Plan:
    """One model, with the input fitted to it."""

    model: ModelLimits
    fitted: FitResult
    reserve: int
    planned: int

    @property
    def requests(self) -> int:
        """The HTTP requests this plan sends: one per chunk."""
        return len(self.fitted.texts)


ROOM_LOOK_AGAIN_S = 1.0  # a provider cooling down is looked at again this soon by the public room check


class WrapperLLMClient:
    """Routing by data class, the model pool, fallback, health, budgets, context fitting, one retry, a call log."""

    def __init__(
        self,
        config: LLMConfig,
        adapters: Mapping[Provider, Adapter],
        call_log: CallLog | None = None,
        *,
        health: ProviderHealth | None = None,
        budget: DailyTokenBudget[Provider] | None = None,
        limiters: Mapping[Provider, RateLimiter] | None = None,
        pool: ModelPool | None = None,
        requests: DailyTokenBudget[Provider] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.config = config
        self.adapters = dict(adapters)
        self.call_log: CallLog = call_log if call_log is not None else InMemoryCallLog()
        self.health = health if health is not None else ProviderHealth()
        if budget is None:
            budget = DailyTokenBudget({p.name: p.daily_tokens for p in config.providers})
        self.budget = budget
        # Requests a day, where a provider sets one (OpenRouter's free limit): each attempt counts one.
        if requests is None:
            requests = DailyTokenBudget({p.name: p.requests_per_day for p in config.providers})
        self.requests = requests
        self.limiters = dict(limiters) if limiters is not None else default_limiters(config)
        self.pool = pool if pool is not None else ModelPool(config.pool)
        self.rng = rng if rng is not None else random.Random()  # the retry's jitter (US-31)
        self._reported_missing: set[Provider] = set()
        self._reported_dead: set[tuple[Provider, str | None]] = set()
        # D-101: each model's recent answer times, for the tasks a fastest task is ranked by (models.yaml `fastest`).
        self.times = AnswerTimes()
        self._timed = frozenset(task for each in config.fastest.values() for task in each.measured_by)

    def candidates(self, data_class: DataClass, difficulty: Difficulty) -> list[ModelLimits]:
        """The models to try, in order. The class filter runs again here, whatever the routes table says."""
        routed = route_models(self.config, data_class, difficulty)
        allowed = allowed_for_class(self.config, routed, data_class)
        return self._with_keys([m for m in allowed if self.config.provider(m.provider).available])

    def order(self, task: LLMTask, data_class: DataClass, difficulty: Difficulty) -> list[ModelLimits]:
        """The models to try, in order. Any task but bulk work keeps the route's order.

        Bulk work takes turns across the models that take turns. Every other model follows in the route's order:
        for public pages, a provider that doesn't rotate (DeepSeek, OpenRouter) and Groq's models (the private and
        Reddit pool, the last resort for public pages) sit where the route puts them. Taking no turn, they move no
        rotation.
        """
        routed = self.candidates(data_class, difficulty)
        lead = [m for m in routed if self.config.provider(m.provider).leads]
        return [*lead, *self._order_followers(task, data_class, [m for m in routed if m not in lead])]

    def _order_followers(self, task: LLMTask, data_class: DataClass, models: list[ModelLimits]) -> list[ModelLimits]:
        """The order of the models behind the lead provider."""
        if task in self.config.fastest:
            return self._quickest_first(task, models)
        if task not in BULK_TASKS:
            return self.pool.order(models, data_class, rotate=False)
        turns = [m for m in models if self._takes_turns(m, task, data_class)]
        rest = [m for m in models if not self._takes_turns(m, task, data_class)]
        return [*self.pool.order(turns, data_class, rotate=True), *rest]

    def _quickest_first(self, task: LLMTask, models: Sequence[ModelLimits]) -> list[ModelLimits]:
        """D-101: the models by the median of their measured answers, quickest first; those not measured yet follow, in
        the route's order. A fastest task takes no turn, so no rotation moves."""
        tasks = self.config.fastest[task].measured_by
        medians = [self.times.median((m.provider, m.model), tasks) for m in models]
        ranked = sorted(range(len(models)), key=lambda i: (medians[i] is None, medians[i] or 0.0, i))
        return [models[i] for i in ranked]

    def answer_time_s(
        self,
        task: LLMTask,
        data_class: DataClass,
        difficulty: Difficulty,
        input_tokens: int,
        max_output_tokens: int,
        within_s: float,
    ) -> float | None:
        """D-101: the time to leave a fastest task's one call if it must answer within `within_s`: the answer time of
        the model it would go to by _in_time's rule (its measured 90th percentile, or models.yaml `unmeasured_s` for one
        not measured yet). None when no model could take a call of this size, or the task is not a fastest task."""
        if task not in self.config.fastest:
            return None
        sizes = [(model, input_tokens, max_output_tokens) for model in self.order(task, data_class, difficulty)]
        chosen = self._in_time(task, data_class, sizes, within_s)
        return chosen[0][1] if chosen else None

    def _in_time(
        self, task: LLMTask, data_class: DataClass, sizes: Sequence[tuple[ModelLimits, int, int]], within_s: float
    ) -> list[tuple[ModelLimits, float]]:
        """D-101: the models a fastest task's call may go to, in the order it tries them, each with its answer time
        (measured 90th percentile, or `unmeasured_s`). First those whose room comes in time for an answer within
        `within_s` (the room's wait and the answer time together), quickest first; then those with room now whose
        answer time is longer (an answer may still come sooner). The given sizes are in quickest-first order. A model
        cooling after a failure, or one that could never take the call, is left out. Looks only; books nothing."""
        settings = self.config.fastest[task]
        keep_free = self.pool.keep_free(task)
        fits: list[tuple[ModelLimits, float]] = []
        rest: list[tuple[ModelLimits, float]] = []
        for model, input_tokens, output_tokens in sizes:
            if self.health.state(model.provider, self._member(model)) == "cooling":
                continue
            wait = self._room_in(model, task, input_tokens, output_tokens, keep_free, data_class)
            if wait is None:
                continue
            p90 = self.times.p90((model.provider, model.model), settings.measured_by)
            answer = settings.unmeasured_s if p90 is None else p90
            if wait + answer <= within_s:
                fits.append((model, answer))
            elif wait <= 0:
                rest.append((model, answer))
        return [*fits, *rest]

    def wait_for_public_room(self, task: LLMTask, input_tokens: int, max_output_tokens: int, within_s: float) -> bool:
        """Wait, up to `within_s`, until a provider on the public route has room for a call of this size (US-46).

        True when one has room now, or when none ever could (every model switched off, spent for the day or too
        small): waiting can't help then, and the call may go and say so. False when the time ran out first. It only
        looks: the call itself books its slot, so no per-minute or daily limit can be passed.
        """
        return self.wait_for_room(task, DataClass.PUBLIC, input_tokens, max_output_tokens, within_s)

    def wait_for_room(
        self, task: LLMTask, data_class: DataClass, input_tokens: int, max_output_tokens: int, within_s: float
    ) -> bool:
        """As wait_for_public_room, for any data class's route: a Reddit thread waits for room in Groq's Reddit lane
        (D-95 b, D-76) the same way a public page waits for a public provider."""
        until = self.pool.now() + max(0.0, within_s)
        while True:
            wait = self.room_in(task, data_class, input_tokens, max_output_tokens)
            if wait is None or wait <= 0:
                return True
            left = until - self.pool.now()
            if left <= 0:
                return False
            self.pool.pause(min(wait, left))

    def public_room_in(self, task: LLMTask, input_tokens: int, max_output_tokens: int) -> float | None:
        """Seconds until a model on the public route could take a call of this size (0: now), booking nothing.

        None when none ever could. A model cooling down after a failure may come back, so it is looked at again soon
        rather than counted out. Groq's models, the last resort for a public page, must leave the shoppers' reserve
        free, keep to the public share of their day, and take the page whole at the pool's public answer size.
        """
        return self.room_in(task, DataClass.PUBLIC, input_tokens, max_output_tokens)

    def room_in(self, task: LLMTask, data_class: DataClass, input_tokens: int, max_output_tokens: int) -> float | None:
        """As public_room_in, on this data class's route. For Reddit text, each Groq model's Reddit lane counts too
        (pool.reddit_minute_share, D-76), as it does when the call books its slot."""
        keep_free = self.pool.keep_free(task)
        soonest: float | None = None
        for model in self.candidates(data_class, Difficulty.LONG):
            wait = self._room_in(model, task, input_tokens, max_output_tokens, keep_free, data_class)
            if wait is not None and (soonest is None or wait < soonest):
                soonest = wait
        return soonest

    def _room_in(
        self,
        model: ModelLimits,
        task: LLMTask,
        input_tokens: int,
        max_output_tokens: int,
        keep_free: int,
        data_class: DataClass = DataClass.PUBLIC,
    ) -> float | None:
        provider, member = model.provider, self._member(model)
        health = self.health.state(provider, member)
        if health == "dead":
            return None
        reserve = reserve_output(model, max_output_tokens)
        if self._last_resort(model, task, data_class) and self.config.pool.public_output_tokens is not None:
            reserve = min(reserve, self.config.pool.public_output_tokens)
        try:
            if input_tokens > model.input_budget(reserve_output=reserve):
                return None
        except ValueError:
            return None
        planned = input_tokens + reserve
        if not self.budget.allows(provider, planned) or not self.requests.allows(provider, 1):
            return None
        if self.pool.has(model):
            ceiling = self.pool.token_ceiling(model, keep_free)
            today = self.pool.tokens_left_today(model)
            public = self.pool.public_tokens_left_today(model) if data_class is DataClass.PUBLIC else None
            if any(left is not None and planned > left for left in (ceiling, today, public)):
                return None
            wait = self.pool.seconds_until_room(model, planned, keep_free, data_class=data_class)
        else:
            limiter = self.limiters.get(provider)
            wait = 0.0 if limiter is None else limiter.seconds_until_room(planned)
        if wait is None:
            return None
        return max(wait, ROOM_LOOK_AGAIN_S) if health == "cooling" else max(0.0, wait)

    def _rotates(self, model: ModelLimits) -> bool:
        return self.config.provider(model.provider).rotates

    def _last_resort(self, model: ModelLimits, task: LLMTask, data_class: DataClass) -> bool:
        """A pool member asked for a public page's bulk work: it takes no turn, and is never waited for (F-6)."""
        return task in BULK_TASKS and data_class is DataClass.PUBLIC and self.pool.has(model)

    def _takes_turns(self, model: ModelLimits, task: LLMTask, data_class: DataClass) -> bool:
        return self._rotates(model) and not self._last_resort(model, task, data_class)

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
        check_data_class(task, data_class)
        full_system = build_system_prompt(system, schema)
        limit_s = time_limit_s(task)
        order = self.order(task, data_class, difficulty)
        first = order[0] if order else None
        ends_at = self.pool.now() + limit_s - time_already_spent()
        call = _Call(
            task,
            data_class,
            full_system,
            schema,
            search_id,
            limit_s,
            ends_at,
            first,
            self.pool.keep_free(task),
            tuple(order),
        )
        pending = [plan for model in order if (plan := self._plan(call, model, user, max_output_tokens))]
        if task in self.config.fastest:
            return self._one_call(call, pending, max_output_tokens)
        hedge = self.config.hedge.get(task) if task not in BULK_TASKS else None
        second = next((p for p in pending[1:] if hedge and p.model.model == hedge.model), None)
        if hedge is not None and second is not None:
            result = self._hedged(call, pending[0], second, hedge.after_s)
            if result is not None:
                return result
            # Both failed: whatever time is left goes to the rest of the route (Groq's other model, for private text).
            pending = [p for p in pending if p is not pending[0] and p is not second]
        retries: dict[str, int] = {}  # per model, for the whole call: coming back to a busy model is not a new retry
        failure_retries: dict[str, int] = {}  # the same, for the one retry after a failure (US-31)
        roomier: dict[str, _Plan] = {}  # the same, for the retry of an answer cut off at its room (S5-6a)
        finished: set[str] = set()  # the models that gave up on this call: no time is kept for them (D-95 a)
        while pending:
            busy: list[_Plan] = []
            for at, plan in enumerate(pending):
                last = at == len(pending) - 1
                result, state = self._try_model(call, plan, retries, failure_retries, last, roomier, finished)
                if result is not None:
                    return result
                if state == "no":
                    finished.add(plan.model.model)
                if state == "busy":
                    busy.append(plan)
            # A model busy for the bigger retry of a cut-off answer waits for room of that size (S5-6a).
            if not self._wait_for_room(call, [roomier.get(p.model.model, p) for p in busy]):
                break
            pending = busy
        raise LLMUnavailable(f"no LLM provider could complete the {task.value} task")

    def _one_call(self, call: _Call[T], plans: Sequence[_Plan], max_output_tokens: int) -> T:
        """D-101: a fastest task's one call, to the first model by _in_time's rule (the quickest whose room and answer
        fit the call's time) that takes the input whole, in one attempt: no retry, no second model, no hedge. A model
        that refuses before anything is sent (busy, out of budget) passes it to the next; once a request has gone, any
        failure ends the call."""
        whole = [plan for plan in plans if plan.fitted.mode == "as_is"]
        sizes = [
            (plan.model, estimate_tokens(call.system) + estimate_tokens(plan.fitted.texts[0]), max_output_tokens)
            for plan in whole
        ]
        left = max(0.0, call.stage_ends_at - self.pool.now())
        for model, _answer in self._in_time(call.task, call.data_class, sizes, left):
            plan = next(each for each in whole if each.model is model)
            once = replace(call, first_choice=plan.model)  # no turn was claimed, so none moves on (BULK_TASKS)
            state, booking = self._may_call(once, plan)
            if state != "go":
                continue  # nothing was sent
            result, *_ = self._attempt(once, plan, booking)
            if result is not None:
                return result
            break  # one request went out: never a second
        raise LLMUnavailable(f"no LLM provider could complete the {call.task.value} task")

    def _hedged(self, call: _Call[T], first: _Plan, second: _Plan, after_s: float) -> T | None:
        """The first model, and the second as well if the first hasn't answered by `after_s` (US-39, config `hedge`).

        The first valid answer wins. The other attempt is left to finish within the call's deadline, its answer
        ignored; both are booked in the pool and recorded, so both count against the budget and the per-minute limits.
        A first model that fails before `after_s` hands over to the second at once. Each model gets one attempt, no
        retry: one request a model, as the pacing counts. Every finished attempt is read, whenever it finished, and the
        wait ends at the call's deadline, never later. None when neither answered by then.
        """
        workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix=f"llm-hedge-{call.task.value}")

        def start(plan: _Plan) -> Future[tuple[T | None, ModelState]]:
            context = contextvars.copy_context()  # the caller's TokenMeter, in the worker too
            no_retry = {plan.model.model: MAX_FAILURE_RETRIES}  # one attempt on this model
            return workers.submit(context.run, self._try_model, call, plan, no_retry, {}, False)

        try:
            unread = [start(first)]
            wait(unread, timeout=after_s)
            if unread[0].done():
                answer = self._answer_of(unread.pop())
                if answer is not None:
                    return answer
            unread.append(start(second))
            while unread:
                for future in [f for f in unread if f.done()]:  # in start order: the first model first
                    unread.remove(future)
                    if (answer := self._answer_of(future)) is not None:
                        return answer
                left = call.stage_ends_at - self.pool.now()
                if not unread or left <= 0:  # every attempt read, or the call's deadline has come
                    return None
                wait(unread, timeout=left, return_when=FIRST_COMPLETED)
            return None  # pragma: no cover - unreachable: the loop returns as soon as unread is empty
        finally:
            workers.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _answer_of(future: Future[tuple[T | None, ModelState]]) -> T | None:
        try:
            result, _state = future.result()
        except Exception as exc:  # an attempt that raised is an attempt that gave no answer (build rule 9)
            log.warning("llm hedge: an attempt raised %s", type(exc).__name__)
            return None
        return result

    def _plan(self, call: _Call[T], model: ModelLimits, user: str, max_output_tokens: int) -> _Plan | None:
        """Fit the input to this model, or None if it can't take it. Each model is fitted again, as limits differ.

        A pool member can't take a call over a minute's tokens, and chunks over a minute's tokens couldn't all go out
        before the stage's limit. So when its rate is the tighter limit, the input is trimmed to one call instead:
        callers put the most important text first, so the lowest-ranked comments go.

        A public page that a pool member reads as the last resort asks for the pool's public answer size, and is never
        trimmed: a trimmed page could lose its data block's closing marker, so that member is skipped instead (F-6).
        """
        last_resort = self._last_resort(model, call.task, call.data_class)
        reserve = reserve_output(model, max_output_tokens)
        if last_resort and self.config.pool.public_output_tokens is not None:
            reserve = min(reserve, self.config.pool.public_output_tokens)
        try:
            budget = model.input_budget(reserve_output=reserve)
            ceiling = self.pool.token_ceiling(model, call.keep_free)
            limited_by_rate = ceiling is not None and ceiling - reserve < budget
            if ceiling is not None and limited_by_rate:
                budget = ceiling - reserve
            fitted = fit(user, call.system, budget, call.task in CHUNKABLE_TASKS and not limited_by_rate)
        except ValueError as exc:
            log.info("llm %s skipped for %s: %s", model.provider.value, call.task.value, exc)
            return None
        if last_resort and fitted.mode == "trimmed":
            log.info("llm %s skipped: a public page is never trimmed to fit it", model.model)
            return None
        return _Plan(model, fitted, reserve, planned_tokens(call.system, fitted, reserve))

    def _try_model(
        self,
        call: _Call[T],
        plan: _Plan,
        retries: dict[str, int],
        failure_retries: dict[str, int],
        last: bool,
        roomier: dict[str, _Plan] | None = None,
        finished: Collection[str] = (),
    ) -> tuple[T | None, ModelState]:
        """One model, retrying invalid output once, and a failure once (US-31). A busy model is left to come back to.

        `last`: no other model on the route is waiting for this call, so a 429 that says how long to wait may be
        waited out. Otherwise the next model is tried at once, which is quicker (F-6).

        `roomier`: per model, the plan for the retry of an answer cut off at its room (S5-6a). It books its own slot
        through the same pacing, so it waits for real room of its size; a model that was busy for it keeps it when it
        comes back, and one whose budget can never give it retries at the room it had, as before."""
        name = plan.model.model
        rooms: dict[str, _Plan] = {} if roomier is None else roomier
        held: Exception | None = None  # a failure set aside for its retry: counted after all if the retry can't go
        while True:
            tried = rooms.get(name, plan)
            state, booking = self._may_call(call, tried)
            if state == "no" and tried is not plan:
                # The bigger room can never be had in this call (a daily or public-share budget): the one retry goes
                # at the room the answer had, as before (US-14: retried once).
                del rooms[name]
                continue
            if state != "go":
                if held is not None:
                    self._count_failure(tried, held)
                return None, state
            # One retry a model in a call, of either kind: a failure's, or invalid output's (US-31).
            used = retries.get(name, 0) + failure_retries.get(name, 0)
            may_retry = used < MAX_FAILURE_RETRIES
            whole = used == 0 and self._alone(call, tried, finished)
            result, outcome, wait, held, cut_off = self._attempt(
                call, tried, booking, may_retry=may_retry, last=last, whole=whole
            )
            if result is not None:
                return result, "go"
            if wait is not None:
                failure_retries[name] = failure_retries.get(name, 0) + 1
                log.info("llm %s: %s; trying it once more in %.1fs", name, outcome, wait)
                self.pool.pause(wait)
                continue
            if not should_retry(outcome, used):
                return None, "no"
            retries[name] = retries.get(name, 0) + 1
            if cut_off:
                rooms[name] = self._roomier(call, tried)

    def _roomier(self, call: _Call[T], plan: _Plan) -> _Plan:
        """The plan for the one retry of an answer cut off at its room (S5-6a): the same input, with CUT_OFF_ROOM times
        the room, within the model's own output limit, the pool's answer size for a public page's last resort and a
        pool member's minute. The same plan when no more room can be had, or the input would not go whole beside it.
        Only public text: Reddit-class work keeps the room its search's Reddit budget counts on (US-14, D-76)."""
        if call.data_class is not DataClass.PUBLIC:
            return plan
        reserve = reserve_output(plan.model, plan.reserve * CUT_OFF_ROOM)
        if self._last_resort(plan.model, call.task, call.data_class) and self.config.pool.public_output_tokens:
            reserve = min(reserve, self.config.pool.public_output_tokens)
        if reserve <= plan.reserve or plan.fitted.mode == "chunked":
            return plan
        try:
            budget = plan.model.input_budget(reserve_output=reserve)
        except ValueError:
            return plan
        ceiling = self.pool.token_ceiling(plan.model, call.keep_free)
        if ceiling is not None:
            budget = min(budget, ceiling - reserve)
        if estimate_tokens(call.system) + estimate_tokens(plan.fitted.texts[0]) > budget:
            return plan
        return _Plan(plan.model, plan.fitted, reserve, planned_tokens(call.system, plan.fitted, reserve))

    def _in_send_window(self) -> bool:
        until = window_until()
        return until is not None and self.pool.now() < until

    def _wait_for_room(self, call: _Call[T], busy: Sequence[_Plan]) -> bool:
        """Sleep until the soonest slot opens. False if nothing can open in time for a call to run.

        A public page waiting for its last resort waits no later than its send window's end (US-46)."""
        latest = call.latest_start
        until = window_until()
        last_resorts = [p for p in busy if self._last_resort(p.model, call.task, call.data_class)]
        if until is not None and last_resorts:
            # As _wait_for_pace: it must still leave a full attempt's time, or the call would start only to time out.
            full = max(self._full_timeout_s(call, p.model) for p in last_resorts)
            latest = min(latest, until, call.stage_ends_at - full - CALL_MARGIN_S)
        waits = [
            self.pool.seconds_until_room(p.model, p.planned, call.keep_free, data_class=call.data_class) for p in busy
        ]
        soonest = min((w for w in waits if w is not None), default=None)
        if soonest is not None and self._a_running_call_may_free_room(call, busy):
            look = min(soonest, RUNNING_CALL_LOOK_S)
            if self.pool.now() + look <= latest:
                self.pool.pause(look)
                return True
        if soonest is None or self.pool.now() + soonest > latest:
            for plan in busy:
                log.info("llm %s skipped: no room before the time limit", plan.model.model)
                self._record(call, plan, "rate_limited")
            return False
        self.pool.pause(soonest)
        return True

    def _a_running_call_may_free_room(self, call: _Call[T], busy: Sequence[_Plan]) -> bool:
        """A reservation shrinks when its call ends, and the minute's count can't know when that will be.

        Only bulk work waits for that. A shopper's call has a quicker fallback, and a late start could only time out.
        """
        if not self.config.pool.book_real_use or call.task not in BULK_TASKS:
            return False
        return any(
            self.pool.running_calls_may_free_room(p.model, p.planned, call.keep_free, data_class=call.data_class)
            for p in busy
        )

    def _with_keys(self, models: Sequence[ModelLimits]) -> list[ModelLimits]:
        """Drop models whose provider has no API key, saying so once (the variable name, never a value)."""
        kept: list[ModelLimits] = []
        for model in models:
            if model.provider in self.adapters:
                kept.append(model)
            elif model.provider not in self._reported_missing:
                self._reported_missing.add(model.provider)
                env_var = self.config.provider(model.provider).api_key_env
                log.info("llm provider %s skipped: %s is not set", model.provider.value, env_var)
        return kept

    def _member(self, model: ModelLimits) -> str | None:
        """The name health tracks this model under: its own for a pool member, its provider's for the rest."""
        return model.model if self.pool.has(model) else None

    def _may_call(self, call: _Call[T], plan: _Plan) -> tuple[ModelState, Booking | None]:
        """Time, budgets, health and rate limit, checked before every call. A call that fails one is never sent."""
        model, planned = plan.model, plan.planned
        provider, member = model.provider, self._member(model)
        if self.pool.now() > call.latest_start:
            log.info("llm %s skipped: too close to the stage's time limit", model.model)
            return "no", None
        if not self._reserve(model, planned, call.data_class):
            log.info("llm %s skipped: %s", model.model, self._why_no_budget(model, planned, call.data_class))
            self._record(call, plan, "skipped_budget")
            return "no", None
        if not self.requests.reserve(provider, plan.requests):
            self._release_tokens(model, planned, call.data_class)
            log.info("llm %s skipped: today's requests are used up", model.model)
            self._record(call, plan, "skipped_budget")
            return "no", None
        if not self.health.allow(provider, member):
            self._release(call, plan)
            self._note_unhealthy(model, member)
            return "no", None
        state, booking = self._take_slot(call, plan)
        takes_turns = self._takes_turns(model, call.task, call.data_class)
        if state == "go" and call.task in BULK_TASKS and model != call.first_choice and takes_turns:
            self.pool.served(model, call.data_class)  # the claimed member was skipped: the turn moved on
        if state != "go":
            self._release(call, plan)
            self.health.release(provider, member)
        return state, booking

    def _reserve(self, model: ModelLimits, tokens: int, data_class: DataClass) -> bool:
        """Hold today's tokens before the call runs, so calls running together can't pass a budget.

        A public call on a pool member must also fit the public share of that member's day (US-46).
        """
        if not self.budget.reserve(model.provider, tokens):
            return False
        if self.pool.reserve(model, tokens, data_class):
            return True
        self.budget.settle(model.provider, tokens, 0)
        return False

    def _why_no_budget(self, model: ModelLimits, tokens: int, data_class: DataClass) -> str:
        public_left = self.pool.public_tokens_left_today(model) if self.pool.has(model) else None
        if data_class is DataClass.PUBLIC and public_left is not None and public_left < tokens:
            return f"{model.provider.value}'s share of today's tokens for public pages is spent"
        return "today's token budget is spent"

    def _note_unhealthy(self, model: ModelLimits, member: str | None) -> None:
        """Say why a model was skipped. A provider dead for the run says so once, not on every call after."""
        state = self.health.state(model.provider, member)
        if state == "dead":
            key = (model.provider, member)
            if key in self._reported_dead:
                return
            self._reported_dead.add(key)
        log.info("llm %s skipped: %s", model.model, state)

    def _release_tokens(self, model: ModelLimits, tokens: int, data_class: DataClass) -> None:
        self.budget.settle(model.provider, tokens, 0)
        self.pool.release(model, tokens, data_class)

    def _release(self, call: _Call[T], plan: _Plan) -> None:
        """A call that was held for but not sent gives back its tokens and its requests."""
        self._release_tokens(plan.model, plan.planned, call.data_class)
        self.requests.settle(plan.model.provider, plan.requests, 0)

    def _take_slot(self, call: _Call[T], plan: _Plan) -> tuple[ModelState, Booking | None]:
        model = plan.model
        if self.pool.has(model):
            # keep_free: the shopper's reserve. A Reddit-class call must also fit its lane (D-76).
            booking = self.pool.try_take(model, plan.planned, call.keep_free, data_class=call.data_class)
            if booking is not None:
                return "go", booking
            if self._last_resort(model, call.task, call.data_class) and not self._in_send_window():
                log.info("llm %s skipped: no room right now, and a public page never waits for it", model.model)
                self._record(call, plan, "rate_limited")
                return "no", None
            # Inside extraction's send window a public page may wait for its last resort, until the window ends.
            return "busy", None
        limiter = self.limiters.get(model.provider)
        if limiter is None:
            return "go", None
        room = self._wait_for_pace(call, plan, limiter) if call.task in BULK_TASKS else limiter.acquire(plan.planned)
        if not room:
            log.info("llm %s skipped: no room in its rate limit in time", model.provider.value)
            self._record(call, plan, "rate_limited")
            return "no", None
        return "go", None

    def _wait_for_pace(self, call: _Call[T], plan: _Plan, limiter: RateLimiter) -> bool:
        """Bulk work waits for a provider's own limit, if that still leaves a full attempt's time. Else the next model.

        Sources run in parallel, so this never holds the limiter's lock while it waits: each keeps its own time limit.
        """
        leaves_an_attempt = call.stage_ends_at - self._full_timeout_s(call, plan.model) - CALL_MARGIN_S
        provider, member = plan.model.provider, self._member(plan.model)
        while limiter.try_book(plan.planned) is None:
            wait = limiter.seconds_until_room(plan.planned)
            if wait is None:
                return False
            start = self.pool.now() + wait
            short = wait <= limiter.max_wait_s and start <= call.latest_start
            if not short and start > leaves_an_attempt:
                return False
            self.pool.pause(wait)
            if self.health.state(provider, member) == "cooling":  # another source just earned a 429 here
                return False
        return True

    def _full_timeout_s(self, call: _Call[T], model: ModelLimits) -> float:
        """The longest one attempt may take, which leaves another model time to answer if this one hangs.

        A task may set its own share (config `first_attempt_share`); every other task keeps ATTEMPT_SHARE. At 1.0 the
        first attempt may use the whole deadline, so no second model is tried: a timeout then ends the call, and the
        task's own fallback answers (US-39)."""
        share = self.config.first_attempt_share.get(call.task, ATTEMPT_SHARE)
        return min(self.config.provider(model.provider).request_timeout_s, call.limit_s * share)

    def _default_timeout_s(self, model: ModelLimits, call: _Call[T]) -> float:
        return min(self.config.provider(model.provider).request_timeout_s, call.limit_s * ATTEMPT_SHARE)

    def _timeout_s(self, call: _Call[T], model: ModelLimits, whole: bool = False) -> float:
        """The time this attempt may take. `whole`: the call's whole time (D-95 a), within the provider's own limit."""
        left = max(call.stage_ends_at - self.pool.now(), CALL_MARGIN_S)
        share = min(self._full_timeout_s(call, model), left)
        if whole:  # the call's whole time, less what keeps the attempt inside the source's limit; never less than share
            own = self.config.provider(model.provider).request_timeout_s
            return max(share, min(own, left - WHOLE_MARGIN_S))
        return share

    def _alone(self, call: _Call[T], plan: _Plan, finished: Collection[str] = ()) -> bool:
        """D-95 (a): may a public page's first extraction attempt on this model use the call's whole time? Only when no
        other model on its route has room for it at this moment: then the time a share would keep for them could not
        be used. Looks only; books nothing."""
        if call.task not in WHOLE_WHEN_ALONE or call.data_class is not DataClass.PUBLIC:
            return False
        sent_in = estimate_tokens(call.system) + estimate_tokens(plan.fitted.texts[0])
        for other in call.route:
            if (other.provider, other.model) == (plan.model.provider, plan.model.model) or other.model in finished:
                continue  # a model that already gave up on this call can't use the time either
            wait = self._room_in(other, call.task, sent_in, plan.reserve, call.keep_free)
            if wait is not None and wait <= 0:
                return False
        return True

    def _attempt(
        self,
        call: _Call[T],
        plan: _Plan,
        booking: Booking | None = None,
        *,
        may_retry: bool = False,
        last: bool = False,
        whole: bool = False,
    ) -> tuple[T | None, AttemptOutcome, float | None, Exception | None, bool]:
        """One attempt on one model: every chunk is sent and parsed. Always writes one call record.

        The third value is the wait before the one retry this failure gets (US-31), or None for no retry. A failure
        about to be retried is not counted against the provider's health yet: it comes back as the fourth value, and
        the caller counts it if the retry never goes out. Otherwise only a failure that repeats is counted. The fifth
        says an unusable answer was cut off at its room (S5-6a): never for a chunked attempt, whose chunks add up."""
        model, fitted, system = plan.model, plan.fitted, call.system
        provider, member = model.provider, self._member(model)
        adapter = self.adapters[provider]
        timeout_s = self._timeout_s(call, model, whole)
        started = monotonic()
        started_at = datetime.now(UTC)
        tokens_in = tokens_out = 0
        usage_reported = True
        unanswered = 0  # estimated input of a chunk whose call failed: it was still sent
        sent = 0  # requests that went out: a chunked attempt stops at the first chunk that fails
        result: T | None = None
        outcome: AttemptOutcome = "ok"
        error: Exception | None = None
        try:
            answers: list[T] = []
            for text in fitted.texts:
                unanswered = estimate_tokens(system) + estimate_tokens(text)
                extra = self.config.request_fields(call.task, model.model)
                sent += 1
                raw = adapter.call(model.model, system, text, plan.reserve, timeout_s, extra)
                unanswered = 0
                tokens_in += raw.input_tokens
                tokens_out += raw.output_tokens
                usage_reported = usage_reported and raw.usage_reported
                answers.append(parse_output(raw.text, call.schema, strict=call.task in RETRIEVED_TEXT_TASKS))
            result = merge_chunk_results(answers, call.schema) if fitted.mode == "chunked" else answers[0]
        except (InvalidOutput, ValidationError):
            outcome = "invalid_output"  # the provider did answer, so its health is fine
        except ProviderFailure as exc:
            outcome, error = exc.outcome, exc
        except Exception as exc:  # an adapter bug must not crash the search (build rule 9)
            log.warning("llm %s raised %s; trying the next model", provider.value, type(exc).__name__)
            outcome, error = "error", exc
        # Cut short: less time than an attempt normally gets. A task with its own longer share (first_attempt_share) is
        # still judged by the default share's time, so a full-length timeout counts against the model's health.
        cut_short = timeout_s < min(self._full_timeout_s(call, model), self._default_timeout_s(model, call))
        wait = self._retry_wait(call, plan, error, cut_short, last) if may_retry and error is not None else None
        if error is None:
            self.health.record_success(provider, member)
        elif wait is not None:
            self.health.release(provider, member)  # it gets one more try: a failure that repeats is what counts
        elif isinstance(error, ProviderTimeout) and cut_short:
            self.health.release(provider, member)  # we gave it less than a fair time: that says nothing about it
        elif self.health.record_failure(provider, error, member):
            # Newly switched off for the run (401 or 402). Said once: a 402 means no balance, so it is never retried
            # and never spends money that isn't a granted balance (D-11).
            log.warning("llm %s switched off for this run: %s", provider.value, error)
            self._reported_dead.add((provider, member))
        used = tokens_in + unanswered + tokens_out
        real_use = _real_use(error, tokens_in + tokens_out, usage_reported)
        if booking is not None and self.config.pool.book_real_use:
            self.pool.book_real_use(model, booking, real_use)
        record_use(plan.planned if real_use is None else real_use)
        self.budget.settle(provider, plan.planned, used)
        self.pool.settle(model, plan.planned, used, call.data_class)
        self.requests.settle(provider, plan.requests, sent)  # each request that went out counts, whatever came back
        duration_ms = int((monotonic() - started) * 1000)
        self._record(call, plan, outcome, tokens_in + unanswered, tokens_out, duration_ms, started_at)
        self._time(call, plan, outcome, cut_short, duration_ms)
        cut_off = (
            outcome == "invalid_output" and fitted.mode != "chunked" and tokens_out >= CUT_OFF_SHARE * plan.reserve
        )
        return result, outcome, wait, error if wait is not None else None, cut_off

    def _time(self, call: _Call[T], plan: _Plan, outcome: AttemptOutcome, cut_short: bool, duration_ms: int) -> None:
        """D-101: a public answer's time, for the tasks a fastest task is ranked by. Only a real answer, valid or not,
        or a timeout: at the attempt's full length, or any of a fastest task's own, as its caller left it the time it
        was cut at (it took at least that long). One request, never a chunked attempt's several."""
        fastest = self.config.fastest.get(call.task)
        timed_out = outcome == "timeout" and (not cut_short or fastest is not None)
        answered = outcome in ("ok", "invalid_output") or timed_out
        one_public_answer = call.data_class is DataClass.PUBLIC and plan.requests == 1 and answered
        if call.task not in self._timed or not one_public_answer:
            return
        key = (plan.model.provider, plan.model.model)
        seconds = duration_ms / 1000
        if fastest is not None and outcome == "timeout" and cut_short:  # it took at least this long: never quicker
            seconds = max(seconds, self.times.median(key, fastest.measured_by) or 0.0)
        self.times.note(key, call.task, seconds)

    def _count_failure(self, plan: _Plan, error: Exception) -> None:
        """A failure set aside for a retry that never went out (no room, no budget): it counts after all."""
        provider, member = plan.model.provider, self._member(plan.model)
        if self.health.record_failure(provider, error, member):
            log.warning(  # pragma: no cover - unreachable: only a 401 or 402 switches one off, never retried
                "llm %s switched off for this run: %s", provider.value, error
            )
            self._reported_dead.add((provider, member))  # pragma: no cover - unreachable: only for a 401 or 402

    def _retry_wait(self, call: _Call[T], plan: _Plan, error: Exception, cut_short: bool, last: bool) -> float | None:
        """The wait before the one retry a failure gets (US-31, app/llm/retry.py), or None.

        A timeout, a connection error or a 5xx gets it after a short jitter. A 429 gets it after its Retry-After, and
        only on the route's last model. Never a chunked attempt (its chunks went out already), a timeout we cut short,
        or any other failure. The retry must still have its full attempt before the stage's limit."""
        if plan.fitted.mode == "chunked":
            return None
        kind: Kind | None = None
        retry_after: float | None = None
        if isinstance(error, ProviderTimeout):
            kind = None if cut_short else "timeout"
        elif isinstance(error, ConnectionFailed):
            kind = "connection"
        elif isinstance(error, ServerError):
            kind = "server"
        elif isinstance(error, RateLimited) and last:
            kind, retry_after = "rate_limited", retry_after_of(error.ratelimit_headers)
        if kind is None:
            return None
        return retry_wait(
            kind,
            retry_after,
            time_left_s=call.stage_ends_at - self.pool.now(),
            attempt_s=self._full_timeout_s(call, plan.model),
            rng=self.rng,
        )

    def _record(
        self,
        call: _Call[T],
        plan: _Plan,
        outcome: AttemptOutcome,
        input_tokens: int = 0,
        output_tokens: int = 0,
        duration_ms: int = 0,
        started_at: datetime | None = None,
    ) -> None:
        self.call_log.record(
            LLMCallRecord(
                search_id=call.search_id,
                task=call.task,
                data_class=call.data_class,
                provider=plan.model.provider,
                model=plan.model.model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                duration_ms=duration_ms,
                outcome=outcome,
                fitted=plan.fitted.mode,
                at=started_at or datetime.now(UTC),  # when the attempt began: the end is at + duration_ms
            )
        )


def build_llm_client(
    config_path: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    call_log: CallLog | None = None,
) -> WrapperLLMClient:
    """The real client: models.yaml, any overrides from the environment (such as MISTRAL_MODEL), and the keys.

    With no `env`, python-dotenv loads .env if there is one (existing environment variables win), then
    os.environ is used. Providers without a key get no adapter and are skipped.
    """
    if env is None:
        load_dotenv()
        env = os.environ
    config = with_env_overrides(load_llm_config(config_path), env)
    try:
        http = build_http_client(config.force_ipv4)
    except Exception as exc:  # a proxy httpx can't use must not crash a request: stages use their fallbacks (rule 9)
        note_no_client(type(exc).__name__)
        client = WrapperLLMClient(config, {}, call_log)
        client._reported_missing.update(Provider)  # the keys may be fine, so nothing should say they are missing
        return client
    adapters: dict[Provider, Adapter] = {}
    for settings in config.providers:
        key = env.get(settings.api_key_env, "").strip()
        if key:
            adapters[settings.name] = OpenAICompatibleAdapter(
                settings.name,
                settings.base_url,
                key,
                http,
                json_mode=settings.json_mode,
                reasoning_effort=settings.reasoning_effort,
            )
    return WrapperLLMClient(config, adapters, call_log)


def satisfies_contract(client: WrapperLLMClient) -> LLMClient:
    """mypy fails here if WrapperLLMClient ever stops matching the LLMClient contract."""
    return client
