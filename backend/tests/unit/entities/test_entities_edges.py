"""US-15 at its edges: the rules on a vague name, two spellings of one kind of product, a region variant's label, the
model's loading steps with fake libraries (no model is ever downloaded), an unreadable config, and a fallback whose
fuzzy run fails too."""

from __future__ import annotations

import logging
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from app.contracts import MatchInput, MatchResult, ProductMention, StageContext
from app.entities import FuzzyMatchStage, ModelMatchStage
from app.entities.clustering import _Cluster, _Entry, _open_members, decide
from app.entities.model import ModelHolder, ModelUnavailable, _onnx_session, _tokenizer
from app.entities.normalise import parse_name
from app.entities.settings import MatcherSettings, load_matcher_settings
from tests.unit.entities.test_model_matcher import _settings

CTX = StageContext(search_id="srch_aaaaaaaaaaaaaaaaaaaaaaaa")


def _match(*mentions: ProductMention) -> MatchResult:
    return FuzzyMatchStage().run(MatchInput(mentions=list(mentions)), CTX)


def _entry(raw: str, *, product_type: bool = False) -> _Entry:
    return _Entry(raw, parse_name(raw), 1, product_type, None)


# --- the rules and the grouping ---------------------------------------------------------------------------------


@pytest.mark.parametrize("vague", ["Sony", "best gaming laptop"])
def test_a_vague_name_is_never_one_product_with_anything(vague: str) -> None:
    assert parse_name(vague).is_vague
    assert decide(parse_name(vague), parse_name("Sony WH-1000XM5")) is False
    assert decide(parse_name("Sony WH-1000XM5"), parse_name(vague)) is False
    assert decide(parse_name(vague), parse_name(vague)) is False  # not even with itself


def test_a_brand_named_twice_in_a_name_is_kept_once() -> None:
    twice = parse_name("Sony WH-1000XM5 Sony")
    assert twice.brands == frozenset({"sony"})
    assert twice.base == parse_name("Sony WH-1000XM5").base == "sony wh1000xm5"


def test_two_spellings_of_one_kind_of_product_are_one_product_type() -> None:
    result = _match(
        ProductMention(raw_name="Noise-Cancelling Headphones", is_product=False),
        ProductMention(raw_name="noise cancelling headphones", is_product=False),
    )
    [product] = result.products
    assert product.kind == "product_type"
    assert {product.name, *product.aliases} == {"Noise-Cancelling Headphones", "noise cancelling headphones"}
    assert set(result.alias_map.values()) == {product.id}


def test_a_region_variant_is_labelled_with_its_region() -> None:
    result = _match(
        ProductMention(raw_name="iPhone 16 128GB India", is_product=True, brand="Apple"),
        ProductMention(raw_name="iPhone 16 128GB USA", is_product=True, brand="Apple"),
    )
    [product] = result.products
    assert sorted(v.label for v in product.variants) == ["128 GB / IN", "128 GB / US"]
    assert sorted(v.attributes["region"] for v in product.variants) == ["IN", "US"]


@pytest.mark.parametrize(
    "cluster",
    [
        _Cluster([_entry("noise cancelling headphones", product_type=True)], product_type=True),
        _Cluster([_entry("Sony WH-1000XM5")], product_type=False, unsure=True),
    ],
    ids=["kind-of-product", "unsure-name"],
)
def test_a_kind_of_product_or_an_unsure_name_is_never_a_cluster_to_join(cluster: _Cluster) -> None:
    """The guard under the blocking index: such clusters are never indexed, so no name is ever compared with them."""
    assert _open_members(_entry("Sony WH-1000XM5 headphones"), cluster) is None


# --- the model's loading steps ----------------------------------------------------------------------------------


def test_a_bug_while_loading_the_model_is_a_plain_reason() -> None:
    def buggy(settings: MatcherSettings) -> Any:
        raise KeyError("made-up bug")

    holder = ModelHolder(_settings(), load=buggy)
    with pytest.raises(ModelUnavailable) as caught:
        holder.get(5.0)
    assert caught.value.reason == "the model could not be loaded (KeyError)"


def _real_download() -> Any:
    """The module's own download function: the session-wide guard in tests/conftest.py swaps it out, and keeps it."""
    found = sys.modules["tests.conftest"]._REAL_DOWNLOADS["app.entities.model"]
    assert (found.__module__, found.__name__) == ("app.entities.model", "_hf_download")
    return found


def test_the_download_hands_every_argument_to_hugging_face_and_gives_a_path_string(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[dict[str, Any]] = []

    def hf_hub_download(**kwargs: Any) -> Path:
        asked.append(kwargs)
        return tmp_path / "model_quantized.onnx"

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(hf_hub_download=hf_hub_download))
    found = _real_download()(repo_id="made-up/matcher", filename="model_quantized.onnx", token=False)
    assert found == str(tmp_path / "model_quantized.onnx")
    assert asked == [{"repo_id": "made-up/matcher", "filename": "model_quantized.onnx", "token": False}]


class _FakeOrt:
    """Stands in for onnxruntime: records how the session was asked for."""

    class SessionOptions:
        log_severity_level = 0

    def __init__(self) -> None:
        self.made: list[tuple[str, Any, list[str]]] = []

    def InferenceSession(self, path: str, sess_options: Any, providers: list[str]) -> str:
        self.made.append((path, sess_options, providers))
        return "session"


def test_the_session_runs_on_the_cpu_and_logs_errors_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ort = _FakeOrt()
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    opened: object = _onnx_session(tmp_path / "model.onnx")
    assert opened == "session"
    [(path, options, providers)] = ort.made
    assert path == str(tmp_path / "model.onnx")
    assert options.log_severity_level == 3
    assert providers == ["CPUExecutionProvider"]


class _FakeTokenizerFile:
    """Stands in for tokenizers.Tokenizer: records truncation and padding."""

    def __init__(self, pad_id: int | None) -> None:
        self.pad_id = pad_id
        self.calls: list[tuple[str, Any]] = []

    def enable_truncation(self, max_length: int) -> None:
        self.calls.append(("truncation", max_length))

    def token_to_id(self, token: str) -> int | None:
        return self.pad_id

    def enable_padding(self, pad_id: int, pad_token: str) -> None:
        self.calls.append(("padding", (pad_id, pad_token)))


@pytest.mark.parametrize(("pad_id", "used"), [(1, 1), (None, 0)])
def test_pairs_are_cut_to_the_max_length_and_padded_with_pad(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pad_id: int | None, used: int
) -> None:
    made = _FakeTokenizerFile(pad_id)
    opened: list[str] = []

    def from_file(path: str) -> _FakeTokenizerFile:
        opened.append(path)
        return made

    monkeypatch.setitem(
        sys.modules, "tokenizers", types.SimpleNamespace(Tokenizer=types.SimpleNamespace(from_file=from_file))
    )
    tokenizer: object = _tokenizer(tmp_path / "tokenizer.json", 128)
    assert tokenizer is made
    assert opened == [str(tmp_path / "tokenizer.json")]
    assert made.calls == [("truncation", 128), ("padding", (used, "[PAD]"))]


# --- settings and the fallback ------------------------------------------------------------------------------------


def test_a_config_that_is_not_a_mapping_turns_the_model_off_with_one_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    listed = tmp_path / "matcher.yaml"
    listed.write_text("- repo\n- revision\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="app.entities"):
        settings = load_matcher_settings(listed, env={})
    assert settings == MatcherSettings()
    assert not settings.pinned
    assert [r.getMessage() for r in caplog.records] == [
        "matcher.yaml is not usable (ValueError); the matcher model is off"
    ]


class _BrokenFuzzy(FuzzyMatchStage):
    def run(self, inp: MatchInput, ctx: StageContext) -> MatchResult:
        raise RuntimeError("made-up bug in the rules")


def test_when_fuzzy_matching_fails_too_the_fallback_keeps_every_name_apart() -> None:
    stage = ModelMatchStage(settings=_settings(use="fuzzy"), baseline=_BrokenFuzzy())
    inp = MatchInput(
        mentions=[
            ProductMention(raw_name="Sony WH-1000XM5", is_product=True),
            ProductMention(raw_name="XM5", is_product=True),
        ]
    )
    result = stage.fallback(inp, CTX, TimeoutError())
    assert sorted(result.alias_map) == ["Sony WH-1000XM5", "XM5"]
    assert len(set(result.alias_map.values())) == 2  # nothing merged, nothing guessed
    assert result.method == "fuzzy"
