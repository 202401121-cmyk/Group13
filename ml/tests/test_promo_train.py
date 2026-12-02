"""US-36 (S6-17): features, the embedding helpers, the exported model's scorer and the training run, on made-up data."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import promo_amend
import promo_embed
import promo_model
import promo_train
import pytest
from promo_data import Item, load_youtube
from promo_embed import (
    EmbeddingUnavailable,
    check_reference,
    embed_all,
    mean_pool,
    memory_settings,
    pinned_file,
    sha256_of,
    text_key,
)
from promo_features import (
    capital_ratio,
    char_grams,
    dense_features,
    phrase_count,
    rules_flag,
    word_grams,
)
from promo_model import logit, probabilities, probability, sigmoid, tfidf_dot, uses_embedding
from promo_raw import write_raw
from promo_train import (
    best_threshold,
    confusion,
    f1_of,
    fit_platt,
    load_phrases,
    metrics,
    paired_bootstrap,
    report_md,
    rescaled_precision,
)

Matrix = np.ndarray[Any, np.dtype[np.float64]]


# --- features --------------------------------------------------------------------------------------------------------


def test_the_phrase_words_ignore_case_punctuation_and_links() -> None:
    assert phrase_count("CHECK-OUT my channel https://x.io/check-out-my", ["check out my", "promo code"]) == 1
    assert phrase_count("checkout", ["check out"]) == 0  # whole words only
    assert capital_ratio("AAaa") == 0.5
    assert word_grams("a big deal") == ["big", "deal", "big deal"]  # one-letter words are not tokens
    assert char_grams("abc") == ["abc"]
    assert dense_features("See https://a.com/x", 0.5, ["see"])[:2] == [1.0, 0.5]
    assert rules_flag("plain", 0.95, []) and not rules_flag("plain", 0.0, [])


# --- the embedding helpers -------------------------------------------------------------------------------------------


def test_mean_pooling_follows_the_mask_and_scales_to_length_one() -> None:
    hidden = np.array([[[1.0, 0.0], [0.0, 1.0], [9.0, 9.0]]])
    pooled = mean_pool(hidden, np.array([[1.0, 1.0, 0.0]]))
    assert np.allclose(pooled, [[2**-0.5, 2**-0.5]])


def _reference(tmp_path: Path, vectors: list[list[float]]) -> Path:
    data = {"sentences": [{"text": f"s{i}", "vector": v} for i, v in enumerate(vectors)]}
    path = tmp_path / "reference.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_reference_check_passes_only_for_the_same_vectors(tmp_path: Path) -> None:
    reference = _reference(tmp_path, [[1.0, 0.0], [0.0, 2.0]])
    same = check_reference(lambda texts: np.array([[1.0, 0.0], [0.0, 1.0]]), reference)
    assert same == pytest.approx(1.0)
    with pytest.raises(EmbeddingUnavailable, match="differ"):
        check_reference(lambda texts: np.array([[0.0, 1.0], [0.0, 1.0]]), reference)


def test_embeddings_are_kept_by_text_and_never_made_twice(tmp_path: Path) -> None:
    calls: list[int] = []

    def embed(texts: Sequence[str]) -> Matrix:
        calls.append(len(texts))
        return np.array([[float(len(t))] * promo_embed.DIMENSIONS for t in texts])

    store = tmp_path / "store.npz"
    first = embed_all(["aa", "b", "aa"], embed, store, log=lambda _: None)
    second = embed_all(["b", "ccc"], embed, store, log=lambda _: None)
    assert calls == [2, 1]  # "aa" once, "b" once, then only "ccc"
    assert first[0][0] == 2.0 and first[2][0] == 2.0 and second[1][0] == 3.0
    assert text_key("aa") == hashlib.sha256(b"aa").hexdigest()


def test_the_pinned_file_must_be_there_with_its_sha256(tmp_path: Path) -> None:
    settings = {"repo": "org/model", "revision": "a" * 40, "model_file": "m.onnx", "model_sha256": "0" * 64}
    with pytest.raises(EmbeddingUnavailable, match="missing"):
        pinned_file(settings, "model_file", "model_sha256", tmp_path)
    path = tmp_path / "models--org--model" / "snapshots" / ("a" * 40) / "m.onnx"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"weights")
    with pytest.raises(EmbeddingUnavailable, match="not the pinned file"):
        pinned_file(settings, "model_file", "model_sha256", tmp_path)
    assert pinned_file({**settings, "model_sha256": sha256_of(path)}, "model_file", "model_sha256", tmp_path) == path


def test_the_memory_settings_are_the_apps_own_pinned_ones(tmp_path: Path) -> None:
    settings = memory_settings()
    assert settings["repo"] == "sentence-transformers/all-MiniLM-L6-v2" and len(settings["revision"]) == 40
    assert settings["dimensions"] == promo_embed.DIMENSIONS
    broken = tmp_path / "memory.yaml"
    broken.write_text("- a list\n", encoding="utf-8")
    with pytest.raises(EmbeddingUnavailable):
        memory_settings(broken)


# --- the exported model's scorer -------------------------------------------------------------------------------------


def _member(embedding: list[float] | None = None, platt: list[float] | None = None) -> dict[str, Any]:
    member: dict[str, Any] = {
        "intercept": -1.0,
        "word": None if embedding else {"deal": [2.0, 2.0]},
        "char": None if embedding else {"dea": [1.0, 1.0]},
        "embedding": embedding,
        "dense": {"mean": [0.0] * 5, "scale": [1.0] * 5, "coef": [0.5, 0.0, 0.0, 0.0, 1.0]},
    }
    if platt:
        member["platt"] = platt
    return member


def _model(*members: dict[str, Any]) -> dict[str, Any]:
    return {"phrases": ["deal"], "members": list(members), "calibration": {"a": 1.0, "b": 0.0}}


def test_the_scorer_adds_tfidf_dense_and_embedding_parts() -> None:
    assert sigmoid(-800.0) >= 0.0 and sigmoid(800.0) == 1.0 and logit(0.5) == 0.0
    assert tfidf_dot(["x"], {"deal": [1.0, 1.0]}) == 0.0
    plain = _model(_member())
    assert probability(plain, "", 0.0) == pytest.approx(sigmoid(-1.0))
    assert probability(plain, "deal", 0.0) == pytest.approx(sigmoid(-1.0 + 2.0 + 1.0 + 1.0))
    two = _model(_member(platt=[1.0, 0.0]), _member(platt=[1.0, 0.0]))
    assert probability(two, "deal", 0.0) == pytest.approx(probability(plain, "deal", 0.0))
    needs = _model(_member(embedding=[1.0] * 384))
    assert uses_embedding(needs) and not uses_embedding(plain)
    with pytest.raises(ValueError, match="needs the sentence embedding"):
        probability(needs, "x", 0.0)
    found = probabilities(needs, ["x", "y"], [0.0, 0.0], lambda texts: [[0.01] * 384 for _ in texts])
    assert found[0] == pytest.approx(sigmoid(-1.0 + 3.84))


# --- the metrics -----------------------------------------------------------------------------------------------------


def test_the_metrics_count_as_defined() -> None:
    y = np.array([1, 1, 0, 0, 0], dtype=np.int64)
    flagged = np.array([True, False, True, False, False])
    c = confusion(y, flagged)
    assert c == {"tp": 1, "fp": 1, "fn": 1, "tn": 2} and f1_of(c) == 0.5
    assert f1_of({"tp": 0, "fp": 0, "fn": 3, "tn": 1}) == 0.0
    m = metrics(y, flagged, flagged.astype(np.float64), [True, False, True, True, False])
    assert m["fpr_genuine"] == pytest.approx(1 / 3, abs=1e-4) and m["fpr_genuine_with_links"] == 0.5
    assert m["precision_at_prevalence"]["0.05"] == rescaled_precision(0.5, 1 / 3, 0.05)
    none = metrics(np.array([0, 0], dtype=np.int64), np.array([False, False]), np.zeros(2), [False, False])
    assert none["pr_auc"] is None and none["fpr_genuine_with_links"] is None and none["precision"] == 0.0
    assert rescaled_precision(0.0, 0.0, 0.05) is None


def test_the_threshold_keeps_false_positives_at_ten_percent_or_less() -> None:
    y = np.array([1] * 5 + [0] * 10, dtype=np.int64)
    p = np.array([0.9, 0.8, 0.7, 0.6, 0.2, 0.65, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.05])
    threshold, f1, fpr = best_threshold(y, p) or (0.0, 0.0, 0.0)
    assert fpr <= 0.1 and threshold == pytest.approx(0.2) and f1 == pytest.approx(10 / 11)  # one false positive
    assert best_threshold(np.array([0, 0], dtype=np.int64), np.array([0.5, 0.5]), max_fpr=0.0) is None


def test_platt_and_the_bootstrap() -> None:
    scores = np.array([-2.0, -1.0, 1.0, 2.0, -1.5, 1.5])
    a, _ = fit_platt(scores, np.array([0, 0, 1, 1, 0, 1], dtype=np.int64))
    assert a > 0
    y = np.array([1, 1, 0, 0], dtype=np.int64)
    out = paired_bootstrap(y, np.array([True, True, False, False]), np.array([True, False, True, False]))
    assert out["resamples"] == promo_train.BOOTSTRAP and out["model_f1"][1] <= 1.0
    assert out["f1_difference"][0] <= out["f1_difference"][1]


def test_the_phrases_come_from_the_apps_config(tmp_path: Path) -> None:
    assert "promo code" in load_phrases()
    broken = tmp_path / "promo.yaml"
    broken.write_text("promo_phrases: 3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no promo_phrases"):
        load_phrases(broken)


# --- a whole run on made-up data -------------------------------------------------------------------------------------


def _fake_vectors(items: Sequence[Item], log: object) -> tuple[dict[str, Matrix], float]:
    vectors = {}
    for item in items:
        seed = int(hashlib.sha256(item.text.encode()).hexdigest()[:8], 16)
        promo = any(w in item.text.casefold() for w in ("subscribe", "win", "free", "promo", "visit", "click"))
        vector = np.random.default_rng(seed).normal(size=384) * 0.1 + (1.0 if promo else -1.0)
        vectors[item.text] = vector / np.linalg.norm(vector)
    return vectors, 1.0


@pytest.mark.parametrize("embeddings", [False, True])
def test_a_whole_run_chooses_tests_once_and_exports_a_file_that_scores_as_trained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, embeddings: bool
) -> None:
    monkeypatch.setattr(promo_train, "embeddings_for", _fake_vectors)
    monkeypatch.setattr(promo_train, "BOOTSTRAP", 20)
    monkeypatch.setattr(promo_train, "GRID", {k: (1.0,) for k in promo_train.GRID})
    out = tmp_path / "model.json"
    result = promo_train.run(write_raw(tmp_path), embeddings, log=lambda _: None, model_out=out)
    assert result["export"]["max_difference_from_trained_model"] < 1e-5
    assert result["export"]["held_out_flags_that_differ"] == 0
    assert set(result["stress"]) == {"sms_test", "wikisqe_test", "ott_positive", "pops_vs_ott_truthful"}
    assert ("lr_embedding" in result["search"]) is embeddings
    assert out.exists() is result["gate"]["ships"]
    text = json.dumps(result)
    assert "Subscribe to my channel" not in text and "battery on my laptop" not in text  # no comment text
    report = report_md(result)
    assert "Ship gate" in report and "scored in one final run" in report and "earlier debug run" in report
    assert result["gate"]["ships"]  # the made-up promotional lines are easy to tell apart
    model = json.loads(out.read_text(encoding="utf-8"))
    assert hashlib.sha256(out.read_bytes()).hexdigest() == result["export"]["sha256"]
    assert "checks" in model or uses_embedding(model)
    train = [i for i in load_youtube(tmp_path / "raw") if i.split == "train"]
    assert model["calibration_prevalence"] == pytest.approx(sum(i.label for i in train) / len(train), abs=1e-6)
    assert model["length_p99"] <= max(len(i.text.strip()) for i in train)
    assert {entry["licence"] for entry in model["licences"]} == {"CC BY 4.0", "CC BY-SA 4.0"}


def test_the_vocabulary_comes_from_training_rows_only() -> None:
    train = [Item(f"plain words about laptops number {i}", i % 2, "sms", "g", "train") for i in range(6)]
    held = [Item("zyxvalonly zyxvalonly appears only here", 1, "sms", "g", "val")] * 3
    featurizer = promo_train.Featurizer(["promo code"]).fit(train)
    assert featurizer.word is not None and featurizer.char is not None
    assert "laptops" in featurizer.word.vocabulary_
    assert "zyxvalonly" not in featurizer.word.vocabulary_ and "zyx" not in featurizer.char.vocabulary_
    assert featurizer.tfidf(held).shape[0] == 3  # held-out rows are only transformed


def test_amend_adds_the_facts_without_changing_a_score(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(promo_train, "BOOTSTRAP", 5)
    monkeypatch.setattr(promo_train, "GRID", {k: (1.0,) for k in promo_train.GRID})
    raw = write_raw(tmp_path)
    out = tmp_path / "model.json"
    result = promo_train.run(raw, False, log=lambda _: None, model_out=out)
    plain = json.loads(out.read_text(encoding="utf-8"))
    for key in ("calibration_prevalence", "length_p99", "licences"):
        plain.pop(key)
    out.write_bytes(promo_amend.dump(plain))  # as the file was before the review
    results, report, honest = tmp_path / "r.json", tmp_path / "r.md", tmp_path / "interim" / "honest.jsonl"
    results.write_text(json.dumps(result), encoding="utf-8")
    data = promo_train.load_data(raw)
    lines: list[str] = []
    amended = promo_amend.amend(data, ["promo code"], out, results, report, honest, lines.append)
    model = json.loads(out.read_text(encoding="utf-8"))
    assert hashlib.sha256(out.read_bytes()).hexdigest() == amended["export"]["sha256"]
    assert model["checks"] == plain["checks"] and "length_p99" in model
    found = amended["held_out_analysis"]
    assert found["comments"] == 0  # every made-up held-out line copies a training line, so none is unseen
    assert "no choice" in found["what"] and "Analysis only" in report.read_text(encoding="utf-8")
    groups = {json.loads(line)["group"] for line in honest.read_text(encoding="utf-8").splitlines()}
    assert groups == {"ott_truthful", "wikisqe_untagged", "held_out_spam"}  # no made-up genuine line has a link
    assert lines and lines[0].startswith("model file:")


def test_unseen_keeps_comments_with_no_copy_in_training() -> None:
    held = [Item(t, 1, "youtube", "v4", "test") for t in ("check out my channel now", "", "a brand new comment here")]
    train = [Item("check out my channel now!", 1, "youtube", "v1", "train")]
    assert [i.text for i in promo_amend.unseen(held, train)] == ["", "a brand new comment here"]
    assert promo_amend.unseen(held, []) == held


def test_a_failed_gate_removes_an_old_model_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(promo_train, "BOOTSTRAP", 5)
    monkeypatch.setattr(promo_train, "GRID", {k: (1.0,) for k in promo_train.GRID})
    monkeypatch.setattr(promo_train, "MAX_FPR", -1.0)  # the gate's rate: no model can keep it
    out = tmp_path / "model.json"
    out.write_text("old", encoding="utf-8")
    result = promo_train.run(write_raw(tmp_path), False, log=lambda _: None, model_out=out)
    assert result["gate"]["ships"] is False and result["export"]["file"] is None
    assert not out.exists()
    assert "Does not ship: the app uses the rules" in report_md(result)


def test_main_writes_the_results_and_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = {"gate": {"ships": False}}
    monkeypatch.setattr(promo_train, "run", lambda raw, emb: fake)
    monkeypatch.setattr(promo_train, "report_md", lambda result: "# report\n")
    monkeypatch.setattr(promo_train, "RESULTS", tmp_path / "r.json")
    monkeypatch.setattr(promo_train, "REPORT", tmp_path / "r.md")
    monkeypatch.setattr(promo_train, "ROOT", tmp_path)
    assert promo_train.main(["--no-embeddings"]) == 0
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8")) == fake


def test_the_honest_rows_take_each_group_from_its_own_set() -> None:
    def item(text: str, label: int, dataset: str, split: str) -> Item:
        return Item(text, label, dataset, "g", split)

    data = promo_train.Data(
        youtube_train=[item("see https://a.com/x for my review", 0, "youtube", "train")],
        youtube_test=[item("buy now", 1, "youtube", "test"), item("nice song", 0, "youtube", "test")],
        sms=[item("ham with www.b.com/y in it", 0, "sms", "val")],
        wiki=[item("a plain sentence", 0, "wikisqe", "test"), item("a training sentence", 0, "wikisqe", "train")],
        ott=[item("a truthful review", 0, "ott", "stress"), item("a fake review", 1, "ott", "stress")],
        pops=[],
    )
    rows = promo_amend.honest_rows(data)
    by_group: dict[str, list[str]] = {}
    for row in rows:
        by_group.setdefault(row["group"], []).append(row["text"])
    assert by_group == {
        "ott_truthful": ["a truthful review"],
        "wikisqe_untagged": ["a plain sentence"],
        "genuine_with_link": ["see https://a.com/x for my review", "ham with www.b.com/y in it"],
        "held_out_spam": ["buy now"],
    }


def test_amend_runs_as_a_script_on_the_real_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []
    monkeypatch.setattr(promo_amend, "load_data", lambda raw: "data")
    monkeypatch.setattr(promo_amend, "load_phrases", lambda: ["p"])

    def fake_amend(*args: object) -> dict[str, Any]:
        seen.extend(args)
        return {}

    monkeypatch.setattr(promo_amend, "amend", fake_amend)
    assert promo_amend.main([]) == 0
    assert seen[:2] == ["data", ["p"]] and seen[2] == promo_train.MODEL_OUT and seen[5] == promo_amend.HONEST


# --- the export rule: no AI tool's name in the exported file ------------------------------------------------------

MADE_UP = frozenset({hashlib.sha256(b"zorbly").hexdigest()})  # a made-up word stands in for the real names


def test_a_term_holding_a_banned_word_is_dropped_and_others_score_as_before() -> None:
    model = _model(_member())
    model["members"][0]["word"].update({"zorbly": [2.0, 5.0], "so zorbly": [2.0, 1.0], "zorblyish": [1.0, 1.0]})
    model["members"][0]["char"].update({"ZORBLY": [1.0, 1.0]})
    plain_before = probability(model, "a great deal", 0.0)
    dropped = promo_model.drop_banned(model, MADE_UP)
    assert dropped == ["so zorbly", "zorbly", "ZORBLY"]  # the word terms, then the character terms
    assert "zorblyish" in model["members"][0]["word"]  # a longer word is another word
    assert probability(model, "a great deal", 0.0) == plain_before  # a text without the term: the same score


def test_a_banned_word_outside_the_vocabulary_is_refused_not_dropped() -> None:
    model = {**_model(_member()), "phrases": ["Zorbly deals"]}
    with pytest.raises(ValueError, match="outside the vocabulary"):
        promo_model.drop_banned(model, MADE_UP)


def test_the_banned_list_is_six_names_by_hash_and_matches_whole_words_only() -> None:
    assert len(promo_model.BANNED_WORD_HASHES) == 6
    assert promo_model.is_banned("x_zorbly-y", MADE_UP) and promo_model.is_banned("ZORBLY", MADE_UP)
    assert not promo_model.is_banned("zorblyish zorbl", MADE_UP)


def test_the_shipped_model_holds_no_banned_word_anywhere() -> None:
    shipped = json.loads((promo_train.MODEL_OUT).read_text(encoding="utf-8"))
    assert promo_model.drop_banned(shipped) == []  # nothing left to drop, and nothing outside the vocabulary
