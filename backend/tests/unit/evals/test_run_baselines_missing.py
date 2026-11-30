"""The offline baselines (evals/run_baselines.py) when their inputs are missing or empty: each measure is reported
missing with its reason, never invented. Then main's table and record, with the run faked."""

from __future__ import annotations

import io
import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest

from evals import run_baselines as rb


@pytest.fixture
def empty(tmp_path: Path) -> rb.Paths:
    paths = rb.Paths(
        ml_results=tmp_path / "ml_results",
        labelling=tmp_path / "labelling",
        briefs=tmp_path / "briefs",
        recordings=tmp_path / "recorded",
        conflicts=tmp_path / "labelling" / "conflicts.csv",
    )
    for folder in (paths.ml_results, paths.labelling, paths.briefs, paths.recordings):
        folder.mkdir(parents=True)
    return paths


def _found(paths: rb.Paths) -> dict[str, dict[str, Any]]:
    return {m["id"]: m for m in rb.run_offline(paths)["measures"]}


def test_a_results_file_without_the_row_reports_that_row_missing(empty: rb.Paths) -> None:
    for name in (rb.FUZZY_FILE, rb.MODEL_FILE):
        (empty.ml_results / name).write_text(json.dumps({"results": []}), encoding="utf-8")
    found = _found(empty)
    fuzzy = found["matching.fuzzy.own_pairs.precision"]
    assert (fuzzy["status"], fuzzy["value"]) == ("missing", None)
    assert fuzzy["detail"] == f"no own_pairs row in {rb.FUZZY_FILE}"
    assert found["matching.model.wdc_80cc20.f1"]["detail"] == f"no wdc_80cc20 row in {rb.MODEL_FILE}"


def test_no_labelled_pairs_no_conflicts_no_briefs_and_no_recordings_are_all_missing(empty: rb.Paths) -> None:
    out = rb.run_offline(empty)
    found = {m["id"]: m for m in out["measures"]}
    for name in ("same_merged", "different_merged", "variant_merged"):
        assert found[f"matching.stage.{name}"]["detail"] == f"no labelled pairs in {rb._rel(empty.labelling)}"
    for measure_id in ("trust.learned.correct", "trust.tier_order.correct", "trust.learned_minus_majority"):
        assert found[measure_id]["detail"] == f"file not found: {rb._rel(empty.conflicts)}"
    for name in ("hard_rule_violations_shown", "most_mentioned_worst_fit_wins", "briefs_as_expected"):
        assert found[f"decide.{name}"]["detail"] == f"no briefs in {rb._rel(empty.briefs)}"
    for measure_id in ("research.recorded.sources", "research.recorded.source_types"):
        assert found[measure_id]["detail"] == f"no recorded web search in {rb._rel(empty.recordings)}"
    missing = [m for m in out["measures"] if m["status"] != "not_recorded"]
    assert all(m["status"] == "missing" and m["value"] is None for m in missing)
    assert out["context"] == {"matching_stage": {}, "trust": {}, "decide": {}, "research_recorded": {}}


def test_a_failed_or_unreadable_recorded_search_is_skipped(empty: rb.Paths) -> None:
    folder = empty.recordings / "made_up_search"
    folder.mkdir()
    calls = [{"status": 500, "response_body": {"organic": []}}, {"status": 200, "response_body": "not an object"}]
    (folder / "serper.json").write_text(json.dumps(calls), encoding="utf-8")
    measures, context = rb.research_recorded(empty)
    assert [m["value"] for m in measures] == [0, 0]
    assert context == {"searches": 0, "sources_by_type": {}, "reddit_links": 0}


# --- main -----------------------------------------------------------------------------------------------------------


def test_the_table_shows_a_dash_for_a_missing_value() -> None:
    record = {"measures": [rb.measure("made.up", None, "rate", "here"), rb.measure("made.count", 3, "count", "here")]}
    lines = rb.table(record).splitlines()
    assert lines[0].split() == ["measure", "value", "unit", "status"]
    assert lines[1].split() == ["made.up", "-", "rate", "missing"]
    assert lines[2].split() == ["made.count", "3", "count", "measured"]


def test_main_writes_the_record_and_prints_its_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import scripts.eval_trust

    stream = io.StringIO()  # a plain stream: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(scripts.eval_trust, "current_commit", lambda: "abc1234")
    monkeypatch.setattr(rb, "run_offline", lambda paths: {"measures": [rb.measure("made.up", 0.5, "rate", "here")]})
    out = tmp_path / "deeper" / "offline.json"
    assert rb.main(["--out", str(out)]) == 0
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["commit"] == "abc1234" and record["runner"] == "python -m evals.run_baselines (offline)"
    assert record["measures"][0]["value"] == 0.5
    assert "made.up" in stream.getvalue() and f"Written: {rb._rel(out)}" in stream.getvalue()


def test_main_on_the_console_stream_still_writes_the_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import scripts.eval_trust

    monkeypatch.setattr(scripts.eval_trust, "current_commit", lambda: "abc1234")
    monkeypatch.setattr(rb, "run_offline", lambda paths: {"measures": [rb.measure("made.up", None, "rate", "here")]})
    assert rb.main(["--out", str(tmp_path / "offline.json")]) == 0
    assert "made.up" in capsys.readouterr().out


def test_running_the_module_parses_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["evals.run_baselines", "--help"])
    monkeypatch.delitem(sys.modules, "evals.run_baselines", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("evals.run_baselines", run_name="__main__")
    assert stop.value.code == 0
    assert "--out" in stream.getvalue()
