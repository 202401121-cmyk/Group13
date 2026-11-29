"""US-31's measure (S6-1, D-103, evals/unchecked_tier.py): decide rerun on recorded decide inputs, before the unchecked
tier and with it, with US-51's own rules for a pick and a match, and its targets unmoved. Made-up inputs here, and the
committed record checked against the real recorded searches. No network."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.contracts import DecideInput
from app.decide import decide
from evals import unchecked_tier as tier
from evals.us51_inputs import Inputs, Pair, Persona, read_all
from evals.us51_live import LIVE_RECORD, load_record
from tests.unit.decide.build import decide_input, known, product, rubric

A, B, X, Y = "prd_alpha_one", "prd_bravo_two", "prd_xray_tier", "prd_yankee_tier"


def _input(*, priced: bool, top: str = X) -> DecideInput:
    """Two products: one priced (checked) only when `priced`, the other always with no price (the tier)."""
    values = [known(A, "battery_life", score=4.0), known(top, "battery_life", score=9.0)]
    if priced:
        values.append(known(A, "price_inr", value=60000))
    return decide_input(rubric(budget_max=70000), [product(A), product(top)], values)


def _inputs(pairs: list[Pair], personas: list[Persona]) -> Inputs:
    return replace(read_all(), pairs=pairs, personas=personas)


def _record(pairs: dict[str, dict[str, DecideInput | None]], shared: DecideInput | None) -> dict[str, Any]:
    def outcome(inp: DecideInput | None) -> dict[str, Any] | None:
        return None if inp is None else {"finished": True, "decide_input": inp.model_dump(mode="json")}

    return {
        "pairs": {pid: {side: outcome(inp) for side, inp in sides.items()} for pid, sides in pairs.items()},
        "personas": {"decide_input": shared.model_dump(mode="json")} if shared is not None else {},
    }


PERSONA = Persona(id="tester", priorities="battery", weights={"battery_life": 8.0})


def test_a_summary_names_the_top_pick_and_whether_it_was_checked() -> None:
    names = {A: "Alpha One", X: "Xray Tier"}
    checked = tier.summary(decide(_input(priced=True)), names)
    assert checked["checked"] == 1 and checked["tier"] == 1 and checked["top"]["name"] == "Alpha One"
    assert checked["top"]["checked"] is True and checked["top"]["label"] == "best_match"
    alone = tier.summary(decide(_input(priced=False)), names)
    assert alone["top"] == {"id": X, "name": "Xray Tier", "checked": False, "label": None}
    before = tier.summary(decide(_input(priced=False), tier=False), names)
    assert before["ranked"] == 0 and before["cant_tell"] == 2 and before["top"] is None


def test_an_unscored_first_product_is_no_pick() -> None:
    plain = decide_input(rubric(budget_max=70000), [product(A)], [known(A, "price_inr", value=60000)])
    assert tier.summary(decide(plain), {})["top"] is None


def test_both_decides_before_and_with_the_tier() -> None:
    calls: list[bool] = []

    def counting(inp: DecideInput, *, tier: bool = True) -> Any:
        calls.append(tier)
        return decide(inp, tier=tier)

    found = tier.both(_input(priced=False), counting)
    assert calls == [False, True]
    assert found["before"]["ranked"] == 0 and found["after"]["tier"] == 2


def test_the_paraphrase_pairs_count_matches_before_and_after() -> None:
    pairs = [Pair("p01", "laptop", "a", "b"), Pair("p02", "laptop", "a", "b"), Pair("p03", "laptop", "a", "b")]
    record = _record(
        {
            "p01": {"a": _input(priced=True), "b": _input(priced=True)},  # the same checked pick: matched both times
            "p02": {"a": _input(priced=False), "b": _input(priced=False)},  # tier picks only: matched with the tier
            "p03": {"a": _input(priced=False), "b": None},  # one side failed: never matched
        },
        None,
    )
    found = tier.measure(record, _inputs(pairs, []), [])
    p = found["paraphrase"]
    assert (p["before"], p["after"], p["after_checked_only"]) == (1, 2, 1)
    assert p["of"] == 10 and p["target"] == 8 and p["met_after"] is False
    rows = {r["pair"]: r for r in p["pairs"]}
    assert rows["p02"]["after"] == {
        "a": "Xray Tier (unchecked tier)",
        "b": "Xray Tier (unchecked tier)",
        "matched": True,
    }
    assert rows["p03"]["after"]["b"] is None
    assert found["personalisation"] == {"before": None, "after": None, "of": 5, "target": 3, "rows": []}
    assert found["targets_moved"] is False and "#175" in found["early_research"]


def test_personalisation_counts_each_personas_pick_before_and_after() -> None:
    record = _record({}, _input(priced=False))
    found = tier.personas(record, _inputs([], [PERSONA, replace(PERSONA, id="other")]), decide)
    assert (found["before"], found["after"], found["met_after"]) == (0, 1, False)
    assert found["rows"][0] == {"persona": "tester", "before": None, "after": "Xray Tier (unchecked tier)"}


def test_the_totals_add_the_searches_up() -> None:
    record = _record({"p01": {"a": _input(priced=True), "b": _input(priced=False, top=Y)}}, None)
    found = tier.measure(record, _inputs([Pair("p01", "laptop", "a", "b")], []), [("gate one", _input(priced=True))])
    assert found["us51_totals"]["before"] == {
        "ranked": 1,
        "scored": 1,
        "checked": 1,
        "tier": 0,
        "cant_tell": 3,
        "with_a_pick": 1,
        "searches": 2,
    }
    assert found["us51_totals"]["after"]["tier"] == 3 and found["us51_totals"]["after"]["with_a_pick"] == 2
    assert found["gate_runs"][0]["input"] == "gate one" and found["gate_totals"]["after"]["searches"] == 1


def test_the_gate_inputs_come_from_the_parity_exports_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    import scripts.export_parity_cases as parity

    monkeypatch.setattr(parity, "recorded_inputs", lambda: iter([("recorded gate_x", _input(priced=True))]))
    assert [name for name, _ in tier.gate_inputs()] == ["recorded gate_x"]


def test_main_writes_the_record_and_refuses_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert tier.main(["--live"]) == 2
    monkeypatch.setattr(tier, "load_record", lambda path: _record({}, _input(priced=False)))
    monkeypatch.setattr(tier, "read_all", lambda: _inputs([], [PERSONA]))
    monkeypatch.setattr(tier, "gate_inputs", lambda: iter([]))
    out = tmp_path / "unchecked-tier.json"
    assert tier.main(out=out) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["personalisation"]["after"] == 1 and written["story"] == "US-31 (S6-1, D-103)"
    assert "Personalisation: 0 of 5 before, 1 with the tier (target 3)" in capsys.readouterr().out


def test_the_committed_record_is_what_the_measure_gives_now() -> None:
    committed = json.loads(tier.OUT.read_text(encoding="utf-8"))
    now = tier.measure(load_record(LIVE_RECORD), read_all(), list(tier.gate_inputs()))
    assert {k: v for k, v in now.items() if k != "generated"} == {
        k: v for k, v in committed.items() if k != "generated"
    }


def test_run_as_a_module_it_refuses_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy
    import sys
    import warnings

    monkeypatch.setattr(sys, "argv", ["unchecked_tier", "--live"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # runpy: the module is already imported
        with pytest.raises(SystemExit) as stopped:
            runpy.run_module("evals.unchecked_tier", run_name="__main__")
    assert stopped.value.code == 2  # it takes no arguments, so nothing is read or written
