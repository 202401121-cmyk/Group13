"""S5-4c Part B (D-91): a fresh, double-labelled sheet of evidence sentences, to confirm the citation check's
on-by-default rule on today's explanations.

Run from backend/:
  python -m evals.citation.evidence_sheet_2 --write     live: public-route LLM calls only; writes the blank sheet
  python -m evals.citation.evidence_sheet_2 --measure   offline: the agreed sheet against the check

--write: the five recorded runs are replayed offline (evals/gate.py), and their products taken in turn by rank, as for
the first sheet (evidence_sheet.py). Each gets the stage's own evidence call (its prompt, the public route, code's
rules), with one change agreed for this sheet (29 Nov 2026): every criterion the product has public quotes for is a
topic, not only its top 3 and trade-off. The prompt allows one sentence a topic, so the stage's own topics give at most
24 sentences; this gives about 76, one call a product (44). Up to COUNT rows; a sheet that holds a label is never
written over.

The people's part (D-55), never a tool's: two people each label every row alone, in separate copies, then agree the
rows they differ on. For this sheet they are Om Pandya and Rushiraj Navar (Om in Jhanvi Barot's place, Om's decision of
29 Nov 2026; LABELLERS). Fewer than 20 rows that look wrong: Rushiraj and Om add deliberately wrong sentences by hand
for the same quotes, until about 25 rows are expected unsupported. Such a row has an id h001, h002 ..., the quote
cell of the row whose quotes it uses, and that row's id in hand_written. The agreed file names both labellers in
every row's written_by.

--measure: each row through the model check (its threshold, code's numbers taken out) and the 6-word rule. The share
of the supported kept and of the unsupported caught, each with a 95% interval, beside the first sheet's. NLI stays on
by default only if the model keeps and catches 80% or more (D-91). Writes evals/results/citation-evidence-2.json, whose
measures evals/thresholds.py turns into floors.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.contracts import Claim, DataClass, Difficulty, LLMClient, LLMTask, LLMUnavailable
from app.entities.clustering import product_id_for
from app.explain.check import checked_by_model, checked_by_quotes
from app.explain.evidence import MAX_QUOTES, EvidenceRequest, Quoted, community_quotes, is_community
from app.explain.facts import ProductFacts, label
from app.explain.nli import PairScorer
from app.explain.parsing import TEXT_MAX, TEXT_MIN, Draft, RawEvidence, drafts_from
from app.explain.prompts import SYSTEM_PROMPT, evidence_message
from app.explain.stage import OUTPUT_TOKENS

from ..run_baselines import RESULTS_DIR
from . import evidence_sheet as first
from .pairs import LABELS, SheetProblem

HERE = Path(__file__).resolve().parent
SHEET = HERE / "evidence_sheet_2.csv"
RECORDS = HERE / "evidence_sheet_2.json"
OUT = RESULTS_DIR / "citation-evidence-2.json"
COLUMNS = ("id", "quote", "sentence", "label", "written_by", "hand_written")
COUNT = 100
MIN_UNSUPPORTED = 20  # fewer, and the share caught has too wide a range to decide on (S5-4c item 6)
HAND_ID = re.compile(r"h\d{3}")
LABELLERS = ("Om Pandya", "Rushiraj Navar")  # this sheet's two (Om, 29 Nov 2026); the first sheet's are pairs.WRITERS
SOURCE = "backend/evals/citation/evidence_sheet_2.csv (the agreed second sheet), app.explain.check, app.explain.nli"
MEASURE_IDS = {
    "kept_supported": "citation.evidence.kept_supported",
    "caught_unsupported": "citation.evidence.caught_unsupported",
}

Row = first.Row


@dataclass(frozen=True)
class Labelled:
    row: Row
    supported: bool
    hand_written: bool


def wide_request(facts: ProductFacts, claims: Sequence[Claim]) -> EvidenceRequest | None:
    """The evidence call's request with every criterion this product has public quotes for: evidence_request's own
    rules (public quotes only, at most MAX_QUOTES a criterion, each once, the name its quotes use most) otherwise."""
    public = sorted(
        (
            c
            for c in claims
            if not c.is_product_type
            and c.criterion_key is not None
            and not is_community(c)
            and product_id_for(c.product_mention) == facts.product_id
        ),
        key=lambda c: c.id,
    )
    if not public:
        return None
    quotes: list[Quoted] = []
    for key in sorted({c.criterion_key for c in public if c.criterion_key is not None}):
        seen: set[str] = set()
        for c in (c for c in public if c.criterion_key == key):
            text = c.quote.strip()
            if text.casefold() in seen:
                continue
            seen.add(text.casefold())
            quotes.append(Quoted(f"q{len(quotes) + 1}", c.id, key, text))
            if len(seen) == MAX_QUOTES:
                break
    names = Counter(c.product_mention.strip() for c in public)
    name = max(dict.fromkeys(c.product_mention.strip() for c in public), key=names.__getitem__)
    labels = {key: facts.labels.get(key, label(key)) for key in dict.fromkeys(q.key for q in quotes)}
    return EvidenceRequest(facts.product_id, name, labels, tuple(quotes))


def asker(llm: LLMClient) -> first.Ask:
    """The stage's own evidence call on the wide request, then code's rules ([] when no provider answered)."""

    def ask(facts: ProductFacts, claims: list[Claim]) -> list[Draft]:
        request = wide_request(facts, claims)
        if request is None:
            return []
        try:
            answer = llm.complete(
                LLMTask.WRITE_EVIDENCE,
                SYSTEM_PROMPT,
                evidence_message(request),
                RawEvidence,
                data_class=DataClass.PUBLIC,
                difficulty=Difficulty.MEDIUM,
                max_output_tokens=OUTPUT_TOKENS,
            )
        except LLMUnavailable:
            return []
        drafts, _ = drafts_from(answer, request, facts, community_quotes(facts, claims))
        return drafts

    return ask


def write(rows: Sequence[Row], sheet: Path = SHEET, records: Path = RECORDS) -> None:
    """The blank sheet (no label, no labeller, no hand-written row) and its records. Never over a labelled sheet."""
    if first._labelled(sheet):
        raise SheetProblem([f"{sheet.name} already holds labels; it is never written over"])
    with sheet.open("w", encoding="utf-8", newline="") as file:
        out = csv.writer(file, lineterminator="\n")
        out.writerow(COLUMNS)
        out.writerows([r.id, first.JOIN.join(r.quotes), r.sentence, "", "", ""] for r in rows)
    records.write_bytes((json.dumps([asdict(r) for r in rows], indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def both_labellers(text: str) -> bool:
    """written_by names both of LABELLERS, in any order, and no one else."""
    names = [n.strip().casefold() for n in re.split(r"\s*(?:,|;|&|\band\b)\s*", text.strip()) if n.strip()]
    return sorted(names) == sorted(w.casefold() for w in LABELLERS)


def load(sheet: Path = SHEET, records: Path = RECORDS, min_unsupported: int = MIN_UNSUPPORTED) -> list[Labelled]:
    """Every row with its agreed label, or SheetProblem naming every row not ready."""
    rows = {row.id: row for row in first.rows_of(records)}
    with sheet.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise SheetProblem([f"the columns are {reader.fieldnames}, not {list(COLUMNS)}"])
        found = list(reader)
    problems: list[str] = []
    out: list[Labelled] = []
    seen: set[str] = set()
    for line in found:
        id_ = (line.get("id") or "").strip()
        quote = (line.get("quote") or "").strip()
        sentence = " ".join((line.get("sentence") or "").split())
        label_ = (line.get("label") or "").strip().casefold()
        base_id = (line.get("hand_written") or "").strip()
        wrong: list[str] = []
        if id_ in seen:
            wrong.append("the id is used twice")
        seen.add(id_)
        if HAND_ID.fullmatch(id_):
            base = rows.get(base_id)
            if base is None:
                wrong.append("hand_written must name the app row whose quotes it uses")
            elif quote != first.JOIN.join(base.quotes):
                wrong.append(f"its quote is not {base_id}'s")
            if not TEXT_MIN <= len(sentence) <= TEXT_MAX:
                wrong.append(f"its sentence must be {TEXT_MIN} to {TEXT_MAX} characters")
            elif base is not None and sentence.casefold() == base.sentence.casefold():
                wrong.append(f"its sentence is {base_id}'s own: a hand-written row needs a new one")
            row = replace(base, id=id_, sentence=sentence) if base is not None else None
        else:
            row = rows.get(id_)
            if row is None:
                problems.append(f"{id_ or 'a row with no id'}: not one of the sheet's ids")
                continue
            if base_id:
                wrong.append("an app row's hand_written must be empty")
            if sentence != row.sentence or quote != first.JOIN.join(row.quotes):
                wrong.append("its sentence or quote is not the one written")
        if label_ not in LABELS:
            wrong.append("the label is not supported or unsupported")
        if not both_labellers(line.get("written_by") or ""):
            wrong.append(f"written_by must name both {' and '.join(LABELLERS)}")
        problems += [f"{id_}: {why}" for why in wrong]
        if not wrong and row is not None:
            out.append(Labelled(row, LABELS[label_], HAND_ID.fullmatch(id_) is not None))
    missing = sorted(set(rows) - seen)
    if missing:
        problems.append(f"{len(missing)} ids are missing: {', '.join(missing)}")
    unsupported = sum(not item.supported for item in out)
    if not problems and unsupported < min_unsupported:
        problems.append(
            f"only {unsupported} rows are unsupported: add hand-written rows until about 25 are (at least "
            f"{min_unsupported}), or the caught share means nothing"
        )
    if problems:
        raise SheetProblem(problems)
    return out


def _first_sheet() -> dict[str, Any] | None:
    if not first.EVIDENCE_OUT.exists():
        return None
    record = json.loads(first.EVIDENCE_OUT.read_text(encoding="utf-8"))
    return {"sentences": record.get("sentences"), "model": record.get("model"), "quote_rule": record.get("quote_rule")}


def measure(
    sheet: Path = SHEET,
    records: Path = RECORDS,
    *,
    scorer: PairScorer | None = None,
    products: Sequence[first.Product] | None = None,
    min_unsupported: int = MIN_UNSUPPORTED,
) -> dict[str, Any]:
    from app.explain.nli import load_nli
    from app.explain.nli_settings import load_nli_settings
    from scripts.eval_trust import current_commit

    settings = load_nli_settings(env={})
    if settings.threshold is None:
        raise SystemExit("config/nli.yaml has no threshold")
    labelled = load(sheet, records, min_unsupported)
    model = scorer if scorer is not None else load_nli(settings)
    facts = {(run, f.product_id): f for run, f, _ in (products if products is not None else first.recorded_products())}
    verdicts: list[dict[str, Any]] = []
    for item in labelled:
        product = facts[(item.row.run, item.row.product_id)]
        (by_model,) = checked_by_model([item.row.draft()], product, model, settings.threshold, 60.0)
        (by_quote,) = checked_by_quotes([item.row.draft()], settings.quoted_words)
        verdicts.append(
            {
                "id": item.row.id,
                "supported": item.supported,
                "hand_written": item.hand_written,
                "model_kept": by_model,
                "quote_rule_kept": by_quote,
            }
        )

    def shares(rows: Sequence[dict[str, Any]], verdict: str) -> dict[str, Any]:
        return first.shares([(bool(v["supported"]), bool(v[verdict])) for v in rows])

    app_rows = [v for v in verdicts if not v["hand_written"]]
    found = shares(verdicts, "model_kept")
    on = first.meets(found)
    return {
        "generated": datetime.now(UTC).date().isoformat(),
        "commit": current_commit(),
        "runner": "python -m evals.citation.evidence_sheet_2 --measure (offline; the model from backend/.cache/nli/)",
        "sentences": len(verdicts),
        "hand_written": len(verdicts) - len(app_rows),
        "threshold": settings.threshold,
        "model": found,
        "model_app_sentences_only": shares(app_rows, "model_kept"),
        "quote_rule": shares(verdicts, "quote_rule_kept"),
        "first_sheet": _first_sheet(),
        "targets": {"kept_supported": first.KEPT_TARGET, "caught_unsupported": first.CAUGHT_TARGET},
        "nli_on_by_default": on,
        "labelled_by": " and ".join(LABELLERS),
        "measures": [
            {
                "id": MEASURE_IDS[key],
                "value": found[key],
                "unit": "rate",
                "status": "measured",
                "source": SOURCE,
                "detail": f"{key.replace('_', ' ')} by the citation check on the second sheet's {len(verdicts)} "
                "agreed sentences (US-22, D-91)",
            }
            for key in ("kept_supported", "caught_unsupported")
            if found[key] is not None
        ],
        "verdicts": verdicts,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.citation.evidence_sheet_2", description=(__doc__ or "").split("\n")[0]
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="live: write the blank sheet from public-route calls")
    mode.add_argument("--measure", action="store_true", help="offline: the agreed sheet against the check")
    args = parser.parse_args(argv)
    if args.write:
        from app.presearch import default_llm

        rows = first.collect(first.recorded_products(), asker(default_llm()), count=COUNT)
        write(rows)
        print(f"{len(rows)} sentences written to {SHEET.as_posix()} (and {RECORDS.name})")
        return 0 if rows else 1
    record = measure()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes((json.dumps(record, indent=2) + "\n").encode("utf-8"))
    print(json.dumps({k: record[k] for k in ("sentences", "hand_written", "model", "nli_on_by_default")}, indent=2))
    print(f"Written: {OUT.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
