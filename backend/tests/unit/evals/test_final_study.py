"""The final 20-brief study (S6-11, #83), with fakes: no network, no model call, nothing under backend/.cache moved.
Every request here is made up."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from evals import final_study as study_mod
from evals import live_briefs
from evals.us51_inputs import Brief

NOON_IST = datetime(2026, 12, 1, 6, 30, tzinfo=UTC)  # 12:00 IST
BEFORE_DAY = datetime(2026, 11, 30, 23, 0, tzinfo=UTC)  # 04:30 IST: the day's caps have not started again
ROOMY = {"serper": 80, "reddit_archive": 400, "jina": 200, "firecrawl": None}
BRIEFS = [
    Brief("b01", "laptop", False, "a made-up light laptop under 60000"),
    Brief("b02", "electric_kettle", True, "a made-up kettle under 2000"),
    Brief("b03", "laptop", False, "a made-up gaming laptop under 90000"),
]


def finished_brief(category: str = "laptop", **products: Any) -> dict[str, Any]:
    """A finished brief as live_briefs records one: numbers and fixed labels only."""
    return {
        "category": category,
        "finished": True,
        "search_seconds": 50.2,
        "presearch_seconds": {"intake": 2.0, "criteria": 3.5},
        "stages": {
            "research": {"status": "fallback", "seconds": 30.0},
            "verify": {"status": "timeout", "seconds": 5.0},
            "explain": {"status": "failed", "seconds": 1.0},
            "decide": {"status": "ok", "seconds": 0.1},
        },
        "steps": {"products_kept": 7},
        "products": {
            "ranked": 3,
            "coverage": [1.0, 0.5, 0.25, 0.25, 0.0, 1.0],  # the first five's mean is 0.4
            "checked_tier": 2,
            "unchecked_tier": 1,
            "confidence": {"high": 1, "low": 2},
            "priced": 4,
            **products,
        },
        "attempts_by_minute": [
            {"minute": 0, "providers": {"groq": {"sent": 4, "answered": 3, "rate_limited": 1}, "gemini": {"sent": 1}}},
            {"minute": 1, "providers": {"groq": {"sent": 2, "answered": 2}, "mistral": {"sent": 1, "answered": 1}}},
        ],
    }


def unfinished_brief(category: str = "electric_kettle") -> dict[str, Any]:
    return {"category": category, "finished": False, "why": "needs a clarification", "presearch_seconds": {"intake": 1}}


class FakeBudget:
    """The run budget's guard: each share is noted, and each brief spends `cost` inside it."""

    def __init__(self, cost: Mapping[str, int] | None = None) -> None:
        self.used: dict[str, int] = {}
        self.cost = cost or {"llm": 12, "serper": 5, "firecrawl": 3}
        self.shares: list[dict[str, int]] = []

    @contextmanager
    def share(self, **parts: int) -> Any:
        self.shares.append(parts)
        yield
        for service, n in self.cost.items():
            self.used[service] = self.used.get(service, 0) + n


def _study(
    run_brief: Callable[[str, str], dict[str, Any]] | None = None,
    *,
    today: Mapping[str, int] | None = None,
    now: datetime = NOON_IST,
    text_in: Callable[[Any], list[str]] = live_briefs.text_in,
    set_aside: Callable[[], int] | None = None,
) -> tuple[study_mod.Study, list[str], list[dict[str, Any]]]:
    """A study on fakes; returns it, what happened in order, and each saved record."""
    events: list[str] = []
    saved: list[dict[str, Any]] = []

    def fake_run(category: str, request: str) -> dict[str, Any]:
        events.append(f"run {category}: {request}")
        return finished_brief(category) if category == "laptop" else unfinished_brief(category)

    def fake_aside() -> int:
        events.append("aside")
        return 2

    study = study_mod.Study(
        run_brief=run_brief or fake_run,
        today=lambda: dict(today or {}),
        per_day=ROOMY,
        budget=FakeBudget(),
        commit="abc1234",
        save=lambda record: saved.append(json.loads(json.dumps(record))),
        set_aside=set_aside or fake_aside,
        restore=lambda: events.append("restore"),
        text_in=text_in,
        now=lambda: now,
    )
    return study, events, saved


# --- the record and the day's room ------------------------------------------------------------------------------------


def test_a_new_record_holds_each_briefs_share_and_is_written_whole(tmp_path: Path) -> None:
    path = tmp_path / "final-study.json"
    record = study_mod.load_record(path)
    assert record["budget"] == {"per_brief": study_mod.PER_BRIEF, "extract_max_sources": 8, "cache": "cold"}
    assert record["calls_used"] == dict.fromkeys(study_mod.PER_BRIEF, 0) and record["briefs"] == {}
    record["budget"]["per_brief"]["llm"] = 1
    assert study_mod.PER_BRIEF["llm"] == 40  # the record holds a copy, never the constant itself
    record["briefs"]["b01"] = {"id": "b01", "category": "electric_kettle"}
    study_mod.write_record(record, path)
    raw = path.read_bytes()
    assert raw.endswith(b"}\n") and b"\r\n" not in raw
    assert not path.with_name(f"{path.name}.writing").exists()  # written to a copy, then moved over the record
    assert study_mod.load_record(path) == record


def test_the_days_room_names_every_service_short_for_one_more_brief() -> None:
    assert study_mod.day_room({"serper": 74, "jina": 190}, ROOMY) == []  # 6 and 10 left: exactly one brief's share
    assert study_mod.day_room({"serper": 75, "jina": 191, "firecrawl": 10**6}, ROOMY) == [
        "serper (5 left today, 6 needed)",
        "jina (9 left today, 10 needed)",
    ]  # Firecrawl has no day cap here, and a service missing from the caps is never short
    assert study_mod.day_room({}, {"serper": 3}) == ["serper (3 left today, 6 needed)"]


# --- a brief's row and the totals -------------------------------------------------------------------------------------


def test_a_finished_briefs_row_reads_its_numbers() -> None:
    done = {**finished_brief(), "id": "b01", "unseen": False, "date": "2026-12-01", "commit": "abc1234"}
    assert study_mod.row(done) == {
        "id": "b01",
        "category": "laptop",
        "unseen": False,
        "finished": True,
        "date": "2026-12-01",
        "commit": "abc1234",
        "why": None,
        "found": 7,
        "priced": 4,
        "ranked_checked": 2,
        "ranked_unchecked": 1,
        "top5_coverage": 0.4,
        "confidence": {"high": 1, "medium": 0, "low": 2},
        "calls": {},  # live_briefs's own record has none: one() adds the brief's
        "seconds": 55.7,  # intake and criteria before the search, then the search
        "search_seconds": 50.2,
        "fallbacks": ["explain", "research", "verify"],
        "providers_answered": {"groq": 5, "mistral": 1},  # a provider that answered nothing is left out
    }


def test_products_listed_with_no_score_stay_out_of_the_top_five_and_the_confidence() -> None:
    """Decide lists unscored products first, with a placeholder coverage of 0 and a low confidence: not ranked."""
    products = {
        "not_ranked": 2,
        "coverage": [0.0, 0.0, 0.8, 0.6, 0.4, 0.2, 0.0, 1.0],  # two placeholders, then the first five ranked
        "checked_tier": 0,
        "unchecked_tier": 6,
        "confidence": {"high": 1, "low": 7},
    }
    done = {**finished_brief(**products), "id": "b01", "unseen": False, "calls": {"serper": 6, "firecrawl": 5}}
    found = study_mod.row(done)
    assert found["top5_coverage"] == 0.4  # (0.8 + 0.6 + 0.4 + 0.2 + 0.0) / 5, the placeholders skipped
    assert found["confidence"] == {"high": 1, "medium": 0, "low": 5}
    assert found["calls"] == {"serper": 6, "firecrawl": 5}
    unscored_only = finished_brief(not_ranked=3, coverage=[0.0] * 3, confidence={"low": 3})
    only_unscored = {**unscored_only, "id": "b02", "unseen": True}
    assert study_mod.row(only_unscored)["top5_coverage"] is None
    assert study_mod.row(only_unscored)["confidence"] == {"high": 0, "medium": 0, "low": 0}


def test_a_row_with_nothing_ranked_and_no_attempts_has_no_coverage_and_no_providers() -> None:
    done = {**finished_brief(coverage=[], checked_tier=0, unchecked_tier=0, confidence={}), "id": "b01"}
    del done["attempts_by_minute"], done["presearch_seconds"]
    got = study_mod.row({**done, "unseen": True})
    assert got["top5_coverage"] is None and got["providers_answered"] == {} and got["seconds"] == 50.2
    assert got["confidence"] == {"high": 0, "medium": 0, "low": 0} and got["date"] is None and got["commit"] is None


def test_a_brief_that_did_not_finish_has_its_reason_and_no_numbers() -> None:
    done = {**unfinished_brief(), "id": "b02", "unseen": True, "date": "2026-12-01", "commit": "abc1234"}
    assert study_mod.row(done) == {
        "id": "b02",
        "category": "electric_kettle",
        "unseen": True,
        "finished": False,
        "date": "2026-12-01",
        "commit": "abc1234",
        "why": "needs a clarification",
    }


def _row(brief_id: str, done: dict[str, Any], unseen: bool = False, date: str | None = "2026-12-01") -> dict[str, Any]:
    return study_mod.row({**done, "id": brief_id, "unseen": unseen, "date": date, "commit": "abc1234"})


def test_totals_sum_the_counts_and_take_medians_over_finished_briefs() -> None:
    slow = finished_brief(coverage=[0.8], checked_tier=0, unchecked_tier=0, confidence={"medium": 3})
    slow["search_seconds"] = 100.0
    rows = [_row("b01", finished_brief()), _row("b02", slow), _row("b03", unfinished_brief(), unseen=True)]
    got = study_mod.totals(rows)
    assert got == {
        "briefs": 3,
        "finished": 2,
        "with_a_ranked_product": 1,  # the slow one ranked nothing in either tier
        "found": 14,
        "priced": 8,
        "ranked_checked": 2,
        "ranked_unchecked": 1,
        "top5_coverage_median": 0.6,
        "confidence": {"high": 1, "medium": 3, "low": 2},
        "seconds_median": round((55.7 + 105.5) / 2, 1),
        "seconds_max": 105.5,
        "fallbacks": {"explain": 2, "research": 2, "verify": 2},
        "providers_answered": {"groq": 10, "mistral": 2},
    }
    none = study_mod.totals([rows[2]])
    assert none["finished"] == 0 and none["seconds_median"] is None and none["seconds_max"] is None
    assert none["top5_coverage_median"] is None and none["confidence"] == {"high": 0, "medium": 0, "low": 0}
    no_cover = study_mod.totals([_row("b01", finished_brief(coverage=[]))])
    assert no_cover["top5_coverage_median"] is None and no_cover["seconds_median"] == 55.7


def test_the_tables_list_every_brief_in_order_and_total_all_seen_unseen_and_each_category() -> None:
    record = study_mod.new_record()
    record["briefs"] = {
        "b03": {**finished_brief(), "id": "b03", "unseen": False, "date": "2026-12-02", "commit": "def5678"},
        "b01": {**finished_brief(), "id": "b01", "unseen": False, "date": None, "commit": None},  # no date: not listed
        "b02": {**unfinished_brief(), "id": "b02", "unseen": True, "date": "2026-12-01", "commit": "abc1234"},
    }
    tables = study_mod.study_tables(record, [*BRIEFS, Brief("b04", "vacuum_cleaner", True, "a made-up vacuum")])
    assert [r["id"] for r in tables["rows"]] == ["b01", "b02", "b03"]  # the file's order, not the record's
    assert tables["not_run"] == ["b04"]
    assert tables["unseen_categories"] == ["electric_kettle", "vacuum_cleaner"]
    assert tables["dates"] == ["2026-12-01", "2026-12-02"] and tables["commits"] == ["abc1234", "def5678"]
    assert tables["totals"]["all"]["briefs"] == 3 and tables["totals"]["all"]["finished"] == 2
    assert tables["totals"]["seen"]["briefs"] == 2 and tables["totals"]["unseen"]["finished"] == 0
    assert list(tables["by_category"]) == ["laptop", "electric_kettle", "vacuum_cleaner"]
    assert tables["by_category"]["vacuum_cleaner"]["briefs"] == 0
    assert tables["by_category"]["laptop"]["found"] == 14


# --- one brief, and the run -------------------------------------------------------------------------------------------


def test_the_run_takes_each_brief_cold_inside_its_share_and_saves_after_each(
    capsys: pytest.CaptureFixture[str],
) -> None:
    study, events, saved = _study()
    record = study_mod.new_record()
    record["calls_used"]["llm"] = 30  # from earlier days
    assert study_mod.run(study, record, BRIEFS) == study_mod.ALL_RUN
    assert events == [
        "aside",
        "run laptop: a made-up light laptop under 60000",
        "restore",
        "aside",
        "run electric_kettle: a made-up kettle under 2000",
        "restore",
        "aside",
        "run laptop: a made-up gaming laptop under 90000",
        "restore",
    ]
    assert study.budget.shares == [study_mod.PER_BRIEF] * 3
    assert len(saved) == 3 and [list(s["briefs"]) for s in saved] == [["b01"], ["b01", "b02"], ["b01", "b02", "b03"]]
    first = record["briefs"]["b01"]
    assert first["id"] == "b01" and first["unseen"] is False and first["cache"] == "cold"
    assert first["date"] == "2026-12-01" and first["commit"] == "abc1234"
    assert first["calls"] == {"llm": 12, "serper": 5, "reddit": 0, "jina": 0, "firecrawl": 3}  # this brief's own
    assert record["briefs"]["b02"]["unseen"] is True and record["briefs"]["b02"]["why"] == "needs a clarification"
    assert record["calls_used"] == {"llm": 30 + 36, "serper": 15, "reddit": 0, "jina": 0, "firecrawl": 9}
    out = capsys.readouterr().out
    assert "== b01 (laptop)" in out and "research cache set aside (2 folders)" in out
    assert json.dumps(study_mod.row(first)) in out


def test_a_brief_already_recorded_is_never_run_again() -> None:
    study, events, _ = _study()
    study.base = {"llm": 100}  # the counts this process began with: kept, never read again from the record
    record = study_mod.new_record()
    record["briefs"] = {"b01": {"id": "b01"}, "b02": {"id": "b02"}}
    assert study_mod.run(study, record, BRIEFS) == study_mod.ALL_RUN
    assert events == ["aside", "run laptop: a made-up gaming laptop under 90000", "restore"]
    assert record["calls_used"]["llm"] == 100 + 12 and record["calls_used"]["serper"] == 5


def test_the_run_stops_for_the_day_without_room_and_never_before_0530_ist() -> None:
    study, events, saved = _study(today={"serper": 75})
    record = study_mod.new_record()
    assert study_mod.run(study, record, BRIEFS) == "no room today for b01: serper (5 left today, 6 needed)"
    assert events == [] and saved == [] and record["briefs"] == {}
    early, events, saved = _study(now=BEFORE_DAY)
    assert study_mod.run(early, study_mod.new_record(), BRIEFS).startswith("before 05:30 IST")
    assert events == [] and saved == []


def test_a_failed_search_is_recorded_with_a_fixed_reason_and_the_cache_put_back(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken(category: str, request: str) -> dict[str, Any]:
        raise RuntimeError("a made-up provider error with text that must never be recorded")

    study, events, saved = _study(broken)
    record = study_mod.new_record()
    assert study_mod.run(study, record, BRIEFS[:1]) == study_mod.ALL_RUN
    done = record["briefs"]["b01"]
    assert done["finished"] is False and done["why"] == study_mod.FAILED_RUN and done["category"] == "laptop"
    assert events == ["aside", "restore"] and len(saved) == 1
    assert "made-up provider error" not in json.dumps(record)
    assert "failed: RuntimeError" in capsys.readouterr().out
    assert study_mod.row(done)["why"] == study_mod.FAILED_RUN


def test_a_cache_that_cannot_be_set_aside_fails_that_brief_alone_and_still_restores() -> None:
    calls: list[str] = []

    def locked() -> int:
        raise PermissionError("a folder is in use")

    def never(category: str, request: str) -> dict[str, Any]:
        calls.append(category)
        return finished_brief(category)

    study, events, _ = _study(never, set_aside=locked)
    record = study_mod.new_record()
    assert study_mod.run(study, record, BRIEFS[:2]) == study_mod.ALL_RUN
    assert calls == [] and events == ["restore", "restore"]  # put back every time, even when nothing moved
    assert {b["why"] for b in record["briefs"].values()} == {study_mod.COLD_REFUSED}


def _done(**fields: Any) -> dict[str, Any]:
    base = {
        "category": "laptop",
        "finished": False,
        "why": study_mod.FAILED_RUN,
        "id": "b01",
        "unseen": False,
        "calls": dict.fromkeys(study_mod.PER_BRIEF, 0),
        "cache": "cold",
        "date": "2026-12-01",
        "commit": "abc1234",
    }
    return {**base, **fields}


def test_the_studys_own_fields_and_fixed_reasons_pass_the_text_check() -> None:
    assert study_mod.free_text(_done(), live_briefs.text_in) == []
    assert study_mod.free_text(_done(why=study_mod.COLD_REFUSED), live_briefs.text_in) == []
    dirty = "abc1234 (with changes not committed to the labels or the trust code)"
    assert study_mod.free_text(_done(commit=dirty), live_briefs.text_in) == []
    assert study_mod.free_text(_done(commit="unknown"), live_briefs.text_in) == []


@pytest.mark.parametrize(
    ("fields", "found"),
    [
        ({"id": "B 01!"}, ["id"]),
        ({"id": "a-much-too-long-id"}, ["id"]),
        ({"date": "1 Dec 2026"}, ["date"]),
        ({"commit": "main"}, ["commit"]),
        ({"why": "a made-up provider said no"}, ["a made-up provider said no"]),
        ({"products": {"top": "Made-up Phone X"}}, ["Made-up Phone X"]),
        ({"id": None, "date": None, "commit": None}, ["id", "date", "commit"]),
    ],
)
def test_a_string_that_is_not_a_fixed_label_is_found(fields: dict[str, Any], found: list[str]) -> None:
    assert study_mod.free_text(_done(**fields), live_briefs.text_in) == found


def test_the_run_refuses_to_write_a_brief_holding_free_text() -> None:
    def named(category: str, request: str) -> dict[str, Any]:
        return {**finished_brief(category), "top": {"name": "Made-up Book 14", "url": "https://example.com/x"}}

    study, _, saved = _study(named)
    record = study_mod.new_record()
    assert study_mod.run(study, record, BRIEFS) == "refused to write b01: 2 strings are not fixed labels"
    refused = record["briefs"]["b01"]  # kept with no numbers and nothing it held, so it is never run again
    assert refused["finished"] is False and refused["why"] == study_mod.REFUSED and "top" not in refused
    assert set(refused) == {"id", "category", "unseen", "calls", "cache", "date", "commit", "finished", "why"}
    assert len(saved) == 1 and record["calls_used"]["llm"] == 12  # its calls still count
    assert study_mod.free_text(refused, live_briefs.text_in) == []  # the refusal itself is a fixed label
    assert study_mod.run(study, record, BRIEFS[:1]) == study_mod.ALL_RUN  # never run again


# --- main and the live study ------------------------------------------------------------------------------------------


def _briefs_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from evals.us51_inputs import read_all

    monkeypatch.setattr(study_mod, "read_all", lambda: dataclasses.replace(read_all(), briefs=BRIEFS))


def test_main_runs_what_is_left_and_writes_the_record_with_its_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _briefs_only(monkeypatch)
    path = tmp_path / "final-study.json"
    study, _, _ = _study()
    study.save = lambda record: study_mod.write_record(record, path)
    assert study_mod.main([], study, path) == 0
    record = study_mod.load_record(path)
    assert record["runs"] == [{"date": "2026-12-01", "commit": "abc1234", "stopped": study_mod.ALL_RUN}]
    assert list(record["briefs"]) == ["b01", "b02", "b03"]
    assert "every brief has run. Calls used in all: {'llm': 36" in capsys.readouterr().out
    assert study_mod.main([], study, path) == 0  # resumed: nothing left, one more run noted
    assert [r["stopped"] for r in study_mod.load_record(path)["runs"]] == [study_mod.ALL_RUN] * 2


def test_main_saves_what_ran_when_the_run_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _briefs_only(monkeypatch)
    path = tmp_path / "final-study.json"
    ran: list[str] = []

    def stopped(category: str, request: str) -> dict[str, Any]:
        if ran:
            study.budget.used["llm"] += 4  # the interrupted brief's own calls, sent before the stop
            raise KeyboardInterrupt
        ran.append(category)
        return finished_brief(category)

    study, events, _ = _study(stopped)
    study.save = lambda record: study_mod.write_record(record, path)
    with pytest.raises(KeyboardInterrupt):
        study_mod.main([], study, path)
    record = study_mod.load_record(path)
    assert list(record["briefs"]) == ["b01"] and record["runs"][-1]["stopped"] == "stopped before it finished"
    assert record["calls_used"]["llm"] == 12 + 4  # the stopped brief's calls are counted too
    assert events[-1] == "restore"  # the cache went back even on the interrupt


def test_main_without_a_study_uses_the_live_one_for_its_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _briefs_only(monkeypatch)
    path = tmp_path / "final-study.json"
    study, _, saved = _study(today={"serper": 80})  # no room: nothing runs
    asked: list[tuple[dict[str, Any], Path]] = []

    def live(record: Mapping[str, Any], at: Path) -> study_mod.Study:
        asked.append((dict(record), at))
        return study

    monkeypatch.setattr(study_mod, "live_study", live)
    assert study_mod.main([], None, path) == 0
    assert asked[0][1] == path and asked[0][0]["briefs"] == {}
    assert saved[-1]["runs"][-1]["stopped"].startswith("no room today for b01")


def test_the_runner_refuses_arguments_prints_utf8_and_runs_as_a_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io
    import runpy
    import sys

    assert study_mod.main(["--anything"]) == 2
    assert "usage: python -m evals.final_study" in capsys.readouterr().err
    _briefs_only(monkeypatch)
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    study, _, _ = _study(now=BEFORE_DAY)
    assert study_mod.main([], study, tmp_path / "s.json") == 0 and sys.stdout.encoding == "utf-8"
    monkeypatch.setattr(sys, "stdout", io.StringIO())  # not a text wrapper: printed as it is
    assert study_mod.main([], study, tmp_path / "s.json") == 0
    assert "before 05:30 IST: run after the day's caps start again." in sys.stdout.getvalue()
    monkeypatch.setattr(sys, "argv", ["python -m evals.final_study", "--unknown"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_module("evals.final_study", run_name="__main__")
    assert ended.value.code == 2


def test_the_live_study_reads_the_caps_installs_the_guard_and_saves_to_its_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    import dotenv

    import scripts.eval_trust as eval_trust

    installed: list[Any] = []
    restored: list[str] = []
    monkeypatch.setattr(dotenv, "load_dotenv", lambda: None)  # never the developer's keys in a test
    monkeypatch.setattr(live_briefs.LiveBudget, "install", lambda self: installed.append(self))
    monkeypatch.setattr(live_briefs, "restore_research_cache", lambda: restored.append("restored") or 0)
    monkeypatch.setattr(eval_trust, "current_commit", lambda: "abc1234")
    monkeypatch.setenv("EXTRACT_MAX_SOURCES", "40")
    monkeypatch.setenv("MATCHER", "model")
    path = tmp_path / "final-study.json"
    study = study_mod.live_study(study_mod.new_record(), path)
    assert installed == [study.budget] and restored == ["restored"]  # anything left aside goes back first
    assert study.budget.limits == dict.fromkeys(study_mod.PER_BRIEF, 10**6)  # each brief's share is what holds it
    assert study.per_day["serper"] == 80 and set(study.per_day) <= set(study_mod.DAY_NAMES.values())
    assert (os.environ["EXTRACT_MAX_SOURCES"], os.environ["MATCHER"]) == ("8", "fuzzy")
    assert study.run_brief is live_briefs.run_brief and study.text_in is live_briefs.text_in
    assert study.set_aside is live_briefs.set_aside_research_cache and study.restore is live_briefs._restore_or_say
    assert study.commit == "abc1234" and study.now is study_mod.utc_now and callable(study.today)
    study.save({"runs": []})
    assert json.loads(path.read_text(encoding="utf-8")) == {"runs": []}
