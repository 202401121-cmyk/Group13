"""The NLI model's failures (US-22, build rule 9): a model file that won't open, a scorer that fails on the reference
pairs, a load that raises something unexpected, and no thread to load in. Each is NliUnavailable with its error type
only, never a stuck "loading". Fakes only: nothing is downloaded and no model is opened.
"""

from __future__ import annotations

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
