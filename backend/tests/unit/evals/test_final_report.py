"""The final evaluation report (S6-11, US-51, #83): built offline from records. "After" is either empty or S5-13's
committed record (only read); the study's record is made up here. Nothing is written into evals/results/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from evals import final_report as report
from evals import final_study as study_mod
from evals import metrics_report as metrics
from evals import us51_live
from evals.us51_inputs import Inputs, Persona, read_all, read_every_persona
from tests.unit.evals.test_final_study import finished_brief, unfinished_brief

UNSEEN = ("electric_kettle", "vacuum_cleaner")


@pytest.fixture(scope="module")
def inputs() -> Inputs:
    return read_all()


@pytest.fixture(scope="module")
def every() -> list[Persona]:
    return read_every_persona()[1]


@pytest.fixture(scope="module")
def recorded() -> dict[str, Any]:
    return us51_live.load_record(us51_live.LIVE_RECORD)  # S5-13's record, as committed: only read


def _study(inputs: Inputs, ids: list[str]) -> dict[str, Any]:
    """A made-up study record: the first id finished, the rest did not; every other brief not run."""
    record = study_mod.new_record()
    by_id = {b.id: b for b in inputs.briefs}
    for n, brief_id in enumerate(ids):
        b = by_id[brief_id]
        done = finished_brief(b.category) if n == 0 else unfinished_brief(b.category)
        record["briefs"][brief_id] = {**done, "id": brief_id, "unseen": b.unseen, "date": "2026-12-01"}
        record["briefs"][brief_id]["commit"] = "abc1234"
    record["calls_used"]["llm"] = 52
    return record


@pytest.fixture(scope="module")
def after_only(inputs: Inputs, every: list[Persona], recorded: dict[str, Any]) -> dict[str, Any]:
    """After: a full record; before: none; the study: b01 finished, b11 did not, the rest not run."""
    return report.build(recorded, {}, _study(inputs, ["b01", "b11"]), inputs, every, decided_with="abc1234")


@pytest.fixture(scope="module")
def before_only(inputs: Inputs, every: list[Persona], recorded: dict[str, Any]) -> dict[str, Any]:
    """After: nothing yet; before: a full record; the study: every brief recorded."""
    ids = [b.id for b in inputs.briefs]
    return report.build({}, recorded, _study(inputs, ids), inputs, every)


def test_the_report_holds_us51_after_and_before_and_every_persona(
    after_only: dict[str, Any], inputs: Inputs, every: list[Persona]
) -> None:
    assert after_only["generated"] == "2026-12-01"  # the latest date of any record read
    assert after_only["commit"] == "4b2b7fc" and after_only["decided_with"] == "abc1234"
    us51 = after_only["us51"]
    assert us51["after"]["record"] == "backend/evals/results/us51-live-final.json.gz"
    assert us51["before"]["record"] == "backend/evals/results/us51-live.json.gz"
    assert [m["count"] for m in us51["after"]["metrics"][:2]] == [1, 1]
    assert [m["count"] for m in us51["before"]["metrics"][:2]] == [None, None]
    persona = after_only["every_persona"]
    assert persona["judged"] == [p.id for p in inputs.personas] and persona["of"] == len(every) == 15
    assert [r["persona"] for r in persona["rows"]] == [p.id for p in every]  # every persona the team wrote
    assert persona["date"] == "2026-11-28" and persona["commit"] == "4b2b7fc" and 1 <= persona["count"] <= 15
    study = after_only["study"]
    assert study["record"] == "backend/evals/results/final-study.json"
    assert study["budget"]["per_brief"] == study_mod.PER_BRIEF and study["calls_used"]["llm"] == 52
    assert [r["id"] for r in study["rows"]] == ["b01", "b11"] and len(study["not_run"]) == 18


def test_the_markdown_shows_each_metric_before_and_after_with_its_date_and_commit(after_only: dict[str, Any]) -> None:
    md = report.markdown(after_only)
    para, pers = after_only["us51"]["after"]["metrics"][:2]
    assert (
        f"| {para['name']} | not run yet | -, - | 1 of 10 | {para['target']} | not met | 2026-11-28 | 4b2b7fc |" in md
    )
    assert f"| {pers['name']} | not run yet | -, - | 1 of 5 | {pers['target']} | not met | 2026-11-28 | 4b2b7fc |" in md
    count = after_only["every_persona"]["count"]
    judged = ", ".join(after_only["every_persona"]["judged"])
    assert (
        f"{count} different top picks of 15, decided on the same recorded input (2026-11-28, 4b2b7fc). The measure "
        f"is judged on {judged} only."
    ) in md
    assert "### Every persona the team wrote (reported, not judged)" in md
    assert "\n21 recorded searches gave no scenario (see the metrics report's rule)." in md
    assert md.startswith("# Final evaluation report (US-51, #83)\n") and md.endswith("\n")


def test_the_markdown_shows_the_studys_rows_totals_and_what_is_not_run(after_only: dict[str, Any]) -> None:
    md = report.markdown(after_only)
    assert (
        "| b01 | smartphone | no | 7 | 4 | 2 | 1 | 0.4 | 1 / 0 / 2 | 55.7 | explain, research, verify "
        "| groq 5, mistral 1 | 0 / 0 "
        "| 2026-12-01 | abc1234 |"
    ) in md
    assert (
        "| b11 | electric_kettle | yes | did not finish: needs a clarification | | | | | | | | | | "
        "2026-12-01 | abc1234 |"
    ) in md
    not_run = ", ".join(f"b{n:02}" for n in [*range(2, 11), *range(12, 21)])
    assert f"\nNot run yet: {not_run}." in md
    assert (
        "| all | 1 of 2 | 1 | 7 | 4 | 2 | 1 | 0.4 | 1 / 0 / 2 | 55.7 | 55.7 | explain 1, research 1, verify 1 |" in md
    )
    assert "| seen categories | 1 of 1 | 1 | 7 | 4 | 2 | 1 | 0.4 | 1 / 0 / 2 | 55.7 | 55.7 |" in md
    assert "| unseen categories | 0 of 1 | 0 | 0 | 0 | 0 | 0 | - | 0 / 0 / 0 | - | - | - |" in md
    assert "| electric_kettle | 0 of 1 | 0 |" in md and "| vacuum_cleaner | 0 of 0 | 0 |" in md
    assert "| laptop | 0 of 0 |" in md and "| smartphone | 1 of 1 |" in md
    assert "Model requests answered, by provider, in all: groq 5, mistral 1." in md
    assert f"Each brief's share: {study_mod.PER_BRIEF}." in md
    assert f"Recorded on 2026-12-01, at commit abc1234. Unseen categories: {', '.join(UNSEEN)}." in md


def test_with_no_after_record_and_every_brief_run_the_report_says_so(before_only: dict[str, Any]) -> None:
    md = report.markdown(before_only)
    para = before_only["us51"]["after"]["metrics"][0]
    assert (
        f"| {para['name']} | 1 of 10 | 2026-11-28, 4b2b7fc | not run yet | {para['target']} | not yet measured |" in md
    )
    assert before_only["every_persona"]["count"] is None
    assert "not run yet, decided on the same recorded input (-, -)." in md
    assert "Not run yet:" not in md and "recorded searches gave no scenario" not in md
    assert before_only["study"]["not_run"] == [] and before_only["study"]["totals"]["all"]["briefs"] == 20
    assert before_only["generated"] == "2026-12-01" and before_only["commit"] is None


def test_with_no_records_at_all_nothing_is_dated(inputs: Inputs, every: list[Persona]) -> None:
    data = report.build({}, {}, study_mod.new_record(), inputs, every)
    assert data["generated"] is None and data["study"]["rows"] == []
    md = report.markdown(data)
    assert "Recorded on -, at commit -." in md
    assert "Calls used in all: {'llm': 0, 'serper': 0, 'reddit': 0, 'jina': 0, 'firecrawl': 0}." in md
    assert "| all | 0 of 0 | 0 | 0 | 0 | 0 | 0 | - | 0 / 0 / 0 | - | - | - |" in md
    assert "Model requests answered, by provider, in all: -." in md
    assert report.build({}, {}, study_mod.new_record(), inputs, every) == data  # the same records, the same report
    assert report._cell(None) == "-" and report._cell(0) == "0"  # a zero is a number, never "not known"
    assert report._confidence({"low": 3}) == "0 / 0 / 3" and report._providers({}) == "-"


def test_a_study_with_no_budget_shows_a_dash(inputs: Inputs, every: list[Persona]) -> None:
    data = report.build({}, {}, {"briefs": {}}, inputs, every)
    md = report.markdown(data)
    assert "Each brief's share: -. Calls used in all: -." in md


def test_write_puts_the_json_and_markdown_where_asked(tmp_path: Path, inputs: Inputs, every: list[Persona]) -> None:
    data = report.build({}, {}, study_mod.new_record(), inputs, every)
    out, md = tmp_path / "r.json", tmp_path / "r.md"
    report.write(data, out, md)
    assert json.loads(out.read_text(encoding="utf-8")) == json.loads(json.dumps(data))
    assert md.read_bytes() == report.markdown(data).encode("utf-8") and b"\r\n" not in out.read_bytes()


def test_main_reads_the_records_writes_both_files_and_prints_the_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], inputs: Inputs
) -> None:
    import io
    import sys

    import scripts.eval_trust as eval_trust

    monkeypatch.setattr(eval_trust, "current_commit", lambda: "abc1234")
    before = tmp_path / "before.json.gz"
    us51_live.write_record(us51_live.new_record(), before)  # a record with nothing run yet
    study = tmp_path / "study.json"
    study_mod.write_record(_study(inputs, ["b01", "b11"]), study)
    out, md = tmp_path / "final.json", tmp_path / "final.md"
    paths = {"after": tmp_path / "missing.json.gz", "before": before, "study": study, "out": out, "md": md}
    assert report.main((), **paths) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["decided_with"] == "abc1234" and data["us51"]["after"]["calls_used"] == {}  # after: no record yet
    assert data["us51"]["before"]["calls_used"]["llm"] == 0 and data["study"]["totals"]["all"]["finished"] == 1
    assert md.read_text(encoding="utf-8") == report.markdown(data)
    printed = capsys.readouterr().out
    assert "Paraphrase consistency: not run yet (not yet measured)" in printed
    assert "20-brief study: 1 of 2 finished, 1 with a ranked product" in printed
    assert f"Written: {out.as_posix()} and {md.as_posix()}" in printed
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    assert report.main((), **paths) == 0 and sys.stdout.encoding == "utf-8"
    monkeypatch.setattr(sys, "stdout", io.StringIO())  # not a text wrapper: printed as it is
    assert report.main((), **paths) == 0 and "1 with a ranked product" in sys.stdout.getvalue()


def test_the_report_refuses_arguments_and_runs_as_a_script(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import runpy
    import sys

    assert report.main(["--anything"]) == 2
    assert "usage: python -m evals.final_report" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["python -m evals.final_report", "--unknown"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_module("evals.final_report", run_name="__main__")
    assert ended.value.code == 2


def test_the_metrics_shown_are_the_metrics_reports_own(after_only: dict[str, Any]) -> None:
    """The same measure, the same targets: each metric's count reads as the metrics report reads it."""
    md = report.markdown(after_only)
    for m in after_only["us51"]["after"]["metrics"]:
        assert f"- **{m['name']}:** {m['what_it_counts']}" in md
        assert f" | {metrics._count(m)} | {m['target']} | {metrics._yes(m['met'])} |" in md
