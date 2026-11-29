"""S5-4c Part B: the second evidence sheet. Every criterion with public quotes is a topic of the stage's own call; the
blank sheet leaves labels and hand-written rows to people; the agreed sheet names both labellers in every row; a
hand-written row uses an app row's quotes; and the measure sits beside the first sheet's, with its floors. Fakes and
made-up text only; no model loads and nothing leaves the machine."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from app.contracts import LLMTask, LLMUnavailable
from app.explain.evidence import evidence_request
from app.explain.facts import ProductFacts, facts_for
from app.explain.parsing import Draft, RawEvidence, RawEvidenceSentence
from evals.citation import evidence_sheet as first
from evals.citation import evidence_sheet_2 as es2
from evals.citation.pairs import SheetProblem
from tests.unit.explain.build import KESTREL, NOVA, claim, every_claim, kestrel, nova

REDDIT = "https://www.reddit.com/r/laptops/comments/abc123/"
BOTH = "Om Pandya and Rushiraj Navar"


def _claims() -> list[Any]:
    return [
        *every_claim(),
        claim(NOVA, "ports", quote="Two USB-C ports and an HDMI port sit on the left side."),
        claim(NOVA, "speakers", quote="The speakers are loud enough for a small room."),
        claim(NOVA, "speakers", 2, quote="The speakers are loud enough for a small room."),  # the same quote again
        claim(NOVA, "webcam", quote="honestly the webcam is grainy in my dim room", url=REDDIT),
        claim(KESTREL, "speakers", quote="Kestrel's speakers sound thin."),
    ]


def test_the_wide_request_has_every_criterion_with_a_public_quote_and_nothing_else() -> None:
    claims = _claims()
    facts = facts_for(nova(), claims)
    narrow = evidence_request(facts, claims)
    wide = es2.wide_request(facts, claims)
    assert narrow is not None and wide is not None
    assert set(narrow.labels) < set(wide.labels)
    assert {"ports", "speakers"} <= set(wide.labels)
    assert "webcam" not in wide.labels  # its only quote is a Reddit comment (D-53)
    texts = [q.quote for q in wide.quotes]
    assert texts.count("The speakers are loud enough for a small room.") == 1  # each quote once
    assert "Kestrel's speakers sound thin." not in texts  # another product's
    assert wide.name == NOVA and wide.product_id == facts.product_id
    assert all(q.ref == f"q{i + 1}" for i, q in enumerate(wide.quotes))


def test_the_wide_request_keeps_at_most_three_quotes_a_criterion_and_none_for_no_public_quote() -> None:
    claims = [claim(NOVA, "ports", n, quote=f"Port note number {n} for this made-up laptop.") for n in range(5)]
    wide = es2.wide_request(facts_for(nova(), claims), claims)
    assert wide is not None and len(wide.quotes) == 3
    reddit_only = [claim(NOVA, "ports", quote="the ports are fine i guess", url=REDDIT)]
    assert es2.wide_request(facts_for(nova(), reddit_only), reddit_only) is None


class _LLM:
    """The evidence call: one sentence a topic that repeats its first quote; or no provider at all."""

    def __init__(self, down: bool = False) -> None:
        self.down = down
        self.calls: list[tuple[LLMTask, Any]] = []

    def complete(self, task: LLMTask, system: str, user: str, schema: type[BaseModel], **kwargs: Any) -> Any:
        self.calls.append((task, kwargs["data_class"]))
        if self.down:
            raise LLMUnavailable("no public provider answered")
        from app.llm.data_block import data_blocks

        ((_, block),) = data_blocks(user)
        payload = json.loads(block)
        return RawEvidence(
            sentences=[
                RawEvidenceSentence(topic=t["topic"], text=t["quotes"][0]["quote"], cites=[t["quotes"][0]["ref"]])
                for t in payload["topics"]
            ]
        )


def test_the_asker_makes_the_stages_own_public_call_on_the_wide_request() -> None:
    claims = _claims()
    llm = _LLM()
    drafts = es2.asker(llm)(facts_for(nova(), claims), claims)  # type: ignore[arg-type]
    assert {d.key for d in drafts} >= {"ports", "speakers"}
    assert [(t, str(c)) for t, c in llm.calls] == [(LLMTask.WRITE_EVIDENCE, "public")]


def test_the_asker_makes_no_call_without_a_public_quote_and_gives_nothing_when_no_provider_answers() -> None:
    llm = _LLM()
    reddit_only = [claim(NOVA, "ports", quote="the ports are fine i guess", url=REDDIT)]
    assert es2.asker(llm)(facts_for(nova(), reddit_only), reddit_only) == []  # type: ignore[arg-type]
    assert llm.calls == []
    claims = _claims()
    assert es2.asker(_LLM(down=True))(facts_for(nova(), claims), claims) == []  # type: ignore[arg-type]


def _products() -> list[first.Product]:
    claims = every_claim()
    return [("run_a", facts_for(nova(), claims), claims), ("run_b", facts_for(kestrel(), claims), claims)]


def _ask(facts: ProductFacts, claims: list[Any]) -> list[Draft]:
    return [
        Draft(f.key, f"A made-up sentence {i} about {facts.product_id}.", f.claim_ids, ("A made-up quote.", "Two."))
        for i, f in enumerate(facts.top[:2])
    ]


def _write(tmp_path: Path) -> tuple[Path, Path, list[first.Row]]:
    sheet, records = tmp_path / "sheet.csv", tmp_path / "sheet.json"
    rows = first.collect(_products(), _ask, count=3)
    es2.write(rows, sheet, records)
    return sheet, records, rows


def _lines(sheet: Path) -> list[dict[str, str]]:
    with sheet.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def _save(sheet: Path, lines: list[dict[str, str]]) -> None:
    with sheet.open("w", encoding="utf-8", newline="") as file:
        out = csv.DictWriter(file, fieldnames=es2.COLUMNS, lineterminator="\n")
        out.writeheader()
        out.writerows(lines)


def _agree(sheet: Path, labels: dict[str, str], who: str = BOTH, extra: list[dict[str, str]] | None = None) -> None:
    lines = _lines(sheet)
    for line in lines:
        line["label"], line["written_by"] = labels.get(line["id"], ""), who
    _save(sheet, [*lines, *(extra or [])])


def test_the_blank_sheet_has_no_label_labeller_or_hand_written_row_and_is_never_written_over(tmp_path: Path) -> None:
    sheet, records, rows = _write(tmp_path)
    lines = _lines(sheet)
    assert list(lines[0]) == list(es2.COLUMNS)
    assert [(line["label"], line["written_by"], line["hand_written"]) for line in lines] == [("", "", "")] * 3
    assert [r["id"] for r in json.loads(records.read_text(encoding="utf-8"))] == [r.id for r in rows]
    _agree(sheet, {"e001": "supported"})
    with pytest.raises(SheetProblem, match="never written over"):
        es2.write(rows, sheet, records)


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        (BOTH, True),
        ("Rushiraj Navar; Om Pandya", True),
        ("om pandya, rushiraj navar", True),
        ("Om Pandya & Rushiraj Navar", True),
        ("Rushiraj Navar", False),
        ("Om and Rushiraj", False),
        ("Rushiraj Navar and Jhanvi Barot", False),  # the first sheet's pair, not this one's
        ("Om Pandya and Rushiraj Navar and Jhanvi Barot", False),
        ("", False),
    ],
)
def test_written_by_names_both_labellers_in_full(text: str, ok: bool) -> None:
    assert es2.both_labellers(text) is ok


def test_an_agreed_sheet_with_hand_written_rows_loads(tmp_path: Path) -> None:
    sheet, records, rows = _write(tmp_path)
    hand = {
        "id": "h001",
        "quote": first.JOIN.join(rows[1].quotes),
        "sentence": "It weighs well over three kilograms.",
        "label": "unsupported",
        "written_by": "Rushiraj Navar and Om Pandya",
        "hand_written": "e002",
    }
    _agree(sheet, {"e001": "supported", "e002": "Supported", "e003": "unsupported"}, extra=[hand])
    loaded = es2.load(sheet, records, 0)
    assert [(i.row.id, i.supported, i.hand_written) for i in loaded] == [
        ("e001", True, False),
        ("e002", True, False),
        ("e003", False, False),
        ("h001", False, True),
    ]
    made = loaded[3].row
    assert (made.run, made.product_id, made.key, made.quotes) == (
        rows[1].run,
        rows[1].product_id,
        rows[1].key,
        rows[1].quotes,
    )
    assert made.sentence == "It weighs well over three kilograms."


def test_every_row_not_ready_is_named(tmp_path: Path) -> None:
    sheet, records, rows = _write(tmp_path)
    bad_hand = [
        {"id": "h001", "quote": "Not its quote.", "sentence": "x", "label": "unsupported", "written_by": BOTH,
         "hand_written": "e001"},
        {"id": "h002", "quote": "", "sentence": "A sentence.", "label": "unsupported", "written_by": BOTH,
         "hand_written": "e999"},
        {"id": "h002", "quote": first.JOIN.join(rows[0].quotes), "sentence": "Another one.", "label": "unsupported",
         "written_by": BOTH, "hand_written": "e001"},
        {"id": "x9", "quote": "", "sentence": "", "label": "", "written_by": "", "hand_written": ""},
    ]  # fmt: skip
    _agree(sheet, {"e001": "supported", "e002": "maybe"}, extra=bad_hand)
    lines = _lines(sheet)
    lines[0]["hand_written"] = "e002"
    lines[2]["written_by"] = "Rushiraj Navar"
    lines[2]["label"] = "supported"
    _save(sheet, lines)
    with pytest.raises(SheetProblem) as caught:
        es2.load(sheet, records, 0)
    assert caught.value.problems == [
        "e001: an app row's hand_written must be empty",
        "e002: the label is not supported or unsupported",
        "e003: written_by must name both Om Pandya and Rushiraj Navar",
        "h001: its quote is not e001's",
        "h001: its sentence must be 3 to 400 characters",
        "h002: hand_written must name the app row whose quotes it uses",
        "h002: the id is used twice",
        "x9: not one of the sheet's ids",
    ]


def test_a_changed_app_row_a_missing_one_or_wrong_columns_are_named(tmp_path: Path) -> None:
    sheet, records, _ = _write(tmp_path)
    _agree(sheet, {i: "supported" for i in ("e001", "e002", "e003")})
    lines = _lines(sheet)
    lines[0]["sentence"] = "An edited sentence."
    _save(sheet, lines[:2])
    with pytest.raises(SheetProblem) as caught:
        es2.load(sheet, records, 0)
    assert caught.value.problems == ["e001: its sentence or quote is not the one written", "1 ids are missing: e003"]
    sheet.write_text("id,quote\n", encoding="utf-8")
    with pytest.raises(SheetProblem, match="the columns are"):
        es2.load(sheet, records, 0)


class _Scorer:
    """Entailment 0.99 unless the sentence holds 'kilograms'."""

    def premises(self, quote: str) -> list[str]:
        return [quote]

    def entailment(self, pairs: Any) -> list[float]:
        return [0.01 if "kilograms" in h else 0.99 for _, h in pairs]


def test_the_measure_reports_both_shares_beside_the_first_sheet_with_its_floors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sheet, records, rows = _write(tmp_path)
    hand = {
        "id": "h001",
        "quote": first.JOIN.join(rows[0].quotes),
        "sentence": "It weighs well over three kilograms.",
        "label": "unsupported",
        "written_by": BOTH,
        "hand_written": "e001",
    }
    _agree(sheet, {"e001": "supported", "e002": "supported", "e003": "unsupported"}, extra=[hand])
    earlier = tmp_path / "first.json"
    earlier.write_text(json.dumps({"sentences": 20, "model": {"kept_supported": 0.9375}, "quote_rule": {}}), "utf-8")
    monkeypatch.setattr(first, "EVIDENCE_OUT", earlier)
    record = es2.measure(sheet, records, scorer=_Scorer(), products=_products(), min_unsupported=0)
    assert (record["sentences"], record["hand_written"]) == (4, 1)
    assert record["model"]["kept_supported"] == 1.0  # e001 and e002
    assert record["model"]["caught_unsupported"] == 0.5  # h001 caught, e003 kept
    assert record["model_app_sentences_only"]["unsupported"] == 1
    assert record["first_sheet"]["sentences"] == 20
    assert record["nli_on_by_default"] is False
    assert [m["id"] for m in record["measures"]] == [
        "citation.evidence.kept_supported",
        "citation.evidence.caught_unsupported",
    ]
    assert all(m["unit"] == "rate" and m["status"] == "measured" and m["value"] is not None for m in record["measures"])
    assert all(m["source"].startswith("backend/evals/citation/evidence_sheet_2") for m in record["measures"])
    assert len(record["commit"]) >= 7  # thresholds.yaml dates each floor to its commit
    from evals.thresholds import PLAN_TARGETS, RECORDS, build, rule_for

    assert set(build([{**record, "file": "x.json"}])["measures"]) == {m["id"] for m in record["measures"]}

    assert es2.OUT in RECORDS
    assert all(PLAN_TARGETS[m["id"]][0] == 0.8 for m in record["measures"])  # D-91's 80%, as the plan's target
    assert all(rule_for(m).margin.startswith("0.05 below") for m in record["measures"])
    assert record["labelled_by"] == BOTH
    assert {v["id"] for v in record["verdicts"]} == {"e001", "e002", "e003", "h001"}


def test_the_measure_without_a_first_record_or_threshold(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sheet, records, _ = _write(tmp_path)
    _agree(sheet, {i: "supported" for i in ("e001", "e002", "e003")})
    monkeypatch.setattr(first, "EVIDENCE_OUT", tmp_path / "none.json")
    record = es2.measure(sheet, records, scorer=_Scorer(), products=_products(), min_unsupported=0)
    assert record["first_sheet"] is None
    assert [m["id"] for m in record["measures"]] == ["citation.evidence.kept_supported"]  # nothing to catch
    import app.explain.nli_settings as nli_settings
    from tests.unit.explain.test_stage import _settings

    monkeypatch.setattr(nli_settings, "load_nli_settings", lambda env: _settings(threshold=None))
    with pytest.raises(SystemExit, match="no threshold"):
        es2.measure(sheet, records, scorer=_Scorer(), products=_products(), min_unsupported=0)


def test_the_measure_defaults_to_the_pinned_model_and_the_recorded_products(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.explain.nli as nli

    sheet, records, _ = _write(tmp_path)
    _agree(sheet, {i: "supported" for i in ("e001", "e002", "e003")})
    monkeypatch.setattr(nli, "load_nli", lambda settings: _Scorer())
    monkeypatch.setattr(first, "recorded_products", _products)
    assert es2.measure(sheet, records, min_unsupported=0)["sentences"] == 3


def test_main_writes_the_blank_sheet_from_the_recorded_products(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.presearch

    monkeypatch.setattr(app.presearch, "default_llm", lambda: "an llm")
    monkeypatch.setattr(es2, "asker", lambda llm: _ask)
    monkeypatch.setattr(first, "recorded_products", _products)
    monkeypatch.setattr(es2, "SHEET", tmp_path / "s.csv")
    monkeypatch.setattr(es2, "RECORDS", tmp_path / "s.json")
    monkeypatch.setattr(es2, "write", lambda rows: written.extend(rows))
    written: list[first.Row] = []
    assert es2.main(["--write"]) == 0
    assert len(written) == 4
    monkeypatch.setattr(first, "recorded_products", lambda: [])
    assert es2.main(["--write"]) == 1


def test_main_measures_and_writes_the_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "results" / "citation-evidence-2.json"
    monkeypatch.setattr(es2, "OUT", out)
    found = {"sentences": 1, "hand_written": 0, "model": {}, "nli_on_by_default": True, "measures": []}
    monkeypatch.setattr(es2, "measure", lambda: found)
    assert es2.main(["--measure"]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == found


def test_run_as_a_module_it_asks_for_a_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy
    import sys
    import warnings

    monkeypatch.setattr(sys, "argv", ["evidence_sheet_2"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        with pytest.raises(SystemExit) as stopped:
            runpy.run_module("evals.citation.evidence_sheet_2", run_name="__main__")
    assert stopped.value.code == 2  # argparse: --write or --measure is required


def test_a_hand_written_row_needs_a_sentence_of_its_own(tmp_path: Path) -> None:
    sheet, records, rows = _write(tmp_path)
    copy = {
        "id": "h001",
        "quote": first.JOIN.join(rows[0].quotes),
        "sentence": rows[0].sentence.upper(),
        "label": "unsupported",
        "written_by": BOTH,
        "hand_written": "e001",
    }
    _agree(sheet, {i: "supported" for i in ("e001", "e002", "e003")}, extra=[copy])
    with pytest.raises(SheetProblem, match="h001: its sentence is e001's own"):
        es2.load(sheet, records, 0)


def test_a_sheet_with_too_few_unsupported_rows_is_not_measured(tmp_path: Path) -> None:
    sheet, records, _ = _write(tmp_path)
    _agree(sheet, {"e001": "supported", "e002": "supported", "e003": "unsupported"})
    with pytest.raises(SheetProblem) as caught:
        es2.load(sheet, records)
    assert caught.value.problems == [
        "only 1 rows are unsupported: add hand-written rows until about 25 are (at least 20), or the caught share "
        "means nothing"
    ]
    assert es2.MIN_UNSUPPORTED == 20
    assert len(es2.load(sheet, records, 1)) == 3


def test_the_committed_sheet_loads_and_its_record_is_its_measure() -> None:
    """The agreed sheet in the repository passes every rule, and the committed record was measured on it."""
    labelled = es2.load()
    assert len(labelled) == 85
    assert sum(not item.supported for item in labelled) >= es2.MIN_UNSUPPORTED
    assert sum(item.hand_written for item in labelled) == 22
    record = json.loads(es2.OUT.read_text(encoding="utf-8"))
    assert {v["id"]: v["supported"] for v in record["verdicts"]} == {i.row.id: i.supported for i in labelled}
    assert {v["id"]: v["hand_written"] for v in record["verdicts"]} == {i.row.id: i.hand_written for i in labelled}
    found = first.shares([(bool(v["supported"]), bool(v["model_kept"])) for v in record["verdicts"]])
    assert json.loads(json.dumps(found)) == record["model"]  # the intervals are tuples until written
    assert {m["id"]: m["value"] for m in record["measures"]} == {
        es2.MEASURE_IDS[key]: found[key] for key in ("kept_supported", "caught_unsupported")
    }
    assert record["nli_on_by_default"] is first.meets(found)
