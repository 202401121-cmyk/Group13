"""US-36 (S6-17): the paths the main promo tests leave out. The ONNX embedder on stand-in libraries, the store when
nothing is new, single texts, models with no TF-IDF table, the averaged model, the embedding-only run and git's absence.
Made-up texts only; no real model, no network."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import types
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import promo_embed
import promo_model
import promo_train
import pytest
from promo_data import Item
from promo_embed import DIMENSIONS, embed_all, onnx_embedder
from promo_features import near_duplicates
from promo_raw import GENUINE, PROMO, write_raw

Matrix = np.ndarray[Any, np.dtype[np.float64]]

# --- onnx_embedder, on stand-ins for onnxruntime and tokenizers ------------------------------------------------------

WORD_IDS = {"alpha": 11, "beta": 12, "gamma": 13}


class _Encoding:
    def __init__(self, ids: list[int], mask: list[int]) -> None:
        self.ids = ids
        self.attention_mask = mask
        self.type_ids = [0] * len(ids)


class _FakeTokenizer:
    """Splits on spaces, pads each batch to its longest text, and records how it was set up."""

    def __init__(self, path: str, pad_lookup: int | None) -> None:
        self.path = path
        self.pad_lookup = pad_lookup
        self.max_length: int | None = None
        self.looked_up: list[str] = []
        self.padding: tuple[int, str] | None = None
        self.batches: list[int] = []

    def enable_truncation(self, max_length: int) -> None:
        self.max_length = max_length

    def token_to_id(self, token: str) -> int | None:
        self.looked_up.append(token)
        return self.pad_lookup

    def enable_padding(self, pad_id: int, pad_token: str) -> None:
        self.padding = (pad_id, pad_token)

    def encode_batch(self, texts: list[str]) -> list[_Encoding]:
        assert self.padding is not None
        self.batches.append(len(texts))
        tokens = [[WORD_IDS[w] for w in text.split()] for text in texts]
        width = max(len(t) for t in tokens)
        pad = self.padding[0]
        return [_Encoding(t + [pad] * (width - len(t)), [1] * len(t) + [0] * (width - len(t))) for t in tokens]


class _Options:
    def __init__(self) -> None:
        self.log_severity_level = 0


class _Input:
    def __init__(self, name: str) -> None:
        self.name = name


class _Fakes:
    def __init__(self) -> None:
        self.tokenizer: _FakeTokenizer | None = None
        self.sessions: list[tuple[str, _Options, list[str]]] = []
        self.feeds: list[dict[str, np.ndarray[Any, Any]]] = []


def _install(monkeypatch: pytest.MonkeyPatch, pad_lookup: int | None, input_names: Sequence[str]) -> _Fakes:
    """Puts stand-in onnxruntime and tokenizers modules in sys.modules. The session's hidden state for a token is the
    one-hot vector at the token's id, so a pooled vector shows exactly which tokens counted."""
    fakes = _Fakes()

    class Tokenizer:
        @staticmethod
        def from_file(path: str) -> _FakeTokenizer:
            fakes.tokenizer = _FakeTokenizer(path, pad_lookup)
            return fakes.tokenizer

    class InferenceSession:
        def __init__(self, path: str, sess_options: _Options, providers: list[str]) -> None:
            fakes.sessions.append((path, sess_options, providers))

        def get_inputs(self) -> list[_Input]:
            return [_Input(name) for name in input_names]

        def run(self, outputs: None, feed: dict[str, np.ndarray[Any, Any]]) -> list[Matrix]:
            assert outputs is None
            fakes.feeds.append(feed)
            ids = feed["input_ids"]
            hidden = np.zeros((*ids.shape, DIMENSIONS))
            for b, row in enumerate(ids):
                for t, token in enumerate(row):
                    hidden[b, t, int(token)] = 1.0
            return [hidden]

    ort = types.ModuleType("onnxruntime")
    ort.__dict__.update(SessionOptions=_Options, InferenceSession=InferenceSession)
    tokenizers = types.ModuleType("tokenizers")
    tokenizers.__dict__.update(Tokenizer=Tokenizer)
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.setitem(sys.modules, "tokenizers", tokenizers)
    return fakes


def _pinned_settings(cache: Path) -> dict[str, Any]:
    """Made-up model and tokenizer files at a made-up revision, with their true SHA-256 in the settings."""
    settings: dict[str, Any] = {
        "repo": "made-up/tiny-model",
        "revision": "f" * 40,
        "model_file": "onnx/model.onnx",
        "tokenizer_file": "tokenizer.json",
        "max_length": 64,
    }
    snapshot = cache / "models--made-up--tiny-model" / "snapshots" / ("f" * 40)
    for name_key, sha_key, body in (
        ("model_file", "model_sha256", b"made-up weights"),
        ("tokenizer_file", "tokenizer_sha256", b'{"made": "up"}'),
    ):
        path = snapshot / settings[name_key]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        settings[sha_key] = hashlib.sha256(body).hexdigest().upper()  # the check ignores case
    return settings


def _one_hot(*ids: int) -> Matrix:
    vector = np.zeros(DIMENSIONS)
    vector[list(ids)] = 1.0
    return vector / np.linalg.norm(vector)


@pytest.mark.parametrize(
    ("pad_lookup", "pad_id", "input_names", "fed"),
    [
        (5, 5, ("input_ids", "attention_mask", "token_type_ids"), {"input_ids", "attention_mask", "token_type_ids"}),
        (None, 0, ("attention_mask", "input_ids"), {"input_ids", "attention_mask"}),  # no [PAD] id, no type input
    ],
)
def test_the_onnx_embedder_pools_real_tokens_and_feeds_only_the_models_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pad_lookup: int | None,
    pad_id: int,
    input_names: Sequence[str],
    fed: set[str],
) -> None:
    fakes = _install(monkeypatch, pad_lookup, input_names)
    settings = _pinned_settings(tmp_path)
    embed = onnx_embedder(settings, tmp_path)
    snapshot = tmp_path / "models--made-up--tiny-model" / "snapshots" / ("f" * 40)
    tokenizer = fakes.tokenizer
    assert tokenizer is not None
    assert tokenizer.path == str(snapshot / "tokenizer.json")
    assert tokenizer.max_length == 64 and tokenizer.looked_up == ["[PAD]"]
    assert tokenizer.padding == (pad_id, "[PAD]")
    [(model_path, options, providers)] = fakes.sessions
    assert model_path == str(snapshot / "onnx" / "model.onnx")
    assert options.log_severity_level == 3 and providers == ["CPUExecutionProvider"]

    vectors = embed(["alpha", "alpha beta"])
    assert vectors.shape == (2, DIMENSIONS) and vectors.dtype == np.float64
    assert np.allclose(vectors[0], _one_hot(11))  # the padding after "alpha" is masked out
    assert vectors[0][pad_id] == 0.0
    assert np.allclose(vectors[1], _one_hot(11, 12))
    [feed] = fakes.feeds
    assert set(feed) == fed and all(array.dtype == np.int64 for array in feed.values())
    assert feed["attention_mask"].tolist() == [[1, 0], [1, 1]]


def test_the_onnx_embedder_works_in_batches_and_returns_nothing_for_no_texts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = _install(monkeypatch, 0, ("input_ids", "attention_mask"))
    embed = onnx_embedder(_pinned_settings(tmp_path), tmp_path)
    texts = ["gamma"] * promo_embed.BATCH + ["beta gamma"]
    vectors = embed(texts)
    assert fakes.tokenizer is not None and fakes.tokenizer.batches == [promo_embed.BATCH, 1]
    assert vectors.shape == (promo_embed.BATCH + 1, DIMENSIONS)
    assert np.allclose(vectors[: promo_embed.BATCH], _one_hot(13)) and np.allclose(vectors[-1], _one_hot(12, 13))
    empty = embed([])
    assert empty.shape == (0, DIMENSIONS)
    assert fakes.tokenizer.batches == [promo_embed.BATCH, 1]  # nothing was encoded for no texts


def test_the_onnx_embedder_refuses_a_file_that_is_not_the_pinned_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = _install(monkeypatch, 0, ("input_ids",))
    settings = {**_pinned_settings(tmp_path), "tokenizer_sha256": "0" * 64}
    with pytest.raises(promo_embed.EmbeddingUnavailable, match="not the pinned file"):
        onnx_embedder(settings, tmp_path)
    assert fakes.tokenizer is None and fakes.sessions == []  # nothing is loaded from an unchecked file


# --- the embedding store ---------------------------------------------------------------------------------------------


def test_a_rerun_with_every_text_known_embeds_and_writes_nothing(tmp_path: Path) -> None:
    def embed(texts: Sequence[str]) -> Matrix:
        return np.array([[float(len(t))] * DIMENSIONS for t in texts])

    def must_not_embed(texts: Sequence[str]) -> Matrix:
        raise AssertionError("every text was in the store")

    store = tmp_path / "store.npz"
    first = embed_all(["one", "three"], embed, store, log=lambda _: None)
    written = store.read_bytes()
    lines: list[str] = []
    again = embed_all(["three", "one", "three"], must_not_embed, store, log=lines.append)
    assert lines == []  # no "embedding N texts" line
    assert store.read_bytes() == written
    assert np.array_equal(again, first[[1, 0, 1]])


# --- near-duplicates of fewer than two texts -------------------------------------------------------------------------


def test_no_text_or_one_text_has_no_near_duplicate() -> None:
    assert near_duplicates([]) == ([], [])
    assert near_duplicates(["only one comment here"]) == ([0.0], [1])


# --- the export rule on members with no TF-IDF table -----------------------------------------------------------------

MADE_UP = frozenset({hashlib.sha256(b"zorbly").hexdigest()})


def test_drop_banned_skips_members_without_tables_and_still_drops_from_the_others() -> None:
    embedding_member: dict[str, Any] = {"intercept": 0.0, "word": None, "char": None, "embedding": [0.1] * DIMENSIONS}
    bare_member: dict[str, Any] = {"intercept": 0.0, "embedding": [0.2] * DIMENSIONS}  # no table keys at all
    tfidf_member: dict[str, Any] = {"intercept": 0.0, "word": {"zorbly": [1.0, 1.0], "deal": [1.0, 2.0]}, "char": {}}
    model = {"phrases": ["deal"], "members": [embedding_member, bare_member, tfidf_member]}
    assert promo_model.drop_banned(model, MADE_UP) == ["zorbly"]
    assert embedding_member["word"] is None and "word" not in bare_member
    assert tfidf_member["word"] == {"deal": [1.0, 2.0]}


# --- promo_train: the model search and the choice --------------------------------------------------------------------

Y = np.array([1, 1, 0, 0], dtype=np.int64)


def test_a_later_c_that_does_no_better_does_not_replace_the_best(monkeypatch: pytest.MonkeyPatch) -> None:
    scores = {1.0: np.array([2.0, 1.0, -1.0, -2.0]), 3.0: np.array([1.0, -1.0, -1.0, -2.0])}
    monkeypatch.setattr(promo_train, "GRID", {"lr_tfidf": (1.0, 3.0)})
    monkeypatch.setattr(promo_train, "out_of_fold", lambda name, c, folds, vectors: (Y, scores[c]))
    lines: list[str] = []
    table, best = promo_train.search(["lr_tfidf"], [], {}, lines.append)
    assert [row["validation_f1"] for row in table["lr_tfidf"]] == [1.0, 0.6667]
    assert best["lr_tfidf"][0] == 1.0 and np.array_equal(best["lr_tfidf"][2], scores[1.0])
    assert lines == ["  lr_tfidf C=1: validation F1 1.0000", "  lr_tfidf C=3: validation F1 0.6667"]


def test_with_one_model_there_is_no_average_to_choose() -> None:
    lines: list[str] = []
    choice, summary = promo_train.choose({"svm_tfidf": (0.1, Y, np.array([2.0, 1.0, -1.0, -2.0]))}, lines.append)
    assert choice.name == "svm_tfidf" and choice.members == [("svm_tfidf", 0.1)] and choice.member_platts == []
    assert set(summary) == {"svm_tfidf"} and summary["svm_tfidf"]["f1"] == 1.0
    assert lines == ["validation: svm_tfidf F1 1.0"]


def test_evaluate_with_no_trained_model_scores_the_rules_only() -> None:
    items = [
        Item("see https://example.com/x now", 1, "youtube", "v4", "test"),
        Item("a plain comment about a keyboard", 0, "youtube", "v4", "test"),
    ]
    out = promo_train.evaluate(None, items, {}, ["promo code"])
    assert set(out) == {"rules"}
    assert out["rules"]["confusion"] == {"tp": 1, "fp": 0, "fn": 0, "tn": 1}


# --- promo_train: the calibrated average of two models ---------------------------------------------------------------


def _training_items() -> list[Item]:
    items = [Item(f"{t} v{k}", 1, "youtube", f"v{k}", "train") for k in range(3) for t in PROMO]
    return items + [Item(f"{t} v{k}", 0, "youtube", f"v{k}", "train") for k in range(3) for t in GENUINE]


def _sigmoid(x: Matrix) -> Matrix:
    return np.asarray(1 / (1 + np.exp(-x)), dtype=np.float64)


def test_the_average_model_scores_as_the_mean_of_its_calibrated_members_and_exports_their_platts() -> None:
    items = _training_items()
    phrases = ["promo code"]
    featurizer = promo_train.Featurizer(phrases).fit(items)
    y = promo_train.labels(items)
    x = featurizer.tfidf(items)
    members = [("lr_tfidf", 1.0), ("svm_tfidf", 0.1)]
    models = [promo_train.make_model(name, c).fit(x, y) for name, c in members]
    platts = [(1.5, -0.25), (0.75, 0.5)]
    raws = [promo_train.raw_scores(model, x) for model in models]
    choice = promo_train.Choice("average", members, platts, {}, y, raws[0])
    trained = promo_train.Trained(choice, featurizer, models, (1.25, -0.125), 0.5)

    mean = (_sigmoid(1.5 * raws[0] - 0.25) + _sigmoid(0.75 * raws[1] + 0.5)) / 2
    assert np.allclose(trained.scores(items, {}), np.log(mean / (1 - mean)))
    p = trained.probabilities(items, {})
    assert p[y == 1].min() > p[y == 0].max()  # the made-up promotional lines all score above the genuine ones

    model = promo_train.export(trained, phrases, "2026-12-01", "abc1234")
    assert model["kind"] == "average" and [m["model"] for m in model["members"]] == ["lr_tfidf", "svm_tfidf"]
    assert [m["platt"] for m in model["members"]] == [[1.5, -0.25], [0.75, 0.5]]
    assert len(model["checks"]) == 2 * len(promo_train.CHECK_TEXTS)  # no embedding: the file carries its checks
    from_file = promo_model.probabilities(model, [i.text for i in items], [i.near_duplicate for i in items])
    assert np.max(np.abs(np.array(from_file) - p)) < 1e-5


# --- promo_train: a run on embeddings alone, and a run that writes no file -------------------------------------------

MARKERS = (*(t[:20] for t in PROMO), "world-leading")


def _separable_vectors(items: Sequence[Item], log: object) -> tuple[dict[str, Matrix], float]:
    """Made-up vectors, seeded by each text: promotional lines lean one way along the first axis, the rest the other."""
    vectors = {}
    for item in items:
        seed = int(hashlib.sha256(item.text.encode()).hexdigest()[:8], 16)
        vector = np.random.default_rng(seed).normal(size=DIMENSIONS) * 0.1
        vector[0] += 1.0 if any(m in item.text for m in MARKERS) else -1.0
        vectors[item.text] = vector / np.linalg.norm(vector)
    return vectors, 0.99999


def test_a_run_on_embeddings_alone_exports_an_embedding_model_with_no_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(promo_train, "embeddings_for", _separable_vectors)
    monkeypatch.setattr(promo_train, "BOOTSTRAP", 5)
    monkeypatch.setattr(promo_train, "GRID", {"lr_embedding": (1.0,)})
    out = tmp_path / "model.json"
    result = promo_train.run(write_raw(tmp_path), True, log=lambda _: None, model_out=out)
    assert result["chosen"]["model"] == "lr_embedding" and set(result["validation"]) == {"lr_embedding"}
    assert result["embedding"]["reference_lowest_cosine"] == 0.99999
    # The file was scored with the run's own vectors, and agrees with the trained model.
    assert result["export"]["max_difference_from_trained_model"] < 1e-5
    assert result["export"]["held_out_flags_that_differ"] == 0
    assert result["gate"]["ships"] and out.exists()
    model = json.loads(out.read_text(encoding="utf-8"))
    [member] = model["members"]
    assert member["word"] is None and member["char"] is None and len(member["embedding"]) == DIMENSIONS
    assert "platt" not in member and "checks" not in model  # checks need no embedder, so an embedding model has none
    assert promo_model.uses_embedding(model)


def test_a_failed_gate_with_no_old_file_writes_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(promo_train, "BOOTSTRAP", 5)
    monkeypatch.setattr(promo_train, "GRID", {k: (1.0,) for k in promo_train.GRID})
    monkeypatch.setattr(promo_train, "MAX_FPR", -1.0)  # the gate's rate: no model can keep it
    out = tmp_path / "model.json"
    result = promo_train.run(write_raw(tmp_path), False, log=lambda _: None, model_out=out)
    assert result["gate"]["ships"] is False and result["export"]["file"] is None
    assert not out.exists() and list(tmp_path.glob("*.json")) == []


# --- promo_train: git and the embedder -------------------------------------------------------------------------------


@pytest.mark.parametrize("error", [OSError("git is not installed"), subprocess.CalledProcessError(128, ["git"])])
def test_the_commit_is_unknown_without_git(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(subprocess, "run", fail)  # the module promo_train calls
    assert promo_train._commit() == "unknown"


def test_the_embeddings_come_from_the_checked_pinned_model_once_per_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = {"made": "up"}
    calls: list[list[str]] = []
    checked: list[object] = []

    def embed(texts: Sequence[str]) -> Matrix:
        calls.append(list(texts))
        return np.array([[float(len(t))] * DIMENSIONS for t in texts])

    def embedder(given: dict[str, Any]) -> promo_embed.Embed:
        assert given is settings
        return embed

    def check(given: promo_embed.Embed) -> float:
        checked.append(given)
        return 0.99995

    real_embed_all = promo_embed.embed_all
    store = tmp_path / "interim" / "store.npz"
    monkeypatch.setattr(promo_embed, "memory_settings", lambda: settings)
    monkeypatch.setattr(promo_embed, "onnx_embedder", embedder)
    monkeypatch.setattr(promo_embed, "check_reference", check)
    monkeypatch.setattr(
        promo_embed, "embed_all", lambda texts, embed, log: real_embed_all(texts, embed, store, log=log)
    )
    items = [Item(t, 0, "sms", "g", "train") for t in ("ccc", "a", "ccc", "bb")]
    lines: list[str] = []
    vectors, lowest = promo_train.embeddings_for(items, lines.append)
    assert lowest == 0.99995 and checked == [embed]
    assert list(vectors) == ["a", "bb", "ccc"]  # each text once, in order
    assert len(calls) == 1 and sorted(calls[0]) == ["a", "bb", "ccc"]  # one call; the store orders by text hash
    assert [float(v[0]) for v in vectors.values()] == [1.0, 2.0, 3.0]
    assert lines == ["embedding 3 texts"] and store.exists()
