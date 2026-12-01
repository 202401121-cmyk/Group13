"""The interview simulator's guards and its default output folder (evals/interview_sim.py)."""

from __future__ import annotations

import io
import random
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.contracts import InterviewState, InterviewStep, InterviewTurn, StageContext
from evals import interview_sim as sim


class _Asks:
    """A broken planner whose step skips validation: a question step with no question."""

    def run(self, inp: InterviewTurn, ctx: StageContext) -> InterviewStep:
        return InterviewStep.model_construct(kind="question", question=None, state=inp.state, questions_asked=0)


def test_a_step_that_asks_nothing_is_an_error() -> None:
    criteria = sim.criteria_for("laptop")
    with pytest.raises(RuntimeError, match="planner 'blank' asked nothing in a 'question' step"):
        sim.interview(_Asks(), criteria, sim.make_shopper(criteria, 0), planner="blank")


def test_only_a_finished_interview_is_scored() -> None:
    criteria = sim.criteria_for("laptop")
    state: InterviewState = sim.state_for(criteria)
    step = InterviewStep.model_construct(kind="finished", rubric=None, state=state, questions_asked=0)
    with pytest.raises(ValueError, match="score a finished interview only"):
        sim.score(criteria, sim.make_shopper(criteria, 0), step, sim.brief_for(criteria))


class _RepeatsFirst:
    """A seeded generator whose first two shuffles come out the same, then each a new one."""

    def __init__(self, seed: object) -> None:
        self._real = random.Random(seed)
        self._calls = 0

    def sample(self, population: list[float], k: int) -> list[float]:
        self._calls += 1
        if self._calls == 2:
            return list(self._first)
        out = self._real.sample(population, k)
        if self._calls == 1:
            self._first = out
        return out


def test_a_repeated_order_is_drawn_again_so_every_product_differs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sim, "random", SimpleNamespace(Random=_RepeatsFirst))
    brief = sim.brief_for(sim.criteria_for("laptop"))
    orders = [tuple(scores.values()) for scores in brief.scores.values()]
    assert len(orders) == sim.PRODUCTS and len(set(orders)) == sim.PRODUCTS


def test_main_writes_to_the_results_folder_by_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import scripts.eval_trust

    stream = io.StringIO()  # a plain stream: nothing to reconfigure
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sim, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(sim, "simulate", lambda planner, seed, shoppers: {"planner": planner, "seed": seed})
    monkeypatch.setattr(sim, "table", lambda records: "TABLE " + ",".join(records))
    monkeypatch.setattr(scripts.eval_trust, "current_commit", lambda: "abc1234")
    assert sim.main(["--planners", "fixed"]) == 0
    out = stream.getvalue()
    assert "TABLE fixed" in out and f"Written: {(tmp_path / 'interview-sim-fixed.json').as_posix()}" in out
    assert '"seed": 47' in (tmp_path / "interview-sim-fixed.json").read_text(encoding="utf-8")


def test_running_the_module_parses_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["evals.interview_sim", "--help"])
    monkeypatch.delitem(sys.modules, "evals.interview_sim", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("evals.interview_sim", run_name="__main__")
    assert stop.value.code == 0
    assert "--planners" in stream.getvalue()
