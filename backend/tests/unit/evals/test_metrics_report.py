"""US-51's report (S5-13): every measure from recorded inputs, offline. The briefs and records are made up."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.contracts import DecideInput, InterviewState
from app.decide import decide
from app.interview.rubric_builder import ALL_ZERO_NOTE, build_rubric, rubric_note
from evals import metrics_report as report
from evals import us51_decide
from evals.interview_sim import criteria_for, state_for
from evals.us51_inputs import Inputs, Pair, Persona
from evals.us51_live import PERSONAS, write_record

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "decide"
PHONE = FIXTURES / "phone_camera_30k.json"


def _input(path: Path = PHONE) -> DecideInput:
    return DecideInput.model_validate(json.loads(path.read_text(encoding="utf-8"))["input"])


def _outcome(top: str | None, *, date: str = "2026-11-28", inp: DecideInput | None = None) -> dict[str, Any]:
    finished = top is not None
    return {
        "finished": finished,
        "why": None if finished else "the search failed",
        "top": {"id": top, "name": f"Name of {top}"} if top else None,
        "date": date,
        "commit": f"c{date[-2:]}",
        "decide_input": inp.model_dump(mode="json") if inp is not None else None,
    }


def _personas(inp: DecideInput, *zero: str) -> list[Persona]:
    keys = [w.key for w in inp.rubric.weights]
    out = []
    for n, pid in enumerate(("camera", "battery", "speed", "screen", "nothing")):
        weights = {key: (0.0 if pid in zero else (10.0 if i == n % len(keys) else 1.0)) for i, key in enumerate(keys)}
        out.append(Persona(pid, f"a made-up persona who cares about {pid}", weights))
    return out


def _inputs(inp: DecideInput, *zero: str) -> Inputs:
    pairs = [Pair(f"p{n:02}", "smartphone", f"made-up a {n}", f"made-up b {n}") for n in range(1, 11)]
    briefs: list[Any] = []
    return Inputs(pairs, ["p11"], ["Writer One"], "a made-up brief", _personas(inp, *zero), ["extra"], ["Writer Two"],
                  briefs, ["b21"], ["Writer Three"])  # fmt: skip


def _record(inp: DecideInput, matched: int = 9, failed: tuple[str, ...] = ("p10",)) -> dict[str, Any]:
    pairs: dict[str, Any] = {}
    for n in range(1, 11):
        pid = f"p{n:02}"
        if pid in failed:
            pairs[pid] = {"a": _outcome("prd_one"), "b": _outcome(None)}
        else:
            pairs[pid] = {"a": _outcome("prd_one", inp=inp), "b": _outcome("prd_one" if n <= matched else "prd_two")}
    return {"pairs": pairs, PERSONAS: _outcome("prd_one", date="2026-11-27", inp=inp), "calls_used": {"llm": 250}}


# --- paraphrases ------------------------------------------------------------------------------------------------------


def test_a_pair_with_a_failed_search_is_not_matched_and_is_listed() -> None:
    inp = _input()
    out = report.paraphrase(_record(inp), _inputs(inp))
    assert out["count"] == 9 and out["met"] is True and out["of"] == 10
    assert out["failed"] == ["p10"]
    assert out["rows"][-1] == {
        "pair": "p10",
        "category": "smartphone",
        "a": "Name of prd_one",
        "b": "failed: the search failed",
        "result": "not matched: a search failed",
    }
    assert (out["date"], out["commit"]) == ("2026-11-28", "c28")


def test_eight_pairs_meet_the_target_and_seven_do_not() -> None:
    inp = _input()
    assert report.paraphrase(_record(inp, matched=8, failed=()), _inputs(inp))["met"] is True
    seven = report.paraphrase(_record(inp, matched=7, failed=()), _inputs(inp))
    assert seven["count"] == 7 and seven["met"] is False
    assert seven["rows"][7]["result"] == "not matched: different top picks"


def test_pairs_not_run_yet_leave_the_measure_unmeasured() -> None:
    inp = _input()
    record = _record(inp)
    del record["pairs"]["p03"]
    record["pairs"]["p04"] = {"a": _outcome("prd_one")}
    out = report.paraphrase(record, _inputs(inp))
    assert out["count"] is None and out["met"] is None
    assert [r["result"] for r in out["rows"][2:4]] == [report.NOT_RUN, report.NOT_RUN]
    assert out["rows"][2]["a"] == report.NOT_RUN


# --- personas ---------------------------------------------------------------------------------------------------------


def test_each_persona_is_decided_on_the_same_values_with_only_its_weights() -> None:
    inp = _input()
    out = report.personas(_record(inp), _inputs(inp))
    assert len(out["rows"]) == 5 and out["of"] == 5 and out["all_zero"] == []
    picks = {row["top_pick"] for row in out["rows"]}
    assert out["count"] == len(picks - {"no product ranked"}) and out["met"] == (out["count"] >= 3)
    assert (out["date"], out["commit"]) == ("2026-11-27", "c27")


def test_a_persona_with_every_weight_zero_gets_the_note_and_is_listed_not_dropped() -> None:
    inp = _input()
    out = report.personas(_record(inp), _inputs(inp, "nothing"))
    zero = out["rows"][-1]
    assert zero["persona"] == "nothing" and zero["note"] == ALL_ZERO_NOTE and out["all_zero"] == ["nothing"]
    base_pick = decide(inp).ranked[0].product_id
    assert zero["top_pick"] == {p.id: p.name for p in inp.products}[base_pick]  # the usual weights


def test_the_personas_weights_are_set_as_the_rubric_editor_sets_them() -> None:
    criteria = criteria_for("smartphone")
    state = state_for(criteria)
    base = build_rubric(state)
    keys = [c.key for c in criteria.criteria]
    for weights in ({k: float(n % 4) * 2.5 for n, k in enumerate(keys)}, dict.fromkeys(keys, 0.0)):
        edited = InterviewState.model_validate({**state.model_dump(), "manual_weights": weights})
        rubric, note = us51_decide.persona_rubric(base, Persona("made_up", "made up", weights))
        assert rubric.weights == build_rubric(edited).weights  # the app's own rule, not a copy of it
        assert note == rubric_note(edited)


def test_without_the_shared_search_the_personas_are_not_measured() -> None:
    inp = _input()
    record = _record(inp)
    record[PERSONAS] = None
    out = report.personas(record, _inputs(inp))
    assert out["count"] is None and out["met"] is None and {r["top_pick"] for r in out["rows"]} == {report.NOT_RUN}
    record[PERSONAS] = _outcome(None)
    failed = report.personas(record, _inputs(inp))
    assert failed["rows"][0]["top_pick"] == "failed: the search failed"


# --- popularity -------------------------------------------------------------------------------------------------------


def test_popularity_counts_the_decide_briefs_and_one_scenario_per_recorded_input() -> None:
    inp = _input()
    out = report.popularity(_record(inp, failed=()), FIXTURES)
    briefs = [r for r in out["rows"] if not r["built"]]
    built = [r for r in out["rows"] if r["built"]]
    assert len(briefs) == 5 and len(built) + out["not_built"] == 11  # the shared brief, and the ten pairs' a sides
    assert out["count"] == 0 and out["met"] is True and out["of"] == len(out["rows"])


def test_the_built_scenario_makes_the_worst_fitting_shown_product_the_most_mentioned() -> None:
    inp = _input()
    built = us51_decide.made_most_mentioned(inp)
    assert built is not None
    counts = {p.id: p.recommender_count for p in built.products}
    most = max(counts, key=lambda pid: counts[pid])
    assert sorted(counts.values())[-1] > sorted(counts.values())[-2]  # one product, uniquely the most mentioned
    from evals import checks

    shown = us51_decide.first_tier(decide(inp))
    fits = {r.product_id: checks.fit(inp.rubric, checks.by_product(inp.values).get(r.product_id, {})) for r in shown}
    assert fits[most] == min(f for f in fits.values() if f is not None)


def _scored(value: dict[str, Any]) -> dict[str, Any]:
    """Every known value at the same score; an unknown stays unscored (never zero)."""
    return value if value["score"] is None else {**value, "score": 5}


def test_no_scenario_is_built_without_two_shown_products_to_compare() -> None:
    inp = _input()
    one = DecideInput.model_validate({**inp.model_dump(mode="json"), "products": [inp.products[0].model_dump()]})
    assert us51_decide.made_most_mentioned(one) is None
    flat = DecideInput.model_validate(
        {**inp.model_dump(mode="json"), "values": [_scored(v.model_dump(mode="json")) for v in inp.values]}
    )
    assert us51_decide.made_most_mentioned(flat) is None  # every shown product fits the same: no worst


def test_a_win_is_counted_when_the_most_mentioned_worst_fit_ranks_first(monkeypatch: pytest.MonkeyPatch) -> None:
    from evals import checks

    monkeypatch.setattr(checks, "most_mentioned_wins_fitting_worst", lambda ranked, fits, counts: True)
    out = report.popularity({}, FIXTURES)
    assert out["count"] == 5 and out["met"] is False and out["date"] is None


# --- US-49 and the report ---------------------------------------------------------------------------------------------


def test_us49s_survival_is_copied_from_its_gate_record_with_its_own_words(tmp_path: Path) -> None:
    gate = {
        "generated": "2026-11-20",
        "commit": "cc6c514",
        "survival_target": 0.9,
        "meets_target": True,
        "recordings": {"one": {"expected": 3, "survived": 3}, "two": {"expected": 1, "survived": 0}},
        "measures": [
            {"id": "gate.claims_kept", "value": 1, "unit": "claims", "detail": "x", "source": "y"},
            {"id": "gate.expected_survival", "value": 0.75, "unit": "rate", "detail": "Its words.", "source": "here"},
        ],
    }
    path = tmp_path / "us49-gate.json"
    path.write_text(json.dumps(gate), encoding="utf-8")
    out = report.survival(path)
    assert out["count"] == 0.75 and out["met"] is True and (out["date"], out["commit"]) == ("2026-11-20", "cc6c514")
    assert out["what_it_counts"] == "Its words. (3 of 4; here)"
    assert out["target"] == "at least 90% of the expected products survive extraction"


def test_the_report_is_the_same_on_two_runs_from_the_same_recorded_inputs(tmp_path: Path) -> None:
    inp = _input()
    first, second = tmp_path / "one", tmp_path / "two"
    for out in (first, second):
        out.mkdir()
        report.write(report.report(_record(inp), _inputs(inp, "nothing")), out / "r.json", out / "r.md")
    assert (first / "r.json").read_bytes() == (second / "r.json").read_bytes()
    assert (first / "r.md").read_bytes() == (second / "r.md").read_bytes()
    data = json.loads((first / "r.json").read_text(encoding="utf-8"))
    assert (data["generated"], data["commit"]) == ("2026-11-28", "c28")  # the recorded runs' own, never today's
    assert [m["id"] for m in data["measures"]] == [report.PARAPHRASE_ID, report.PERSONA_ID, report.POPULARITY_ID]
    assert all(m["status"] == "measured" for m in data["measures"])
    text = (first / "r.md").read_text(encoding="utf-8")
    assert "| Paraphrase consistency | 9 of 10 |" in text and "| p10 | smartphone |" in text
    assert ALL_ZERO_NOTE in text and "written but not run: p11" in text and "Writer One" in text
    assert "| US-49: expected products surviving extraction | 99.22% |" in text


def test_an_unfinished_report_says_so_and_marks_the_measures_missing(tmp_path: Path) -> None:
    data = report.report({}, _inputs(_input()))
    assert [m["status"] for m in data["measures"]] == ["missing"] * 3  # no recorded run: no date, so no floor
    text = report.markdown(data)
    assert f"| Paraphrase consistency | {report.NOT_RUN} |" in text and "not yet measured" in text
    assert data["generated"] is None


def test_main_writes_both_files_and_refuses_arguments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inp = _input()
    live = tmp_path / "live.json"
    write_record(_record(inp), live)
    monkeypatch.setattr(report, "read_all", lambda: _inputs(inp))
    assert report.main([], live, tmp_path / "m.json", tmp_path / "m.md") == 0
    assert (tmp_path / "m.md").read_bytes().endswith(b"\n") and b"\r\n" not in (tmp_path / "m.json").read_bytes()
    assert report.main([], tmp_path / "none.json", tmp_path / "e.json", tmp_path / "e.md") == 0
    assert report.main(["--write"]) == 2


def test_the_not_built_note_shows_when_a_recorded_search_gave_no_scenario() -> None:
    inp = _input()
    one = DecideInput.model_validate({**inp.model_dump(mode="json"), "products": [inp.products[0].model_dump()]})
    record = {PERSONAS: _outcome("prd_one", inp=one), "pairs": {}}
    data = report.report(record, _inputs(inp))
    assert data["metrics"][2]["not_built"] == 1
    assert "1 recorded searches gave no scenario" in report.markdown(data)


def test_a_persona_with_no_ranked_product_adds_no_pick(monkeypatch: pytest.MonkeyPatch) -> None:
    inp = _input()
    monkeypatch.setattr(us51_decide, "decide", lambda given: SimpleNamespace(ranked=[], method="weighted"))
    out = report.personas(_record(inp), _inputs(inp))
    assert out["count"] == 0 and {r["top_pick"] for r in out["rows"]} == {"no product ranked"}


def test_the_report_runs_as_a_script_and_writes_utf8(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import runpy
    import sys

    inp = _input()
    live = tmp_path / "live.json"
    write_record(_record(inp), live)
    monkeypatch.setattr(report, "read_all", lambda: _inputs(inp))
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    assert report.main([], live, tmp_path / "m.json", tmp_path / "m.md") == 0
    assert sys.stdout.encoding == "utf-8"  # the rupee sign prints on Windows
    monkeypatch.setattr(sys, "stdout", io.StringIO())  # not a text wrapper: printed as it is
    assert report.main([], live, tmp_path / "s.json", tmp_path / "s.md") == 0
    monkeypatch.setattr(sys, "argv", ["python -m evals.metrics_report", "--unknown"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_module("evals.metrics_report", run_name="__main__")
    assert ended.value.code == 2


def test_the_floors_for_the_new_measures_keep_their_targets_beside_them() -> None:
    from evals import thresholds

    inp = _input()
    data = report.report(_record(inp), _inputs(inp))
    built = thresholds.build([{**data, "file": "backend/evals/results/metrics_report.json"}])["measures"]
    para, pers, pop = built[report.PARAPHRASE_ID], built[report.PERSONA_ID], built[report.POPULARITY_ID]
    assert pop["kind"] == "safety" and pop["floor"] == 0.0 and pop["direction"] == "at_most"
    assert para["floor"] == 8.0 and para["target"]["value"] == 8 and para["target"]["note"] == "met"  # 9 less 10%
    assert pers["target"]["value"] == 3 and pers["measured_on"] == "live"
    assert thresholds.METRICS_OUT in thresholds.RECORDS


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Galaxy S24", "Samsung Galaxy S24", False),  # another word: never guessed the same
        ("Samsung Galaxy S24", "Samsung Galaxy S24 8GB 256GB", True),
        ("Redmi Note 13 (8GB/256GB)", "Redmi Note 13 8 GB RAM 256 GB", True),
        ("iPhone 15", "iPhone 15 Pro", False),
        ("Nord CE 4 5G", "Nord CE 4", False),
    ],
)
def test_two_picks_are_one_model_only_when_just_their_memory_differs(a: str, b: str, same: bool) -> None:
    assert report.same_model({"id": "prd_a", "name": a}, {"id": "prd_b", "name": b}) is same
    assert report.same_model({"id": "prd_same", "name": a}, {"id": "prd_same", "name": b})


def test_a_pair_naming_one_model_with_and_without_its_memory_matches() -> None:
    inp = _input()
    record = _record(inp, failed=())
    record["pairs"]["p01"]["b"] = {
        **_outcome("prd_one_8gb"),
        "top": {"id": "prd_one_8gb", "name": "Name of prd_one 8GB"},
    }
    out = report.paraphrase(record, _inputs(inp))
    assert out["rows"][0]["result"] == "matched: the same model, named with and without its memory"
    assert out["count"] == 9


def test_a_persona_whose_first_product_has_no_score_adds_no_pick(monkeypatch: pytest.MonkeyPatch) -> None:
    inp = _input()

    def unscored(given: DecideInput) -> Any:
        result = decide(given)
        # the checked products with no score; the unchecked tier always has one (D-103), so it goes
        ranked = [{**r.model_dump(), "score": None, "label": None} for r in result.ranked if not r.unchecked]
        return type(result).model_validate({**result.model_dump(), "ranked": ranked})

    monkeypatch.setattr(us51_decide, "decide", unscored)
    out = report.personas(_record(inp), _inputs(inp))
    assert out["count"] == 0 and {r["top_pick"] for r in out["rows"]} == {report.NOT_SCORED}


def test_no_scenario_is_built_where_the_fit_and_decide_disagree_on_the_worst(monkeypatch: pytest.MonkeyPatch) -> None:
    from evals import checks

    inp = _input()
    last = [r.product_id for r in decide(inp).ranked if r.score is not None][-1]
    fits = {r.product_id: (1.0 if r.product_id != last else 9.0) for r in decide(inp).ranked}
    monkeypatch.setattr(checks, "fit", lambda rubric, values: fits.get(next(iter(values.values())).product_id))
    assert us51_decide.made_most_mentioned(inp) is None  # decide's last fits best by opinions: no fair scenario


def test_the_report_names_the_decide_it_ran_the_personas_and_popularity_with() -> None:
    inp = _input()
    data = report.report(_record(inp), _inputs(inp), decided_with="abc1234")
    assert [m.get("decided_with") for m in data["metrics"]] == [None, "abc1234", "abc1234", None]


def test_a_persona_pick_that_differs_on_the_marked_input_keeps_the_live_pick_and_is_listed() -> None:
    inp = _input()
    record = _record(inp)
    record[PERSONAS]["live_picks"] = {"camera": "prd_made_up_live", "battery": None}
    out = report.personas(record, _inputs(inp))
    rows = {r["persona"]: r for r in out["rows"]}
    assert rows["camera"]["top_pick"] == "prd_made_up_live" and rows["camera"]["differs_from_live"]
    assert "camera" in out["differs_from_live"]
    now = us51_decide.persona_pick(inp, _personas(inp)[1])["top"]
    assert ("battery" in out["differs_from_live"]) == (now is not None)
    assert not rows["speed"]["differs_from_live"]  # no live pick recorded: the marked input's stands
    text = report.markdown(report.report(record, _inputs(inp)))
    assert "this persona gave another result than the live run: camera" in text


def test_a_scenario_that_differs_on_the_marked_input_keeps_the_live_one_and_is_listed() -> None:
    inp = _input()
    record = {PERSONAS: {**_outcome("prd_one", inp=inp), "live_scenario": {"built": True, "wins": True}}, "pairs": {}}
    record["pairs"]["p01"] = {"a": {**_outcome("prd_one", inp=inp), "live_scenario": us51_decide.scenario(inp)}}
    record["pairs"]["p02"] = {"a": {**_outcome("prd_one", inp=inp), "live_scenario": {"built": False, "wins": None}}}
    out = report.popularity(record, FIXTURES)
    shared = next(r for r in out["rows"] if r["scenario"] == "recorded search, personas' shared brief")
    assert shared["wins"] is True and out["met"] is False  # the live run's scenario stands
    assert "personas' shared brief" in out["differs_from_live"] and "p01 a" not in out["differs_from_live"]
    assert ("p02 a" in out["differs_from_live"]) == us51_decide.scenario(inp)["built"]
    assert "this scenario gave another result than the live run" in report.markdown(report.report(record, _inputs(inp)))


def test_a_pair_whose_search_ranked_nothing_is_no_pick_not_a_failure() -> None:
    inp = _input()
    record = _record(inp, failed=())
    record["pairs"]["p03"]["b"] = {**_outcome(None), "why": "no product ranked"}
    record["pairs"]["p04"]["a"] = {**_outcome(None), "why": "no product was scored"}
    out = report.paraphrase(record, _inputs(inp))
    rows = {r["pair"]: r for r in out["rows"]}
    assert rows["p03"]["result"] == "not matched: no scored pick" and rows["p03"]["b"] == "no pick: no product ranked"
    assert rows["p04"]["a"] == "no pick: no product was scored"
    assert out["no_pick"] == ["p03", "p04"] and out["failed"] == [] and out["count"] == 7
