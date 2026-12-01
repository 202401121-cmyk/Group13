"""US-22's hand-run citation harnesses (S5-4, S5-4b), run offline: config/nli.yaml written in place, the sheets'
checks, the evidence sheet's live and offline modes, the model comparison and the measuring run. The model, its
download, the tokenizer and the LLM are fakes; the recorded runs are replayed offline. Made-up text only."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import runpy
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import yaml  # type: ignore[import-untyped]

from app.contracts import Claim, DataClass, Difficulty, LLMTask
from app.explain.evidence import evidence_request
from app.explain.facts import ProductFacts, facts_for
from app.explain.nli import CACHE_DIR, OnnxNli
from app.explain.nli_settings import NliSettings, load_nli_settings
from app.explain.parsing import Draft, RawEvidence, RawEvidenceSentence
from app.explain.stage import OUTPUT_TOKENS
from evals.citation import evidence_sheet as es
from evals.citation import metrics, model_check, sheet
from evals.citation import run as citation_run
from evals.citation.config_file import write_config
from evals.citation.pairs import LabelledPair, SheetProblem, load_pairs
from tests.fakes.llm import FakeLLMClient
from tests.unit.explain.build import NOVA, claim, contribution, nova, ranked

COMMIT = "a150876415327c80daeff35ca6f68f5ed8cf5c24"

NLI_CONFIG = Path(__file__).resolve().parents[3] / "config" / "nli.yaml"
NLI_CONFIG_BEFORE = NLI_CONFIG.read_bytes()  # read when the module is collected, before any test runs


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


# --- a model and tokenizer with no model file ------------------------------------------------------------------------


class _Encoding:
    def __init__(self, ids: list[int], offsets: Sequence[tuple[int, int]] = ()) -> None:
        self.ids = ids
        self.attention_mask = [1] * len(ids)
        self.type_ids = [0] * len(ids)
        self.offsets = list(offsets)


def _overlap(premise: str, hypothesis: str) -> int:
    """The share of the hypothesis's words found in the premise, in percent."""
    words = set(re.findall(r"[a-z0-9]+", premise.lower()))
    said = re.findall(r"[a-z0-9]+", hypothesis.lower())
    return round(100 * sum(w in words for w in said) / max(1, len(said)))


class _WordTokenizer:
    """Words as tokens. A pair is one id: how much of the hypothesis the premise holds, in percent."""

    def encode(
        self, sequence: Any, pair: Any = None, is_pretokenized: bool = False, add_special_tokens: bool = True
    ) -> _Encoding:
        spans = [(m.start(), m.end()) for m in re.finditer(r"\S+", sequence)]
        return _Encoding([b - a for a, b in spans], spans)

    def encode_batch(self, input: list[Any]) -> list[Any]:
        return [_Encoding([_overlap(p, h)]) for p, h in input]


class _Session:
    """An ONNX session: the entailment logit rises with the overlap id, plus `shift`. Records every feed."""

    def __init__(self, shift: float = 0.0) -> None:
        self.shift = shift
        self.feeds: list[dict[str, Any]] = []

    def get_inputs(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(name="input_ids"), SimpleNamespace(name="attention_mask")]

    def run(self, _outputs: Any, feed: dict[str, Any]) -> list[Any]:
        self.feeds.append(feed)
        return [np.array([[0.0, (row[0] - 50) / 10 + self.shift, 0.0] for row in feed["input_ids"].tolist()])]


def _settings(**changes: Any) -> NliSettings:
    values: dict[str, Any] = {
        "repo": "cross-encoder/nli-deberta-v3-xsmall",
        "revision": COMMIT,
        "model_file": "onnx/model_O4.onnx",
        "threshold": 0.5,
        **changes,
    }
    return NliSettings.model_validate(values)


def _scorer(shift: float = 0.0, settings: NliSettings | None = None) -> OnnxNli:
    return OnnxNli(_Session(shift), _WordTokenizer(), _WordTokenizer(), settings or _settings())


def _pair(i: int, supported: bool) -> LabelledPair:
    quote = f"The made-up blender number {i} crushed ice in under a minute and stayed quiet."
    sentence = (
        f"The made-up blender number {i} crushed ice quickly."
        if supported
        else "It was loud and could not handle frozen fruit at all."
    )
    return LabelledPair(f"c{i:03d}", quote, "https://a.example.test/", sentence, supported, "Jhanvi Barot")


# --- config/nli.yaml, written in place --------------------------------------------------------------------------------


def test_write_config_writes_the_new_value_in_place(tmp_path: Path) -> None:
    path = tmp_path / "nli.yaml"
    path.write_text("# kept\nthreshold: null  # tuned\nquoted_words: 6\n", encoding="utf-8")
    write_config({"threshold": 0.61}, path)
    assert path.read_text(encoding="utf-8") == "# kept\nthreshold: 0.61  # tuned\nquoted_words: 6\n"


def test_write_config_writes_nothing_when_the_file_would_not_be_yaml(tmp_path: Path) -> None:
    path = tmp_path / "nli.yaml"
    broken = "threshold: null\nother: [never closed\n"
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        write_config({"threshold": 0.61}, path)
    assert path.read_text(encoding="utf-8") == broken


# --- the bootstrap and the sheets -------------------------------------------------------------------------------------


def test_a_bootstrap_sample_with_only_one_kind_of_sentence_is_left_out() -> None:
    """With one right pair (kept) and one wrong pair (caught), every sample holding both gives exactly (1, 0). A
    sample of only one kind would give a 0 caught or a 1 rejected, so the interval shows none was counted."""
    pairs = [metrics.Scored("c001", True, 0.9, True), metrics.Scored("c002", False, 0.1, True)]
    assert metrics.bootstrap(pairs, 0.5, resamples=200) == {"caught": (1.0, 1.0), "wrongly_rejected": (0.0, 0.0)}


def _write_pairs(path: Path, columns: Sequence[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        out = csv.DictWriter(file, fieldnames=list(columns), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def _drawn() -> list[sheet.Quote]:
    return [
        sheet.Quote(f"Made-up quote {i} with enough words in it.", "https://a.example.test/", "run") for i in (0, 1)
    ]


def _pair_row(id_: str, i: int) -> dict[str, str]:
    return {
        "id": id_,
        "quote": f"Made-up quote {i} with enough words in it.",
        "source_address": "https://a.example.test/",
        "sentence": "A sentence a person wrote.",
        "label": "supported",
        "written_by": "Rushiraj Navar",
    }


def test_a_pairs_sheet_with_other_columns_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "pairs.csv"
    _write_pairs(path, ("id", "quote", "sentence"), [{"id": "c001", "quote": "q", "sentence": "s"}])
    with pytest.raises(SheetProblem) as caught:
        load_pairs(path, _drawn())
    assert caught.value.problems == [
        f"the columns are ['id', 'quote', 'sentence'], not {list(sheet.COLUMNS)}",
    ]


def test_a_pairs_row_not_drawn_or_there_twice_is_named(tmp_path: Path) -> None:
    path = tmp_path / "pairs.csv"
    rows = [_pair_row("c001", 0), _pair_row("c001", 0), _pair_row("c009", 1), _pair_row("", 1), _pair_row("c002", 1)]
    _write_pairs(path, sheet.COLUMNS, rows)
    with pytest.raises(SheetProblem) as caught:
        load_pairs(path, _drawn())
    assert caught.value.problems == [
        "c001: not one of the drawn ids, or there twice",
        "c009: not one of the drawn ids, or there twice",
        "a row with no id: not one of the drawn ids, or there twice",
    ]


def _quotes(kind: str, count: int) -> list[sheet.Quote]:
    return [
        sheet.Quote(
            f"Made-up {kind} sentence number {i} about a kettle.", f"https://{kind}.example.test/", "run_k", kind
        )
        for i in range(count)
    ]


def test_the_sheet_runner_writes_the_blank_sheet_and_its_split_then_never_writes_over_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[set[str]] = []

    def passages(taken: set[str]) -> list[sheet.Quote]:
        seen.append(set(taken))
        return _quotes("page", 70)

    monkeypatch.setattr(sheet, "candidates", lambda: _quotes("extraction", 40))
    monkeypatch.setattr(sheet, "passages", passages)
    monkeypatch.setattr(sheet, "BACKEND", tmp_path)
    monkeypatch.setattr(sheet, "SHEET", tmp_path / "pairs.csv")
    monkeypatch.setattr(sheet, "SPLIT", tmp_path / "split.json")

    assert sheet.main() == 0
    assert seen == [{sheet.key(q.quote) for q in _quotes("extraction", 40)}]  # no page sentence repeats a quote
    with (tmp_path / "pairs.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 100 and {(r["sentence"], r["label"], r["written_by"]) for r in rows} == {("", "", "")}
    split = json.loads((tmp_path / "split.json").read_text(encoding="utf-8"))
    assert (split["draw_seed"], split["split_seed"], len(split["tune"]), len(split["test"])) == (22, 63, 40, 60)
    out = capsys.readouterr().out
    assert "100 quotes from 1 recorded runs (run_k): 40 extraction quotes and 60 sentences" in out
    assert "Written: pairs.csv and split.json" in out

    rows[0]["sentence"] = "A sentence a person wrote."
    _write_pairs(tmp_path / "pairs.csv", sheet.COLUMNS, rows)
    assert sheet.main() == 1
    assert "already holds sentences; it is never written over" in capsys.readouterr().out


def test_run_as_a_script_the_sheet_runner_never_writes_over_the_committed_sheet(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert sheet._started(sheet.SHEET)  # people's sentences are in it, so the run stops before writing anything
    before = sheet.SHEET.read_bytes()
    assert _as_main(monkeypatch, "evals.citation.sheet") == 1
    assert "already holds sentences" in capsys.readouterr().out
    assert sheet.SHEET.read_bytes() == before


# --- the evidence sheet -----------------------------------------------------------------------------------------------

KEYS = ("battery_life", "cpu_performance", "keyboard_comfort", "weight")


def _quote(key: str) -> str:
    return f"The {key.replace('_', ' ')} of the {NOVA} held up well in every one of our tests."


def _claims() -> list[Claim]:
    return [claim(NOVA, key, quote=_quote(key)) for key in KEYS]


def _facts(product: Any = None) -> ProductFacts:
    return facts_for(product or nova(), _claims())


def _answer() -> RawEvidence:
    """One sentence per criterion, each its first quote word for word: what code's rules keep."""
    request = evidence_request(_facts(), _claims())
    assert request is not None
    firsts = {q.key: q for q in reversed(request.quotes)}
    return RawEvidence(sentences=[RawEvidenceSentence(text=q.quote, cites=[q.ref]) for q in firsts.values()])


def test_the_evidence_call_is_the_stages_own_public_call_and_code_keeps_its_sentences() -> None:
    llm = FakeLLMClient({LLMTask.WRITE_EVIDENCE: _answer()})
    drafts = es.asker(llm)(_facts(), _claims())
    assert drafts and all(d.text == _quote(d.key) for d in drafts)
    assert all(d.quotes == (_quote(d.key),) for d in drafts)
    (call,) = llm.calls
    assert (call.task, call.schema, call.data_class, call.difficulty, call.max_output_tokens) == (
        LLMTask.WRITE_EVIDENCE,
        "RawEvidence",
        DataClass.PUBLIC,
        Difficulty.MEDIUM,
        OUTPUT_TOKENS,
    )


def test_no_provider_answering_gives_no_sentences() -> None:
    llm = FakeLLMClient()  # every call: LLMUnavailable
    assert es.asker(llm)(_facts(), _claims()) == []
    assert len(llm.calls) == 1


def test_a_product_without_a_score_is_never_asked() -> None:
    unscored = ranked(NOVA, 1, *(contribution(k, 7.0, 0.25) for k in KEYS), scored=False)
    llm = FakeLLMClient({LLMTask.WRITE_EVIDENCE: _answer()})
    assert es.asker(llm)(_facts(unscored), _claims()) == []
    assert llm.calls == []


def _rows(count: int) -> list[es.Row]:
    return [
        es.Row(f"e{i:03d}", "run_a", f"prd_made_up_{i}", "battery_life", ("clm_1",), ("A quote.",), f"Sentence {i}.")
        for i in range(1, count + 1)
    ]


def test_with_enough_rows_already_written_no_product_is_asked() -> None:
    asked: list[str] = []

    def ask(facts: ProductFacts, claims: list[Claim]) -> list[Draft]:
        asked.append(facts.product_id)
        return []

    done = _rows(2)
    assert es.collect([("run_b", _facts(), _claims())], ask, count=2, done=done) == done
    assert asked == []


def _evidence_sheet(tmp_path: Path, rows: list[es.Row]) -> tuple[Path, Path]:
    path, records = tmp_path / "evidence.csv", tmp_path / "evidence.json"
    es.write(rows, path, records)
    return path, records


def _relabel(path: Path, change: Any) -> None:
    with path.open(encoding="utf-8", newline="") as file:
        lines = list(csv.DictReader(file))
    lines = [line for line in (change(dict(line)) for line in lines) if line is not None]
    with path.open("w", encoding="utf-8", newline="") as file:
        out = csv.DictWriter(file, fieldnames=es.COLUMNS, lineterminator="\n")
        out.writeheader()
        out.writerows(lines)


def test_an_evidence_sheet_with_other_columns_is_refused(tmp_path: Path) -> None:
    path, records = _evidence_sheet(tmp_path, _rows(1))
    path.write_text("id,sentence\ne001,Sentence 1.\n", encoding="utf-8")
    with pytest.raises(SheetProblem, match=r"the columns are \['id', 'sentence'\]"):
        es.load(path, records)


def test_an_evidence_row_not_written_and_a_row_left_out_are_both_named(tmp_path: Path) -> None:
    path, records = _evidence_sheet(tmp_path, _rows(3))

    def change(line: dict[str, str]) -> dict[str, str] | None:
        if line["id"] == "e002":
            return None  # deleted
        line["label"], line["written_by"] = "supported", "Jhanvi Barot"
        if line["id"] == "e003":
            line["id"] = "e099"
        return line

    _relabel(path, change)
    with open(path, "a", encoding="utf-8", newline="") as file:
        file.write(",A quote.,Sentence 9.,supported,Jhanvi Barot\n")
    with pytest.raises(SheetProblem) as caught:
        es.load(path, records)
    assert caught.value.problems == [
        "e099: not one of the sheet's ids",
        "a row with no id: not one of the sheet's ids",
        "2 ids are missing: e002, e003",
    ]


class _Fixed:
    """A scorer giving every pair `value`."""

    def __init__(self, value: float) -> None:
        self.value = value
        self.pairs: list[tuple[str, str]] = []

    def premises(self, quote: str) -> list[str]:
        return [quote]

    def entailment(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        self.pairs += list(pairs)
        return [self.value] * len(pairs)


def _measured_sheet(tmp_path: Path) -> tuple[Path, Path]:
    llm = FakeLLMClient({LLMTask.WRITE_EVIDENCE: _answer()})
    rows = es.collect([("run_a", _facts(), _claims())], es.asker(llm), count=3)
    rows[2] = es.Row(**{**rows[2].__dict__, "sentence": "Reviewers were happy with how it handled long work days."})
    path, records = _evidence_sheet(tmp_path, rows)
    labels = {
        "e001": ("supported", "Rushiraj Navar"),
        "e002": ("supported", "jhanvi"),
        "e003": ("unsupported", "jhanvi"),
    }

    def change(line: dict[str, str]) -> dict[str, str]:
        line["label"], line["written_by"] = labels[line["id"]]
        return line

    _relabel(path, change)
    return path, records


def test_the_labelled_evidence_sheet_is_measured_with_the_model_and_the_6_word_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, records = _measured_sheet(tmp_path)
    scorer = _Fixed(0.9)
    loaded: list[NliSettings] = []
    monkeypatch.setattr("app.explain.nli_settings.load_nli_settings", lambda env: _settings(threshold=0.5))
    monkeypatch.setattr("app.explain.nli.load_nli", _noting(loaded, scorer))
    monkeypatch.setattr(es, "recorded_products", lambda: [("run_a", _facts(), _claims())])

    record = es.measure(path, records)
    assert loaded[0].threshold == 0.5 and record["threshold"] == 0.5
    assert [(v["id"], v["supported"], v["model_kept"], v["quote_rule_kept"]) for v in record["verdicts"]] == [
        ("e001", True, True, True),
        ("e002", True, True, True),
        ("e003", False, True, False),  # the model passes it; it quotes no 6 words in a row
    ]
    assert record["labelled_by"] == {"Jhanvi Barot": 2, "Rushiraj Navar": 1}
    assert (record["model"]["kept_supported"], record["model"]["caught_unsupported"]) == (1.0, 0.0)
    assert (record["quote_rule"]["kept_supported"], record["quote_rule"]["caught_unsupported"]) == (1.0, 1.0)
    assert record["nli_on_by_default"] is False and record["sentences"] == 3
    assert len(scorer.pairs) == 3


def test_measuring_needs_a_tuned_threshold(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.explain.nli_settings.load_nli_settings", lambda env: _settings(threshold=None))
    with pytest.raises(SystemExit, match="no threshold"):
        es.measure(tmp_path / "evidence.csv", tmp_path / "evidence.json")


def _many_runs(count: int) -> list[es.Product]:
    return [(f"run_{i:02d}", _facts(), _claims()) for i in range(count)]


def _point_sheet_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    path, records = tmp_path / "evidence_sheet.csv", tmp_path / "evidence_sheet.json"
    monkeypatch.setattr(es, "SHEET", path)
    monkeypatch.setattr(es, "RECORDS", records)
    monkeypatch.setattr(es.write, "__defaults__", (path, records))  # main writes to write()'s own defaults
    return path, records


def test_the_write_mode_fills_the_blank_sheet_to_20_sentences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path, records = _point_sheet_at(tmp_path, monkeypatch)
    llm = FakeLLMClient({LLMTask.WRITE_EVIDENCE: _answer()})
    monkeypatch.setattr("app.presearch.default_llm", lambda: llm)
    monkeypatch.setattr(es, "recorded_products", lambda: _many_runs(10))

    assert es.main(["--write"]) == 0
    assert [r.id for r in es.rows_of(records)] == [f"e{i:03d}" for i in range(1, 21)]
    assert len(llm.calls) == 5  # four sentences a product (its top 3 and its trade-off): the 5th fills row 20
    assert all(c.data_class is DataClass.PUBLIC for c in llm.calls)
    assert f"20 sentences written to {path.as_posix()} (and evidence_sheet.json)" in capsys.readouterr().out


def test_the_write_mode_keeps_rows_already_written_and_says_when_it_is_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path, records = _point_sheet_at(tmp_path, monkeypatch)
    es.write(_rows(2), path, records)
    llm = FakeLLMClient({LLMTask.WRITE_EVIDENCE: _answer()})
    monkeypatch.setattr("app.presearch.default_llm", lambda: llm)
    monkeypatch.setattr(es, "recorded_products", lambda: _many_runs(2))

    assert es.main(["--write"]) == 1  # 2 kept and 8 new: short of 20
    rows = es.rows_of(records)
    assert rows[:2] == _rows(2) and len(rows) == 10
    assert "10 sentences written" in capsys.readouterr().out


def test_the_write_mode_never_writes_over_a_labelled_sheet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path, records = _point_sheet_at(tmp_path, monkeypatch)
    es.write(_rows(1), path, records)
    _relabel(path, lambda line: {**line, "label": "supported", "written_by": "Jhanvi Barot"})
    before = path.read_bytes()
    monkeypatch.setattr(es, "recorded_products", lambda: _many_runs(1))
    with pytest.raises(SheetProblem, match="never written over"):
        es.main(["--write"])
    assert path.read_bytes() == before


def test_the_measure_mode_writes_the_record_and_prints_its_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    record = {
        "sentences": 20,
        "threshold": 0.5,
        "model": {"kept_supported": 0.9},
        "quote_rule": {"kept_supported": 0.4},
        "nli_on_by_default": True,
        "verdicts": [],
    }
    out = tmp_path / "results" / "citation-evidence.json"
    monkeypatch.setattr(es, "EVIDENCE_OUT", out)
    monkeypatch.setattr(es, "measure", lambda: record)
    assert es.main(["--measure"]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == record
    printed = capsys.readouterr().out
    assert json.loads(printed.split("Written:")[0]) == {k: v for k, v in record.items() if k != "verdicts"}
    assert f"Written: {out.as_posix()}" in printed


# --- the model comparison ---------------------------------------------------------------------------------------------

SIZES = {
    model_check.FULL: 400,
    "onnx/model_qint8_avx512.onnx": 100,
    "onnx/model_quint8_avx2.onnx": 50,  # the smallest, but too far from the full model
    "onnx/model_O4.onnx": 200,
}
SHIFTS = {model_check.FULL: 0.0, "onnx/model_qint8_avx512.onnx": 0.001, "onnx/model_quint8_avx2.onnx": 3.0}


class _Files:
    """The model's files as the download gives them: made-up bytes of each file's size, in tmp_path."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.asked: list[tuple[str, str, str]] = []
        self.sessions: dict[str, _Session] = {}

    def download(self, repo: str, revision: str, filename: str) -> Path:
        self.asked.append((repo, revision, filename))
        path = self.root / filename.replace("/", "_")
        path.write_bytes(b"x" * SIZES.get(filename, 30) if filename in SIZES else b'{"tokenizer": true}')
        return path

    def session(self, path: Path) -> _Session:
        name = path.name.replace("onnx_", "onnx/")
        self.sessions[name] = _Session(SHIFTS.get(name, 0.0))
        return self.sessions[name]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _model_check_fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pairs: list[LabelledPair]) -> Any:
    files = _Files(tmp_path)
    written: list[dict[str, Any]] = []
    monkeypatch.setattr(model_check, "load_nli_settings", lambda env: _settings())
    monkeypatch.setattr(model_check, "load_split", lambda: ([p.id for p in pairs], ["c999"]))
    monkeypatch.setattr(model_check, "load_pairs", lambda: [*pairs, _pair(999, True)])
    monkeypatch.setattr(model_check, "download", files.download)
    monkeypatch.setattr(model_check, "onnx_session", files.session)
    monkeypatch.setattr(model_check, "pair_tokenizer", lambda path, max_length: _WordTokenizer())
    monkeypatch.setattr(model_check, "write_config", written.append)
    return files, written


def test_the_model_check_picks_the_smallest_file_close_to_the_full_model_and_pins_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pairs = [_pair(i, i % 2 == 0) for i in range(12)]
    files, written = _model_check_fakes(tmp_path, monkeypatch, pairs)

    record = model_check.run(write=True)
    assert [f for _, _, f in files.asked] == ["tokenizer.json", model_check.FULL, *list(SIZES)[1:]]
    assert {(r, v) for r, v, _ in files.asked} == {("cross-encoder/nli-deberta-v3-xsmall", COMMIT)}
    assert record["chosen_here"] == "onnx/model_qint8_avx512.onnx"
    assert record["pairs"] == 12 and record["tolerance"] == 0.02  # the 40 tuning pairs only: c999 is a test pair
    rows = record["files"]
    assert {name: row["bytes"] for name, row in rows.items()} == SIZES
    assert rows[model_check.FULL]["difference_max"] == 0.0 and rows["onnx/model_O4.onnx"]["difference_max"] == 0.0
    assert rows["onnx/model_quint8_avx2.onnx"]["difference_max"] > 0.02
    assert rows["onnx/model_quint8_avx2.onnx"]["over_tolerance"] > 0
    assert all(row["sha256"] == _sha(tmp_path / name.replace("/", "_")) for name, row in rows.items())
    assert record["tokenizer_sha256"] == _sha(tmp_path / "tokenizer.json")
    assert set(record["machine"]) >= {"avx2", "avx512f", "onnxruntime"}
    assert all(len(s.feeds) == 2 + 1 for s in files.sessions.values())  # a warm-up batch, then 12 pairs in 2 batches

    full = model_check.best_entailment(_scorer(), [(p.quote, p.sentence) for p in pairs])
    (values,) = written
    assert values["model_file"] == "onnx/model_qint8_avx512.onnx"
    assert values["model_sha256"] == rows["onnx/model_qint8_avx512.onnx"]["sha256"]
    assert values["tokenizer_sha256"] == record["tokenizer_sha256"]
    assert values["reference"] == [
        {"premise": pairs[i].quote, "hypothesis": pairs[i].sentence, "entailment": round(full[i], 6)}
        for i in (0, 2, 4, 6, 8, 10)
    ]


def test_the_model_check_writes_no_config_unless_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, written = _model_check_fakes(tmp_path, monkeypatch, [_pair(i, True) for i in range(3)])
    assert model_check.run(write=False)["chosen_here"] == "onnx/model_qint8_avx512.onnx"
    assert written == []


@pytest.mark.parametrize("settings", [_settings(repo=""), _settings(revision="main")])
def test_the_model_check_needs_a_repo_and_an_exact_revision(
    monkeypatch: pytest.MonkeyPatch, settings: NliSettings
) -> None:
    monkeypatch.setattr(model_check, "load_nli_settings", lambda env: settings)
    with pytest.raises(SystemExit, match="needs repo and an exact revision"):
        model_check.run()


def test_the_model_download_is_the_public_file_at_the_pinned_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import huggingface_hub

    asked: list[dict[str, Any]] = []

    def fake(**kwargs: Any) -> str:
        asked.append(kwargs)
        return str(tmp_path / "model.onnx")

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake)
    assert model_check.download("org/model", COMMIT, "onnx/model.onnx") == tmp_path / "model.onnx"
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
        "files": {
            "onnx/model.onnx": {"bytes": 1000, "difference_max": 0.0, "ms_per_pair": 12.0},
            "onnx/model_O4.onnx": {"bytes": 500, "difference_max": 0.004, "ms_per_pair": 6.25},
        },
    }


@pytest.mark.parametrize(("avx512", "isa", "argv"), [(True, "avx512", ["--write-config"]), (False, "avx2", [])])
def test_the_model_checks_record_is_named_for_the_machines_instruction_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    avx512: bool,
    isa: str,
    argv: list[str],
) -> None:
    asked: list[bool] = []
    monkeypatch.setattr(model_check, "run", _noting(asked, _check_record(avx512)))
    assert model_check.main([*argv, "--out-dir", str(tmp_path / "out")]) == 0
    out = tmp_path / "out" / f"citation-model-check-{isa}.json"
    assert json.loads(out.read_text(encoding="utf-8")) == _check_record(avx512)
    assert asked == [bool(argv)]
    printed = capsys.readouterr().out.splitlines()
    assert printed[0].split() == [
        "onnx/model.onnx",
        "1,000",
        "bytes",
        "largest",
        "difference",
        "0.0000",
        "12.0",
        "ms/pair",
    ]
    assert printed[-2:] == [f"chosen on this machine ({isa}): onnx/model_O4.onnx", f"Written: {out.as_posix()}"]


# --- the measuring run ------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def batches() -> list[tuple[str, ProductFacts, list[Draft]]]:
    # Set up before the per-test guards apply, so the replay runs inside the gate's own network block.
    from evals import gate

    with gate.no_network():
        return citation_run.evidence_batches()


def test_each_recorded_top_3_product_with_public_quotes_is_one_batch(
    batches: list[tuple[str, ProductFacts, list[Draft]]],
) -> None:
    from evals.gate import recordings

    assert batches
    assert {run for run, _, _ in batches} <= {folder.name for folder in recordings()}
    assert all(facts.rank <= citation_run.WRITTEN for _, facts, _ in batches)
    for _, _, drafts in batches:
        assert [d.key for d in drafts] == sorted({d.key for d in drafts})
        for draft in drafts:
            assert draft.text == draft.quotes[0]  # the sentence is its criterion's first quote
            assert len(draft.claim_ids) == len(draft.quotes)


def test_scored_pairs_carry_the_best_chunk_and_the_number_rule() -> None:
    pairs = [
        _pair(1, True),
        _pair(2, False),
        LabelledPair("c003", "It weighs 2 kg.", "u", "It weighs 3 kg.", True, "x"),
    ]
    found = citation_run.scored(_scorer(), pairs)
    assert [(s.id, s.supported, s.numbers_ok) for s in found] == [
        ("c001", True, True),
        ("c002", False, True),
        ("c003", True, False),
    ]
    assert found[0].entailment > 0.5 > found[1].entailment


def test_a_batch_counts_every_chunk_of_every_quote() -> None:
    scorer = _scorer(settings=_settings(premise_tokens=8, premise_overlap=0))
    twenty = " ".join(f"word{i}" for i in range(20))  # three chunks of at most 8 words
    drafts = [
        Draft("battery_life", "s", ("c1", "c2"), (twenty, "A short quote.")),
        Draft("weight", "s", ("c3",), ("Light.",)),
    ]
    assert citation_run.batch_pairs(scorer, drafts) == 3 + 1 + 1


def _small_batches() -> list[tuple[str, ProductFacts, list[Draft]]]:
    drafts = [Draft(k, _quote(k), (f"clm_{k}",), (_quote(k),)) for k in KEYS[:2]]
    return [("run_b", _facts(), drafts), ("run_a", _facts(nova(2)), drafts[:1])]


def test_the_timing_reads_every_batch_and_gives_the_median_and_the_slowest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(citation_run, "evidence_batches", _small_batches)
    session = _Session()
    scorer = OnnxNli(session, _WordTokenizer(), _WordTokenizer(), _settings())
    took = citation_run.timing(scorer, _settings(time_limit_s=4.0), 0.5)
    assert (took["products"], took["runs"], took["pairs_per_product"], took["limit_s"]) == (
        2,
        ["run_a", "run_b"],
        {"median": 1.5, "most": 2},
        4.0,
    )
    assert 0.0 <= took["seconds_median"] <= took["seconds_slowest"]
    assert len(session.feeds) == 3  # a warm-up, then one batch per product


def test_the_timing_needs_a_product_to_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(citation_run, "evidence_batches", list)
    with pytest.raises(SystemExit, match="no product with a public quote"):
        citation_run.timing(_scorer(), _settings(), 0.5)


def _run_fakes(monkeypatch: pytest.MonkeyPatch, scorer: Any, threshold: float | None = 0.5) -> dict[str, Any]:
    seen: dict[str, Any] = {"matcher": [], "nli": [], "written": []}
    readings = iter(range(1, 9))

    def memory() -> tuple[int, int]:
        step = next(readings)
        return 100 * step * 1024 * 1024, 50 * step * 1024 * 1024

    tune = [_pair(i, i % 2 == 0) for i in range(1, 9)]
    test = [_pair(i, i % 3 != 0) for i in range(9, 21)]
    monkeypatch.setattr("app.entities.model.load_model_scorer", seen["matcher"].append)
    monkeypatch.setattr("scripts.eval_trust.current_commit", lambda: "abc1234")
    monkeypatch.setattr(citation_run, "load_nli_settings", lambda env: _settings(threshold=threshold))
    monkeypatch.setattr(citation_run, "load_nli", lambda settings: seen["nli"].append(settings) or scorer)
    monkeypatch.setattr(citation_run, "memory_bytes", memory)
    monkeypatch.setattr(citation_run, "load_split", lambda: ([p.id for p in tune], [p.id for p in test]))
    monkeypatch.setattr(citation_run, "load_pairs", lambda: [*tune, *test])
    monkeypatch.setattr(citation_run, "write_config", seen["written"].append)
    monkeypatch.setattr(citation_run, "evidence_batches", _small_batches)
    seen["tune"], seen["test"] = tune, test
    return seen


def test_the_measuring_run_tunes_on_the_tuning_pairs_and_reports_on_the_test_pairs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _run_fakes(monkeypatch, _scorer(), threshold=None)
    record = citation_run.run(write_threshold=True)

    assert len(seen["matcher"]) == 1
    assert seen["nli"][0].threshold == 0.5  # a model with no threshold yet still loads to be measured
    tuning = citation_run.scored(_scorer(), seen["tune"])
    test = citation_run.scored(_scorer(), seen["test"])
    threshold = metrics.tune(tuning)
    assert record["threshold"] == threshold and seen["written"] == [{"threshold": threshold}]
    caught, rejected = metrics.rates(test, threshold)
    assert (record["test"]["caught"], record["test"]["wrongly_rejected"]) == (round(caught, 4), round(rejected, 4))
    assert (record["test"]["pairs"], record["test"]["wrong"], record["test"]["right"]) == (12, 4, 8)
    assert record["tuning"]["pairs"] == 8 and record["commit"] == "abc1234"
    assert record["writers"] == {"Jhanvi Barot": 20}
    assert record["test"]["misjudged"] == metrics.misjudged(test, threshold)
    assert [m["id"] for m in record["measures"]] == [
        "citation.test.caught_wrong",
        "citation.test.wrongly_rejected",
        "citation.check_seconds_median",
        "citation.check_seconds_slowest",
    ]
    assert record["peak_memory"] == {
        "start_peak_mb": 100.0,
        "start_now_mb": 50.0,
        "with_matcher_peak_mb": 200.0,
        "with_matcher_now_mb": 100.0,
        "with_both_peak_mb": 300.0,
        "with_both_now_mb": 150.0,
        "after_timing_peak_mb": 400.0,
        "after_timing_now_mb": 200.0,
    }
    assert record["time"]["products"] == 2 and record["model"]["file"] == "onnx/model_O4.onnx"


def test_the_measuring_run_leaves_the_threshold_alone_unless_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _run_fakes(monkeypatch, _scorer())
    citation_run.run()
    assert seen["written"] == []


def test_the_measuring_run_refuses_a_scorer_that_is_not_the_onnx_model(monkeypatch: pytest.MonkeyPatch) -> None:
    _run_fakes(monkeypatch, _Fixed(0.9))
    with pytest.raises(SystemExit, match="not the ONNX model"):
        citation_run.run()


@pytest.mark.parametrize("argv", [["--write-threshold"], []])
def test_the_measuring_runs_record_is_written_and_summed_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    record = {k: {"made": "up"} for k in ("threshold", "tuning", "test", "time", "peak_memory", "measures")}
    asked: list[bool] = []
    out = tmp_path / "results" / "citation.json"
    monkeypatch.setattr(citation_run, "CITATION_OUT", out)
    monkeypatch.setattr(citation_run, "run", _noting(asked, record))
    assert citation_run.main(argv) == 0
    assert asked == [bool(argv)]
    assert json.loads(out.read_text(encoding="utf-8")) == record
    printed = capsys.readouterr().out
    assert json.loads(printed.split("Written:")[0]) == {k: v for k, v in record.items() if k != "measures"}


@pytest.mark.parametrize(
    "module", ["evals.citation.run", "evals.citation.model_check", "evals.citation.evidence_sheet"]
)
def test_each_harness_runs_as_a_script(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], module: str
) -> None:
    """Asked for its help, each answers and stops: nothing is loaded, measured or written."""
    assert _as_main(monkeypatch, module, "--help") == 0
    assert f"usage: python -m {module}" in capsys.readouterr().out


def test_the_repository_config_is_untouched_by_these_tests() -> None:
    assert NLI_CONFIG.read_bytes() == NLI_CONFIG_BEFORE  # no test here rewrote config/nli.yaml
    assert load_nli_settings(env={}).threshold is not None
