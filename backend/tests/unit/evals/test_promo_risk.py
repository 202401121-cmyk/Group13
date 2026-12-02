"""The promotional classifier's record for the floors (US-36, S6-17): floors only for the model that ships, and the
weight honest text keeps in the app (S6-17 review H1). Made-up texts only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from app.promo.model import ModelUnavailable
from app.promo.settings import PromoSettings
from evals import promo_risk
from tests.unit.promo.build import model_data, with_checks, write_model

HONEST_ROWS = [
    {"group": "ott_truthful", "text": "We stayed three nights; the room was quiet and the staff were kind."},
    {"group": "ott_truthful", "text": "Breakfast was fine, the pool was cold, the view was lovely."},
    {"group": "wikisqe_untagged", "text": "The river flows north through the valley."},
    {"group": "genuine_with_link", "text": "My review of it is at https://example.com/r/1 if useful."},
    {"group": "held_out_spam", "text": "subscribe to my deal channel"},
]


def _ml(ships: bool, sha: str = "0" * 64) -> dict[str, Any]:
    side = {"n": 10, "promotional": 5, "f1": 0.9, "fpr_genuine": 0.0, "confusion": {"tp": 5, "fp": 0, "fn": 0, "tn": 5}}
    return {
        "generated": "2026-12-01",
        "commit": "abc1234",
        "chosen": {"model": "lr_tfidf"},
        "held_out_runs": "scored in one final run; an earlier debug run also scored them",
        "gate": {"ships": ships, "model_f1": 0.9, "rules_f1": 0.7, "model_fpr_genuine": 0.0},
        "held_out": {
            "model": side,
            "rules": {**side, "f1": 0.7},
            "bootstrap": {"f1_difference": [0.1, 0.3]},
        },
        "export": {"sha256": sha},
    }


def _honest(tmp_path: Path) -> Path:
    path = tmp_path / "honest.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in HONEST_ROWS) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def unpinned(monkeypatch: pytest.MonkeyPatch) -> None:
    """The made-up model files here are not the shipped one, so the settings carry no pin."""
    monkeypatch.setattr(promo_risk, "load_promo_settings", lambda: PromoSettings(promo_phrases=("subscribe",)))


def test_the_made_up_comments_are_200_and_the_same_each_time() -> None:
    texts = promo_risk.made_up_comments()
    assert len(texts) == 200 and texts == promo_risk.made_up_comments()
    assert all(1 <= len(t.split()) <= 80 for t in texts)


def test_a_model_kept_back_by_the_gate_gives_no_floor(tmp_path: Path) -> None:
    record = promo_risk.build(_ml(ships=False), tmp_path / "missing.json", "abc1234")
    assert record["measures"] == [] and "uses the US-13 rules" in record["note"]
    assert "debug run" in record["held_out_runs"]


def test_a_shipped_file_that_is_not_the_measured_one_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ModelUnavailable, match="not the file the training results name"):
        promo_risk.build(_ml(ships=True), tmp_path / "missing.json", "abc1234")


@pytest.mark.usefixtures("unpinned")
def test_the_shipped_model_gives_its_floors_the_honest_weights_and_a_timing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_model(tmp_path, with_checks(model_data()))
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(promo_risk, "CONFIG_DIR", tmp_path)
    record = promo_risk.build(_ml(ships=True, sha=sha), path, "abc1234", runs=2, honest_path=_honest(tmp_path))
    by_id = {m["id"]: m for m in record["measures"]}
    assert by_id["promo.held_out.f1"]["value"] == 0.9
    assert by_id["promo.held_out.f1_over_rules"]["value"] == pytest.approx(0.2)
    assert by_id["promo.held_out.fpr_genuine"]["unit"] == "rate"
    honest = record["honest_weights"]
    assert honest["ott_truthful"]["texts"] == 2 and honest["held_out_spam"]["texts"] == 1
    assert by_id["promo.honest_long.mean_weight"]["value"] == honest["ott_truthful"]["after"]
    assert "promo.held_out_spam" not in json.dumps(record["measures"])  # spam weights are reported, never floored
    assert set(by_id) >= {"promo.honest_short.mean_weight", "promo.honest_with_link.mean_weight"}
    assert record["timing"]["comments"] == 200 and record["timing"]["target_ms"] == 100


def test_honest_weights_are_measured_now_and_as_before_the_review(tmp_path: Path) -> None:
    from app.promo.model import PromoModel

    model = PromoModel(model_data(calibration_prevalence=0.5, threshold=0.5))
    rows = [{"group": "g", "text": "subscribe deal deal"}]
    path = tmp_path / "h.jsonl"
    path.write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
    found = promo_risk.honest_weights(path, PromoSettings(promo_phrases=("subscribe",)), model)
    assert found["g"]["texts"] == 1 and found["g"]["after"] > found["g"]["before"]  # the prior shift lifts it
    before = promo_risk.before_review(PromoSettings(weight_prior=0.05))
    assert before.weight_prior is None and not before.length_guard and before.near_copy_min_chars == 0


def test_measures_skip_a_group_that_is_not_there() -> None:
    found = promo_risk.measures(_ml(ships=True), {"ott_truthful": {"texts": 3, "before": 0.7, "after": 0.95}})
    assert [m["id"] for m in found][-1] == "promo.honest_long.mean_weight"
    assert len(promo_risk.measures(_ml(ships=True))) == 3


@pytest.mark.usefixtures("unpinned")
def test_main_writes_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_model(tmp_path, with_checks(model_data()))
    ml = tmp_path / "promo_risk.json"
    ml.write_text(json.dumps(_ml(ships=True, sha=hashlib.sha256(path.read_bytes()).hexdigest())), encoding="utf-8")
    monkeypatch.setattr(promo_risk, "ML_RESULTS", ml)
    monkeypatch.setattr(promo_risk, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(promo_risk, "HONEST", _honest(tmp_path))
    monkeypatch.setattr(promo_risk.build, "__defaults__", (promo_risk.RUNS, _honest(tmp_path)))
    monkeypatch.setattr(promo_risk, "timing", lambda runs=1: {"median_ms": 1.0, "runs": 1})
    out = tmp_path / "out"
    assert promo_risk.main(["--out-dir", str(out)]) == 0
    record = json.loads((out / "promo-risk.json").read_text(encoding="utf-8"))
    assert len(record["measures"]) == 6
    printed = capsys.readouterr().out
    assert "200 comments scored in 1.0 ms" in printed and "ott_truthful" in printed and "before" in printed


@pytest.mark.usefixtures("unpinned")
def test_main_says_when_the_honest_texts_are_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_model(tmp_path, with_checks(model_data()))
    ml = tmp_path / "promo_risk.json"
    ml.write_text(json.dumps(_ml(ships=True, sha=hashlib.sha256(path.read_bytes()).hexdigest())), encoding="utf-8")
    monkeypatch.setattr(promo_risk, "ML_RESULTS", ml)
    monkeypatch.setattr(promo_risk, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(promo_risk.build, "__defaults__", (promo_risk.RUNS, tmp_path / "none.jsonl"))
    assert promo_risk.main(["--out-dir", str(tmp_path / "out")]) == 1
    assert "promo_amend.py" in capsys.readouterr().out


def test_main_says_why_it_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ml = tmp_path / "promo_risk.json"
    ml.write_text(json.dumps(_ml(ships=True)), encoding="utf-8")
    monkeypatch.setattr(promo_risk, "ML_RESULTS", ml)
    monkeypatch.setattr(promo_risk, "CONFIG_DIR", tmp_path)
    assert promo_risk.main(["--out-dir", str(tmp_path / "out")]) == 1
    assert "Not written" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_main_writes_a_kept_back_record_without_timing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ml = tmp_path / "promo_risk.json"
    ml.write_text(json.dumps(_ml(ships=False)), encoding="utf-8")
    monkeypatch.setattr(promo_risk, "ML_RESULTS", ml)
    assert promo_risk.main(["--out-dir", str(tmp_path / "out")]) == 0
    assert "200 comments" not in capsys.readouterr().out


def test_it_runs_as_a_module(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import runpy
    import sys

    monkeypatch.setattr(sys, "argv", ["promo_risk", "--help"])
    with pytest.raises(SystemExit) as done:
        runpy.run_module("evals.promo_risk", run_name="__main__")
    assert done.value.code == 0 and "usage" in capsys.readouterr().out
