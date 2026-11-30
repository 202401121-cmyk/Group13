"""Each category's Reddit settings (US-12, US-13), from one file: config/reddit_categories.yaml (S6-9, #181).

A category's entry holds its subreddits and, optionally, how much a thread in each one counts (relevance). A category
config/categories.yaml doesn't name may give its product family, for the shared subreddits; one it names takes its
family from there. So a new category is searched on Reddit from its entry here alone.

Checked when it loads, never read half-way: a typo raises SubredditConfigError on the first read (the tests read the
shipped file, so it can't merge), and that search's Reddit lane fails as one source, never the search. Only these keys
are taken, so the file can't name an address: Reddit is still read only through the archives or Reddit's own API
(settings.py), with usernames kept as a salted hash and the data cached for at most 24 hours (D-53).
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.intake.lexicon import load_lexicon

from .base import valid_subreddit

DEFAULT_SUBREDDITS_PATH = Path(__file__).resolve().parents[3] / "config" / "reddit_categories.yaml"
MAX_PER_SEARCH = 4  # one request each, out of the search's budget of 14 (US-12)


class SubredditConfigError(ValueError):
    """config/reddit_categories.yaml is missing, unreadable or breaks a rule."""


def _names(values: list[str]) -> list[str]:
    bad = [v for v in values if not valid_subreddit(v)]
    if bad:
        raise ValueError(f"not a subreddit name (2-21 letters, digits or _ and no r/): {bad}")
    if len({v.lower() for v in values}) != len(values):
        raise ValueError(f"a subreddit is listed twice: {values}")
    return values


class SharedGroup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    subreddits: list[str] = Field(min_length=1)
    families: list[str] = Field(min_length=1)

    @field_validator("subreddits")
    @classmethod
    def _check_names(cls, value: list[str]) -> list[str]:
        return _names(value)


Weight = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class CategoryReddit(BaseModel):
    """One category's entry: its subreddits, best first; how much a thread in each counts (relevance, optional); and,
    only for a category config/categories.yaml doesn't name, its product family."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    subreddits: list[str] = Field(min_length=1)
    relevance: dict[str, Weight] = Field(default_factory=dict)
    family: str | None = None

    @field_validator("subreddits")
    @classmethod
    def _check_names(cls, value: list[str]) -> list[str]:
        return _names(value)

    @model_validator(mode="after")
    def _own_rows(self) -> CategoryReddit:
        own = {name.casefold() for name in self.subreddits}
        stray = sorted(name for name in self.relevance if name.casefold() not in own)
        if stray:
            raise ValueError(f"a relevance row names a subreddit that is not one of its own: {stray}")
        if len({name.casefold() for name in self.relevance}) != len(self.relevance):
            raise ValueError(f"a subreddit has two relevance rows: {sorted(self.relevance)}")
        return self


class SubredditConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    checked: date
    categories: dict[str, CategoryReddit]
    shared: list[SharedGroup] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_against_lexicon(self) -> SubredditConfig:
        lexicon = load_lexicon()
        known = set(lexicon.categories)
        missing = sorted(known - set(self.categories))
        if missing:
            raise ValueError(f"every category in config/categories.yaml needs subreddits; missing: {missing}")
        twice = sorted(c for c, entry in self.categories.items() if c in known and entry.family is not None)
        if twice:
            raise ValueError(f"a category config/categories.yaml names takes its family from there: {twice}")
        families = {entry.family for entry in lexicon.data.categories}
        bad = {f for g in self.shared for f in g.families} | {e.family for e in self.categories.values() if e.family}
        if bad - families:
            raise ValueError(f"not a product family in config/categories.yaml: {sorted(bad - families)}")
        return self

    def family_of(self, category: str) -> str | None:
        entry = self.categories.get(category)
        return entry.family if entry is not None and entry.family else load_lexicon().family_of(category)

    def relevance_of(self, category: str) -> dict[str, float]:
        """How much a thread in each of the category's own subreddits counts, where its entry says; {} otherwise."""
        entry = self.categories.get(category)
        return dict(entry.relevance) if entry is not None else {}

    def every_subreddit(self) -> frozenset[str]:
        """Every subreddit named here: the only ones research ever lists threads from."""
        names = [name for entry in self.categories.values() for name in entry.subreddits]
        return frozenset(names + [name for group in self.shared for name in group.subreddits])

    def for_category(self, category: str) -> list[str]:
        """The category's own subreddits, then the shared ones for its family, each once, in that order."""
        family = self.family_of(category)
        entry = self.categories.get(category)
        names = list(entry.subreddits) if entry is not None else []
        for group in self.shared:
            if family in group.families:
                names.extend(group.subreddits)
        unique: list[str] = []
        for name in names:
            if name.lower() not in {u.lower() for u in unique}:
                unique.append(name)
        return unique


def load_subreddits(path: Path | str | None = None) -> SubredditConfig:
    """Read and check config/reddit_categories.yaml (or `path`). Raises SubredditConfigError with the reason."""
    return _load(str(path) if path is not None else str(DEFAULT_SUBREDDITS_PATH))


@lru_cache(maxsize=4)
def _load(path: str) -> SubredditConfig:
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise SubredditConfigError(f"cannot read {path}: {exc}") from exc
    try:
        return SubredditConfig.model_validate(raw)
    except ValidationError as exc:
        raise SubredditConfigError(f"invalid subreddit list {path}:\n{exc}") from exc


def subreddits_for(category: str, limit: int = MAX_PER_SEARCH) -> list[str]:
    """The first `limit` subreddits to search for a category; none for a category we have no list for."""
    return load_subreddits().for_category(category)[:limit]
