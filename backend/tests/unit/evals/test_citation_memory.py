"""P-49's memory check for the citation model (S5-4b DECIDED 9): the largest recorded batch, each measuring process's
job and answer, and the child process that holds only the model. The model, its tokenizer, onnxruntime and the child
process are fakes; nothing is downloaded or measured for real. Made-up text only."""

from __future__ import annotations

import importlib
import json
import math
import re
import runpy
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar

import pytest

from app.explain.check import hypothesis
from app.explain.facts import ProductFacts, facts_for
from app.explain.nli import sha256_of
from app.explain.nli_settings import NliSettings, load_nli_settings
from app.explain.parsing import Draft
from evals.citation import memory
from evals.citation import run as citation_run
from tests.unit.explain.build import NOVA, claim, nova

CHILD_MODULE = "evals.citation.memory_child"


SHORT = "Its battery lasted a full working day."  # 7 words: one chunk of 8
LONG = " ".join(f"word{i}" for i in range(19)) + "."  # 19 words: chunks of 8, 8 and 3
SENTENCE = "The weight of the Nova Book 14 was fine."


def _facts() -> ProductFacts:
    return facts_for(nova(), [claim(NOVA, "battery_life", quote=SHORT)])


class _Counter:
    """A tokenizer that counts words: each word's offsets."""

    def __init__(self) -> None:
        self.read: list[str] = []

    def encode(self, text: str, add_special_tokens: bool = True) -> SimpleNamespace:
        assert add_special_tokens is False
        self.read.append(text)
        return SimpleNamespace(offsets=[(m.start(), m.end()) for m in re.finditer(r"\S+", text)])


def _settings(**changes: Any) -> NliSettings:
    return NliSettings.model_validate({**load_nli_settings(env={}).model_dump(), **changes})


def _pinned(tmp_path: Path) -> tuple[Path, Path]:
    model, tokenizer = tmp_path / "model.onnx", tmp_path / "tokenizer.json"
    model.write_bytes(b"made-up model bytes")
    tokenizer.write_text("{}", encoding="utf-8")
    return model, tokenizer


# --- the largest batch ------------------------------------------------------------------------------------------------


def _batches() -> list[tuple[str, ProductFacts, list[Draft]]]:
    facts = _facts()
    one = [Draft("battery_life", SHORT, ("clm_a",), (SHORT,))]
    two = [*one, Draft("weight", SENTENCE, ("clm_b", "clm_c"), (LONG, SHORT))]
    return [("run_a", facts, one), ("run_b", facts, two), ("run_c", facts, one)]


def test_the_largest_batch_is_the_recorded_product_with_the_most_pairs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter = _Counter()
    monkeypatch.setattr(memory, "load_nli_settings", lambda env: _settings(premise_tokens=8, premise_overlap=0))
    monkeypatch.setattr(memory, "pinned_files", lambda settings: _pinned(tmp_path))
    monkeypatch.setattr(memory, "pair_tokenizer", lambda path, max_length: counter)
    monkeypatch.setattr(memory, "evidence_batches", _batches)

    about, pairs = memory.largest_batch()
    assert about == {"run": "run_b", "product_id": _facts().product_id, "sentences": 2, "pairs": 5}
    assert pairs == [
        (SHORT, hypothesis(SHORT, _facts(), "battery_life")),
        ("word0 word1 word2 word3 word4 word5 word6 word7", hypothesis(SENTENCE, _facts(), "weight")),
        ("word8 word9 word10 word11 word12 word13 word14 word15", hypothesis(SENTENCE, _facts(), "weight")),
        ("word16 word17 word18.", hypothesis(SENTENCE, _facts(), "weight")),
        (SHORT, hypothesis(SENTENCE, _facts(), "weight")),
    ]


def test_with_no_recorded_batch_there_is_nothing_to_measure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(memory, "pinned_files", lambda settings: _pinned(tmp_path))
    monkeypatch.setattr(memory, "pair_tokenizer", lambda path, max_length: _Counter())
    monkeypatch.setattr(memory, "evidence_batches", list)
    with pytest.raises(SystemExit, match="gave no batch to check"):
        memory.largest_batch()


# --- one measuring process --------------------------------------------------------------------------------------------


def test_each_measurement_is_a_fresh_child_given_the_pinned_files_and_the_pairs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, tokenizer = _pinned(tmp_path)
    settings = _settings(model_sha256=sha256_of(model))
    jobs: list[dict[str, Any]] = []
    commands: list[list[str]] = []

    def child(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert kwargs == {"capture_output": True, "text": True, "check": True, "timeout": 600}
        commands.append(command)
        jobs.append(json.loads(Path(command[2]).read_text(encoding="utf-8")))
        answer = {"lean": jobs[-1]["lean"], "memory": {"start_peak_mb": 20.0}, "probabilities": [0.25]}
        return subprocess.CompletedProcess(command, 0, stdout=f"a warning first\n{json.dumps(answer)}\n")

    monkeypatch.setattr(memory, "load_nli_settings", lambda env: settings)
    monkeypatch.setattr(memory, "pinned_files", lambda s: (model, tokenizer))
    monkeypatch.setattr(subprocess, "run", child)

    got = memory.measure([("A premise.", "A hypothesis.")], lean=True)
    assert got == {"lean": True, "memory": {"start_peak_mb": 20.0}, "probabilities": [0.25]}
    assert commands[0][:2] == [sys.executable, str(memory.CHILD)]
    assert jobs == [
        {
            "model": str(model),
            "tokenizer": str(tokenizer),
            "max_length": settings.max_length,
            "entailment_index": settings.entailment_index,
            "pairs": [["A premise.", "A hypothesis."]],
            "lean": True,
        }
    ]
    assert not Path(commands[0][2]).exists()  # the job's folder is gone once the child has answered


def test_a_cached_model_that_is_not_the_pinned_one_is_never_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[Any] = []
    monkeypatch.setattr(memory, "load_nli_settings", lambda env: _settings(model_sha256="0" * 64))
    monkeypatch.setattr(memory, "pinned_files", lambda s: _pinned(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a))
    with pytest.raises(SystemExit, match="not the pinned one"):
        memory.measure([("p", "h")], lean=False)
    assert ran == []


# --- the record -------------------------------------------------------------------------------------------------------


def _measured(peaks: tuple[float, float], probabilities: tuple[list[float], list[float]]) -> Any:
    def measure(pairs: list[tuple[str, str]], lean: bool) -> dict[str, Any]:
        peak = peaks[lean]
        steps = {"start_peak_mb": 30.0, "start_now_mb": 30.0, "scored_peak_mb": peak, "scored_now_mb": peak - 50}
        return {"lean": lean, "memory": steps, "probabilities": probabilities[lean]}

    return measure


@pytest.mark.parametrize(
    ("peaks", "probabilities", "fits", "same"),
    [
        ((520.0, 440.0), ([0.9, 0.1], [0.9 + 5e-7, 0.1]), True, True),
        ((520.0, 450.5), ([0.9, 0.1], [0.9, 0.11]), False, False),
    ],
)
def test_the_record_compares_each_process_peak_with_the_limit_and_their_probabilities(
    monkeypatch: pytest.MonkeyPatch,
    peaks: tuple[float, float],
    probabilities: tuple[list[float], list[float]],
    fits: bool,
    same: bool,
) -> None:
    import onnxruntime

    batch = {"run": "run_b", "product_id": "prd_made_up", "sentences": 2, "pairs": 2}
    monkeypatch.setattr(memory, "largest_batch", lambda: (batch, [("p", "h"), ("q", "h")]))
    monkeypatch.setattr(memory, "measure", _measured(peaks, probabilities))
    record = memory.run()
    assert record["batch"] == batch
    assert record["peak_mb"] == {"default": peaks[0], "lean": peaks[1]}
    assert (record["limit_mb"], record["lean_fits"], record["same_probabilities"]) == (450.0, fits, same)
    assert record["default"]["scored_peak_mb"] == peaks[0] and record["lean"]["scored_peak_mb"] == peaks[1]
    assert record["machine"]["onnxruntime"] == onnxruntime.__version__
    settings = load_nli_settings(env={})
    assert record["model"] == {"repo": settings.repo, "revision": settings.revision, "file": settings.model_file}


def test_the_record_is_written_and_summed_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    record = {
        "batch": {"pairs": 2},
        "peak_mb": {"default": 500.0, "lean": 400.0},
        "limit_mb": 450.0,
        "lean_fits": True,
        "same_probabilities": True,
        "machine": {"processor": "made-up"},
    }
    out = tmp_path / "results" / "citation-memory.json"
    monkeypatch.setattr(memory, "MEMORY_OUT", out)
    monkeypatch.setattr(memory, "run", lambda: record)
    assert memory.main() == 0
    assert json.loads(out.read_text(encoding="utf-8")) == record
    printed = capsys.readouterr().out
    assert json.loads(printed.split("Written:")[0]) == {k: v for k, v in record.items() if k != "machine"}
    assert f"Written: {out.as_posix()}" in printed


def test_run_as_a_script_it_stops_plainly_when_there_is_no_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The script's own run, its imports read afresh: the patched pieces are the ones it imports."""
    monkeypatch.setattr("app.explain.nli.pinned_files", lambda settings: _pinned(tmp_path))
    monkeypatch.setattr("app.explain.nli.pair_tokenizer", lambda path, max_length: _Counter())
    monkeypatch.setattr(citation_run, "evidence_batches", list)
    monkeypatch.setattr(sys, "argv", ["evals.citation.memory"])
    monkeypatch.delitem(sys.modules, "evals.citation.memory", raising=False)
    with pytest.raises(SystemExit, match="gave no batch to check"):
        runpy.run_module("evals.citation.memory", run_name="__main__")


# --- the child process ------------------------------------------------------------------------------------------------


class _Options:
    def __init__(self) -> None:
        self.log_severity_level = 0
        self.enable_cpu_mem_arena = True
        self.enable_mem_pattern = True


class _Runtime:
    """onnxruntime: a session whose logits are 0, 2, 0 for each pair."""

    def __init__(self) -> None:
        self.sessions: list[dict[str, Any]] = []
        self.SessionOptions = _Options

    def InferenceSession(self, path: str, sess_options: _Options, providers: list[str]) -> Any:
        made: dict[str, Any] = {"path": path, "options": sess_options, "providers": providers, "feeds": []}
        self.sessions.append(made)

        def run(_outputs: Any, feed: dict[str, Any]) -> list[Any]:
            made["feeds"].append(feed)
            return [[[0.0, 2.0, 0.0] for _ in range(len(feed["input_ids"]))]]

        return SimpleNamespace(
            get_inputs=lambda: [SimpleNamespace(name="input_ids"), SimpleNamespace(name="token_type_ids")], run=run
        )


class _Tokenizer:
    made: ClassVar[list[_Tokenizer]] = []

    def __init__(self, path: str, pad: int | None) -> None:
        self.path = path
        self.pad = pad
        self.settings: dict[str, Any] = {}

    @classmethod
    def from_file(cls, path: str) -> _Tokenizer:
        made = cls(path, cls.pad_id)
        cls.made.append(made)
        return made

    pad_id: ClassVar[int | None] = 0

    def enable_truncation(self, max_length: int) -> None:
        self.settings["max_length"] = max_length

    def token_to_id(self, token: str) -> int | None:
        assert token == "[PAD]"
        return self.pad

    def enable_padding(self, pad_id: int, pad_token: str) -> None:
        self.settings["padding"] = (pad_id, pad_token)

    def encode_batch(self, pairs: Sequence[tuple[str, str]]) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(ids=[1, len(p), len(h)], attention_mask=[1, 1, 1], type_ids=[0, 0, 1]) for p, h in pairs
        ]


def _child_modules(monkeypatch: pytest.MonkeyPatch, pad: int | None) -> _Runtime:
    runtime = _Runtime()
    onnx = ModuleType("onnxruntime")
    onnx.SessionOptions = runtime.SessionOptions  # type: ignore[attr-defined]
    onnx.InferenceSession = runtime.InferenceSession  # type: ignore[attr-defined]
    tokenizers = ModuleType("tokenizers")
    tokenizers.Tokenizer = _Tokenizer  # type: ignore[attr-defined]
    monkeypatch.setattr(_Tokenizer, "made", [])
    monkeypatch.setattr(_Tokenizer, "pad_id", pad)
    monkeypatch.setitem(sys.modules, "onnxruntime", onnx)
    monkeypatch.setitem(sys.modules, "tokenizers", tokenizers)
    readings = iter([(10, 5), (300, 200), (420, 250)])
    monkeypatch.setattr("evals.memory_probe.memory_bytes", lambda: tuple(x * 1024 * 1024 for x in next(readings)))
    monkeypatch.setattr(sys, "path", list(sys.path))  # the child puts backend/ first on its path
    return runtime


def _job(tmp_path: Path, lean: bool) -> Path:
    job = {
        "model": "made-up/model.onnx",
        "tokenizer": "made-up/tokenizer.json",
        "max_length": 256,
        "entailment_index": 1,
        "pairs": [["A premise.", "A hypothesis."], ["Another premise here.", "Its hypothesis."]],
        "lean": lean,
    }
    path = tmp_path / "job.json"
    path.write_text(json.dumps(job), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _no_child_left_behind() -> Iterator[None]:
    """The child binds faked readers when imported: it never stays imported after a test."""
    yield
    sys.modules.pop(CHILD_MODULE, None)


def _child() -> ModuleType:
    sys.modules.pop(CHILD_MODULE, None)
    return importlib.import_module(CHILD_MODULE)


ENTAILMENT = math.exp(2) / (math.exp(2) + 2)


@pytest.mark.parametrize(("lean", "pad"), [(True, 7), (False, None)])
def test_the_child_holds_only_the_model_and_prints_its_memory_and_probabilities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], lean: bool, pad: int | None
) -> None:
    runtime = _child_modules(monkeypatch, pad)
    monkeypatch.delitem(sys.modules, CHILD_MODULE, raising=False)
    _child().main(str(_job(tmp_path, lean)))

    answer = json.loads(capsys.readouterr().out)
    assert answer["lean"] is lean
    assert answer["memory"] == {
        "start_peak_mb": 10.0,
        "start_now_mb": 5.0,
        "loaded_peak_mb": 300.0,
        "loaded_now_mb": 200.0,
        "scored_peak_mb": 420.0,
        "scored_now_mb": 250.0,
    }
    assert answer["probabilities"] == pytest.approx([ENTAILMENT, ENTAILMENT])
    (session,) = runtime.sessions
    assert (session["path"], session["providers"]) == ("made-up/model.onnx", ["CPUExecutionProvider"])
    options = session["options"]
    assert (options.enable_cpu_mem_arena, options.enable_mem_pattern) == (not lean, not lean)
    assert options.log_severity_level == 3
    (feed,) = session["feeds"]
    assert sorted(feed) == ["input_ids", "token_type_ids"]  # only the inputs the model has
    assert feed["input_ids"].tolist() == [[1, 10, 13], [1, 21, 15]]
    (tokenizer,) = _Tokenizer.made
    assert tokenizer.settings == {"max_length": 256, "padding": (0 if pad is None else pad, "[PAD]")}


def test_run_as_a_script_the_child_reads_the_job_named_on_its_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _child_modules(monkeypatch, 0)
    monkeypatch.setattr(sys, "argv", ["memory_child.py", str(_job(tmp_path, True))])
    runpy.run_path(str(memory.CHILD), run_name="__main__")
    answer = json.loads(capsys.readouterr().out)
    assert answer["lean"] is True and answer["probabilities"] == pytest.approx([ENTAILMENT, ENTAILMENT])
    assert sys.path[0] == str(Path(memory.CHILD).resolve().parents[2])
