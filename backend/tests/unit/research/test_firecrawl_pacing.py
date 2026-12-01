"""S6-7 (US-38): Firecrawl paced below the account's limit, and that pace shared on one machine.

Firecrawl's 10 a minute and 2 at once cover the whole account, but the gate counted one process only, so two runs a
minute apart had both maps refused (#177). Now the gate paces at 8 a minute (research.yaml), a request past the minute
waits for the next place when its caller may wait that long, a 429 pauses every stage for its Retry-After (or a backoff
with jitter), and the processes on one laptop share one pace through a small file under backend/.cache.

Every clock, sleep and random draw here is a fake: no test sleeps, and no test touches the real backend/.cache (each
pace file is in the test's own tmp_path). Made-up replies through a mock transport; no live call is made.
"""

from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.llm.retry import RetryClock
from app.research import readers
from app.research.cache import ResearchCache
from app.research.readers import (
    LOCK_POLL_S,
    LOCK_REST_S,
    LOCK_STALE_S,
    LOCK_WAIT_S,
    FirecrawlClient,
    FirecrawlGate,
    PaceFile,
    PaceState,
    never_sent,
    shared_gate,
)
from app.research.settings import FirecrawlLimits, ProviderCap, load_research_settings
from tests.fakes.store_web import book

BACKEND = Path(__file__).resolve().parents[3]
PAGE = "https://www.reviews.example/nova-book-14"
WALL = datetime(2026, 12, 1, tzinfo=UTC).timestamp()


class Time:
    """The gate's monotonic clock and the wall clock the pace file keeps, moved on together; sleeping moves both."""

    def __init__(self) -> None:
        self.now = 1_000.0
        self.wall_now = WALL
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def wall(self) -> float:
        return self.wall_now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.passes(seconds)

    def passes(self, seconds: float) -> None:
        self.now += seconds
        self.wall_now += seconds


def _gate(t: Time, pace: Path | None = None, **changed: Any) -> FirecrawlGate:
    """A gate on the shipped limits (8 a minute, 2 at once), its clocks, sleep and jitter all fakes."""
    options: dict[str, Any] = {"limits": FirecrawlLimits(), "wall": t.wall, "sleep": t.sleep, "jitter": lambda: 0.0}
    return FirecrawlGate(t.clock, pace_file=pace, **{**options, **changed})


def _go(gate: FirecrawlGate, wait_s: float | None = None) -> bool:
    """One request through the gate, sent at once: True when it went."""
    if gate.try_start(wait_s) is not None:
        return False
    gate.finish(200)
    return True


def _sent(pace: Path) -> list[list[Any]]:
    return list(json.loads(pace.read_text(encoding="utf-8"))["sent"])


# --- Decision 1: 8 a minute, 2 at once; the ninth waits ------------------------------------------------------------


def test_the_shipped_pace_is_8_a_minute_and_2_at_once() -> None:
    shipped = load_research_settings(env={}).firecrawl_limits
    assert (shipped.per_minute, shipped.at_once) == (8, 2)  # below the account's 10; its 2 browsers
    assert FirecrawlLimits() == shipped  # a broken research.yaml falls back to the same pace


def test_a_ninth_request_in_a_minute_waits_for_the_first_to_leave_it() -> None:
    t = Time()
    gate = _gate(t)
    for _ in range(8):
        assert _go(gate)
        t.passes(1)  # 8 requests, a second apart, from 1000 s
    t.passes(48)  # 1056 s: the first leaves the minute at 1060 s
    assert gate.try_start(10.0) is None  # its caller may wait 10 s: it waits the 4 s, then goes
    assert t.slept == [4.0]
    gate.finish(200)


def test_a_ninth_request_is_refused_when_its_place_comes_later_than_its_caller_may_wait() -> None:
    t = Time()
    gate = _gate(t)
    for _ in range(8):
        assert _go(gate)
        t.passes(1)
    assert gate.try_start(5.0) == "rate_limited"  # 52 s to wait: past the 5 s its caller has, so the page is skipped
    assert gate.try_start(51.0) == "rate_limited"
    assert t.slept == []  # a refusal never waits first
    assert gate.try_start(52.5) is None and t.slept == [52.0]  # a search window that long waits for it
    gate.finish(200)


def test_a_wait_that_frees_no_place_comes_out_of_what_the_caller_may_wait() -> None:
    t = Time()
    slept: list[float] = []
    gate = _gate(t, sleep=slept.append)  # a sleep that moves no clock: the place never frees
    for _ in range(8):
        assert _go(gate)
    t.passes(57)
    assert gate.try_start(5.0) == "rate_limited"  # 3 s waited of its 5, then 3 more needed: never a wait without end
    assert slept == [3.0]


def test_a_caller_with_no_deadline_never_waits_for_the_minute() -> None:
    t = Time()
    gate = _gate(t)
    for _ in range(8):
        assert _go(gate)
    t.passes(59)  # the first place frees in 1 s
    assert gate.try_start() == "rate_limited"  # main's behaviour: a full minute refuses it at once
    assert t.slept == []


def test_a_snapshot_and_a_backup_search_never_sleep_for_the_minute() -> None:
    """Commerce's page check (snapshot) and Serper's backup (search) have no deadline to wait inside: a full minute
    refuses them at once, as on main, so commerce's own time is never spent asleep."""
    t = Time()
    gate = _gate(t)
    for _ in range(8):
        assert _go(gate)
    t.passes(59)
    seen: list[httpx.Request] = []
    http = httpx.Client(transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(500)))
    client = FirecrawlClient(http, "fc-made-up", cache=ResearchCache(folder=None), gate=gate)
    assert client.snapshot(PAGE, book().search()) == ("rate_limited", "paced")
    found = client.search("nova book 14 review", "IN", book().search())
    assert found.failure is not None and found.failure.detail == "Firecrawl: search paced"
    assert t.slept == [] and seen == []


def test_two_at_once_still_holds_after_a_wait_for_the_minute() -> None:
    t = Time()
    gate = _gate(t, wait_s=0.0)
    assert gate.try_start() is None and gate.try_start() is None  # both of the plan's browsers busy
    assert gate.try_start() == "rate_limited"
    assert len(gate._started) == 2  # the third's place in the minute went back
    gate.finish(200)
    gate.finish(200)


# --- Decision 1: a 429 pauses every stage, for its Retry-After or a backoff with jitter -----------------------------


def test_a_429_with_retry_after_in_seconds_pauses_for_that_long() -> None:
    t = Time()
    gate = _gate(t)
    assert gate.try_start() is None
    gate.finish(429, "20")
    t.passes(19.9)
    assert gate.try_start() == "rate_limited"
    t.passes(0.1)
    assert _go(gate)


def test_a_429_with_retry_after_as_a_date_pauses_until_then() -> None:
    t = Time()
    gate = _gate(t)
    assert gate.try_start() is None
    gate.finish(429, format_datetime(datetime(2026, 12, 1, 0, 0, 30, tzinfo=UTC), usegmt=True))  # 30 s from now
    assert gate._cool_until - t.now == pytest.approx(30.0)
    t.passes(30)
    assert _go(gate)


def test_a_retry_after_past_cool_max_is_capped() -> None:
    t = Time()
    gate = _gate(t)
    assert gate.try_start() is None
    gate.finish(429, "100000")
    assert gate._cool_until - t.now == 300.0  # research.yaml's cool_max_s


def test_a_429_with_no_retry_after_backs_off_doubling_with_jitter() -> None:
    t = Time()
    gate = _gate(t, jitter=lambda: 0.5)  # half the jitter: an eighth more
    cools = []
    for status in (429, 429, 429, 429, 200, 429):
        gate._slots.acquire()  # the request's slot, as try_start would have taken it
        gate.finish(status)
        cools.append(round(gate._cool_until - t.now, 3))
        t.passes(400)  # past every pause
    assert cools[:4] == [67.5, 135.0, 270.0, 300.0]  # 60 s doubled for each 429 in a row, capped at cool_max_s
    assert cools[5] == 67.5  # a request that went well starts the backoff again


@pytest.mark.parametrize("said", [None, "", "soon"])
def test_a_429_whose_retry_after_says_nothing_backs_off(said: str | None) -> None:
    t = Time()
    gate = _gate(t, jitter=lambda: 1.0)
    assert gate.try_start() is None
    gate.finish(429, said)
    assert gate._cool_until - t.now == 75.0  # cool_s and the most jitter: a quarter more


def test_the_backoffs_jitter_is_random_by_default() -> None:
    t = Time()
    gate = FirecrawlGate(t.clock, limits=FirecrawlLimits(), wall=t.wall, sleep=t.sleep)
    assert gate.try_start() is None
    gate.finish(429)
    assert 60.0 <= gate._cool_until - t.now <= 75.0


def test_a_429_pauses_every_stage_in_the_process() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(429, headers={"Retry-After": "30"})

    http = httpx.Client(transport=httpx.MockTransport(handle))
    retry = RetryClock(sleep=lambda _: None)
    research = FirecrawlClient(http, "fc-made-up", cache=ResearchCache(folder=None), retry=retry)
    commerce = FirecrawlClient(http, "fc-made-up", cache=ResearchCache(folder=None), retry=retry)
    assert research.gate is commerce.gate is shared_gate()  # one gate a process, built without one
    assert research.scrape(PAGE, book().search()) == ("rate_limited", "HTTP 429")
    assert commerce.map("https://www.croma.com", "Nova Book 14", book().search()) == ("rate_limited", "paced")
    assert len(seen) == 1  # the second stage sent nothing while Firecrawl cooled


def test_the_429s_retry_after_reaches_the_gate_from_a_request() -> None:
    t = Time()
    gate = _gate(t)
    reply = httpx.Response(429, headers={"retry-after": "12"})
    http = httpx.Client(transport=httpx.MockTransport(lambda _: reply))
    client = FirecrawlClient(http, "fc-made-up", cache=ResearchCache(folder=None), gate=gate)
    assert client.scrape(PAGE, book().search()) == ("rate_limited", "HTTP 429")
    assert gate._cool_until - t.now == 12.0


# --- Decision 2: processes on one laptop share one pace through a file ---------------------------------------------


def test_two_processes_on_one_machine_keep_one_pace(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    first, second = _gate(t, pace), _gate(t, pace)  # two runs on one laptop: one file, nothing else shared
    assert all(_go(first) for _ in range(5))
    assert all(_go(second) for _ in range(3))
    assert not _go(second) and not _go(first)  # the 8 are the account's on this machine, not each process's
    assert len(_sent(pace)) == 8
    t.passes(60)
    assert _go(second) and _go(first)


def test_a_process_waits_for_a_place_another_process_holds(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    first, second = _gate(t, pace), _gate(t, pace)
    assert all(_go(first) for _ in range(8))
    t.passes(57)
    assert second.try_start(5.0) is None and t.slept == [3.0]  # its own minute is empty: the file's is not
    second.finish(200)


def test_a_429_in_one_process_pauses_the_other(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    first, second = _gate(t, pace), _gate(t, pace)
    assert first.try_start() is None
    first.finish(429, "30")
    assert second.try_start() == "rate_limited"
    t.passes(29)
    assert second.try_start() == "rate_limited"
    t.passes(1)
    assert _go(second)


def test_a_place_given_back_leaves_the_shared_minute_too(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    gate = _gate(t, pace)
    assert gate.try_start() is None
    gate.unsent()  # no time left, or a cap refused it: never sent
    assert _sent(pace) == [] and len(gate._started) == 0
    other = _gate(t, pace)
    assert all(_go(other) for _ in range(8))


def test_a_stale_entry_expires(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    old = [[WALL - 61 + i * 0.1, f"gone-{i}"] for i in range(8)]  # a run over a minute ago
    pace.write_text(json.dumps({"sent": [*old, [WALL - 30, "recent"]], "cool_until": WALL - 1}), encoding="utf-8")
    gate = _gate(t, pace)
    assert all(_go(gate) for _ in range(7))  # only the one from 30 s ago still counts
    assert not _go(gate)
    assert not any(name.startswith("gone") for _, name in _sent(pace))


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        "[1, 2]",
        '{"sent": "many"}',
        '{"cool_until": "later"}',
        '{"sent": [[1, 2, 3]]}',
        '{"sent": [["when", "who"]]}',
        '{"sent": [[true, "who"]]}',
    ],
)
def test_a_corrupt_pace_file_is_ignored_and_the_gate_still_paces(
    tmp_path: Path, text: str, caplog: pytest.LogCaptureFixture
) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    pace.write_text(text, encoding="utf-8")
    gate = _gate(t, pace)
    with caplog.at_level(logging.WARNING, logger="app.research.readers"):
        assert all(_go(gate) for _ in range(8))
        assert not _go(gate)
    warnings = [r for r in caplog.records if "pace file could not be read" in r.getMessage()]
    assert len(warnings) == 1  # logged once, never raised
    assert len(_sent(pace)) == 8  # written afresh: the next process shares it again


def test_an_unusable_pace_file_leaves_the_gate_pacing_alone(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    pace.mkdir()  # a folder where the file should be: reading it fails on every system
    gate = _gate(t, pace)
    with caplog.at_level(logging.WARNING, logger="app.research.readers"):
        assert all(_go(gate) for _ in range(8))
        assert not _go(gate)  # its own count still holds the minute
        t.passes(61)
        assert _go(gate)  # the file is tried again after its rest, and still the search goes on
    assert len([r for r in caplog.records if "pace file is not usable" in r.getMessage()]) == 1
    assert not (tmp_path / "firecrawl_pace.json.lock").exists()


def test_a_write_that_fails_leaves_no_file_behind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object) -> None:
        raise PermissionError("made up")

    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    monkeypatch.setattr(readers.os, "replace", refuse)
    gate = _gate(t, pace)
    assert _go(gate)
    assert sorted(p.name for p in tmp_path.iterdir()) == []  # no half-written file, and the lock removed


def test_a_pace_that_isnt_plain_numbers_is_never_written(tmp_path: Path) -> None:
    pace = tmp_path / "firecrawl_pace.json"
    shared = PaceFile(pace, sleep=Time().sleep)
    assert shared.change(WALL, lambda state: (PaceState(cool_until=math.inf), "written")) is None
    assert sorted(p.name for p in tmp_path.iterdir()) == []  # nothing written: no Infinity for the next reader
    assert shared.change(WALL + 1, lambda state: (state, "read")) is None  # resting a few seconds
    assert shared.change(WALL + LOCK_REST_S, lambda state: (state, "read")) == "read"  # then the file again


def test_leftover_temporary_files_are_removed(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    left, fresh = tmp_path / ".firecrawl-pace-left.tmp", tmp_path / ".firecrawl-pace-fresh.tmp"
    left.write_text("half", encoding="utf-8")
    fresh.write_text("another process is writing this", encoding="utf-8")
    long_ago = time.time() - 61
    os.utime(left, (long_ago, long_ago))
    assert _go(_gate(t, pace))
    assert not left.exists() and fresh.exists()  # a minute old: a process stopped while writing it


# --- A readable but bad pace file never stops pacing, nor loosens it ------------------------------------------------


def _paces_and_shares(t: Time, pace: Path) -> None:
    """Two gates on the file: the minute's 8 between them, and a 429 in one pausing the other."""
    first, second = _gate(t, pace), _gate(t, pace)
    assert all(_go(first) for _ in range(5)) and all(_go(second) for _ in range(3))
    assert not _go(first) and not _go(second)
    body = pace.read_text(encoding="utf-8")
    assert "Infinity" not in body and "NaN" not in body
    t.passes(60)
    assert first.try_start() is None
    first.finish(429, "30")
    assert second.try_start() == "rate_limited"  # shared still
    t.passes(30)
    assert _go(second)


@pytest.mark.parametrize(
    "text",
    [
        '{"sent": [], "cool_until": Infinity}',
        '{"sent": [], "cool_until": NaN}',
        '{"sent": [], "cool_until": 1e12}',  # far past any cool-down: never 5 minutes' pause, let alone years
        '{"sent": [], "cool_until": -Infinity}',
        json.dumps({"sent": [[WALL + 3600 + i, f"later-{i}"] for i in range(8)]}),  # eight from the future
        '{"sent": [[Infinity, "a"], [NaN, "b"], [-Infinity, "c"], [1e400, "d"]]}',
    ],
)
def test_a_bad_time_in_the_pace_file_neither_stops_nor_loosens_pacing(tmp_path: Path, text: str) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    pace.write_text(text, encoding="utf-8")
    _paces_and_shares(t, pace)


def test_a_wall_clock_moved_back_a_day_neither_stops_nor_loosens_pacing(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    before = _gate(t, pace)
    assert all(_go(before) for _ in range(7))
    assert before.try_start() is None
    before.finish(429, "30")  # written as a pause till 30 s from now
    t.wall_now -= 86_400  # the laptop's clock set back a day
    t.passes(60)
    _paces_and_shares(t, pace)  # entries and the pause from "tomorrow" are dropped, never kept for a day


def test_a_real_pause_up_to_cool_max_is_kept(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    first, second = _gate(t, pace), _gate(t, pace)
    assert first.try_start() is None
    first.finish(429, "100000")  # capped at cool_max_s, 300 s
    t.passes(299)
    assert second.try_start() == "rate_limited"
    t.passes(1)
    assert _go(second)


# --- The lock ----------------------------------------------------------------------------------------------------


def _old(path: Path) -> None:
    long_ago = time.time() - 60
    os.utime(path, (long_ago, long_ago))


def test_a_lock_left_by_a_stopped_process_is_broken(tmp_path: Path) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    lock = tmp_path / "firecrawl_pace.json.lock"
    lock.write_text("a stopped process", encoding="utf-8")
    _old(lock)
    gate = _gate(t, pace)
    assert _go(gate)
    assert len(_sent(pace)) == 1 and not lock.exists() and t.slept == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["firecrawl_pace.json"]  # nothing moved aside is left


def test_two_breakers_of_one_stale_lock_never_both_hold_it(tmp_path: Path) -> None:
    pace = tmp_path / "firecrawl_pace.json"
    lock = tmp_path / "firecrawl_pace.json.lock"
    lock.write_text("a stopped process", encoding="utf-8")
    _old(lock)
    first, second = PaceFile(pace), PaceFile(pace)  # both found the lock stale
    assert first._break() and first._create()  # the first broke it, and took the lock
    assert second._break() is False  # the second moved the first's fresh lock aside: it puts it back
    assert lock.read_text(encoding="utf-8") == first._token
    assert second._create() is False  # so the lock is busy for it
    first._unlock()
    assert not lock.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == []


def test_a_lock_already_gone_cant_be_broken(tmp_path: Path) -> None:
    assert PaceFile(tmp_path / "firecrawl_pace.json")._break() is False


def test_a_lock_moved_aside_by_mistake_is_dropped_when_another_is_there(tmp_path: Path) -> None:
    pace = tmp_path / "firecrawl_pace.json"
    lock, aside = tmp_path / "firecrawl_pace.json.lock", tmp_path / ".firecrawl-pace-stale-x.tmp"
    lock.write_text("a third process", encoding="utf-8")
    aside.write_text("moved aside", encoding="utf-8")
    PaceFile(pace)._put_back(aside)
    assert lock.read_text(encoding="utf-8") == "a third process" and not aside.exists()


def test_a_lock_that_is_no_longer_ours_is_left_alone(tmp_path: Path) -> None:
    pace = tmp_path / "firecrawl_pace.json"
    mine = PaceFile(pace)
    assert mine._create()
    mine.lock_path.write_text("broken as stale and taken by another", encoding="utf-8")
    mine._unlock()
    assert mine.lock_path.read_text(encoding="utf-8") == "broken as stale and taken by another"


def test_a_folder_we_may_not_write_to_is_an_error_not_a_wait(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_open = os.open

    def refuse(path: Any, *args: Any) -> int:
        if str(path).endswith(".lock"):
            raise PermissionError("made up")
        return real_open(path, *args)

    monkeypatch.setattr(readers.os, "open", refuse)
    pace = tmp_path / "firecrawl_pace.json"
    t = Time()
    shared = PaceFile(pace, sleep=t.sleep)
    assert shared.change(WALL, lambda state: (state, "read")) is None
    assert t.slept == []  # no lock there: never waited for
    (tmp_path / "firecrawl_pace.json.lock").write_text("being removed", encoding="utf-8")
    assert PaceFile(pace, sleep=t.sleep)._create() is False  # access denied while a lock is there: busy


def test_a_lock_held_too_long_leaves_the_gate_alone_for_a_few_seconds(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    t = Time()
    pace = tmp_path / "firecrawl_pace.json"
    (tmp_path / "firecrawl_pace.json.lock").write_text("busy", encoding="utf-8")  # another process, not done
    gate = _gate(t, pace)
    with caplog.at_level(logging.WARNING, logger="app.research.readers"):
        assert _go(gate)  # the search goes on, this process counting alone
        waited = len(t.slept)
        assert sum(t.slept) == pytest.approx(LOCK_WAIT_S, abs=LOCK_POLL_S)  # about 2 s for the lock
        assert _go(gate) and len(t.slept) == waited  # resting: the lock isn't waited for again at once
        t.passes(LOCK_REST_S)
        assert _go(gate) and len(t.slept) == 2 * waited  # a few seconds later it is
    assert not pace.exists()
    assert "lock was not free in time" in caplog.text


def test_the_waits_for_the_lock_are_of_random_length(tmp_path: Path) -> None:
    t = Time()
    (tmp_path / "firecrawl_pace.json.lock").write_text("busy", encoding="utf-8")
    draws = iter([0.0, 1.0] * 1000)
    shared = PaceFile(tmp_path / "firecrawl_pace.json", sleep=t.sleep, jitter=lambda: next(draws))
    assert shared._lock() is False
    assert t.slept[:2] == [LOCK_POLL_S * 0.5, LOCK_POLL_S * 1.5]
    assert sum(t.slept) >= LOCK_WAIT_S


def test_a_lock_that_is_gone_is_not_stale(tmp_path: Path) -> None:
    assert PaceFile._stale(tmp_path / "firecrawl_pace.json.lock", LOCK_STALE_S) is False


def test_the_shared_gate_keeps_the_machines_pace_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pace = tmp_path / "research" / "firecrawl_pace.json"
    monkeypatch.setattr("app.research.readers.DEFAULT_PACE_PATH", pace)
    shared_gate.cache_clear()
    gate = shared_gate()
    assert gate.try_start() is None
    gate.finish(200)
    assert len(_sent(pace)) == 1  # its folder made when first needed


_PROCESS = """
import sys
from pathlib import Path

from app.research.readers import FirecrawlGate
from app.research.settings import FirecrawlLimits

gate = FirecrawlGate(limits=FirecrawlLimits(per_minute=8, at_once=8), pace_file=Path(sys.argv[1]), wait_s=0.0)
print("ready", flush=True)
sys.stdin.readline()  # "go": both processes book at once
went = 0
for _ in range(8):
    if gate.try_start(0.0) is None:
        went += 1
        gate.finish(200)
print(went, flush=True)
"""


def test_two_real_processes_share_the_pace(tmp_path: Path) -> None:
    pace = tmp_path / "firecrawl_pace.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COV_CORE_", "COVERAGE_"))}
    env |= {"PYTHONUTF8": "1", "PYTHON_DOTENV_DISABLED": "1"}
    runs = [
        subprocess.Popen(
            [sys.executable, "-c", _PROCESS, str(pace)],
            cwd=BACKEND,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    try:
        for run in runs:  # each has imported the app and made its gate
            ready: list[str] = []
            reader = threading.Thread(target=lambda r=run, into=ready: into.append(r.stdout.readline()), daemon=True)
            reader.start()
            reader.join(timeout=120)
            assert ready == ["ready\n"], "a process never got ready"
        replies = [run.communicate(input="go\n", timeout=120) for run in runs]
        went = [int(out.strip()) if out.strip().isdigit() else -1 for out, _ in replies]
        assert sum(went) == 8, [err for _, err in replies]  # 16 asked between them at once: the minute's 8, never 16
        assert len(_sent(pace)) == 8
    finally:
        for run in runs:
            if run.poll() is None:
                run.kill()
                run.wait(timeout=120)


# --- Decision 3: the S5-22 gaps --------------------------------------------------------------------------------------


def test_a_booked_retry_that_isnt_sent_gives_its_place_back() -> None:
    t = Time()
    gate = _gate(t)
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(503)

    client = FirecrawlClient(
        httpx.Client(transport=httpx.MockTransport(handle)),
        "fc-made-up",
        cache=ResearchCache(folder=None),
        gate=gate,
        retry=RetryClock(sleep=lambda _: None),
    )
    usage = book(firecrawl_pages=ProviderCap(per_search=1, per_day=30)).search()  # room for the first page only
    assert client.scrape(PAGE, usage) == ("error", "HTTP 503")
    assert len(seen) == 1  # the retry's page was refused
    assert len(gate._started) == 1  # so its place in the minute went back: only the request sent holds one


def test_batch_scrape_is_used_by_no_stage() -> None:
    """Its progress checks and cancel don't go through the gate (readers.batch_scrape): a stage that takes it up puts
    them through the gate first, and changes this test."""
    users = [
        path.relative_to(BACKEND).as_posix()
        for path in (BACKEND / "app").rglob("*.py")
        if "batch_scrape(" in path.read_text(encoding="utf-8") and path.name != "readers.py"
    ]
    assert users == []


@pytest.mark.parametrize(
    ("failure", "unsent"),
    [
        (("blocked", "FIRECRAWL_API_KEY is not set"), True),
        (("quota_exhausted", "a cap is reached"), True),
        (("timeout", "no time left to ask"), True),
        (("rate_limited", "paced"), True),
        (("quota_exhausted", "switched off for this run"), True),
        (("error", "request failed (OverBudget)"), True),
        (("quota_exhausted", "HTTP 402"), False),
        (("rate_limited", "HTTP 429"), False),
        (("timeout", "no reply within 12s"), False),
        (("error", "the reply had no links"), False),
    ],
)
def test_which_failures_never_left_the_machine(failure: Any, unsent: bool) -> None:
    assert never_sent(failure) is unsent


def test_a_cool_max_shorter_than_the_cool_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cool_max_s"):
        FirecrawlLimits(cool_s=60, cool_max_s=30)
    broken = tmp_path / "research.yaml"
    broken.write_text("firecrawl_limits: {cool_s: 60, cool_max_s: 30}\n", encoding="utf-8")
    assert load_research_settings(broken, env={}).firecrawl_limits == FirecrawlLimits()


def test_a_retry_gets_no_place_when_firecrawl_is_off_or_the_minute_is_full() -> None:
    t = Time()
    full = _gate(t)
    assert all(_go(full) for _ in range(8))
    assert full.book_retry() is None and t.slept == []  # a retry never waits for the minute
    off = _gate(t)
    assert off.try_start() is None
    off.finish(401)
    assert off.book_retry() is None


class _SaysWhenWaited:
    """The gate's slots, saying when a request has started to wait for one (no polling, no sleeping)."""

    def __init__(self, slots: threading.BoundedSemaphore) -> None:
        self.slots = slots
        self.waiting = threading.Event()

    def acquire(self, timeout: float) -> bool:
        self.waiting.set()
        return self.slots.acquire(timeout=timeout)

    def release(self) -> None:
        self.slots.release()


def test_a_request_that_waited_for_a_slot_rereads_firecrawls_health_and_gives_its_place_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = Time()
    gate = _gate(t, limits=FirecrawlLimits(at_once=1), wait_s=30.0)
    assert gate.try_start() is None  # the plan's one browser, busy
    slots = _SaysWhenWaited(gate._slots)
    monkeypatch.setattr(gate, "_slots", slots)
    answer: list[object] = []
    waiting = threading.Thread(target=lambda: answer.append(gate.try_start()))
    waiting.start()
    assert slots.waiting.wait(timeout=10)  # its place in the minute is held while it waits for the slot
    assert len(gate._started) == 2
    gate.finish(402)  # out of credits: switched off as the slot frees
    waiting.join(timeout=10)
    assert answer == ["quota_exhausted"]
    assert len(gate._started) == 1  # only the request that went keeps its place
