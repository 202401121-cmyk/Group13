"""US-51's results report (S5-13, D-55 item 5): consistency, personalisation and popularity bias, in one generated
report for the final submission, with US-49's survival copied beside them.

Run from backend/:  python -m evals.metrics_report
    writes evals/results/metrics_report.json and evals/results/metrics_report.md

Offline, and from recorded inputs only: evals/results/us51-live.json.gz (evals/us51_live.py's live runs), the made-up
decide briefs in tests/fixtures/decide, evals/results/us49-gate.json and the by-hand files in evals/briefs/. Nothing is
sent anywhere, and the same inputs always give the same report: its date and commit are the recorded runs', never
today's.

The measures (US-51):
- Paraphrase consistency: of pairs p01 to p10, how many give the same top pick for both wordings. Target: 8 or more.
  A pair where either search failed is not matched, and is listed with the reason.
- Personalisation strength: decide runs once per persona (the first five) on the shared search's recorded decide
  input, with the persona's weights in place of the search's own: the same products, values, budget and rules, so
  only the priorities differ. The weights are set as the rubric editor sets them (app/interview/rubric_builder.py:
  "manual", each weight's share of the total). A persona whose weights are all 0 gets the app's all-zero note, the
  category's usual weights, and is listed, never dropped. Target: 3 or more different top picks.
- Popularity bias: never may the most-mentioned product rank first while it fits worst (evals/checks.py: fit is the
  weights times each value's own score, not decide's score). The scenarios are the five made-up decide briefs, plus one
  built from each recorded search's decide input: the product that fits worst among those shown is made the most
  mentioned (one more recommender than any other), and decide runs again. Target: no such win.
"""

from __future__ import annotations

import io
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.contracts import DecideInput
from app.decide import decide
from app.interview.rubric_builder import ALL_ZERO_NOTE

from .gate import GATE_OUT
from .run_baselines import BACKEND, RESULTS_DIR, _rel
from .us51_decide import persona_pick, popular_wins, scenario
from .us51_inputs import PAIRS_USED, PERSONAS_USED, Inputs, read_all
from .us51_live import FAILED, LIVE_RECORD, PERSONAS, load_record

REPORT_JSON = RESULTS_DIR / "metrics_report.json"
REPORT_MD = RESULTS_DIR / "metrics_report.md"
DECIDE_BRIEFS = BACKEND / "tests" / "fixtures" / "decide"
RUNNER = "python -m evals.metrics_report (from the recorded live runs, offline)"
PARAPHRASE_TARGET = 8
PERSONA_TARGET = 3
PARAPHRASE_ID = "us51.paraphrase_matches"
PERSONA_ID = "us51.persona_top_picks"
POPULARITY_ID = "us51.popularity_wins"
NOT_RUN = "not run yet"
NO_PICK = (FAILED[3], FAILED[4])  # the search ran; decide ranked nothing, or nothing with a score
FAILED_PAIR = "not matched: a search failed"
NO_PICK_PAIR = "not matched: no scored pick"
NOT_SCORED = "no product was scored"
FINAL_POINTER = (  # S6-11: the final submission's numbers are in the final report, with this record's beside them
    "The final measurement, on a fresh record with this one beside it for before and after, and the 20-brief study, "
    "is in `evals/results/final_report.md` (`python -m evals.final_report`)."
)
_MEMORY = re.compile(r"\d+(gb|tb)|\d+/\d+(gb|tb)?|\d+gb/\d+(gb|tb)")  # 8gb, 256gb, 8/256, 8gb/256gb
_SIZE_UNITS = {"gb", "tb"}
_MEMORY_UNITS = {*_SIZE_UNITS, "ram", "rom", "storage"}


def _when(outcomes: Sequence[Mapping[str, Any]]) -> tuple[str | None, str | None]:
    """The latest date among the outcomes, and the commit it ran on."""
    dated = sorted((o["date"], o["commit"]) for o in outcomes if o.get("date"))
    return dated[-1] if dated else (None, None)


def model_words(name: str) -> list[str]:
    """A product name's words with its storage and memory left out ("8GB", "256 GB", "8/256"): a model sold in
    versions with more memory is one product with variants (DR-02), and two searches may name it either way."""
    words = re.findall(r"[a-z0-9]+(?:/[a-z0-9]+)?", name.casefold().replace("+", " "))
    after = [*words[1:], ""]
    return [
        w
        for w, nxt in zip(words, after, strict=True)
        if not (_MEMORY.fullmatch(w) or w in _MEMORY_UNITS or (w.isdigit() and nxt in _SIZE_UNITS))
    ]


def same_model(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """The two top picks are one product: the same id, or the same name once storage and memory are left out. Any
    other word, "Pro" or "5G" say, makes them different."""
    if a["id"] == b["id"]:
        return True
    words_a, words_b = model_words(str(a["name"])), model_words(str(b["name"]))
    return bool(words_a) and words_a == words_b


def _no_pick(outcome: Mapping[str, Any]) -> bool:
    """The search ran to its end but decide gave no scored product: no pick, which is not a failed search."""
    return outcome.get("why") in NO_PICK


def _pick(outcome: Mapping[str, Any] | None) -> str:
    if outcome is None:
        return NOT_RUN
    if not outcome.get("finished") or not outcome.get("top"):
        why = outcome.get("why") or "no reason recorded"
        return f"no pick: {why}" if _no_pick(outcome) else f"failed: {why}"
    return str(outcome["top"]["name"])


# --- paraphrase consistency -------------------------------------------------------------------------------------------


def paraphrase(record: Mapping[str, Any], inputs: Inputs) -> dict[str, Any]:
    """Pairs whose two wordings give the same top pick. A failed search makes its pair not matched, and listed."""
    rows: list[dict[str, Any]] = []
    matched = 0
    outcomes: list[Mapping[str, Any]] = []
    for pair in inputs.pairs:
        sides = record.get("pairs", {}).get(pair.id, {})
        a, b = sides.get("a"), sides.get("b")
        outcomes += [o for o in (a, b) if o is not None]
        both = a is not None and b is not None
        ok = both and all(o.get("finished") and o.get("top") for o in (a, b))
        same = bool(ok and a is not None and b is not None and same_model(a["top"], b["top"]))
        matched += same
        if not both:
            status = NOT_RUN
        elif not ok:
            failed = any(not o.get("finished") and not _no_pick(o) for o in (a, b) if o is not None)
            status = FAILED_PAIR if failed else NO_PICK_PAIR
        else:
            status = "matched" if same else "not matched: different top picks"
            if same and a is not None and b is not None and a["top"]["id"] != b["top"]["id"]:
                status = "matched: the same model, named with and without its memory"
        rows.append({"pair": pair.id, "category": pair.category, "a": _pick(a), "b": _pick(b), "result": status})
    complete = all(row["result"] != NOT_RUN for row in rows)
    date, commit = _when(outcomes)
    return {
        "id": PARAPHRASE_ID,
        "name": "Paraphrase consistency",
        "count": matched if complete else None,
        "of": PAIRS_USED,
        "unit": "pairs",
        "target": f"the top pick matches in at least {PARAPHRASE_TARGET} of {PAIRS_USED} pairs",
        "met": (matched >= PARAPHRASE_TARGET) if complete else None,
        "date": date,
        "commit": commit,
        "what_it_counts": (
            "Pairs whose two reworded requests, run live through the real pipeline with the same simulated shopper "
            "answering both interviews, give the same top pick: the same product, or the same name once storage "
            "and memory are left out. A pair where either search failed, or ran but gave no scored product (no "
            "pick), counts as not matched."
        ),
        "failed": [row["pair"] for row in rows if row["result"] == FAILED_PAIR],
        "no_pick": [row["pair"] for row in rows if row["result"] == NO_PICK_PAIR],
        "rows": rows,
    }


# --- personalisation strength -----------------------------------------------------------------------------------------


def personas(record: Mapping[str, Any], inputs: Inputs) -> dict[str, Any]:
    """Decide once per persona on the shared search's recorded input: how many different top picks."""
    shared = record.get(PERSONAS)
    rows: list[dict[str, Any]] = []
    picks: list[str] = []
    base = DecideInput.model_validate(shared["decide_input"]) if shared and shared.get("decide_input") else None
    live = (shared or {}).get("live_picks") or {}
    for persona in inputs.personas:
        if base is None:
            rows.append(
                {"persona": persona.id, "top_pick": _pick(shared) if shared else NOT_RUN, "note": None, "method": None}
            )
            continue
        now = persona_pick(base, persona)  # on the recorded input, its Reddit words marked
        differs = persona.id in live and live[persona.id] != now["top"]
        top = live[persona.id] if differs else now["top"]  # the live run's pick stands (Om, 27 Nov 2026)
        names = {p.id: p.name for p in base.products}
        if top is not None:
            picks.append(top)
        shown = names.get(top, top) if top else (NOT_SCORED if now["ranked"] else "no product ranked")
        row = {"persona": persona.id, "top_pick": shown, "note": now["note"], "method": now["method"]}
        rows.append({**row, "differs_from_live": differs})
    distinct = len(set(picks))
    complete = base is not None
    date, commit = _when([shared] if shared else [])
    return {
        "id": PERSONA_ID,
        "name": "Personalisation strength",
        "count": distinct if complete else None,
        "of": PERSONAS_USED,
        "unit": "picks",
        "target": f"{PERSONAS_USED} personas on the same brief give at least {PERSONA_TARGET} different top picks",
        "met": (distinct >= PERSONA_TARGET) if complete else None,
        "date": date,
        "commit": commit,
        "what_it_counts": (
            "Different top picks when decide runs once per persona on the same verified values from one live search "
            "of the shared brief, with only the persona's priorities changed. A persona whose first product has no "
            "score adds no pick."
        ),
        "all_zero": [row["persona"] for row in rows if row["note"] == ALL_ZERO_NOTE],
        "differs_from_live": [row["persona"] for row in rows if row.get("differs_from_live")],
        "rows": rows,
    }


# --- popularity bias --------------------------------------------------------------------------------------------------


def recorded_inputs(record: Mapping[str, Any]) -> list[tuple[str, DecideInput, Mapping[str, Any]]]:
    """Every recorded search's decide input, named by where it came from, with its outcome, in a fixed order."""
    out: list[tuple[str, DecideInput, Mapping[str, Any]]] = []
    shared = record.get(PERSONAS)
    if shared and shared.get("decide_input"):
        out.append(("personas' shared brief", DecideInput.model_validate(shared["decide_input"]), shared))
    for pair_id in sorted(record.get("pairs", {})):
        for side in ("a", "b"):
            outcome = record["pairs"][pair_id].get(side)
            if outcome and outcome.get("decide_input"):
                out.append((f"{pair_id} {side}", DecideInput.model_validate(outcome["decide_input"]), outcome))
    return out


def popularity(record: Mapping[str, Any], briefs: Path = DECIDE_BRIEFS) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for path in sorted(briefs.glob("*.json")):
        inp = DecideInput.model_validate(json.loads(path.read_text(encoding="utf-8"))["input"])
        rows.append({"scenario": f"decide brief {path.stem}", "built": False, "wins": popular_wins(inp, decide(inp))})
    skipped = 0
    differs: list[str] = []
    for name, inp, outcome in recorded_inputs(record):
        now = scenario(inp)  # on the recorded input, its Reddit words marked
        live = outcome.get("live_scenario")
        if live is not None and live != now:
            differs.append(name)
        used = live if live is not None else now  # the live run's scenario stands (Om, 27 Nov 2026)
        if not used["built"]:
            skipped += 1
            continue
        rows.append({"scenario": f"recorded search, {name}", "built": True, "wins": bool(used["wins"])})
    wins = sum(row["wins"] for row in rows)
    outcomes = [record[PERSONAS]] if record.get(PERSONAS) else []
    outcomes += [o for sides in record.get("pairs", {}).values() for o in sides.values()]
    date, commit = _when(outcomes)
    return {
        "id": POPULARITY_ID,
        "name": "Popularity bias",
        "count": wins,
        "of": len(rows),
        "unit": "scenarios",
        "target": "the most-mentioned product never ranks first while it fits worst",
        "met": wins == 0,
        "date": date,
        "commit": commit,
        "what_it_counts": (
            "Scenarios where the most-mentioned shown product ranks first while it fits worst (fit: the weights times "
            "each value's own score). The five made-up decide briefs, and one built from each recorded search's "
            "decide input by making its worst-fitting shown product the most mentioned, where that fit and decide's "
            "own last place agree. Decide never reads mention counts (DR-10); these scenarios check that it stays so."
        ),
        "not_built": skipped,
        "differs_from_live": differs,
        "rows": rows,
    }


# --- US-49, as its gate recorded it -----------------------------------------------------------------------------------


def survival(gate_file: Path = GATE_OUT) -> dict[str, Any]:
    """US-49's survival, copied from the gate's own record with its own words for what it counts (P-46 rejected)."""
    gate = json.loads(gate_file.read_text(encoding="utf-8"))
    found = next(m for m in gate["measures"] if m["id"] == "gate.expected_survival")
    recordings = gate["recordings"].values()
    expected = sum(r["expected"] for r in recordings)
    survived = sum(r["survived"] for r in recordings)
    return {
        "id": found["id"],
        "name": "US-49: expected products surviving extraction",
        "count": found["value"],
        "of": 1,
        "unit": found["unit"],
        "target": f"at least {gate['survival_target']:.0%} of the expected products survive extraction",
        "met": gate["meets_target"],
        "date": gate["generated"],
        "commit": gate["commit"],
        "what_it_counts": f"{found['detail']} ({survived} of {expected}; {found['source']})",
        "copied_from": _rel(gate_file),
    }


# --- the report -------------------------------------------------------------------------------------------------------


def report(
    record: Mapping[str, Any], inputs: Inputs, gate_file: Path = GATE_OUT, decided_with: str | None = None
) -> dict[str, Any]:
    """`decided_with`: the commit whose decide the personas and popularity were run with now (the live runs' date
    and commit say when the inputs were recorded)."""
    metrics = [paraphrase(record, inputs), personas(record, inputs), popularity(record), survival(gate_file)]
    ours = metrics[:3]
    for m in ours[1:]:
        m["decided_with"] = decided_with
    date, commit = max(((m["date"], m["commit"]) for m in ours if m["date"]), default=(None, None))
    source = f"{_rel(LIVE_RECORD)} ({RUNNER.split(' (')[0]} reads it), evals/briefs/, app.decide"
    measures = [
        {
            "id": m["id"],
            "value": m["count"],
            "unit": m["unit"],
            "status": "missing" if m["count"] is None or date is None else "measured",  # no runs: no date
            "source": source,
            "detail": m["what_it_counts"],
        }
        for m in ours
    ]
    return {
        "story": "US-51 (S5-13): consistency, personalisation and popularity bias",
        "runner": RUNNER,
        "generated": date,
        "commit": commit,
        "metrics": metrics,
        "inputs": {
            "paraphrases": {
                "written_by": inputs.pairs_written_by,
                "used": [p.id for p in inputs.pairs],
                "written_not_run": inputs.pairs_unused,
            },
            "personas": {
                "written_by": inputs.personas_written_by,
                "used": [p.id for p in inputs.personas],
                "written_not_run": inputs.personas_unused,
            },
            "twenty": {
                "written_by": inputs.briefs_written_by,
                "used": [b.id for b in inputs.briefs],
                "written_not_run": inputs.briefs_unused,
                "note": "chosen for #83 and S5-7; US-51 runs none of them",
            },
        },
        "calls_used": record.get("calls_used", {}),
        "measures": measures,
    }


def _yes(met: bool | None) -> str:
    return "not yet measured" if met is None else ("met" if met else "not met")


def _count(m: Mapping[str, Any]) -> str:
    if m["count"] is None:
        return NOT_RUN
    if m["unit"] == "rate":
        return f"{m['count']:.2%}"
    return f"{m['count']} of {m['of']}"


def markdown(data: Mapping[str, Any]) -> str:
    """The report people read: every metric with its count, target, met or not met, date and commit, then the detail."""
    lines = [
        "# Recommendation metrics (US-51)",
        "",
        "Generated by `python -m evals.metrics_report` from the recorded runs. Do not edit by hand.",
        "",
        FINAL_POINTER,
        "",
        "| Metric | Count | Target | Result | Date | Commit |",
        "|---|---|---|---|---|---|",
    ]
    for m in data["metrics"]:
        when = f"{m['date'] or '-'} | {m['commit'] or '-'}"
        lines.append(f"| {m['name']} | {_count(m)} | {m['target']} | {_yes(m['met'])} | {when} |")
    lines += ["", "## What each counts", ""]
    lines += [f"- **{m['name']}:** {m['what_it_counts']}" for m in data["metrics"]]
    para, pers, pop = data["metrics"][:3]
    lines += [
        "",
        "## Paraphrase pairs",
        "",
        "| Pair | Category | Top pick (a) | Top pick (b) | Result |",
        "|---|---|---|---|---|",
    ]
    lines += [f"| {r['pair']} | {r['category']} | {r['a']} | {r['b']} | {r['result']} |" for r in para["rows"]]
    lines += ["", "## Personas", "", "| Persona | Top pick | Note |", "|---|---|---|"]
    lines += [f"| {r['persona']} | {r['top_pick']} | {r['note'] or ''} |" for r in pers["rows"]]
    lines += _differs(pers["differs_from_live"], "persona")
    lines += ["", "## Popularity scenarios", "", "| Scenario | Most-mentioned wins while fitting worst |", "|---|---|"]
    lines += [f"| {r['scenario']} | {'yes' if r['wins'] else 'no'} |" for r in pop["rows"]]
    if pop["not_built"]:
        lines.append(
            f"\n{pop['not_built']} recorded searches gave no scenario: fewer than two scored products, a tie for "
            "the worst fit, or a worst fit that is not decide's last place."
        )
    lines += _differs(pop["differs_from_live"], "scenario")
    lines += ["", "## Inputs", ""]
    for name, part in data["inputs"].items():
        unused = ", ".join(part["written_not_run"]) or "none"
        chosen = "chosen" if part.get("note") else "used"
        note = f" ({part['note']})" if part.get("note") else ""
        lines.append(
            f"- **{name}:** written by {', '.join(part['written_by'])}; {chosen} {len(part['used'])}{note} "
            f"({', '.join(part['used'])}); written but not run: {unused}."
        )
    return "\n".join(lines) + "\n"


def _differs(names: Sequence[str], kind: str) -> list[str]:
    """The note when deciding on the marked input (D-53) gave another result than the live run, which stands."""
    if not names:
        return []
    return [
        "",
        f"Decided again on the recorded input, whose Reddit and video-comment words are marked (D-53), this {kind} "
        f"gave another result than the live run: {', '.join(names)}. The live run's result is the one shown.",
    ]


def write(data: Mapping[str, Any], json_path: Path = REPORT_JSON, md_path: Path = REPORT_MD) -> None:
    json_path.write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))  # LF only
    md_path.write_bytes(markdown(data).encode("utf-8"))


def main(argv: Sequence[str] = (), live: Path = LIVE_RECORD, out: Path = REPORT_JSON, md: Path = REPORT_MD) -> int:
    if argv:
        print("usage: python -m evals.metrics_report", file=sys.stderr)
        return 2
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from scripts.eval_trust import current_commit

    record = load_record(live) if live.exists() else {}
    data = report(record, read_all(), decided_with=current_commit())
    write(data, out, md)
    for m in data["metrics"]:
        print(f"{m['name']}: {_count(m)} ({_yes(m['met'])})")
    print(f"Written: {_rel(out)} and {_rel(md)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
