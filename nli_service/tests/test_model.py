"""The service's model (US-22, D-93): the pinned files only, both sha256 checked, onnxruntime with its memory arena and
memory pattern off, the reference pairs read before first use, and three probabilities per pair in sub-batches. Fakes
stand at the library edge (huggingface_hub, onnxruntime, tokenizers); the real model is measured by
backend/evals/citation/service.py."""

from __future__ import annotations

import hashlib
import math
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import numpy as np
import pytest

import model
from model import ModelUnavailable, Pinned, Scorer, load_pinned, load_scorer, softmax

LOGITS = [0.0, 2.0, 0.0]  # entailment exp(2) / (exp(2) + 2) = 0.786986


def entail(logits: list[float]) -> float:
    return softmax(logits)[1]


class Session:
    """onnxruntime's InferenceSession: the same logits for every pair; records each batch's size."""

    def __init__(self, logits: list[float] = LOGITS, inputs: tuple[str, ...] = ("input_ids", "attention_mask")) -> None:
        self.logits = logits
        self.inputs = inputs
        self.batches: list[int] = []
        self.fed: list[set[str]] = []

    def get_inputs(self) -> list[Any]:
        return [SimpleNamespace(name=n) for n in self.inputs]

    def run(self, _: Any, feed: dict[str, Any]) -> list[Any]:
        n = len(next(iter(feed.values())))
        self.batches.append(n)
        self.fed.append(set(feed))
        return [np.array([self.logits] * n)]


class Tokenizer:
    def encode_batch(self, pairs: list[Any]) -> list[Any]:
        return [SimpleNamespace(ids=[1, 2], attention_mask=[1, 1], type_ids=[0, 0]) for _ in pairs]


def pinned(tmp_path: Path, **changes: Any) -> tuple[Pinned, dict[str, Path]]:
    files = {"onnx/model_O4.onnx": b"made-up model bytes", "tokenizer.json": b"{}"}
    paths: dict[str, Path] = {}
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        paths[name] = path
    values: dict[str, Any] = {
        **load_pinned().model_dump(),
        "model_sha256": hashlib.sha256(files["onnx/model_O4.onnx"]).hexdigest(),
        "tokenizer_sha256": hashlib.sha256(files["tokenizer.json"]).hexdigest(),
        "reference": [{"premise": "p", "hypothesis": "h", "entailment": round(entail(LOGITS), 6)}],
    }
    return Pinned.model_validate({**values, **changes}), paths


def local(paths: dict[str, Path], asked: list[dict[str, Any]] | None = None) -> Any:
    def download(**kwargs: Any) -> str:
        if asked is not None:
            asked.append(kwargs)
        return str(paths[kwargs["filename"]])

    return download


def test_the_model_file_is_read_with_its_exact_revision_and_no_token(tmp_path: Path) -> None:
    settings, paths = pinned(tmp_path)
    asked: list[dict[str, Any]] = []
    session = Session()
    scorer = load_scorer(
        tmp_path,
        settings,
        download=local(paths, asked),
        open_session=lambda _: session,
        open_tokenizer=lambda *_: Tokenizer(),
    )
    assert isinstance(scorer, Scorer)
    assert {a["revision"] for a in asked} == {settings.revision}
    assert {a["filename"] for a in asked} == {"onnx/model_O4.onnx", "tokenizer.json"}
    assert all(a["token"] is False and a["local_files_only"] is True for a in asked)
    assert session.batches == [1]  # the reference pair, read before first use


def test_a_file_not_yet_in_the_cache_is_downloaded_once(tmp_path: Path) -> None:
    settings, paths = pinned(tmp_path)
    asked: list[bool] = []

    def download(**kwargs: Any) -> str:
        asked.append(kwargs["local_files_only"])
        if kwargs["local_files_only"]:
            raise FileNotFoundError("not cached")
        return str(paths[kwargs["filename"]])

    load_scorer(
        tmp_path, settings, download=download, open_session=lambda _: Session(), open_tokenizer=lambda *_: Tokenizer()
    )
    assert asked == [True, False, True, False]


def test_a_failed_download_is_unavailable(tmp_path: Path) -> None:
    settings, _ = pinned(tmp_path)

    def down(**_: Any) -> str:
        raise ConnectionError("no network")

    with pytest.raises(ModelUnavailable, match=r"the download failed \(ConnectionError\)"):
        load_scorer(tmp_path, settings, download=down)


@pytest.mark.parametrize("which", ["model_sha256", "tokenizer_sha256"])
def test_a_file_whose_sha256_differs_is_never_used(tmp_path: Path, which: str) -> None:
    settings, paths = pinned(tmp_path, **{which: "0" * 64})
    with pytest.raises(ModelUnavailable, match="sha256 differs"):
        load_scorer(tmp_path, settings, download=local(paths), open_session=lambda _: Session())


def test_a_model_that_cannot_open_is_unavailable(tmp_path: Path) -> None:
    settings, paths = pinned(tmp_path)

    def broken(_: Path) -> Any:
        raise RuntimeError("bad file")

    with pytest.raises(ModelUnavailable, match=r"could not be loaded \(RuntimeError\)"):
        load_scorer(
            tmp_path, settings, download=local(paths), open_session=broken, open_tokenizer=lambda *_: Tokenizer()
        )


def test_a_machine_whose_probabilities_differ_from_the_full_models_never_uses_it(tmp_path: Path) -> None:
    settings, paths = pinned(tmp_path)
    with pytest.raises(ModelUnavailable, match="differ from the full model's"):
        load_scorer(
            tmp_path,
            settings,
            download=local(paths),
            open_session=lambda _: Session([0.0, -3.0, 0.0]),
            open_tokenizer=lambda *_: Tokenizer(),
        )


def test_logits_of_the_wrong_shape_are_unavailable(tmp_path: Path) -> None:
    settings, paths = pinned(tmp_path)
    with pytest.raises(ModelUnavailable, match="logits of shape"):
        load_scorer(
            tmp_path,
            settings,
            download=local(paths),
            open_session=lambda _: Session([0.0, 1.0]),
            open_tokenizer=lambda *_: Tokenizer(),
        )


def test_a_tokenizer_that_fails_on_the_reference_pairs_is_unavailable(tmp_path: Path) -> None:
    settings, paths = pinned(tmp_path)

    class Broken:
        def encode_batch(self, _: Any) -> Any:
            raise ValueError("bad text")

    with pytest.raises(ModelUnavailable, match=r"could not read the reference pairs \(ValueError\)"):
        load_scorer(
            tmp_path,
            settings,
            download=local(paths),
            open_session=lambda _: Session(),
            open_tokenizer=lambda *_: Broken(),
        )


class Lengths:
    """A tokenizer whose pairs have the token lengths their premise names ("p12": 12 tokens), padded per batch."""

    def encode_batch(self, pairs: list[Any]) -> list[Any]:
        sizes = [int(p[0][1:]) for p in pairs]
        longest = max(sizes)
        return [
            SimpleNamespace(ids=[1] * longest, attention_mask=[1] * n + [0] * (longest - n), type_ids=[0] * longest)
            for n in sizes
        ]


def test_short_pairs_share_model_calls_of_at_most_512_tokens_and_give_three_probabilities_each(tmp_path: Path) -> None:
    settings, _ = pinned(tmp_path)
    session = Session(inputs=("input_ids", "attention_mask", "token_type_ids"))
    found = Scorer(session, Lengths(), settings).probabilities([("p60", "h")] * 64)
    assert session.batches == [8] * 8  # 8 x 60 = 480 tokens a call: one 512-token pair's worth
    assert session.fed[0] == {"input_ids", "attention_mask", "token_type_ids"}
    assert len(found) == 64 and all(len(row) == 3 for row in found)
    assert math.isclose(sum(found[0]), 1.0) and math.isclose(found[0][1], entail(LOGITS))


def test_long_pairs_go_alone_and_similar_lengths_together_in_the_order_given(tmp_path: Path) -> None:
    settings, _ = pinned(tmp_path)

    class Marked(Session):
        def run(self, _: Any, feed: dict[str, Any]) -> list[Any]:
            self.batches.append(len(feed["input_ids"]))
            self.fed.append(set(feed))
            return [np.array([[0.0, float(sum(mask)), 0.0] for mask in feed["attention_mask"]])]

    session = Marked()
    pairs = [("p512", "h"), ("p10", "h"), ("p512", "h"), ("p200", "h"), ("p10", "h"), ("p300", "h")]
    found = Scorer(session, Lengths(), settings).probabilities(pairs)
    assert session.batches == [2, 1, 1, 1, 1]  # the two of 10 (3 x 200 is over 512), then each alone
    tokens = [round(math.log(row[1] / row[0])) for row in found]  # each row's logit was its own length
    assert tokens == [512, 10, 512, 200, 10, 300]


def test_no_pairs_make_no_model_call(tmp_path: Path) -> None:
    settings, _ = pinned(tmp_path)
    session = Session()
    assert Scorer(session, Lengths(), settings).probabilities([]) == []
    assert session.batches == []


def test_softmax_is_stable_for_large_logits() -> None:
    assert softmax([1000.0, 1000.0]) == [0.5, 0.5]


def test_the_pinned_file_reads_as_an_exact_revision() -> None:
    found = load_pinned()
    assert len(found.revision) == 40 and found.model_file == "onnx/model_O4.onnx"


def test_the_session_has_onnxruntimes_memory_arena_and_pattern_off(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[Any] = []

    class Options:
        pass

    def session(path: str, sess_options: Any, providers: list[str]) -> Any:
        made.append((path, sess_options, providers))
        return Session()

    fake = ModuleType("onnxruntime")
    fake.SessionOptions = Options  # type: ignore[attr-defined]
    fake.InferenceSession = session  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    model.onnx_session(Path("m.onnx"))
    ((path, options, providers),) = made
    assert path == "m.onnx" and providers == ["CPUExecutionProvider"]
    assert options.enable_cpu_mem_arena is False and options.enable_mem_pattern is False
    assert (options.intra_op_num_threads, options.inter_op_num_threads) == (1, 1)
    assert options.log_severity_level == 3


@pytest.mark.parametrize("pad", [7, None])
def test_the_tokenizer_cuts_each_pair_to_the_models_length_and_pads_the_batch(
    monkeypatch: pytest.MonkeyPatch, pad: int | None
) -> None:
    calls: list[tuple[str, Any]] = []

    class Tok:
        @classmethod
        def from_file(cls, path: str) -> Tok:
            calls.append(("file", path))
            return cls()

        def enable_truncation(self, max_length: int) -> None:
            calls.append(("truncate", max_length))

        def token_to_id(self, token: str) -> int | None:
            return pad

        def enable_padding(self, pad_id: int, pad_token: str) -> None:
            calls.append(("pad", (pad_id, pad_token)))

    fake = ModuleType("tokenizers")
    fake.Tokenizer = Tok  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tokenizers", fake)
    model.pair_tokenizer(Path("t.json"), 512)
    assert calls == [("file", "t.json"), ("truncate", 512), ("pad", (pad if pad is not None else 0, "[PAD]"))]


def test_the_download_goes_through_huggingface_hub(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[dict[str, Any]] = []
    fake = ModuleType("huggingface_hub")
    fake.hf_hub_download = lambda **kw: asked.append(kw) or "/cache/file"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)
    assert model._hf_download(repo_id="r", filename="f", token=False) == "/cache/file"
    assert asked == [{"repo_id": "r", "filename": "f", "token": False}]


def test_the_build_step_fetches_both_pinned_files_into_the_cache(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings, paths = pinned(tmp_path)
    asked: list[dict[str, Any]] = []

    def download(**kwargs: Any) -> str:
        asked.append(kwargs)
        return str(paths[kwargs["filename"]])

    real = model.load_pinned
    try:
        model.load_pinned = lambda path=model.CONFIG_PATH: settings  # type: ignore[assignment]
        assert model.main({"NLI_CACHE_DIR": str(tmp_path)}, download=download) == 0
    finally:
        model.load_pinned = real  # type: ignore[assignment]
    assert {a["cache_dir"] for a in asked} == {str(tmp_path)}
    assert str(tmp_path) in capsys.readouterr().out


def test_the_build_step_fails_when_a_file_is_not_the_pinned_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, paths = pinned(tmp_path)  # these files' sha256 are not model.yaml's
    assert model.main({"NLI_CACHE_DIR": str(tmp_path)}, download=local(paths)) == 1
    assert "sha256 differs" in capsys.readouterr().err


def test_the_cache_is_beside_the_service_unless_nli_cache_dir_says(tmp_path: Path) -> None:
    assert model.cache_dir_from({}) == model.DEFAULT_CACHE
    assert model.DEFAULT_CACHE.parent == Path(model.__file__).resolve().parent
    assert model.cache_dir_from({"NLI_CACHE_DIR": f" {tmp_path} "}) == tmp_path


def test_run_as_a_script_it_exits_with_the_build_steps_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy

    def down(**_: Any) -> str:
        raise ConnectionError("no network")

    fake = ModuleType("huggingface_hub")
    fake.hf_hub_download = down  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(model.__file__, run_name="__main__")
    assert stopped.value.code == 1
