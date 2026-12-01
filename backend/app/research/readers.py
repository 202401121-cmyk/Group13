"""Readers for pages a plain fetch can't read (US-38, the page half; D-62, D-64), and Firecrawl search as a backup.

- Jina Reader (r.jina.ai) is tried first: it keeps no request data, and works without a key (JINA_API_KEY raises its
  limit). Then Firecrawl /v2/scrape, when Jina fails or its text is also thin, and then, the last step (D-100 item 1),
  Firecrawl /v2/scrape with the page rendered: a wait for its scripts and scrolling down, never a click.
- D-100 (Firecrawl's docs read 27 Nov 2026, docs.firecrawl.dev: billing, rate-limits, features/map, advanced scraping
  guide, scrape and batch-scrape references): a scrape is 1 credit with or without actions and waitFor; /v2/map is 1
  credit a call; a search 2 credits per 10 results (rounded up) and 1 for each page it scrapes; a batch scrape 1 a page.
  Every request asks for the basic proxy: never Firecrawl's enhanced (anti-bot) proxy, which its default "auto" can
  step up to. maxAge is our 24-hour page cache (Firecrawl caps it at 7 days); a rendered scrape is never kept in
  Firecrawl's cache (actions turn storeInCache off).
- map (D-100 items 2 and 9) finds a page's address on one site by the product's name, for 1 credit. Batch scrape is
  here for a stage's several pages; under our plan's limits single calls never lose to it (docs/api-setup.md). No
  stage uses it (S6-7): its start goes through the gate, but its progress checks and its cancel don't, and it reads
  with both of the plan's browsers while holding one slot. A stage that takes it up puts those through the gate first.
- Firecrawl's limits (docs.firecrawl.dev/rate-limits, read 25 Nov 2026): the free plan allows 10 requests a minute
  and 2 at once, for the whole account. We pace at 8 a minute (S6-7), in research.yaml (firecrawl_limits), not here
  (D-99), and the processes on one machine share that pace through a small file (PaceFile). A scrape is 1 credit; a
  search 2 credits per 10 results. Our own caps (research.yaml) keep a search, a day and the plan's credits inside that.
  HTTP 401 or 402 switches Firecrawl off for the run; 429 cools it for the whole process and the machine, for its
  Retry-After or a backoff. A full minute is waited for only by a request with a deadline, and only when its place
  comes before then; otherwise the page is skipped, and the coverage note says so.
- Commerce (US-24, D-99) asks either reader for a page's snapshot: its own HTTP status, its address after redirects,
  its title and its HTML as served, so code can check the page is a product page before a link to it is shown.

The caller decides what may be read: robots.txt first, and never YouTube, social sites or logged-in pages (pages.py).
Reader text goes through the one cleaning function, and the stage caps it, as for every page. Keys never reach a log or
a repr; only HTTP statuses do.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
import os
import random
import re
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, TypeVar

import httpx

from app.contracts import SourceFailure, SourceType
from app.llm.retry import RetryClock, parse_retry_after

from .cache import ResearchCache
from .cleaning import clean_text
from .reddit.base import FailureReason
from .retrying import send_once_more
from .serper import SerperResult, read_results
from .settings import FirecrawlLimits, load_research_settings
from .usage import SearchUsage

log = logging.getLogger(__name__)

JINA_URL = "https://r.jina.ai/"
FIRECRAWL_SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"
FIRECRAWL_SEARCH_URL = "https://api.firecrawl.dev/v2/search"
FIRECRAWL_MAP_URL = "https://api.firecrawl.dev/v2/map"
FIRECRAWL_BATCH_URL = "https://api.firecrawl.dev/v2/batch/scrape"
READER_TIMEOUT_S = 12.0  # inside the page's own limit, so a stuck reader can't cost the search
FIRECRAWL_TIMEOUT_MS = 10_000  # what Firecrawl itself may take; our request waits a little longer
MAX_AGE_MS = 86_400_000  # a copy of the page up to a day old is fine, and costs less
COUNTRY = "IN"
SEARCH_RESULTS = 10
SCRAPE_CREDITS = 1
SEARCH_CREDITS = 2  # per 10 results
SNAPSHOT_MAX_CHARS = 1_500_000  # a page's HTML kept for commerce's checks, as research.yaml's max_page_bytes
SEARCH_PAGES = 3  # D-101: the results a search has Firecrawl read in the same call (2 credits, and 1 a page)
FIRECRAWL_MIN_S = 1.0  # Firecrawl's least timeout: a request due sooner isn't sent
SEARCH_STEP_S = 2.0  # of a reading search's time, kept for Firecrawl's search itself and its reply, beyond the reads
MAP_CREDITS = 1  # a map call, however many links come back (docs.firecrawl.dev/billing, read 27 Nov 2026)
MAP_LIMIT = 20  # links a map gives back: the few that best match the product's name are all we read
PROXY = "basic"  # D-100 item 7: never the enhanced (anti-bot) proxy that Firecrawl's default "auto" may step up to
RENDER_WAIT_MS = 2_000  # the rendered step's wait for the page's scripts, before it scrolls
RENDER_ACTIONS: tuple[dict[str, Any], ...] = (
    {"type": "scroll", "direction": "down"},
    {"type": "wait", "milliseconds": 1_000},
    {"type": "scroll", "direction": "down"},
    {"type": "wait", "milliseconds": 1_000},
)  # scrolling only: a click on a section that isn't on the page fails the whole scrape (D-100 item 1)
RENDER_MIN_S = 6.0  # with less than this left, the rendered step isn't sent: its waits alone take 4 seconds
RENDER_MAX_S = 15.0  # the most a rendered scrape may take, deadline or not: waits, scrolling and the read
BATCH_POLL_S = 1.0  # how often a batch scrape's progress is asked for
JINA, FIRECRAWL = "Jina Reader", "Firecrawl"  # the names the coverage note uses (app/pipeline.py)
# S6-7: Firecrawl's minute and cool-down, shared by the processes on this machine (PaceFile). None: each process alone.
DEFAULT_PACE_PATH: Path | None = Path(__file__).resolve().parents[2] / ".cache" / "research" / "firecrawl_pace.json"
PACE_WINDOW_S = 60.0  # Firecrawl's minute
COOL_JITTER = 0.25  # a 429 with no Retry-After cools up to a quarter longer, at random: processes wake apart
MAX_DOUBLINGS = 16  # 429s in a row past this double the cool-down no further (it is capped at cool_max_s anyway)
PACE_FUTURE_S = 1.0  # a time in the pace file later than now by more than this is no real one (a clock moved back)
LOCK_WAIT_S = 2.0  # the pace file's lock is waited for this long before the gate counts this process alone
LOCK_POLL_S = 0.01  # the mean step of that wait: each is between half and one and a half of it, at random
LOCK_REST_S = 5.0  # after the lock or the file failed, the gate counts this process alone this long, then tries again
LOCK_STALE_S = 10.0  # a lock this old was left by a process that stopped while holding it: a change takes milliseconds
TEMP_PREFIX = ".firecrawl-pace-"  # the pace file's temporary files (and a stale lock moved aside)
TEMP_STALE_S = 60.0  # a temporary file this old was left by a process that stopped: it is removed
NOT_SENT = ("is not set", "a cap is reached", "no time left", "paced", "switched off", "OverBudget")
T = TypeVar("T")

_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_JINA_BODY = "Markdown Content:"
_JINA_STATUS = re.compile(r"returned error (\d{3})")  # its warning when the page itself answered with an error


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class ReaderText:
    title: str
    text: str


@dataclass(frozen=True)
class PageSnapshot:
    """A page as a reader opened it, for commerce's checks (D-99), never shown to anyone: the page's own HTTP status
    (None when the reader didn't say), its address after redirects ("" when the reader didn't say), its title and its
    HTML as served, scripts kept, up to SNAPSHOT_MAX_CHARS."""

    status: int | None
    final_url: str
    title: str
    html: str


@dataclass(frozen=True)
class SearchedPage:
    """One search result Firecrawl read in the search's own call (D-101): the address it landed on, as plain text."""

    url: str
    title: str
    text: str


@dataclass(frozen=True)
class MappedLink:
    """One address a map found on a site, with its title when Firecrawl gave one."""

    url: str
    title: str = ""


@dataclass(frozen=True)
class SearchPages:
    """A search with its results read: the pages that came back with text, in the search's order, or why none did.
    `unread`: results that came back without text (a read that failed or timed out, a status other than 200), which a
    later search may well read."""

    pages: tuple[SearchedPage, ...] = ()
    failure: SourceFailure | None = None
    unread: int = 0


def search_credits(results: int, *, read: bool) -> int:
    """What a Firecrawl search costs: 2 credits for each 10 results, and 1 for each result it reads (D-101)."""
    return SEARCH_CREDITS * -(-results // SEARCH_RESULTS) + (results * SCRAPE_CREDITS if read else 0)


def never_sent(failure: tuple[FailureReason, str]) -> bool:
    """A Firecrawl failure whose request never left the machine (D-78): no key, our own cap, no time left to ask, the
    gate's refusal (paced, or switched off for the run), or a live run's budget (OverBudget). An HTTP status left."""
    return any(said in failure[1] for said in NOT_SENT)


def reader_failure(reader: str, reason: FailureReason, detail: str, kind: SourceType) -> SourceFailure:
    """A reader that failed or was capped, named so the coverage note can say which (criterion 5)."""
    return SourceFailure(source_type=kind, reason=reason, detail=f"{reader}: {detail}"[:300])


def plain_text(markdown: str) -> str:
    """A reader's markdown as plain text: images dropped, links kept as their words, then the one cleaning function."""
    return clean_text(_LINK.sub(r"\1", _IMAGE.sub("", markdown)))


def _reason(status: int) -> FailureReason:
    if status in (401, 403):
        return "blocked"
    if status == 402:
        return "quota_exhausted"
    if status == 429:
        return "rate_limited"
    if status in (404, 410):
        return "not_found"
    return "error"


class JinaReader:
    """GET r.jina.ai/<url>. Counted against the "jina" cap: 10 pages a search (research.yaml)."""

    name = JINA

    def __init__(self, http: httpx.Client, api_key: str | None, *, retry: RetryClock | None = None) -> None:
        self.http = http
        self._api_key = api_key
        self.retry = retry if retry is not None else RetryClock()  # the one retry (US-31)

    def __repr__(self) -> str:
        return f"JinaReader(key_set={self._api_key is not None})"

    def read(self, url: str, usage: SearchUsage) -> ReaderText | tuple[FailureReason, str]:
        response = self._get(url, usage, {"Accept": "text/plain", "X-Return-Format": "markdown"})
        if isinstance(response, tuple):
            return response
        title, _, body = response.text.partition(_JINA_BODY)
        found = re.search(r"^Title:\s*(.+)$", title, re.MULTILINE)
        return ReaderText(found.group(1).strip() if found else "", plain_text(body if body else response.text))

    def snapshot(self, url: str, usage: SearchUsage) -> PageSnapshot | tuple[FailureReason, str]:
        """The page as JSON with its HTML (x-respond-with: html; the HTML is under data.html, or data.content): its
        address after loading, its title, and a status read from Jina's warning when the page answered with an error.
        No warning is taken as the page's 200."""
        response = self._get(url, usage, {"Accept": "application/json", "X-Respond-With": "html"})
        if isinstance(response, tuple):
            return response
        try:
            reply = response.json()
        except ValueError:
            return "error", "the reply was not JSON"
        data = reply.get("data") if isinstance(reply, dict) else None
        html = (
            next((data[k] for k in ("html", "content") if isinstance(data.get(k), str)), None)
            if isinstance(data, dict)
            else None
        )
        if not isinstance(data, dict) or html is None:
            return "error", "the reply had no page"
        final, title, warning = data.get("url"), data.get("title"), data.get("warning")
        said = _JINA_STATUS.search(warning) if isinstance(warning, str) else None
        status = int(said.group(1)) if said else (None if isinstance(warning, str) else 200)
        return PageSnapshot(
            status,
            final if isinstance(final, str) else "",
            title if isinstance(title, str) else "",
            html[:SNAPSHOT_MAX_CHARS],
        )

    def _get(self, url: str, usage: SearchUsage, headers: dict[str, str]) -> httpx.Response | tuple[FailureReason, str]:
        """One read of the page through Jina, with its one retry: the reply, or why there is none."""
        if not usage.take("jina"):
            return "quota_exhausted", "a cap is reached"
        if self._api_key:
            headers = {**headers, "Authorization": f"Bearer {self._api_key}"}
        response = send_once_more(
            lambda: self.http.get(f"{JINA_URL}{url}", headers=headers, timeout=READER_TIMEOUT_S),
            self.retry,
            READER_TIMEOUT_S,
            lambda: usage.take("jina"),  # a retry is a page read like any other
            "Jina",
        )
        if isinstance(response, httpx.TimeoutException):
            return "timeout", f"no reply within {READER_TIMEOUT_S:g}s"
        if isinstance(response, httpx.HTTPError):
            return "error", f"request failed ({type(response).__name__})"
        if response.status_code != 200:
            return _reason(response.status_code), f"HTTP {response.status_code}"
        return response


@cache
def firecrawl_limits() -> FirecrawlLimits:
    """Firecrawl's limits from research.yaml, read once a process (no .env needed: they are not secrets)."""
    return load_research_settings(env={}).firecrawl_limits


@dataclass(frozen=True)
class PaceState:
    """What the pace file holds: the requests sent in the last minute (when, and whose), oldest first, and the moment
    Firecrawl cools until, on the wall clock (seconds since the epoch: a time every process on the laptop reads alike).
    """

    sent: tuple[tuple[float, str], ...] = ()
    cool_until: float = 0.0


Place = tuple[float, str]  # a request's place in the minute: when it was booked (the gate's clock) and its own name


class PaceFile:
    """Firecrawl's minute and its cool-down, shared by every process on this machine through one small JSON file
    (S6-7): two runs a minute apart are one account to Firecrawl, so they keep one pace. Never the database (rule 8).

    A change is made under a lock: a file beside it, made with O_CREAT | O_EXCL so only one process holds it, holding
    its holder's own token, and removed by that holder once the change is written. The lock is waited for up to
    LOCK_WAIT_S, in steps of random length. A lock older than LOCK_STALE_S was left by a process that stopped while
    holding it: it is moved aside under a name of its own and removed only if what was moved is still that old lock;
    a fresh lock moved by mistake (another process broke the old one first and took the lock) is put back, so two
    processes never hold it at once.

    Entries older than a minute expire as the file is read, and so do times no real request could have: not finite, or
    later than now (a wall clock moved back), and a cool-down longer than cool_max_s. A file that can't be read as the
    pace is treated as empty and written afresh. Any other trouble (no lock in time, a disk error) leaves the gate
    counting this process alone for LOCK_REST_S, never failing a search (rule 9); it is logged once. Different machines
    can't share it (docs/drills.md: one search source at a time against the account during a demo).
    """

    def __init__(
        self,
        path: Path,
        *,
        cool_max_s: float = 300.0,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self.path = path
        self.lock_path = path.with_name(f"{path.name}.lock")
        self.cool_max_s = cool_max_s
        self._sleep = sleep
        self._jitter = jitter
        self._warned = False
        self._rest_until = float("-inf")
        self._token = ""  # what this process wrote in the lock it last took

    def change(self, now: float, edit: Callable[[PaceState], tuple[PaceState, T]]) -> T | None:
        """`edit`'s answer on the file's pace at `now` (wall clock), its new pace written back when it changed. None
        when the file can't be used now: the gate then counts this process alone."""
        if now < self._rest_until:
            return None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self._lock():
                self._rest(now, "its lock was not free in time")
                return None
            try:
                state = self._read(now)
                new, answer = edit(state)
                if new != state:
                    self._write(new)
                return answer
            finally:
                self._unlock()
        except (OSError, ValueError) as exc:  # ValueError: a pace that isn't plain numbers is never written
            self._rest(now, type(exc).__name__)
            return None

    def _rest(self, now: float, why: str) -> None:
        self._rest_until = now + LOCK_REST_S
        self._warn(f"research: Firecrawl's pace file is not usable ({why}); this process paces alone for now")

    def _warn(self, message: str) -> None:
        if not self._warned:
            self._warned = True
            log.warning(message)

    def _lock(self) -> bool:
        """The lock, waited for up to LOCK_WAIT_S in steps of random length, so processes waiting together don't keep
        asking at the same moment. A stale lock is broken (_break) and the lock taken at once."""
        waited = 0.0
        while True:
            if self._create() or (self._stale(self.lock_path, LOCK_STALE_S) and self._break() and self._create()):
                return True
            if waited >= LOCK_WAIT_S:
                return False
            pause = LOCK_POLL_S * (0.5 + self._jitter())
            self._sleep(pause)
            waited += pause

    def _create(self) -> bool:
        """The lock, made only if none exists, with this process's token in it; False when another process holds it.
        Windows may say "access denied" for a lock another process is removing: that is waited out too, but only while
        a lock is there, so a folder we may not write to is an error, not a wait."""
        token = f"{os.getpid()}-{uuid.uuid4().hex}-{time.time():.6f}"
        try:
            handle = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        except PermissionError:
            if self.lock_path.exists():
                return False
            raise
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(token)
        self._token = token
        return True

    def _break(self) -> bool:
        """A stale lock moved aside under a name of its own, then removed if what was moved is still stale. A fresh
        lock is moved only when another process broke the stale one and took the lock first: it is put back, and the
        lock is busy. True when the stale lock is gone."""
        aside = self.path.with_name(f"{TEMP_PREFIX}stale-{uuid.uuid4().hex}.tmp")
        try:
            os.rename(self.lock_path, aside)
        except OSError:
            return False  # gone already, or held open by its holder: busy
        if self._stale(aside, LOCK_STALE_S):
            with contextlib.suppress(OSError):
                os.unlink(aside)
            return True
        self._put_back(aside)
        return False

    def _put_back(self, aside: Path) -> None:
        """Another process's fresh lock, moved aside by mistake, back in place, unless a lock is there again by now: it
        is then dropped (its holder's own token no longer matches, so it removes nothing on its way out)."""
        with contextlib.suppress(OSError):
            if self.lock_path.exists():
                os.unlink(aside)
            else:
                os.replace(aside, self.lock_path)

    def _unlock(self) -> None:
        """The lock removed, only if it is still the one this process took (another may have broken it as stale)."""
        with contextlib.suppress(OSError):
            if self.lock_path.read_text(encoding="utf-8") == self._token:
                os.unlink(self.lock_path)

    @staticmethod
    def _stale(path: Path, age_s: float) -> bool:
        """A file last changed over `age_s` ago, on the real clock, as the file's own time is. False when it is gone."""
        try:
            return os.stat(path).st_mtime < time.time() - age_s
        except OSError:
            return False

    def _read(self, now: float) -> PaceState:
        if not self.path.exists():
            return PaceState()
        try:
            state = _pace_state(json.loads(self.path.read_text(encoding="utf-8")), now, self.cool_max_s)
        except ValueError:
            state = None
        if state is None:
            self._warn("research: Firecrawl's pace file could not be read; it is ignored and written afresh")
            return PaceState()
        return state

    def _write(self, state: PaceState) -> None:
        """The pace written whole, through a temporary file; temporary files a stopped process left are removed."""
        for left in self.path.parent.glob(f"{TEMP_PREFIX}*.tmp"):
            if self._stale(left, TEMP_STALE_S):
                with contextlib.suppress(OSError):
                    os.unlink(left)
        body = {"sent": [list(entry) for entry in state.sent], "cool_until": state.cool_until}
        handle, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=TEMP_PREFIX, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(body, file, allow_nan=False)
            os.replace(temporary, self.path)
        except (OSError, ValueError):
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _pace_state(raw: object, now: float, cool_max_s: float) -> PaceState | None:
    """The file's pace at `now`, or None when it isn't the pace's shape. A time no real request could have is dropped,
    so a bad file can neither stop Firecrawl nor loosen its pace: a sent time older than a minute, later than now (by
    more than PACE_FUTURE_S: a wall clock moved back), or not finite; a cool-down already over, longer than cool_max_s
    from now, or not finite."""
    if not isinstance(raw, dict):
        return None
    sent, cool = raw.get("sent", []), raw.get("cool_until", 0.0)
    if not isinstance(sent, list) or not _is_number(cool):
        return None
    kept: list[tuple[float, str]] = []
    for entry in sent:
        if not (isinstance(entry, list) and len(entry) == 2 and _is_number(entry[0]) and isinstance(entry[1], str)):
            return None
        if now - PACE_WINDOW_S < entry[0] <= now + PACE_FUTURE_S:  # NaN and infinities fail both
            kept.append((float(entry[0]), entry[1]))
    if not now < cool <= now + cool_max_s + PACE_FUTURE_S:
        cool = 0.0
    return PaceState(tuple(sorted(kept)), float(cool))


def _booking(per_minute: int, now: float, name: str) -> Callable[[PaceState], tuple[PaceState, tuple[bool, float]]]:
    """A place in the shared minute: (cooling, wait). Cooling: a 429 told a process on this machine to slow down.
    Otherwise the seconds until a place frees, or 0.0 when this request's place is booked."""

    def edit(state: PaceState) -> tuple[PaceState, tuple[bool, float]]:
        if state.cool_until > now:
            return state, (True, 0.0)
        if len(state.sent) >= per_minute:
            return state, (False, state.sent[-per_minute][0] + PACE_WINDOW_S - now)
        return PaceState((*state.sent, (now, name)), state.cool_until), (False, 0.0)

    return edit


def _dropping(name: str) -> Callable[[PaceState], tuple[PaceState, None]]:
    """A booked place given back: its request never went."""

    def edit(state: PaceState) -> tuple[PaceState, None]:
        return PaceState(tuple(e for e in state.sent if e[1] != name), state.cool_until), None

    return edit


def _cooling(until: float) -> Callable[[PaceState], tuple[PaceState, None]]:
    """Firecrawl cools until `until` for every process on this machine."""

    def edit(state: PaceState) -> tuple[PaceState, None]:
        return PaceState(state.sent, max(state.cool_until, until)), None

    return edit


class FirecrawlGate:
    """Firecrawl's limits for the whole process: so many at once and a minute (research.yaml), and its health.

    The minute is paced below the account's own limit (S6-7: 8 of Firecrawl's 10), and, with a pace file, shared with
    every other process on this machine (PaceFile). A request past the minute's places waits for the next one when its
    caller has a deadline and the place comes inside it, else it is refused and the page skipped. A request past the
    ones at once waits briefly for a slot. 401 or 402 switches Firecrawl off until the process
    restarts. A 429 cools it, for every stage of the process and every process sharing the file: for its Retry-After,
    at most cool_max_s, or, when it gives none, cool_s doubled for each 429 in a row (at most cool_max_s), stretched by
    up to a quarter at random so two processes don't wake together.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        *,
        limits: FirecrawlLimits | None = None,
        per_minute: int | None = None,
        wait_s: float = 5.0,
        pace_file: Path | None = None,
        wall: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        known = limits if limits is not None else firecrawl_limits()
        self._clock = clock
        self._per_minute = per_minute if per_minute is not None else known.per_minute
        self._cool_s = known.cool_s
        self._cool_max_s = known.cool_max_s
        self._wait_s = wait_s
        self._wall = wall  # the pace file's clock: every process reads it alike
        self._sleep = sleep
        self._jitter = jitter
        self._file = (
            PaceFile(pace_file, cool_max_s=known.cool_max_s, sleep=sleep, jitter=jitter)
            if pace_file is not None
            else None
        )
        self._name = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"  # this gate's requests, among every process's in the file
        self._numbers = itertools.count(1)
        self._slots = threading.BoundedSemaphore(known.at_once)
        self._lock = threading.Lock()
        self._mine = threading.local()  # this thread's place in the minute, while its request is held
        self._started: deque[Place] = deque()
        self._dead: FailureReason | None = None
        self._cool_until = 0.0
        self._strikes = 0  # 429s in a row with no Retry-After

    def try_start(self, wait_s: float | None = None) -> FailureReason | None:
        """None means go (a slot is taken, so finish() must follow). Otherwise why not. `wait_s`: the longest this
        request may wait, from a caller with a deadline (D-101: a search whose answer is due inside a window): for the
        minute's next place, then for a slot (never more than the gate's own for a slot). A caller with no deadline
        (None) never waits for the minute: a full minute refuses it at once, and only a slot is waited for, briefly.

        The minute's place is held before waiting for a slot, so requests waiting together can't pass the minute, and
        Firecrawl's health is read again after the wait: another request may have just switched it off or cooled it.
        """
        left = 0.0 if wait_s is None else wait_s  # for the minute's next place
        while True:
            with self._lock:
                problem = self._problem()
                if problem is not None:
                    return problem
                booked = self._book()
                if isinstance(booked, tuple):
                    self._mine.place = booked
                    break
            if booked is None or booked > left:
                return "rate_limited"  # cooling elsewhere, or the next place comes too late for this request
            self._sleep(booked)
            left -= booked
        slot_s = self._wait_s if wait_s is None else min(self._wait_s, max(0.0, left))
        if not self._slots.acquire(timeout=slot_s):
            self.give_back(booked)
            return "rate_limited"
        with self._lock:
            problem = self._problem()
        if problem is not None:
            self._slots.release()
            self.give_back(booked)
            return problem
        return None

    def _problem(self) -> FailureReason | None:
        """Dead for the run, or cooling. The caller holds the lock."""
        if self._dead is not None:
            return self._dead
        return "rate_limited" if self._clock() < self._cool_until else None

    def _book(self) -> Place | float | None:
        """A place in the minute, booked here and in the pace file, or the seconds until one frees, or None while a
        429 has Firecrawl cooling on this machine. The caller holds the lock."""
        now = self._clock()
        while self._started and self._started[0][0] <= now - PACE_WINDOW_S:
            self._started.popleft()
        if len(self._started) >= self._per_minute:
            return self._started[-self._per_minute][0] + PACE_WINDOW_S - now
        place = (now, f"{self._name}-{next(self._numbers)}")
        if self._file is not None:
            wall = self._wall()
            shared = self._file.change(wall, _booking(self._per_minute, wall, place[1]))
            if shared is not None:  # None: the file can't be used now, and this process counts alone
                cooling, wait = shared
                if cooling:
                    return None
                if wait > 0:
                    return wait
        self._started.append(place)
        return place

    def book_retry(self) -> Place | None:
        """A retry inside a running request's slot (US-31): it needs its own place in the minute, and Firecrawl well.
        Its place, which give_back() returns if the retry isn't sent after all, or None for no retry. Never waited for:
        its request already holds a slot."""
        with self._lock:
            if self._problem() is not None:
                return None
            booked = self._book()
            return booked if isinstance(booked, tuple) else None

    def give_back(self, place: Place) -> None:
        """A held place in the minute whose request never went: here and in the pace file."""
        with self._lock:
            with contextlib.suppress(ValueError):
                self._started.remove(place)
            if self._file is not None:
                self._file.change(self._wall(), _dropping(place[1]))

    def unsent(self) -> None:
        """This thread's request never went (no time left, or a cap refused it): its slot and its place in the minute
        go back, so the minute counts only requests sent."""
        self._slots.release()
        self.give_back(self._mine.place)

    def finish(self, status: int | None, retry_after: str | None = None) -> None:
        """The request is over: give its slot back, and note what its status says about Firecrawl. `retry_after`: a
        429's Retry-After header, as sent."""
        with self._lock:
            if status in (401, 402) and self._dead is None:
                self._dead = "blocked" if status == 401 else "quota_exhausted"
                log.warning("research: Firecrawl switched off for this run (HTTP %d)", status)
            elif status == 429:
                cool = self._cool_for(retry_after)
                self._cool_until = max(self._cool_until, self._clock() + cool)
                log.warning("research: Firecrawl asked us to slow down (HTTP 429); paused for %.0f s", cool)
                if self._file is not None:
                    wall = self._wall()
                    self._file.change(wall, _cooling(wall + cool))
            elif status is not None:
                self._strikes = 0
        self._slots.release()

    def _cool_for(self, retry_after: str | None) -> float:
        """How long a 429 pauses Firecrawl. The caller holds the lock."""
        said = parse_retry_after(retry_after, datetime.fromtimestamp(self._wall(), UTC))
        if said is not None:
            return min(said, self._cool_max_s)
        self._strikes += 1
        backoff = self._cool_s * 2.0 ** min(self._strikes - 1, MAX_DOUBLINGS)
        return min(self._cool_max_s, backoff * (1 + COOL_JITTER * self._jitter()))


@cache
def shared_gate() -> FirecrawlGate:
    """The one gate every Firecrawl client in the process shares, made when first needed. Its minute and cool-down are
    shared with the other processes on this machine through DEFAULT_PACE_PATH (None: this process alone)."""
    return FirecrawlGate(pace_file=DEFAULT_PACE_PATH)


class FirecrawlClient:
    """/v2/scrape for a page, /v2/search as Serper's backup. Credits count against the "firecrawl" cap."""

    name = FIRECRAWL

    def __init__(
        self,
        http: httpx.Client,
        api_key: str | None,
        *,
        cache: ResearchCache,
        gate: FirecrawlGate | None = None,
        now: Callable[[], datetime] = _utc_now,
        retry: RetryClock | None = None,
    ) -> None:
        self.http = http
        self._api_key = api_key
        self.cache = cache
        self.gate = gate if gate is not None else shared_gate()
        self._now = now
        self.retry = retry if retry is not None else RetryClock()  # the one retry (US-31)

    def __repr__(self) -> str:
        return f"FirecrawlClient(key_set={self._api_key is not None})"

    def scrape(
        self,
        url: str,
        usage: SearchUsage,
        *,
        keep_in_their_cache: bool = True,
        before_cleaning: Callable[[str], str] | None = None,
        rendered: bool = False,
        until: float | None = None,
    ) -> ReaderText | tuple[FailureReason, str]:
        """One page as markdown, made plain. Reddit text passes keep_in_their_cache=False (D-53), and a filter that
        runs on the markdown itself, while a profile link still shows whose name its words are. `rendered` (D-100 item
        1): the page's scripts are waited for and it is scrolled, never clicked; with less than RENDER_MIN_S before
        `until` it isn't sent."""
        if not self._api_key:
            return "blocked", "FIRECRAWL_API_KEY is not set"
        if usage.left("firecrawl_pages") < 1 or usage.left("firecrawl") < SCRAPE_CREDITS:
            return "quota_exhausted", "a cap is reached"
        if rendered and until is not None and until - time.monotonic() < RENDER_MIN_S:
            return "timeout", "no time left to render the page"
        body: dict[str, Any] = {
            "url": url,
            "formats": ["markdown"],
            "onlyMainContent": True,
            "maxAge": MAX_AGE_MS,
            "location": {"country": COUNTRY},
            "timeout": FIRECRAWL_TIMEOUT_MS,
            "proxy": PROXY,
        }
        if not keep_in_their_cache:
            body["storeInCache"] = False
        least = FIRECRAWL_MIN_S
        retry = True
        if rendered:
            body["waitFor"] = RENDER_WAIT_MS
            body["actions"] = [dict(action) for action in RENDER_ACTIONS]
            body["maxAge"] = 0  # the plain scrape just read Firecrawl's copy: the rendered step asks for a fresh one
            latest = time.monotonic() + RENDER_MAX_S
            until = latest if until is None else min(until, latest)
            least, retry = RENDER_MIN_S, False  # one try: a second would cost another page for the same page
        reply = self._post(
            FIRECRAWL_SCRAPE_URL, body, usage, SCRAPE_CREDITS, page=1, retry=retry, until=until, least_s=least
        )
        if isinstance(reply, tuple):
            return reply
        return _page_text(reply.get("data"), before_cleaning)

    def map(
        self, site: str, search: str, usage: SearchUsage, *, until: float | None = None
    ) -> list[MappedLink] | tuple[FailureReason, str]:
        """The addresses on one site (`site`: its own https address) that best match `search`, the product's name
        only, for MAP_CREDITS (D-100 items 2 and 9). Kept 24 hours, so a second ask that day costs nothing."""
        if not self._api_key:
            return "blocked", "FIRECRAWL_API_KEY is not set"
        kept = self.kept_map(site, search)
        if kept is not None:
            return kept
        if usage.left("firecrawl") < MAP_CREDITS:
            return "quota_exhausted", "a cap is reached"
        body: dict[str, Any] = {
            "url": site,
            "search": search,
            "limit": MAP_LIMIT,
            "includeSubdomains": False,
            "location": {"country": COUNTRY},
        }
        reply = self._post(FIRECRAWL_MAP_URL, body, usage, MAP_CREDITS, until=until)
        if isinstance(reply, tuple):
            return reply
        found = reply.get("links")
        if not isinstance(found, list):
            return "error", "the reply had no links"
        links = [link for item in found if (link := _mapped(item)) is not None]
        self.cache.put_text(("firecrawl_map", site, search), json.dumps([[link.url, link.title] for link in links]))
        return links

    def kept_map(self, site: str, search: str) -> list[MappedLink] | tuple[FailureReason, str] | None:
        """What map() answers from its 24-hour cache, sending nothing (S6-7: a kept map is not one of commerce's 3 a
        search), or None when nothing is kept."""
        kept = self.cache.get_text(("firecrawl_map", site, search))
        return None if kept is None else _links(kept)

    def batch_scrape(
        self, urls: Sequence[str], usage: SearchUsage, *, until: float
    ) -> dict[str, ReaderText | tuple[FailureReason, str]]:
        """Several pages in one request (D-100 item 4): every page and credit counted before it goes, all or none, its
        progress asked for until `until`, then what was read. A page not read by then is cancelled with the job, so it
        costs nothing more; one Firecrawl couldn't read says why. Never retried.

        Unused by every stage (S6-7): only its first request goes through the gate. Its progress checks and its cancel
        don't, and it reads with up to at_once of the plan's browsers while holding one slot, so a stage that takes it
        up first puts those through the gate (and the module's test of its use changes with it)."""
        wanted = list(dict.fromkeys(urls))
        if not self._api_key:
            return dict.fromkeys(wanted, ("blocked", "FIRECRAWL_API_KEY is not set"))
        body: dict[str, Any] = {
            "urls": wanted,
            "formats": ["markdown"],
            "onlyMainContent": True,
            "maxAge": MAX_AGE_MS,
            "location": {"country": COUNTRY},
            "proxy": PROXY,
            "maxConcurrency": firecrawl_limits().at_once,
        }
        reply = self._post(FIRECRAWL_BATCH_URL, body, usage, len(wanted), page=len(wanted), retry=False, until=until)
        if isinstance(reply, tuple):
            return dict.fromkeys(wanted, reply)
        job = reply.get("id")
        if not isinstance(job, str) or not job:
            return dict.fromkeys(wanted, ("error", "the reply had no job"))
        read: dict[str, ReaderText | tuple[FailureReason, str]] = {}
        while True:
            status = self._job(job, until)
            for item in status.get("data", []) if isinstance(status.get("data"), list) else []:
                url, page = _batched(item)
                if url in wanted and url not in read and page is not None:
                    read[url] = page
            if status.get("status") in ("completed", "failed") or len(read) == len(wanted):
                break
            if time.monotonic() + BATCH_POLL_S >= until:
                self._cancel(job)
                break
            time.sleep(BATCH_POLL_S)
        return {url: read.get(url, ("timeout", "not read in time")) for url in wanted}

    def _job(self, job: str, until: float) -> dict[str, Any]:
        """A batch's progress, or nothing when it can't be read (the pages it has are then not waited for)."""
        try:
            response = self.http.get(
                f"{FIRECRAWL_BATCH_URL}/{job}",
                headers={"Authorization": f"Bearer {self._api_key or ''}"},
                timeout=max(FIRECRAWL_MIN_S, until - time.monotonic()),
            )
            reply = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            reply = None
        return reply if isinstance(reply, dict) else {"status": "failed"}

    def _cancel(self, job: str) -> None:
        """A batch past its time: cancelled, so the pages it hasn't read cost nothing."""
        with contextlib.suppress(httpx.HTTPError):
            self.http.delete(
                f"{FIRECRAWL_BATCH_URL}/{job}",
                headers={"Authorization": f"Bearer {self._api_key or ''}"},
                timeout=FIRECRAWL_MIN_S,
            )

    def snapshot(self, url: str, usage: SearchUsage) -> PageSnapshot | tuple[FailureReason, str]:
        """The page's own status, its address after redirects, its title and its raw HTML (rawHtml keeps the page's
        scripts, so its schema.org data). One credit and one page, as any scrape."""
        if not self._api_key:
            return "blocked", "FIRECRAWL_API_KEY is not set"
        if usage.left("firecrawl_pages") < 1 or usage.left("firecrawl") < SCRAPE_CREDITS:
            return "quota_exhausted", "a cap is reached"
        body: dict[str, Any] = {
            "url": url,
            "formats": ["rawHtml"],
            "maxAge": MAX_AGE_MS,
            "location": {"country": COUNTRY},
            "timeout": FIRECRAWL_TIMEOUT_MS,
            "proxy": PROXY,
        }
        reply = self._post(FIRECRAWL_SCRAPE_URL, body, usage, SCRAPE_CREDITS, page=1)
        if isinstance(reply, tuple):
            return reply
        data = reply.get("data")
        html = data.get("rawHtml") if isinstance(data, dict) else None
        meta = data.get("metadata") if isinstance(data, dict) else None
        if not isinstance(html, str) or not isinstance(meta, dict):
            return "error", "the reply had no page"
        status, final, title = meta.get("statusCode"), meta.get("url"), meta.get("title")
        if isinstance(title, list):
            title = next((t for t in title if isinstance(t, str)), "")
        return PageSnapshot(
            status if isinstance(status, int) and not isinstance(status, bool) else None,
            final if isinstance(final, str) else "",
            title if isinstance(title, str) else "",
            html[:SNAPSHOT_MAX_CHARS],
        )

    def search(self, query: str, region: str, usage: SearchUsage, sites: Sequence[str] = ()) -> SerperResult:
        """The same query Serper would get, as web_search snippets (via search_snippet). Kept 24 hours."""
        text = f"{query} ({' OR '.join(f'site:{site}' for site in sites)})" if sites else query
        country = region.upper() if len(region) == 2 else COUNTRY
        key = ("firecrawl_search", text, country)
        cached = self.cache.get_sources(key)
        if cached is not None:
            links = self.cache.get_text((*key, "reddit_links")) or ""
            titles = self.cache.get_text((*key, "reddit_titles")) or ""
            return SerperResult(
                cached,
                tuple(line for line in titles.split("\n") if line),
                reddit_links=tuple(line for line in links.split("\n") if line),
                from_cache=True,
            )
        if not self._api_key:
            return _search_failure("blocked", "FIRECRAWL_API_KEY is not set")
        if usage.left("firecrawl") < SEARCH_CREDITS:
            return _search_failure("quota_exhausted", "a cap is reached")
        reply = self._post(
            FIRECRAWL_SEARCH_URL, {"query": text, "limit": SEARCH_RESULTS, "country": country}, usage, SEARCH_CREDITS
        )
        if isinstance(reply, tuple):
            return _search_failure(*reply)
        data = reply.get("data")
        web = data.get("web") if isinstance(data, dict) else None
        if not isinstance(web, list):
            return _search_failure("error", "the reply had no results list")
        items = [
            {"link": item.get("url"), "title": item.get("title"), "snippet": item.get("description")}
            for item in web
            if isinstance(item, dict)
        ]
        found = read_results(items, self._now)
        self.cache.put_sources(key, found.sources)
        self.cache.put_text((*key, "reddit_links"), "\n".join(found.reddit_links))
        self.cache.put_text((*key, "reddit_titles"), "\n".join(found.reddit_titles))
        return found

    def search_pages(
        self,
        query: str,
        region: str,
        usage: SearchUsage,
        *,
        results: int = SEARCH_PAGES,
        until: float,
        exclude: Sequence[str] = (),
    ) -> SearchPages:
        """One search whose top results Firecrawl reads in the same call (D-101), so no read step follows. Its credits
        (search_credits) are all counted before it is sent, and it is never retried. Its answer is due by `until`, on
        the monotonic clock: a slot isn't waited for past that, Firecrawl's own timeout is what is left once it goes,
        and with less than FIRECRAWL_MIN_S left it isn't sent. `exclude`: sites Firecrawl must not search, so it never
        reads their pages (D-53: Reddit and YouTube).

        A result comes back only with its page's text, read as plain text: one Firecrawl couldn't read (an error, or a
        status other than 200) is left out. Nothing is cached here: the caller keeps only the pages it may use."""
        if not self._api_key:
            return SearchPages(failure=_search_failure("blocked", "FIRECRAWL_API_KEY is not set").failure)
        credits = search_credits(results, read=True)
        if usage.left("firecrawl") < credits:
            return SearchPages(failure=_search_failure("quota_exhausted", "a cap is reached").failure)
        body: dict[str, Any] = {
            "query": query,
            "limit": results,
            "country": region.upper() if len(region) == 2 else COUNTRY,
            # PDFs aren't parsed: a parsed PDF costs a credit a page, and only one a result is counted.
            "scrapeOptions": {
                "formats": ["markdown"],
                "onlyMainContent": True,
                "maxAge": MAX_AGE_MS,
                "parsers": [],
                "proxy": PROXY,
            },
        }
        if exclude:
            body["excludeDomains"] = list(exclude)
        reply = self._post(FIRECRAWL_SEARCH_URL, body, usage, credits, retry=False, until=until)
        if isinstance(reply, tuple):
            return SearchPages(failure=_search_failure(*reply).failure)
        _count_more(usage, reply.get("creditsUsed"), credits)
        data = reply.get("data")
        web = data.get("web") if isinstance(data, dict) else None
        if not isinstance(web, list):
            return SearchPages(failure=_search_failure("error", "the reply had no results list").failure)
        pages = tuple(page for item in web if (page := _searched_page(item)) is not None)
        return SearchPages(pages, unread=sum(1 for item in web if isinstance(item, dict)) - len(pages))

    def _post(
        self,
        url: str,
        body: dict[str, Any],
        usage: SearchUsage,
        credits: int,
        *,
        page: int = 0,
        retry: bool = True,
        until: float | None = None,
        least_s: float = FIRECRAWL_MIN_S,
    ) -> dict[str, Any] | tuple[FailureReason, str]:
        """One request through the gate, its credits counted before it goes, all of them or none (D-78). `retry`: the
        one retry a failure may get (US-31). `until`: when its answer is due (D-101): the slot is waited for no longer,
        Firecrawl's timeout fields become the time then left, and with less than `least_s` left, before or after the
        wait for the slot, it isn't sent."""
        least = least_s + (SEARCH_STEP_S if "scrapeOptions" in body else 0.0)
        if until is not None and until - time.monotonic() < least:
            return "timeout", "no time left to ask"
        slot_s = None if until is None else max(0.0, until - time.monotonic() - least)
        problem = self.gate.try_start(slot_s)
        if problem is not None:
            return problem, "switched off for this run" if problem in ("blocked", "quota_exhausted") else "paced"
        status: int | None = None
        retry_after: str | None = None
        went = False
        timeout_s = READER_TIMEOUT_S
        try:
            if until is not None:
                left = until - time.monotonic()
                if left < least:
                    return "timeout", "no time left to ask"
                body = _with_timeout(body, int(left * 1000))
                timeout_s = left + 1.0  # our own wait: a little past Firecrawl's
            if not self._take(usage, credits, page):
                return "quota_exhausted", "a cap is reached"

            def again() -> bool:
                """A retry costs what the first request did: a place in the minute, its page and its credits (US-31).
                A place booked for a retry a cap then refuses goes back (S6-7): the minute counts only requests sent."""
                place = self.gate.book_retry() if retry else None
                if place is None:
                    return False
                if self._take(usage, credits, page):
                    return True
                self.gate.give_back(place)
                return False

            went = True
            response = send_once_more(
                lambda: self.http.post(
                    url,
                    json=body,
                    headers={"Authorization": f"Bearer {self._api_key or ''}"},
                    timeout=timeout_s,
                ),
                self.retry,
                timeout_s,
                again,
                "Firecrawl",
                rate_limits=False,  # its 429 pauses Firecrawl for the whole process and machine: never retried
            )
            if isinstance(response, httpx.TimeoutException):
                return "timeout", f"no reply within {timeout_s:g}s"
            if isinstance(response, httpx.HTTPError):
                return "error", f"request failed ({type(response).__name__})"
            status = response.status_code
            if status != 200:
                retry_after = response.headers.get("retry-after")  # read by the gate on a 429 only
                return _reason(status), f"HTTP {status}"
            try:
                reply = response.json()
            except ValueError:
                return "error", "the reply was not JSON"
            if not isinstance(reply, dict) or reply.get("success") is False:
                return "error", "the reply said it failed"
            return reply
        finally:
            if went:
                self.gate.finish(status, retry_after)
            else:
                self.gate.unsent()

    @staticmethod
    def _take(usage: SearchUsage, credits: int, page: int) -> bool:
        """A request's pages (1 for a scrape, one each for a batch's) and all its credits, or nothing: pages taken
        before a cap said no are given back, so a request that never goes counts nothing (D-78)."""
        taken = 0
        while taken < int(page) and usage.take("firecrawl_pages"):
            taken += 1
        if taken == int(page) and usage.take("firecrawl", count=credits):
            return True
        for _ in range(taken):
            usage.untake("firecrawl_pages")
        return False


def _page_text(
    data: object, before_cleaning: Callable[[str], str] | None = None
) -> ReaderText | tuple[FailureReason, str]:
    """A scraped page's markdown and title, made plain."""
    markdown = data.get("markdown") if isinstance(data, dict) else None
    if not isinstance(markdown, str):
        return "error", "the reply had no page text"
    meta = data.get("metadata") if isinstance(data, dict) else None
    title = meta.get("title") if isinstance(meta, dict) else ""
    if isinstance(title, list):
        title = next((t for t in title if isinstance(t, str)), "")
    if before_cleaning is not None:
        markdown = before_cleaning(markdown)
    return ReaderText(title if isinstance(title, str) else "", plain_text(markdown))


def _batched(item: object) -> tuple[str, ReaderText | tuple[FailureReason, str] | None]:
    """One page of a batch: the address it was asked as, and its text, why Firecrawl couldn't read it, or None."""
    if not isinstance(item, dict):
        return "", None
    meta = item.get("metadata")
    meta = meta if isinstance(meta, dict) else {}
    url = meta.get("sourceURL") or meta.get("url") or ""
    status = meta.get("statusCode")
    if isinstance(status, int) and not isinstance(status, bool) and status != 200:
        return str(url), (_reason(status), f"the page answered HTTP {status}")
    if meta.get("error"):
        return str(url), ("error", "Firecrawl couldn't read the page")
    return str(url), _page_text(item)


def _mapped(item: object) -> MappedLink | None:
    """A map's link: an address, or an address and its title."""
    if isinstance(item, str) and item.startswith("https://"):
        return MappedLink(item)
    if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].startswith("https://"):
        title = item.get("title")
        return MappedLink(item["url"], title if isinstance(title, str) else "")
    return None


def _links(kept: str) -> list[MappedLink] | tuple[FailureReason, str]:
    try:
        return [MappedLink(str(url), str(title)) for url, title in json.loads(kept)]
    except (ValueError, TypeError):
        return "error", "a kept map could not be read"


def _with_timeout(body: dict[str, Any], ms: int) -> dict[str, Any]:
    """The request with Firecrawl's own timeout set. A search that reads its results gives each read SEARCH_STEP_S
    less, so one slow page comes back as unread instead of making the whole reply late."""
    timed = {**body, "timeout": ms}
    if isinstance(body.get("scrapeOptions"), dict):
        timed["scrapeOptions"] = {**body["scrapeOptions"], "timeout": ms - int(SEARCH_STEP_S * 1000)}
    return timed


def _count_more(usage: SearchUsage, reported: object, counted: int) -> None:
    """Credits Firecrawl says a request used beyond those counted before it went: spent, so counted too, as far as
    the caps let them be (the day's and the total's counts then stay true)."""
    if not isinstance(reported, int) or reported <= counted:
        return
    taken = sum(1 for _ in range(reported - counted) if usage.take("firecrawl"))
    if taken < reported - counted:
        log.warning("research: Firecrawl used %d credits more than its caps had room for", reported - counted - taken)


def _search_failure(reason: FailureReason, detail: str) -> SerperResult:
    return SerperResult(failure=reader_failure(FIRECRAWL, reason, f"search {detail}", SourceType.WEB_SEARCH))


def _searched_page(item: object) -> SearchedPage | None:
    """One result of a search that read its results (D-101): its landed address and its text as plain text. None for a
    result Firecrawl couldn't read: no text, an error, or a status other than 200."""
    if not isinstance(item, dict):
        return None
    meta = item.get("metadata")
    meta = meta if isinstance(meta, dict) else {}
    markdown, status = item.get("markdown"), meta.get("statusCode")
    if not isinstance(markdown, str) or meta.get("error") or (status is not None and status != 200):
        return None
    url = next((u for u in (meta.get("url"), meta.get("sourceURL"), item.get("url")) if isinstance(u, str) and u), None)
    if url is None:
        return None
    title = next((t for t in (meta.get("title"), item.get("title")) if isinstance(t, str)), "")
    return SearchedPage(url=url, title=title, text=plain_text(markdown))


class SearchWithBackup:
    """The first web search, then its backup: Serper, then Firecrawl's search, as config/research.yaml's `web_search`
    lists them (D-62, US-35). When the first errors, is capped for the day or has no credits, the same query goes to
    the backup.

    The first's own share of a search's queries (its `cap` in research.yaml's caps, `cost` units a query) is not it
    failing, so it never sends a query to the backup. A missing or refused key is a set-up problem the team must see, so
    it doesn't either. When both fail, Serper's failure stands for web search and Firecrawl's is named beside it,
    whichever was asked first, so the coverage note names each once (app/pipeline.py, build_coverage_note).
    """

    def __init__(self, primary: Any, backup: Any, *, cap: str = "serper", cost: int = 1) -> None:
        self.primary = primary
        self.backup = backup
        self.cap = cap  # the caps entry the first provider counts its queries against
        self.cost = cost  # what one of its queries takes from that cap: Serper 1, Firecrawl's search 2

    def __repr__(self) -> str:
        return f"SearchWithBackup({self.primary!r}, {self.backup!r})"

    def search(self, query: str, region: str, usage: SearchUsage, sites: Sequence[str] = ()) -> SerperResult:
        found: SerperResult = self.primary.search(query, region, usage, sites)
        failure = found.failure
        if failure is None or failure.reason == "blocked":
            return found
        own_left = usage.per_search(self.cap) - usage.used.get(self.cap, 0)
        if failure.reason == "quota_exhausted" and own_left < self.cost:
            return found  # this search's own share of queries is used up: not a reason to spend credits
        backup: SerperResult = self.backup.search(query, region, usage, sites)
        if backup.failure is None:
            return backup
        web, named = (failure, backup.failure) if self.cap == "serper" else (backup.failure, failure)
        return SerperResult(  # both failed: Serper's failure for web search, and Firecrawl named too (criterion 5)
            found.sources,
            found.reddit_titles,
            web,
            reddit_links=found.reddit_links,
            also_failed=(named,),
        )


def web_search_chain(order: Sequence[str], providers: Mapping[str, Any | None]) -> Any | None:
    """Research's web search, from research.yaml's `web_search` (US-35): the providers named there that could be
    built, in that order. The first is asked; the next, if any, is its backup (SearchWithBackup). A provider that could
    not be built (Firecrawl with no key) is left out, as it always was. None when no named provider could be built."""
    chain = [(name, providers[name]) for name in order if providers.get(name) is not None]
    if not chain:
        return None
    (name, first), *rest = chain
    cost = SEARCH_CREDITS if name == "firecrawl" else 1
    return SearchWithBackup(first, rest[0][1], cap=name, cost=cost) if rest else first
