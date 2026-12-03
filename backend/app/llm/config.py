"""Provider settings and model limits, loaded from config/models.yaml (US-26, US-46).

The file is checked when it loads, so a bad config stops the app at startup rather than at the first call.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs; adding types-PyYAML is a dependency
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.contracts import DataClass, Difficulty, LLMTask, ModelLimits, Provider

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "models.yaml"


class LLMConfigError(ValueError):
    """config/models.yaml is missing, unreadable or breaks a rule."""


class ProviderSettings(BaseModel):
    """How to reach one provider. Not a contract: it never leaves the LLM wrapper."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Provider
    base_url: str
    api_key_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$", description="Environment variable holding the key")
    request_timeout_s: float = Field(default=30, gt=0)
    # Build rule 8 (US-46): may this provider, on the plan we use, train on what we send? True means public data
    # only. Set from the provider's own terms page, with the date it was read, so a reviewer can check it again.
    trains_on_inputs: bool
    terms_url: str
    terms_checked: date
    # Limits we hold ourselves to (US-46). None = no limit of our own; the provider's limits still apply.
    reasoning_effort: str | None = Field(
        default=None,
        description="Sent as is. Thinking counts against a model's output limit, so a long think can cut off",
    )
    json_mode: bool = Field(default=False, description="Send response_format json_object (Mistral supports it)")
    requests_per_second: float | None = Field(default=None, gt=0)
    requests_per_minute: int | None = Field(default=None, gt=0)
    tokens_per_minute: int | None = Field(default=None, gt=0)
    limits_checked: date | None = Field(default=None, description="When the provider's own limits were last read")
    daily_tokens: int | None = Field(default=None, gt=0, description="Tokens per UTC day, counted in memory")
    requests_per_day: int | None = Field(
        default=None, gt=0, description="Requests per UTC day, counted in memory: past it, skipped with no call"
    )
    # Bulk work takes turns across the providers that rotate (US-46). False keeps a provider in its routes as the
    # fallback after them, never taking a turn: OpenRouter's free models allow 50 requests a day and answer slowly.
    rotates: bool = True
    # True = tried before every other provider on its routes, for every task. The others stay behind it, in order.
    leads: bool = False
    # False = skip it with no call, for example while the account answers HTTP 402. Its row and flags stay.
    available: bool = True
    unavailable_reason: str | None = None

    @field_validator("base_url", "terms_url")
    @classmethod
    def _https_only(cls, value: str) -> str:
        if not re.match(r"^https://[^\s/]+", value):
            raise ValueError(f"URLs must start with https://, got {value!r}")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _says_why_unavailable(self) -> ProviderSettings:
        if not self.available and not self.unavailable_reason:
            raise ValueError(f"{self.name.value} is not available, so it needs an unavailable_reason")
        return self


class PoolMember(BaseModel):
    """One model's own limits (US-46). Not on ModelLimits, which is a contract and holds window sizes only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Provider
    model: str = Field(min_length=1)
    requests_per_minute: int = Field(gt=0)
    tokens_per_minute: int = Field(gt=0)
    tokens_per_day: int = Field(gt=0)
    requests_per_day: int = Field(gt=0, description="Recorded to check the API's headers; tokens run out first")


class PoolSettings(BaseModel):
    """The members of the model pool, and where their limits came from, so a reviewer can check them again."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    limits_url: str
    limits_checked: date
    reddit_tokens_per_search: int = Field(gt=0, description="What a search's Reddit extraction may plan to use")
    book_real_use: bool = Field(
        default=False, description="After a call, book what it really used in place of what was held for it"
    )
    extract_reserve_tokens_per_minute: int = Field(
        default=0, ge=0, description="What bulk work must leave of each member's minute, for calls a shopper waits on"
    )
    public_output_tokens: int | None = Field(
        default=None,
        gt=0,
        description="The answer a public page may ask a member for when it reads one as the last resort (F-6)",
    )
    public_daily_share: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="The share of each member's day public pages may use; private and Reddit work keep the rest",
    )
    reddit_minute_share: float = Field(
        default=0.5,
        gt=0,
        le=1,
        description="The share of each member's tokens a minute Reddit-class calls may use (D-76), so public pages"
        " always find room",
    )
    members: list[PoolMember] = Field(min_length=1)

    @property
    def combined_tokens_per_minute(self) -> int:
        return sum(m.tokens_per_minute for m in self.members)

    def member(self, provider: Provider, model: str) -> PoolMember | None:
        return next((m for m in self.members if (m.provider, m.model) == (provider, model)), None)


class ModelRequestSettings(BaseModel):
    """Fields sent with one task's calls to one model. Not a contract: it never leaves the LLM wrapper."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reasoning_effort: str | None = None
    include_reasoning: bool | None = None


class HedgeSettings(BaseModel):
    """A second request for a task with a shopper waiting (US-39): sent to `model` when the first model hasn't answered
    by `after_s`. The first valid answer wins; the other is left to finish and ignored. Both are booked and counted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    after_s: float = Field(gt=0, description="Seconds after the first request when the second goes out")
    model: str = Field(min_length=1, description="The model the second request goes to")


class FastestSettings(BaseModel):
    """A task whose one call has a short window (D-101): it goes to the model with room whose answers to the tasks in
    `measured_by` have been quickest in this process, and gets one attempt (app/llm/answer_times.py)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    measured_by: tuple[LLMTask, ...] = Field(min_length=1, description="The tasks whose answer times rank the models")
    unmeasured_s: float = Field(gt=0, description="The answer time taken for a model not measured yet")


# Which providers a call may use, in order, by what its prompt carries and how big the job is (US-46).
Routes = dict[DataClass, dict[Difficulty, list[Provider]]]


class LLMConfig(BaseModel):
    """How to reach each provider, the limits of every model, and the provider chain for every kind of call."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    providers: list[ProviderSettings] = Field(min_length=1)
    models: list[ModelLimits] = Field(min_length=1)
    routes: Routes
    pool: PoolSettings
    force_ipv4: bool = Field(default=True, description="Connect to every provider over IPv4 only (docs/api-setup.md)")
    task_settings: dict[LLMTask, dict[str, ModelRequestSettings]] = Field(default_factory=dict)
    hedge: dict[LLMTask, HedgeSettings] = Field(
        default_factory=dict, description="A task's second request to another model when the first is slow (US-39)"
    )
    first_attempt_share: dict[LLMTask, float] = Field(
        default_factory=dict,
        description=(
            "The share of a call's time limit one attempt of this task may take. A task not listed keeps the "
            "wrapper's ATTEMPT_SHARE (0.6), which leaves another model time if the first hangs (US-39)"
        ),
    )
    fastest: dict[LLMTask, FastestSettings] = Field(
        default_factory=dict, description="A task's one call goes to the quickest model with room, once (D-101)"
    )

    @model_validator(mode="after")
    def _check(self) -> LLMConfig:
        names = [p.name for p in self.providers]
        duplicates = sorted({n.value for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"each provider may appear only once: {duplicates}")
        missing = sorted(p.value for p in Provider if p not in names)
        if missing:
            raise ValueError(f"no provider entry for: {missing}")

        pairs = [(m.provider, m.model) for m in self.models]
        repeated = sorted({f"{p.value}/{m}" for p, m in pairs if pairs.count((p, m)) > 1})
        if repeated:
            raise ValueError(f"each model may appear only once: {repeated}")
        without_model = sorted(p.value for p in Provider if not any(m.provider == p for m in self.models))
        if without_model:
            raise ValueError(f"every provider needs at least one model: {without_model}")

        # Build rule 8: Gemini's free tier may train on prompts, so personal tasks must never be routed there.
        unsafe = [m.model for m in self.models if m.provider == Provider.GEMINI and not m.trains_on_free_tier]
        if unsafe:
            raise ValueError(f"Gemini models must set trains_on_free_tier: true (build rule 8): {unsafe}")
        trains = {p.name: p.trains_on_inputs for p in self.providers}
        mismatched = sorted(
            f"{m.provider.value}/{m.model}" for m in self.models if m.trains_on_free_tier != trains[m.provider]
        )
        if mismatched:
            raise ValueError(f"trains_on_free_tier must match the provider's trains_on_inputs: {mismatched}")
        self._check_routes(trains)
        self._check_pool(set(pairs))
        self._check_task_settings({model for _, model in pairs})
        self._check_first_attempt_share()
        self._check_hedge({model for _, model in pairs})
        return self

    def _check_routes(self, trains: dict[Provider, bool]) -> None:
        """Every class and difficulty has a chain; private and Reddit chains never name a training provider."""
        missing = sorted(f"{c.value}/{d.value}" for c in DataClass for d in Difficulty if not self.chain(c, d))
        if missing:
            raise ValueError(f"every data class and difficulty needs a route with at least one provider: {missing}")
        available = {p.name: p.available for p in self.providers}
        for data_class, by_difficulty in self.routes.items():
            for difficulty, chain in by_difficulty.items():
                where = f"{data_class.value}/{difficulty.value}"
                if len(set(chain)) != len(chain):
                    raise ValueError(f"route {where} names a provider twice: {[p.value for p in chain]}")
                training = [p.value for p in chain if trains[p]]
                if data_class is not DataClass.PUBLIC and training:
                    raise ValueError(
                        f"route {where} may not use providers that train on inputs (build rule 8): {training}"
                    )
                unavailable = [p.value for p in chain if not available[p]]
                if data_class is not DataClass.PUBLIC and unavailable:
                    raise ValueError(f"route {where} names an unavailable provider: {unavailable}")

    def _check_pool(self, known_models: set[tuple[Provider, str]]) -> None:
        """Every member is a real model, listed once. The reserve leaves room, and the Reddit budget fits above it."""
        members = [(m.provider, m.model) for m in self.pool.members]
        unknown = sorted(f"{p.value}/{m}" for p, m in members if (p, m) not in known_models)
        if unknown:
            raise ValueError(f"every pool member needs a row in models: {unknown}")
        if len(set(members)) != len(members):
            raise ValueError("each pool member may appear only once")
        if self.pool.reddit_tokens_per_search > self.pool.combined_tokens_per_minute:
            raise ValueError("reddit_tokens_per_search must fit in one minute of the pool's combined token rate")
        reserve = self.pool.extract_reserve_tokens_per_minute
        if any(m.tokens_per_minute <= reserve for m in self.pool.members):
            raise ValueError("extract_reserve_tokens_per_minute must leave every pool member room for bulk work")
        if self.pool.reddit_tokens_per_search > sum(m.tokens_per_minute - reserve for m in self.pool.members):
            raise ValueError("reddit_tokens_per_search must fit in the pool's minute above the reserve")

    def _check_hedge(self, known_models: set[str]) -> None:
        unknown = sorted({h.model for h in self.hedge.values()} - known_models)
        if unknown:
            raise ValueError(f"hedge names no such model: {unknown}")
        both = sorted(task.value for task in self.hedge if task in self.fastest)
        if both:
            raise ValueError(f"a fastest task sends one request, so it is never hedged: {both}")

    def _check_first_attempt_share(self) -> None:
        wrong = sorted(task.value for task, share in self.first_attempt_share.items() if not 0 < share <= 1)
        if wrong:
            raise ValueError(f"first_attempt_share must be above 0 and at most 1: {wrong}")

    def _check_task_settings(self, known_models: set[str]) -> None:
        unknown = sorted({model for rows in self.task_settings.values() for model in rows} - known_models)
        if unknown:
            raise ValueError(f"task_settings names no such model: {unknown}")

    def request_fields(self, task: LLMTask, model: str) -> dict[str, Any]:
        """The fields this task sends to this model. Empty for almost every task and model."""
        row = self.task_settings.get(task, {}).get(model)
        return row.model_dump(exclude_none=True) if row is not None else {}

    def chain(self, data_class: DataClass, difficulty: Difficulty) -> list[Provider]:
        """The providers to try, in order, for one kind of call."""
        return list(self.routes.get(data_class, {}).get(difficulty, []))

    def provider(self, name: Provider) -> ProviderSettings:
        return next(p for p in self.providers if p.name == name)


def load_llm_config(path: Path | str | None = None) -> LLMConfig:
    """Read and check config/models.yaml (or `path`). Raises LLMConfigError with the reason."""
    where = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    try:
        raw = yaml.safe_load(where.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise LLMConfigError(f"cannot read LLM config {where}: {exc}") from exc
    try:
        return LLMConfig.model_validate(raw)
    except ValidationError as exc:
        raise LLMConfigError(f"invalid LLM config {where}:\n{exc}") from exc


# Settings a member may change in .env without editing models.yaml (US-46). Unset or empty keeps the file's value.
# Every provider's daily token budget can be set this way (F-4), as GROQ_DAILY_TOKENS, GEMINI_DAILY_TOKENS and so on.
ENV_OVERRIDES: dict[Provider, dict[str, str]] = {
    provider: {f"{provider.value.upper()}_DAILY_TOKENS": "daily_tokens"} for provider in Provider
}
ENV_OVERRIDES[Provider.MISTRAL] = {
    "MISTRAL_MODEL": "model",
    "MISTRAL_RPS": "requests_per_second",
    "MISTRAL_RPM": "requests_per_minute",
    "MISTRAL_TPM": "tokens_per_minute",
    "MISTRAL_DAILY_TOKENS": "daily_tokens",
}


def with_env_overrides(config: LLMConfig, env: Mapping[str, str]) -> LLMConfig:
    """The config with any ENV_OVERRIDES values from `env` applied, checked again. Raises LLMConfigError.

    The model override renames the provider's first model and keeps its limits: if you pick a model with a
    smaller window, change its row in models.yaml too.
    """
    providers = [p.model_dump() for p in config.providers]
    models = [m.model_dump() for m in config.models]
    for provider, variables in ENV_OVERRIDES.items():
        for var, field in variables.items():
            text = env.get(var, "").strip()
            if not text:
                continue
            if field == "model":
                row = next((m for m in models if m["provider"] == provider), None)
                if row is not None:  # pragma: no branch - unreachable: a validated config gives every provider a model
                    row["model"] = text
                continue
            settings = next(p for p in providers if p["name"] == provider)
            try:
                settings[field] = float(text) if field == "requests_per_second" else int(text)
            except ValueError:
                raise LLMConfigError(f"{var} must be a number") from None
    try:
        return LLMConfig.model_validate(
            {
                "providers": providers,
                "models": models,
                "routes": config.routes,
                "pool": config.pool,
                "task_settings": config.task_settings,
                "first_attempt_share": config.first_attempt_share,
                "hedge": config.hedge,
                "fastest": config.fastest,
                "force_ipv4": config.force_ipv4,
            }
        )
    except ValidationError as exc:
        used = sorted(var for variables in ENV_OVERRIDES.values() for var in variables if env.get(var, "").strip())
        raise LLMConfigError(f"invalid LLM settings from the environment ({', '.join(used)}):\n{exc}") from exc
