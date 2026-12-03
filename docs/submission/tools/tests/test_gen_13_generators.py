"""DOC-13's generators, run on the real records in this repository: each writes what is committed, and each runs as a
script. Branches that the real records do not reach are tested on small made-up records."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path
from types import ModuleType

import pytest
from conftest import TOOLS

import gen_13_cards as cards
import gen_13_data as data
import gen_13_matcher as matcher
import gen_13_promo as promo
import gen_13_system as system
import gen_13_util as u
import stories

MODULES: list[ModuleType] = [matcher, cards, promo, data, system]


@pytest.mark.parametrize("module", MODULES, ids=lambda m: m.__name__)
def test_the_committed_files_are_up_to_date(module: ModuleType, tmp_path: Path) -> None:
    assert module.main(["--out", str(tmp_path)]) == 0
    written = sorted(p.name for p in tmp_path.iterdir())
    assert written
    for name in written:
        committed = (u.OUT / name).read_text(encoding="utf-8")
        assert (tmp_path / name).read_text(encoding="utf-8") == committed, name


@pytest.mark.parametrize("module", MODULES, ids=lambda m: m.__name__)
def test_runs_as_a_script(module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = f"{module.__name__}.py"
    monkeypatch.setattr(sys, "argv", [script, "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / script), run_name="__main__")
    assert exit_info.value.code == 0


def test_set_names() -> None:
    assert matcher.set_name("own_pairs") == "Our own pairs (machine labels)"
    assert matcher.set_name("wdc_products 80cc20rnd000un") == "WDC 80cc20rnd000un"


def test_trust_answers() -> None:
    assert cards._answer(None, None) == "no answer"
    assert cards._answer("6 L", False) == "6 L (wrong)"
    assert cards._answer("30 h", True) == "30 h (right)"


def test_simulations_read_from_code() -> None:
    assert cards.simulations("x = 1\nSIMULATIONS = 250\n") == 250


def test_target_of_falls_back_to_the_f1_criterion() -> None:
    backlog = stories.load()
    assert "F1" in system.target_of(backlog.get("US-36"))
    assert "target" in system.target_of(backlog.get("US-19"))


def test_story_values_cover_every_ml_story() -> None:
    values = system.story_values(stories.load())
    assert values["13-us15-title"] == "Match product names and variants"
    assert len(values) == 6 * len(system.ML_STORIES)


def test_shown_metric_by_unit() -> None:
    assert system._shown({"unit": "rate", "count": 0.9922, "of": 1}) == "99.22%"
    assert system._shown({"unit": "pairs", "count": 1, "of": 10}) == "1 of 10"
