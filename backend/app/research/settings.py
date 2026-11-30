"""The research stage's settings (US-12, US-27), from config/research.yaml and two environment switches.

RESEARCH_CACHE=off   read and keep nothing in the 24-hour research cache
RESEARCH_PAGES=off   fetch no review pages; their search results stay as snippets

A bad file never stops a search (build rule 9): it is logged by name and the defaults here are used. The Serper key
is not a setting: app/research/stage.py reads it from the environment and hands it only to the Serper source.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

log = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "research.yaml"
MAX_SOURCES = 60  # ResearchResult.sources may hold no more than this

DEFAULT_REVIEW_DOMAINS = (
    "91mobiles.com",
    "smartprix.com",
    "digit.in",
    "gadgets360.com",
    "notebookcheck.net",
    "gsmarena.com",
    "rtings.com",
)
# The only uses a query may hold (config/research.yaml can change them). Intake keeps no list: its use case is free
# text.
DEFAULT_KNOWN_USES = (
    "coding",
    "programming",
    "gaming",
    "travel",
    "office",
    "student",
    "students",
    "video editing",
    "photo editing",
    "music",
    "running",
    "gym",
    "calls",
)
_KNOWN_USE = re.compile(r"[a-z]+(?: [a-z]+)*")
_DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")


class ProviderCap(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    per_search: int = Field(ge=0)
    per_day: int = Field(ge=0)
    total: int | None = Field(default=None, ge=0)


def _default_caps() -> dict[str, ProviderCap]:
    return {
        "serper": ProviderCap(per_search=6, per_day=80, total=2400),  # D-78: never above 80 a day
        "reddit_archive": ProviderCap(per_search=14, per_day=500),
        "pages": ProviderCap(per_search=24, per_day=200),
        # The page readers (US-38, team's choice): Jina pages, Firecrawl pages, and Firecrawl credits (a page is 1, a
        # search 2), for research and for commerce's store pages (US-24).
        "jina": ProviderCap(per_search=10, per_day=200),
        "firecrawl_pages": ProviderCap(per_search=8, per_day=150),  # D-100: the rendered step reads a page again
        # D-99 (Om's student credits): 300 a day, and the total stops Firecrawl for good.
        "firecrawl": ProviderCap(per_search=30, per_day=300, total=9000),
        # YouTube (US-38): search.list calls (YouTube allows 100 a day; the team's cap is 80), and quota units for
        # videos.list and commentThreads.list (1 each, from 10,000 a day): one search, one videos call and five
        # comment reads a search, with room for the one retry a failed call gets (US-31).
        "youtube_search": ProviderCap(per_search=2, per_day=80),
        "youtube": ProviderCap(per_search=8, per_day=9000),
    }


class FirecrawlLimits(BaseModel):
    """Firecrawl's own limits for our plan (docs.firecrawl.dev/rate-limits): readers.FirecrawlGate keeps inside them.
    The free plan (read 25 Nov 2026) allows 10 requests a minute and 2 at once for the whole account; we pace at 8
    (S6-7), so a run on another machine or a retry doesn't tip it over. A 429 with no Retry-After pauses Firecrawl for
    cool_s, doubled for each one in a row; a pause, Retry-After's too, is never longer than cool_max_s."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    per_minute: int = Field(default=8, ge=1)
    at_once: int = Field(default=2, ge=1)
    cool_s: float = Field(default=60.0, ge=0)
    cool_max_s: float = Field(default=300.0, ge=0)

    @model_validator(mode="after")
    def _check(self) -> FirecrawlLimits:
        if self.cool_max_s < self.cool_s:
            raise ValueError("cool_max_s is the longest pause, so it can't be shorter than cool_s")
        return self


WebSearchProvider = Literal["serper", "firecrawl"]
DEFAULT_WEB_SEARCH: tuple[WebSearchProvider, ...] = ("serper", "firecrawl")  # D-62: Firecrawl's search is the backup


class ResearchSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    pool_size: int = Field(default=6, ge=1, le=32)
    deadline_s: float = Field(default=36.0, gt=0, lt=40)  # the runner gives the stage 40 seconds
    max_reddit_threads: int = Field(default=20, ge=0)
    max_web_results: int = Field(default=20, ge=0)
    max_review_pages: int = Field(default=12, ge=0)
    max_youtube_videos: int = Field(default=5, ge=0, le=50)  # US-38: 3 to 5 review videos; 0 turns YouTube off
    youtube_comments_per_video: int = Field(default=20, ge=0, le=100)  # the top comments by relevance
    max_pages_per_domain: int = Field(default=3, ge=0)
    reddit_comment_threads: int = Field(default=8, ge=0)
    min_page_chars: int = Field(default=500, ge=1)
    max_page_bytes: int = Field(default=1_500_000, ge=1)
    # Above about 5,000 a source no longer fits every model untrimmed, and trimming could cut off its data block.
    max_source_tokens: int = Field(default=3000, ge=100, le=5000)
    serper_interval_s: float = Field(default=0.2, ge=0)
    page_interval_s: float = Field(default=2.0, ge=0)
    max_crawl_delay_s: float = Field(default=10.0, ge=0)
    caps: dict[str, ProviderCap] = Field(default_factory=_default_caps)
    firecrawl_limits: FirecrawlLimits = Field(default_factory=FirecrawlLimits)
    review_domains: tuple[str, ...] = DEFAULT_REVIEW_DOMAINS
    # Maker pages are tier 1 and store pages tier 5 (DR-03). Found by search and read like review pages (US-38).
    maker_domains: dict[str, tuple[str, ...]] = Field(default_factory=dict, description="Brand -> its own domains")
    retailer_domains: tuple[str, ...] = ()
    max_maker_pages: int = Field(default=3, ge=0)
    max_store_pages: int = Field(default=3, ge=0)
    known_uses: tuple[str, ...] = DEFAULT_KNOWN_USES
    # Research's web-search providers, in order (US-35): the first is asked, the second is its backup.
    web_search: tuple[WebSearchProvider, ...] = Field(default=DEFAULT_WEB_SEARCH, min_length=1, max_length=2)
    cache_on: bool = True
    pages_on: bool = True

    @model_validator(mode="after")
    def _check(self) -> ResearchSettings:
        total = self.max_reddit_threads + self.max_web_results + self.max_review_pages + self.max_youtube_videos
        if total > MAX_SOURCES:
            raise ValueError(f"the source caps add up to {total}, over the contract's limit of {MAX_SOURCES}")
        domains = [*self.review_domains, *self.retailer_domains, *(d for ds in self.maker_domains.values() for d in ds)]
        if not all(_DOMAIN.fullmatch(domain) for domain in domains):
            raise ValueError("a site is a plain lowercase domain, such as rtings.com")
        if not all(_KNOWN_USE.fullmatch(use) for use in self.known_uses):
            raise ValueError("a known use is lowercase words only, so it can hold no search operator")
        if len(set(self.web_search)) != len(self.web_search):
            raise ValueError("web_search names a provider twice")
        return self


def load_research_settings(path: Path | str | None = None, env: Mapping[str, str] | None = None) -> ResearchSettings:
    """Read the settings. With no `env`, python-dotenv loads .env first (existing environment variables win)."""
    if env is None:
        load_dotenv()
        env = os.environ
    switches = {"cache_on": _on(env.get("RESEARCH_CACHE")), "pages_on": _on(env.get("RESEARCH_PAGES"))}
    where = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    try:
        values = yaml.safe_load(where.read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            raise ValueError("not a mapping")
        return ResearchSettings.model_validate({**values, **switches})
    except (OSError, yaml.YAMLError, ValueError, ValidationError, TypeError) as exc:
        log.warning("%s is not usable (%s); using the defaults", where.name, type(exc).__name__)
        return ResearchSettings.model_validate(switches)


def _on(raw: str | None) -> bool:
    return (raw or "").strip().lower() != "off"


def maker_domains_of(settings: ResearchSettings) -> tuple[str, ...]:
    """Every maker's domains, in the order research.yaml lists them."""
    return tuple(domain for domains in settings.maker_domains.values() for domain in domains)
