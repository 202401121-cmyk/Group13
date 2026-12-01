"""US-06's hand-run memory harnesses (S5-3, P-10), run offline: the memory reader off Windows, the cost of both models,
the model file check and the returning-shopper run's command line. The models, their download and the process's memory
readings are fakes; nothing is downloaded or loaded for real."""

from __future__ import annotations

import io
import json
import runpy
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar

import pytest

from app.contracts import CriteriaInput
from app.criteria import fallback_set
from app.entities.settings import load_matcher_settings
from app.memory import MemorySettings, load_memory_settings
from app.memory.embedder import CACHE_DIR
from evals import memory_cost, memory_probe
from evals import memory_model_check as check
from evals import memory_sim as sim

COMMIT = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MB = 1024 * 1024


def _as_main(monkeypatch: pytest.MonkeyPatch, module: str, *argv: str) -> int | str | None:
    """Runs `python -m module argv...` in this process; its exit code."""
    monkeypatch.setattr(sys, "argv", [module, *argv])
    monkeypatch.delitem(sys.modules, module, raising=False)
    with pytest.raises(SystemExit) as done:
        runpy.run_module(module, run_name="__main__")
    return done.value.code


def _noting(seen: list[Any], answer: Any) -> Callable[[Any], Any]:
    """A one-argument stand-in: notes what it is given and gives `answer`."""

    def call(given: Any) -> Any:
        seen.append(given)
        return answer

    return call


@pytest.mark.parametrize("module", ["evals.memory_cost", "evals.memory_model_check", "evals.memory_sim"])
def test_each_harness_runs_as_a_script(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], module: str
) -> None:
    """Asked for its help, each answers and stops: nothing is loaded, measured or written."""
    assert _as_main(monkeypatch, module, "--help") == 0
    assert f"usage: python -m {module}" in capsys.readouterr().out


# --- the memory reader, off Windows -----------------------------------------------------------------------------------


class _Proc:
    """Path("/proc/self/statm") with made-up text, or an error."""

    answer: ClassVar[str | Exception] = ""
    asked: ClassVar[list[str]] = []

    def __init__(self, path: str) -> None:
        self.path = path

    def read_text(self, encoding: str) -> str:
        _Proc.asked.append(f"{self.path} {encoding}")
        if isinstance(_Proc.answer, Exception):
            raise _Proc.answer
        return _Proc.answer


def _off_windows(monkeypatch: pytest.MonkeyPatch, platform: str, statm: str | Exception, rss: int = 2048) -> None:
    resource = ModuleType("resource")
    resource.RUSAGE_SELF = 0  # type: ignore[attr-defined]
    resource.getrusage = lambda who: SimpleNamespace(ru_maxrss=rss)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "resource", resource)
    monkeypatch.setattr(memory_probe, "Path", _Proc)
    monkeypatch.setattr(_Proc, "answer", statm)
    monkeypatch.setattr(_Proc, "asked", [])
    monkeypatch.setattr("os.sysconf", lambda name: 4096 if name == "SC_PAGE_SIZE" else 0, raising=False)
    monkeypatch.setattr(sys, "platform", platform)


def test_on_linux_the_peak_is_the_max_resident_set_in_kib_and_now_comes_from_proc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _off_windows(monkeypatch, "linux", "9000 2500 300 1 0 700 0\n")
    assert memory_probe.memory_bytes() == (2048 * 1024, 2500 * 4096)
    assert _Proc.asked == ["/proc/self/statm ascii"]


def test_on_macos_the_max_resident_set_is_already_in_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    _off_windows(monkeypatch, "darwin", OSError("no /proc here"), rss=5_000_000)
    assert memory_probe.memory_bytes() == (5_000_000, 5_000_000)  # with no /proc, now is the peak


@pytest.mark.parametrize("statm", ["", "9000 many\n"])
def test_an_unreadable_proc_line_gives_the_peak_for_now(monkeypatch: pytest.MonkeyPatch, statm: str) -> None:
    _off_windows(monkeypatch, "linux", statm)
    assert memory_probe.memory_bytes() == (2048 * 1024, 2048 * 1024)


# --- what memory costs ------------------------------------------------------------------------------------------------


class _Embedder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[1.0, 0.0, 0.0] for _ in texts]


def _readings(monkeypatch: pytest.MonkeyPatch, module: Any) -> None:
    steps = iter(range(1, 10))

    def memory() -> tuple[int, int]:
        step = next(steps)
        return 100 * step * MB, 60 * step * MB

    monkeypatch.setattr(module, "memory_bytes", memory)


def test_the_ten_criteria_are_the_laptops_then_the_phones_as_recall_reads_them() -> None:
    laptop = fallback_set(CriteriaInput(category="laptop", category_label="Laptop")).criteria
    phone = fallback_set(CriteriaInput(category="smartphone", category_label="Smartphone")).criteria
    texts = memory_cost.ten_criteria()
    assert len(texts) == 10
    assert texts[0] == f"{laptop[0].label}: {laptop[0].definition}"
    assert texts[len(laptop) :] == [f"{c.label}: {c.definition}" for c in phone[: 10 - len(laptop)]]  # 9 + 1 (S6-18)


def test_the_peak_is_the_first_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(memory_cost, "memory_bytes", lambda: (321, 123))
    assert memory_cost.peak_bytes() == 321


def test_the_cost_loads_both_models_reads_memory_after_each_and_times_30_embeddings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import onnxruntime

    embedder = _Embedder()
    loaded: list[Any] = []
    monkeypatch.setattr(memory_cost, "load_model_scorer", loaded.append)
    monkeypatch.setattr(memory_cost, "load_embedder", _noting(loaded, embedder))
    _readings(monkeypatch, memory_cost)

    record = memory_cost.run()
    assert loaded == [load_matcher_settings(env={}), load_memory_settings(env={})]
    assert embedder.calls == [memory_cost.ten_criteria()] * 31  # a warm-up, then 30 timed
    assert {k: v for k, v in record["peak_memory"].items() if k.endswith("_mb")} == {
        "start_peak_mb": 100.0,
        "start_now_mb": 60.0,
        "with_matcher_peak_mb": 200.0,
        "with_matcher_now_mb": 120.0,
        "with_both_peak_mb": 300.0,
        "with_both_now_mb": 180.0,
        "after_embedding_peak_mb": 400.0,
        "after_embedding_now_mb": 240.0,
    }
    assert record["peak_memory"]["matcher_load_s"] >= 0.0 and record["peak_memory"]["memory_load_s"] >= 0.0
    timed = record["embed_10_criteria_ms"]
    assert timed["runs"] == 30 and 0.0 <= timed["median"] <= timed["slowest"]
    settings = load_memory_settings(env={})
    assert record["matcher"] == load_matcher_settings(env={}).revision
    assert record["memory_model"] == f"{settings.repo}@{settings.revision} {settings.model_file}"
    assert record["machine"]["onnxruntime"] == onnxruntime.__version__


def test_the_cost_record_is_written_where_asked_and_summed_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    record = {"peak_memory": {"start_peak_mb": 90.0}, "embed_10_criteria_ms": {"median": 4.5}, "matcher": "abc"}
    monkeypatch.setattr(memory_cost, "run", lambda: record)
    assert memory_cost.main(["--out-dir", str(tmp_path / "out")]) == 0
    out = tmp_path / "out" / "memory-cost.json"
    assert json.loads(out.read_text(encoding="utf-8")) == record
    printed = capsys.readouterr().out
    assert json.loads(printed.split("Written:")[0]) == {k: v for k, v in record.items() if k != "matcher"}
    assert f"Written: {out.as_posix()}" in printed


# --- the model file check ---------------------------------------------------------------------------------------------

SIZES = {
    check.FULL: 400,
    "onnx/model_qint8_avx512.onnx": 100,
    "onnx/model_quint8_avx2.onnx": 50,  # the smallest, but its vectors point elsewhere
    "onnx/model_O4.onnx": 200,
}
DRIFT = {"onnx/model_qint8_avx512.onnx": 0.001, "onnx/model_quint8_avx2.onnx": 5.0}
TEXTS = [f"Made-up criterion {i}: a plain line about it" for i in range(12)]


class _Files:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.asked: list[tuple[str, str, str]] = []
        self.embedders: dict[str, _FileEmbedder] = {}

    def download(self, repo: str, revision: str, filename: str) -> Path:
        self.asked.append((repo, revision, filename))
        path = self.root / filename.replace("/", "_")
        path.write_bytes(b"x" * SIZES[filename] if filename in SIZES else b'{"made-up": "tokenizer"}')
        return path

    def embedder(self, session: Path, tokenizer: Any, dimensions: int) -> _FileEmbedder:
        assert (tokenizer, dimensions) == ("the tokenizer", 384)
        name = session.name.replace("onnx_", "onnx/")
        self.embedders[name] = _FileEmbedder(DRIFT.get(name, 0.0))
        return self.embedders[name]


class _FileEmbedder:
    """Each text's vector from its length; `drift` moves every vector off the full model's."""

    def __init__(self, drift: float) -> None:
        self.drift = drift
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[1.0, len(t) / 10, self.drift] for t in texts]


def _check_fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Files:
    files = _Files(tmp_path)
    settings = MemorySettings(repo="sentence-transformers/all-MiniLM-L6-v2", revision=COMMIT)
    monkeypatch.setattr(check, "load_memory_settings", lambda env: settings)
    monkeypatch.setattr(check, "sentences", lambda: TEXTS)
    monkeypatch.setattr(check, "download", files.download)
    monkeypatch.setattr(check, "text_tokenizer", lambda path, max_length: "the tokenizer")
    monkeypatch.setattr(check, "onnx_session", lambda path: path)
    monkeypatch.setattr(check, "OnnxEmbedder", files.embedder)
    monkeypatch.setattr(check, "CONFIG_DIR", tmp_path / "config")
    (tmp_path / "config").mkdir()
    return files


def test_the_check_picks_the_smallest_file_whose_vectors_match_the_full_models_and_writes_the_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = _check_fakes(tmp_path, monkeypatch)
    record = check.run(write_reference=True)

    assert [f for _, _, f in files.asked] == ["tokenizer.json", *SIZES]
    assert record["chosen_here"] == "onnx/model_qint8_avx512.onnx"
    rows = record["files"]
    assert {name: row["bytes"] for name, row in rows.items()} == SIZES
    assert rows[check.FULL]["cosine_min"] == 1.0 and rows[check.FULL]["under_min"] == 0
    assert rows["onnx/model_qint8_avx512.onnx"]["cosine_min"] >= 0.99
    assert rows["onnx/model_quint8_avx2.onnx"]["under_min"] == 12
    assert rows["onnx/model_quint8_avx2.onnx"]["cosine_p1"] == rows["onnx/model_quint8_avx2.onnx"]["cosine_min"]
    assert record["sentences"] == 12 and record["min_cosine"] == 0.99
    assert all(e.calls == [TEXTS[:8], TEXTS] for e in files.embedders.values())  # a warm-up, then every sentence

    written = json.loads((tmp_path / "config" / "memory_reference.json").read_text(encoding="utf-8"))
    assert (written["repo"], written["revision"], written["model_file"]) == (
        "sentence-transformers/all-MiniLM-L6-v2",
        COMMIT,
        check.FULL,
    )
    assert written["sentences"] == [
        {"text": TEXTS[i], "vector": [1.0, round(len(TEXTS[i]) / 10, 7), 0.0]} for i in (0, 2, 4, 6, 8, 10)
    ]


def test_the_check_writes_no_reference_unless_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _check_fakes(tmp_path, monkeypatch)
    assert check.run()["chosen_here"] == "onnx/model_qint8_avx512.onnx"
    assert list((tmp_path / "config").iterdir()) == []


@pytest.mark.parametrize(
    "settings", [MemorySettings(repo="", revision=COMMIT), MemorySettings(repo="r", revision="main")]
)
def test_the_check_needs_a_repo_and_an_exact_revision(
    monkeypatch: pytest.MonkeyPatch, settings: MemorySettings
) -> None:
    monkeypatch.setattr(check, "load_memory_settings", lambda env: settings)
    with pytest.raises(SystemExit, match="needs repo and an exact revision"):
        check.run()


def test_asking_for_more_sentences_than_the_criteria_give_is_refused() -> None:
    with pytest.raises(ValueError, match=r"distinct sentences, not 100000"):
        check.sentences(100_000)


def test_the_reference_file_keeps_one_sentence_to_a_block_and_is_json() -> None:
    reference = {
        "about": "made-up",
        "sentences": [{"text": "a: b", "vector": [0.5, 0.25]}, {"text": "c", "vector": [1]}],
    }
    text = check.reference_json(reference)
    assert json.loads(text) == reference
    assert text.splitlines() == [
        "{",
        '  "about": "made-up",',
        '  "sentences": [',
        '    {"text": "a: b",',
        '     "vector": [0.5, 0.25]},',
        '    {"text": "c",',
        '     "vector": [1]}',
        "  ]",
        "}",
    ]


def test_the_model_download_is_the_public_file_at_the_pinned_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import huggingface_hub

    asked: list[dict[str, Any]] = []

    def fake(**kwargs: Any) -> str:
        asked.append(kwargs)
        return str(tmp_path / "m.onnx")

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake)
    assert check.download("org/model", COMMIT, "onnx/model.onnx") == tmp_path / "m.onnx"
    assert asked == [
        {
            "repo_id": "org/model",
            "filename": "onnx/model.onnx",
            "revision": COMMIT,
            "cache_dir": str(CACHE_DIR),
            "token": False,
        }
    ]


def _check_record(avx512: bool) -> dict[str, Any]:
    return {
        "machine": {"avx512f": avx512},
        "chosen_here": "onnx/model_O4.onnx",
        "files": {"onnx/model_O4.onnx": {"bytes": 2000, "cosine_min": 0.995, "ms_per_sentence": 0.5}},
    }


@pytest.mark.parametrize(("avx512", "isa", "argv"), [(True, "avx512", ["--write-reference"]), (False, "avx2", [])])
def test_the_checks_record_is_named_for_the_machines_instruction_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    avx512: bool,
    isa: str,
    argv: list[str],
) -> None:
    asked: list[bool] = []
    monkeypatch.setattr(check, "run", _noting(asked, _check_record(avx512)))
    assert check.main([*argv, "--out-dir", str(tmp_path)]) == 0
    out = tmp_path / f"memory-model-check-{isa}.json"
    assert json.loads(out.read_text(encoding="utf-8")) == _check_record(avx512)
    assert asked == [bool(argv)]
    printed = capsys.readouterr().out.splitlines()
    assert printed[0].split() == [
        "onnx/model_O4.onnx",
        "2,000",
        "bytes",
        "min",
        "cos",
        "0.995000",
        "0.50",
        "ms/sentence",
    ]
    assert printed[1:] == [f"chosen on this machine ({isa}): onnx/model_O4.onnx", f"Written: {out.as_posix()}"]


# --- the returning shoppers' run --------------------------------------------------------------------------------------


def test_the_ready_holder_starts_nothing_and_hands_over_its_embedder() -> None:
    embedder = sim.WordEmbedder()
    ready = sim._Ready(embedder)
    ready.start()  # nothing to start: the embedder is ready at once
    assert ready.get(timeout=0.0) is embedder


def test_a_first_session_with_no_final_rubric_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sim, "interview", lambda *args, **kwargs: SimpleNamespace(rubric=None))
    with pytest.raises(RuntimeError, match="did not finish with a rubric"):
        sim.run_one(0, sim.WordEmbedder(), MemorySettings())


def test_the_embedder_is_the_model_unless_the_word_stand_in_is_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = MemorySettings(repo="sentence-transformers/all-MiniLM-L6-v2", revision=COMMIT)
    model: Any = _Embedder()  # the loaded model, by identity
    monkeypatch.setattr(sim, "load_embedder", lambda s: model if s is settings else None)
    word, about = sim._embedder("word", settings)
    assert isinstance(word, sim.WordEmbedder) and about == {"embedder": "word (model-free stand-in)"}
    loaded, about = sim._embedder("model", settings)
    assert loaded is model
    assert about == {"embedder": "model", "repo": settings.repo, "revision": COMMIT, "model_file": settings.model_file}


def test_a_run_unlike_the_committed_one_must_say_where_it_goes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as done:
        sim.main(["--embedder", "word"])
    assert done.value.code == 2
    assert "needs --out-dir: it never replaces the committed record" in capsys.readouterr().err


def test_the_run_writes_its_record_where_asked_and_prints_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stdout = io.StringIO()  # not a console stream: left as it is
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr("scripts.eval_trust.current_commit", lambda: "abc1234")
    assert sim.main(["--embedder", "word", "--shoppers", "2", "--seed", "5", "--out-dir", str(tmp_path)]) == 0

    record = json.loads((tmp_path / "memory-sim.json").read_text(encoding="utf-8"))
    expected = sim.simulate(sim.WordEmbedder(), load_memory_settings(env={}), seed=5, shoppers=2)
    assert {k: v for k, v in record.items() if k in expected} == json.loads(json.dumps(expected))
    assert (record["commit"], record["runner"], record["model"]) == (
        "abc1234",
        sim.RUNNER,
        {"embedder": "word (model-free stand-in)"},
    )
    lines = stdout.getvalue().splitlines()
    assert lines[0].split() == ["repeated_without", str(expected["summary"]["repeated_without"])]
    assert lines[-1] == f"Written: {(tmp_path / 'memory-sim.json').as_posix()}"


def test_a_console_stream_is_switched_to_utf8_before_anything_is_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    monkeypatch.setattr("scripts.eval_trust.current_commit", lambda: "abc1234")
    assert sim.main(["--embedder", "word", "--shoppers", "1", "--out-dir", str(tmp_path)]) == 0
    assert console.encoding == "utf-8"
    console.flush()
    assert b"Written:" in console.buffer.getvalue()
