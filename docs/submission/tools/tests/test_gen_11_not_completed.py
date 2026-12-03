from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import TOOLS

import gen_11_not_completed as gen
import stories


def _story(sid: str, status: str, req: tuple[str, ...] = ("FR-01",)) -> Any:
    return SimpleNamespace(
        id=sid,
        title="A title",
        status=status,
        req=list(req),
        owner="An Owner",
        sprint=1,
        front="As a shopper, I want it.",
        criteria=["First criterion", "Second criterion"],
        evidence="Seen in `a_file` and **bold**, see [the log](x.txt).",
        points=3,
    )


def test_group_of_knows_every_status_and_refuses_others() -> None:
    statuses = ["met", "met (on its pull request only)", "partly met (1 of 2)", "not met", "cancelled"]
    assert [gen.group_of(s) for s in statuses] == [name for name, _ in gen.GROUPS]
    with pytest.raises(ValueError, match="fits no group"):
        gen.group_of("unclear")


def test_facts_are_read_by_json_path_regex_or_both(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text(json.dumps({"x": [{"y": 0.125, "t": "n = 7 here"}]}), encoding="utf-8")
    (tmp_path / "a.md").write_text("took 12 seconds on 2026-12-03", encoding="utf-8")
    specs = {
        "pct": {"file": "a.json", "json": "x.0.y", "fmt": "pct:1"},
        "pctv": {"file": "a.json", "json": "x.0.y", "fmt": "pctv:1"},
        "dec": {"file": "a.json", "json": "x.0.y", "fmt": "dec:2"},
        "count": {"file": "a.json", "json": "x", "fmt": "count"},
        "both": {"file": "a.json", "json": "x.0.t", "regex": r"n = (\d+)", "fmt": "int"},
        "text": {"file": "a.md", "regex": r"took (\d+ seconds)", "fmt": "text"},
        "date": {"file": "a.md", "regex": r"on (\S+)", "fmt": "date"},
    }
    facts = gen.read_facts(specs, tmp_path)
    assert facts["count"] == "1"
    assert facts["both"] == "7"
    assert facts["text"] == "12 seconds"
    assert facts["date"] == "3 Dec 2026"
    assert facts["pct"].startswith("12.")
    assert facts["pctv"].startswith("0.1")
    assert facts["dec"].startswith("0.1")
    with pytest.raises(ValueError, match="no match"):
        gen.read_fact({"file": "a.md", "regex": "absent (x)", "fmt": "text"}, tmp_path)
    with pytest.raises(ValueError, match="unknown format"):
        gen.read_fact({"file": "a.json", "json": "x.0.y", "fmt": "odd"}, tmp_path)


def test_fill_escapes_the_sentence_and_places_facts() -> None:
    assert gen.fill("50% of {a-1} & more", {"a-1": r"\num{5}"}) == r"50\% of \num{5} \& more"
    assert gen.fill("no places", {}) == "no places"
    with pytest.raises(KeyError, match="no fact named"):
        gen.fill("{missing}", {})


def test_markdown_helpers() -> None:
    assert gen.md_inline("a `b_c` **d** [e](f.txt)") == r"a \texttt{b\_c} \textbf{d} e"
    text = "| ID | Failure |\n|---|---|\n| S1 | one \\| two |\n\nafter\n"
    assert gen.md_table(text, "| ID |") == [["S1", "one \\| two"]]
    assert gen.md_table("| ID |\n|---|\n| S2 |", "| ID |") == [["S2"]]
    with pytest.raises(ValueError, match="no table"):
        gen.md_table(text, "| Nothing |")


def test_numbered_lists() -> None:
    text = "### Points\n\n   stray indent\n1. first\n   wrapped\n2. second\n\n## Next\n3. not this\n"
    assert gen.md_numbered(text, "### Points") == ["first wrapped", "second"]
    assert gen.md_numbered("### Points\n1. only", "### Points") == ["only"]
    with pytest.raises(ValueError, match="no heading"):
        gen.md_numbered(text, "### Absent")
    with pytest.raises(ValueError, match="no numbered list"):
        gen.md_numbered("### Points\nwords\n", "### Points")


def test_counts_must_match_the_release_check() -> None:
    line = "**Counts:** 2 met (1 of them on their pull request only), 1 partly met, 0 not met, 1 cancelled"
    assert gen.release_counts(line) == (2, 1, 0, 1)
    with pytest.raises(ValueError, match="no count line"):
        gen.release_counts("nothing")
    backlog: Any = [
        _story("US-01", "met"),
        _story("US-02", "met (on its pull request only)"),
        _story("US-03", "partly met (1 of 3)", ("NFR-02", "DR-01", "FR-10", "FR-02")),
        _story("US-04", "cancelled"),
    ]
    by_group = gen.counts(backlog)
    gen.check_counts(by_group, (2, 1, 0, 1))
    with pytest.raises(ValueError, match="count line"):
        gen.check_counts(by_group, (3, 1, 0, 1))
    pending = gen.not_completed(backlog)
    assert [s.id for s in pending] == ["US-03", "US-04"]
    assert gen.unmet_criteria(backlog) == 2
    assert [r[0] for r in gen.requirement_rows(pending)] == [
        r"\req{FR-01}",
        r"\req{FR-02}",
        r"\req{FR-10}",
        r"\req{NFR-02}",
        r"\req{DR-01}",
    ]


def test_every_missed_criterion_needs_an_entry() -> None:
    backlog: Any = [_story("US-03", "partly met (1 of 2)"), _story("US-04", "cancelled"), _story("US-05", "met")]
    good: list[dict[str, Any]] = [
        {"id": "US-03", "criteria": [{"n": 1}, {"n": 2, "counted_met": True}]},
        {"id": "US-04", "criteria": []},
    ]
    gen.check_entries(backlog, good)
    with pytest.raises(ValueError, match="has no entry"):
        gen.check_entries(backlog, good[:1])
    with pytest.raises(ValueError, match="misses 1 criteria, its entry gives 2"):
        gen.check_entries(backlog, [{"id": "US-03", "criteria": [{"n": 1}, {"n": 2}]}, good[1]])


def test_story_block_shows_each_kind_of_criterion() -> None:
    entry = {
        "criteria": [
            {"n": 1, "measured": "Took {s}.", "date": "d", "sources": ["a.json"]},
            {"n": 2, "counted_met": True, "measured": "Counted.", "date": "d", "sources": ["b.md"]},
            {"n": None, "target": "A team target.", "measured": "Missed.", "date": "d", "sources": ["c.md"]},
        ]
    }
    text = gen.story_block(_story("US-09", "partly met (1 of 2)"), entry, {"s": "5 s", "d": "3 Dec 2026"})
    assert r"\label{11:sec:US-09}" in text
    assert r"\textbf{Criterion 1.} ``First criterion''" in text
    assert r"\textbf{Criterion 2 (counted met, not re-checked).} ``Second criterion''" in text
    assert r"\textbf{Team target.} A team target." in text
    assert "Took 5 s." in text
    assert r"\texttt{a\_file}" in text


def test_main_writes_every_file_from_the_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    for s in gen.not_completed(stories.load()):
        assert (tmp_path / f"story-{s.id}.tex").is_file()
    study = (tmp_path / "study.tex").read_text(encoding="utf-8")
    assert r"\label{11:tab:study}" in study
    values = (tmp_path / "values.tex").read_text(encoding="utf-8")
    assert r"\setval{11-cancelled}{1}" in values


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_11_not_completed.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_11_not_completed.py"), run_name="__main__")
    assert exit_info.value.code == 0
