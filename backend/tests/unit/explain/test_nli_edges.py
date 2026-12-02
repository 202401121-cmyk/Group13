"""The NLI model's failures (US-22, build rule 9): a model file that won't open, a scorer that fails on the reference
pairs, a load that raises something unexpected, and no thread to load in. Each is NliUnavailable with its error type
only, never a stuck "loading". Fakes only: nothing is downloaded and no model is opened.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.explain import nli
from app.explain.nli import NliHolder, NliUnavailable, check_against, load_nli
from app.explain.nli_settings import ReferencePair

from .test_nli import _download, _files, _pinned, _settings, _Tokenizer

REFERENCE = [ReferencePair(premise="a b", hypothesis="a", entailment=0.9)]


def test_a_model_file_that_will_not_open_is_unavailable(tmp_path: Path) -> None:
    model, tokenizer = _files(tmp_path)

    def broken(_path: Path) -> Any:
        raise RuntimeError("a made-up runtime error with a path C:/secret")

    with pytest.raises(NliUnavailable) as caught:
        load_nli(
            _pinned(model, tokenizer),
            tmp_path,
            download=_download(model, tokenizer, []),
            open_session=broken,
            open_tokenizer=lambda _path, _length: _Tokenizer(),
        )
    assert caught.value.reason == "the model could not be loaded (RuntimeError)"


class _Raises:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def entailment(self, pairs: Any) -> list[float]:
        raise self.error

    def premises(self, quote: str) -> list[str]:
        return [quote]


def test_a_scorer_that_cannot_read_the_reference_pairs_is_unavailable() -> None:
    with pytest.raises(NliUnavailable) as caught:
        check_against(_Raises(ValueError("made-up shape error")), REFERENCE, 0.05)
    assert caught.value.reason == "the model could not read the reference pairs (ValueError)"


def test_a_scorer_that_is_itself_unavailable_keeps_its_own_reason() -> None:
    own = NliUnavailable("scoring took longer than 0.1 s")
    with pytest.raises(NliUnavailable) as caught:
        check_against(_Raises(own), REFERENCE, 0.05)
    assert caught.value is own


def test_a_load_that_raises_anything_else_is_a_failed_load_with_its_type() -> None:
    def load(_: Any) -> Any:
        raise KeyError("made-up library bug")

    holder = NliHolder(_settings(), load=load, clock=lambda: 0.0)
    with pytest.raises(NliUnavailable) as caught:
        holder.get(5.0)
    assert caught.value.reason == "the model could not be loaded (KeyError)"


class _NoThread:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def start(self) -> None:
        raise RuntimeError("can't start new thread")


def test_no_thread_to_load_in_is_a_failed_load_never_a_stuck_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    loads: list[int] = []

    def load(_: Any) -> Any:
        loads.append(1)
        return None

    holder = NliHolder(_settings(), load=load, retry_after_s=600, clock=lambda: 0.0)
    monkeypatch.setattr(nli, "threading", SimpleNamespace(Thread=_NoThread, Lock=threading.Lock))
    with pytest.raises(NliUnavailable) as caught:
        holder.get(5.0)
    assert caught.value.reason == "the model could not be loaded (RuntimeError)"
    with pytest.raises(NliUnavailable, match=r"could not be loaded \(RuntimeError\)"):
        holder.get(5.0)  # remembered: no second try before retry_after_s
    assert loads == []


def test_a_step_longer_than_a_chunk_still_ends_after_the_last_token() -> None:
    """NliSettings never allows it (overlap >= 0), but chunks() itself stops at the end without a final break."""
    offsets = [(0, 1), (2, 3), (4, 5), (6, 7)]
    assert nli.chunks("a b c d", offsets, size=2, overlap=-5) == ["a b"]


# --- the real loading steps, with the libraries faked (S6-5: these ran only when a load leaked at collection) ---------


def test_the_download_hands_every_argument_to_hugging_face_and_gives_a_path_string(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[dict[str, Any]] = []

    def hf_hub_download(**kwargs: Any) -> Path:
        asked.append(kwargs)
        return tmp_path / "model_O4.onnx"

    real = sys.modules["tests.conftest"]._REAL_DOWNLOADS["app.explain.nli"]  # the session guard keeps the real one
    assert (real.__module__, real.__name__) == ("app.explain.nli", "_hf_download")
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(hf_hub_download=hf_hub_download))
    found = real(repo_id="made-up/nli", filename="onnx/model_O4.onnx", token=False)
    assert found == str(tmp_path / "model_O4.onnx")
    assert asked == [{"repo_id": "made-up/nli", "filename": "onnx/model_O4.onnx", "token": False}]


def test_the_session_runs_on_the_cpu_and_logs_errors_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    made: list[tuple[str, Any, list[str]]] = []

    class SessionOptions:
        log_severity_level = 0

    def inference_session(path: str, sess_options: Any, providers: list[str]) -> str:
        made.append((path, sess_options, providers))
        return "session"

    fake = SimpleNamespace(SessionOptions=SessionOptions, InferenceSession=inference_session)
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    opened: object = nli.onnx_session(tmp_path / "model.onnx")
    assert opened == "session"
    [(path, options, providers)] = made
    assert path == str(tmp_path / "model.onnx")
    assert options.log_severity_level == 3
    assert providers == ["CPUExecutionProvider"]


class _FakeTokenizerFile:
    """Stands in for tokenizers.Tokenizer: records what the scorer asked of it."""

    def __init__(self, pad_id: int | None) -> None:
        self.pad_id = pad_id
        self.calls: list[tuple[str, Any]] = []

    def enable_truncation(self, max_length: int) -> None:
        self.calls.append(("truncation", max_length))

    def token_to_id(self, token: str) -> int | None:
        return self.pad_id

    def enable_padding(self, pad_id: int, pad_token: str) -> None:
        self.calls.append(("padding", (pad_id, pad_token)))

    def no_truncation(self) -> None:
        self.calls.append(("no truncation", None))

    def no_padding(self) -> None:
        self.calls.append(("no padding", None))


def _fake_tokenizers(monkeypatch: pytest.MonkeyPatch, made: _FakeTokenizerFile) -> list[str]:
    opened: list[str] = []

    def from_file(path: str) -> _FakeTokenizerFile:
        opened.append(path)
        return made

    monkeypatch.setitem(sys.modules, "tokenizers", SimpleNamespace(Tokenizer=SimpleNamespace(from_file=from_file)))
    return opened


@pytest.mark.parametrize(("pad_id", "used"), [(7, 7), (None, 0)])
def test_with_a_max_length_pairs_are_cut_to_it_and_padded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pad_id: int | None, used: int
) -> None:
    made = _FakeTokenizerFile(pad_id)
    opened = _fake_tokenizers(monkeypatch, made)
    tokenizer: object = nli.pair_tokenizer(tmp_path / "tokenizer.json", 512)
    assert tokenizer is made
    assert opened == [str(tmp_path / "tokenizer.json")]
    assert made.calls == [("truncation", 512), ("padding", (used, "[PAD]"))]


def test_with_no_max_length_a_text_keeps_its_full_length(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    made = _FakeTokenizerFile(7)
    _fake_tokenizers(monkeypatch, made)
    tokenizer: object = nli.pair_tokenizer(tmp_path / "tokenizer.json", None)
    assert tokenizer is made
    assert made.calls == [("no truncation", None), ("no padding", None)]
