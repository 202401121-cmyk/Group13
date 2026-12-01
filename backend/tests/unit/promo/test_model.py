"""The promotional-risk model file (US-36, S6-17 DECIDED 7): plain JSON, checked before use, scored in plain Python."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from app.promo.features import (
    LINK,
    capital_ratio,
    char_grams,
    link_count,
    near_duplicates,
    normalise,
    phrase_count,
    rules_flag,
    similarity,
    word_grams,
)
from app.promo.model import ModelUnavailable, PromoModel, logit, read_model, sigmoid, tfidf_dot
from app.promo.settings import load_promo_settings
from app.research.reddit import quality

from .build import member, model_data, with_checks, write_model

BACKEND = Path(__file__).resolve().parents[3]
ROOT = BACKEND.parent
SHIPPED = BACKEND / "config" / "promo_risk_model.json"
RESULTS = ROOT / "ml" / "results" / "promo_risk.json"


# --- the features match the training side's --------------------------------------------------------------------------


def test_the_link_pattern_is_us13s_own() -> None:
    assert LINK.pattern == quality._LINK.pattern


def test_the_features_read_text_as_training_did() -> None:
    assert normalise("  Check THIS:  https://x.io/a\nnow ") == "check this: linktoken now"
    assert link_count("see https://a.com/x and www.b.com/y") == 2
    assert capital_ratio("ABcd 12") == 0.5 and capital_ratio("123") == 0.0
    assert phrase_count("Use my PROMO-code today, subscribe!", ["promo code", "subscribe", "dm me", " "]) == 2
    assert word_grams("big deal now") == ["big", "deal", "now", "big deal", "deal now"]
    assert char_grams("abcd") == ["abc", "bcd", "abcd"]
    assert char_grams("ab") == []
    assert similarity("", "") == 0.0 and similarity("abc", "abc") == 1.0


def test_near_copies_chain_into_one_cluster() -> None:
    scores, sizes = near_duplicates(["great laptop", "great laptop!", "great laptop!!", "awful"], at=0.9)
    assert sizes == [3, 3, 3, 1]
    assert scores[3] < 0.9 and min(scores[:3]) >= 0.9


def test_one_text_or_none_has_no_near_copies() -> None:
    assert near_duplicates(["alone"]) == ([0.0], [1])
    assert near_duplicates([]) == ([], [])


def test_the_rules_are_a_link_a_near_copy_or_a_phrase() -> None:
    assert rules_flag("see https://a.com/x", 0.0, [])
    assert rules_flag("plain words", 0.95, [])
    assert rules_flag("use my promo code", 0.0, ["promo code"])
    assert not rules_flag("plain words", 0.5, ["promo code"])


# --- scoring ---------------------------------------------------------------------------------------------------------


def test_the_math_helpers() -> None:
    assert sigmoid(0.0) == 0.5 and sigmoid(-50.0) > 0.0 and sigmoid(50.0) <= 1.0
    assert logit(0.5) == 0.0 and math.isfinite(logit(0.0)) and math.isfinite(logit(1.0))
    assert tfidf_dot(["zzz"], {"abc": [1.0, 1.0]}) == 0.0
    assert tfidf_dot(["abc", "abc"], {"abc": [2.0, 3.0]}) == pytest.approx(3.0)  # one term: length 1, times its coef


def test_two_members_average_their_calibrated_probabilities() -> None:
    one = PromoModel(model_data())
    two = PromoModel(model_data(members=[member(platt=[1.0, 0.0]), member(platt=[1.0, 0.0])]))
    for text in ("subscribe deal", "fine laptop"):
        assert two.probability(text, 0.0) == pytest.approx(one.probability(text, 0.0))


def test_a_model_with_embeddings_says_so_and_needs_one() -> None:
    needs = PromoModel(model_data(members=[member(embedding=[0.5] * 384)]))
    assert needs.uses_embedding and not PromoModel(model_data()).uses_embedding
    assert 0.0 < needs.probability("x", 0.0, [0.01] * 384) < 1.0
    with pytest.raises(ModelUnavailable, match="needs the sentence embedding"):
        needs.probability("x", 0.0, None)


# --- reading the file ------------------------------------------------------------------------------------------------


def test_a_good_file_with_its_checks_is_read(tmp_path: Path) -> None:
    data = with_checks(model_data())
    model = read_model(write_model(tmp_path, data))
    assert model.threshold == 0.5 and model.phrases == ("subscribe", "promo code")


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ModelUnavailable, match="there is no model file"):
        read_model(tmp_path / "nothing.json")


@pytest.mark.parametrize("content", [b"{not json", b"\xff\xfe\x00", b"[]"])
def test_an_unreadable_or_wrong_file_is_refused(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "promo_risk_model.json"
    path.write_bytes(content)
    with pytest.raises(ModelUnavailable):
        read_model(path)


def test_a_folder_in_place_of_the_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "promo_risk_model.json").mkdir()
    with pytest.raises(ModelUnavailable, match="can't be read"):
        read_model(tmp_path / "promo_risk_model.json")


def _dense(**changes: Any) -> dict[str, Any]:
    return {**member(), "dense": {**member()["dense"], **changes}}


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"format": "pickle"}, "expected format"),
        ({"members": []}, "no usable members"),
        ({"members": [member()] * 3}, "no usable members"),
        ({"calibration": "platt"}, "no usable members"),
        ({"members": [{**member(), "dense": None}]}, "no usable dense"),
        ({"members": ["not a member"]}, "no usable dense"),
        ({"members": [_dense(mean=[0.0])]}, "no usable dense"),
        ({"members": [_dense(coef=[0.0])]}, "no usable dense"),
        ({"members": [_dense(scale=[1.0, 1.0, 0.0, 1.0, 1.0])]}, "no usable dense"),
        ({"members": [member(embedding=[0.1] * 10)]}, "not 384 wide"),
        ({"members": [member(), member()]}, "no calibration"),
        ({"phrases": "subscribe"}, "no phrase list"),
        ({"members": [{**member(), "intercept": "high"}]}, "broken"),
        ({"threshold": None}, "broken"),
        ({"members": [{k: v for k, v in member().items() if k != "intercept"}]}, "broken"),
    ],
)
def test_a_file_without_the_formats_fields_is_refused(tmp_path: Path, changes: dict[str, Any], reason: str) -> None:
    with pytest.raises(ModelUnavailable, match=reason):
        read_model(write_model(tmp_path, model_data(**changes)))


def test_a_file_whose_numbers_were_changed_fails_its_own_checks(tmp_path: Path) -> None:
    data = with_checks(model_data())
    data["members"][0]["intercept"] = -1.0  # a corrupt number: still the format, but not the trained model
    with pytest.raises(ModelUnavailable, match="does not give its own check probabilities"):
        read_model(write_model(tmp_path, data))


def test_a_check_with_a_broken_entry_is_refused(tmp_path: Path) -> None:
    data = {**model_data(), "checks": [{"text": "x"}]}
    with pytest.raises(ModelUnavailable, match="broken"):
        read_model(write_model(tmp_path, data))


# --- what ships ------------------------------------------------------------------------------------------------------


def _results() -> dict[str, Any]:
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_the_model_file_ships_exactly_when_the_gate_passed_and_is_the_one_measured() -> None:
    results = _results()
    if results["gate"]["ships"]:
        import hashlib

        assert hashlib.sha256(SHIPPED.read_bytes()).hexdigest() == results["export"]["sha256"]
        settings = load_promo_settings()
        assert settings.model_sha256 == results["export"]["sha256"]  # the pin is the measured file
        model = read_model(SHIPPED, settings.model_sha256)  # runs its own made-up checks
        assert model.threshold == pytest.approx(results["chosen"]["threshold"], abs=1e-6)
        assert model.phrases == settings.promo_phrases
        assert model.calibration_prevalence == results["metadata"]["calibration_prevalence"]
        assert model.length_p99 == results["metadata"]["length_p99"]
        assert {entry["licence"] for entry in model.data["licences"]} == {"CC BY 4.0", "CC BY-SA 4.0"}
    else:
        assert not SHIPPED.exists()


def test_the_settings_file_reads_and_a_broken_one_gives_the_defaults(tmp_path: Path) -> None:
    settings = load_promo_settings()
    assert settings.min_weight == 0.1 and settings.near_duplicate_at == 0.9 and len(settings.promo_phrases) >= 20
    broken = tmp_path / "promo.yaml"
    broken.write_text("- a list\n", encoding="utf-8")
    assert load_promo_settings(broken).promo_phrases == ()
