"""US-31's measure (S6-1, D-103): what the unchecked tier changes, on recorded searches, with no new live search.

Run from backend/:  python -m evals.unchecked_tier      (writes evals/results/unchecked-tier.json)

Decide runs twice on each recorded decide input: as it did before the tier (`tier=False`: a product held only by a rule
it couldn't check stays "can't tell"), and as it does now. The inputs:
- the 21 live searches of US-51 (evals/results/us51-live.json.gz, #180): the paraphrase pairs' 20 and the personas' one;
- the five recorded runs the quality gate replays (tests/fixtures/recorded/gate_*).
For each: products ranked, scored, checked and in the tier, and the top pick. Then US-51's two live metrics again, with
its own rules (evals/metrics_report.py): a pick is a scored top product, and a pair matches when both picks are the same
model. US-51's targets are not moved; the record says whether they would now be met.

#175's records (the early-research runs) were kept outside the repository and hold counts only, not decide's input, so
decide can't be rerun on them; the record quotes their counts.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.contracts import DecideInput, DecideResult

from .metrics_report import PARAPHRASE_TARGET, PERSONA_TARGET, recorded_inputs, same_model
from .run_baselines import RESULTS_DIR, _rel
from .us51_decide import persona_rubric
from .us51_inputs import PAIRS_USED, PERSONAS_USED, Inputs, read_all
from .us51_live import LIVE_RECORD, PERSONAS, load_record

OUT = RESULTS_DIR / "unchecked-tier.json"
RUNNER = "python -m evals.unchecked_tier (offline: decide rerun on recorded decide inputs, before and with the tier)"
EARLY_RECORDS = (
    "#175's early-research records were kept outside the repository and hold counts only, not decide's input, so "
    "decide can't be rerun on them. Its laptop brief held 97 products as can't tell (87 by an unknown price, 10 by an "
    "unknown RAM) and ranked 2, with no score."
)

Decide = Any  # app.decide.decide, passed in so the tests can count its calls


def _decide() -> Decide:
    from app.decide import decide

    return decide


def summary(result: DecideResult, names: Mapping[str, str]) -> dict[str, Any]:
    """What one decision shows: how many ranked, scored, checked and in the tier, and its top pick."""
    tier = [r for r in result.ranked if r.unchecked]
    first = result.ranked[0] if result.ranked else None
    top = first if first is not None and first.score is not None else None
    return {
        "ranked": len(result.ranked),
        "scored": sum(1 for r in result.ranked if r.score is not None),
        "checked": len(result.ranked) - len(tier),
        "tier": len(tier),
        "cant_tell": sum(1 for f in result.filtered if f.group == "cant_tell"),
        "filtered_out": sum(1 for f in result.filtered if f.group == "filtered_out"),
        "top": None
        if top is None
        else {
            "id": top.product_id,
            "name": names.get(top.product_id, top.product_id),
            "checked": not top.unchecked,
            "label": top.label,
        },
    }


def both(inp: DecideInput, decide: Decide) -> dict[str, Any]:
    """The decision before the tier and with it, each summed up."""
    names = {p.id: p.name for p in inp.products}
    return {"before": summary(decide(inp, tier=False), names), "after": summary(decide(inp), names)}


def gate_inputs() -> Iterator[tuple[str, DecideInput]]:
    """Each recorded gate run's decide input, caught as the gate's offline replay hands it to decide."""
    from scripts.export_parity_cases import recorded_inputs as caught

    yield from caught()


def _matched(a: Mapping[str, Any] | None, b: Mapping[str, Any] | None) -> bool:
    return a is not None and b is not None and same_model(a, b)


def paraphrase(rows: Mapping[str, Mapping[str, Any]], inputs: Inputs) -> dict[str, Any]:
    """US-51's paraphrase pairs again, before and with the tier: a pair matches when both sides' picks are the same
    model. A side whose search failed has no decide input, so no pick either way."""
    out: dict[str, Any] = {"before": 0, "after": 0, "after_checked_only": 0, "pairs": []}
    for pair in inputs.pairs:
        sides = {side: rows.get(f"{pair.id} {side}") for side in ("a", "b")}
        row: dict[str, Any] = {"pair": pair.id}
        for when in ("before", "after"):
            tops = [s[when]["top"] if s is not None else None for s in sides.values()]
            same = _matched(tops[0], tops[1])
            out[when] += same
            row[when] = {"a": _name(tops[0]), "b": _name(tops[1]), "matched": same}
            if when == "after" and same and all(t is not None and t["checked"] for t in tops):
                out["after_checked_only"] += 1
        out["pairs"].append(row)
    out["of"] = PAIRS_USED
    out["target"] = PARAPHRASE_TARGET
    out["met_after"] = out["after"] >= PARAPHRASE_TARGET
    return out


def _name(top: Mapping[str, Any] | None) -> str | None:
    if top is None:
        return None
    return f"{top['name']}{'' if top['checked'] else ' (unchecked tier)'}"


def personas(record: Mapping[str, Any], inputs: Inputs, decide: Decide) -> dict[str, Any]:
    """US-51's personalisation again: decide once per persona on the shared search's input, before and with the tier,
    and count the different top picks (a persona whose first product has no score adds none)."""
    shared = record.get(PERSONAS) or {}
    if not shared.get("decide_input"):
        return {"before": None, "after": None, "of": PERSONAS_USED, "target": PERSONA_TARGET, "rows": []}
    base = DecideInput.model_validate(shared["decide_input"])
    names = {p.id: p.name for p in base.products}
    picks: dict[str, list[str]] = {"before": [], "after": []}
    rows: list[dict[str, Any]] = []
    for persona in inputs.personas:
        rubric, _ = persona_rubric(base.rubric, persona)
        inp = DecideInput.model_validate({**base.model_dump(mode="json"), "rubric": rubric.model_dump()})
        row: dict[str, Any] = {"persona": persona.id}
        for when, tier in (("before", False), ("after", True)):
            top = summary(decide(inp, tier=tier), names)["top"]
            if top is not None:
                picks[when].append(top["id"])
            row[when] = _name(top)
        rows.append(row)
    after = len(set(picks["after"]))
    return {
        "before": len(set(picks["before"])),
        "after": after,
        "of": PERSONAS_USED,
        "target": PERSONA_TARGET,
        "met_after": after >= PERSONA_TARGET,
        "rows": rows,
    }


def _totals(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    keys = ("ranked", "scored", "checked", "tier", "cant_tell")
    totals = {when: {k: sum(r[when][k] for r in rows) for k in keys} for when in ("before", "after")}
    for when in ("before", "after"):
        totals[when]["with_a_pick"] = sum(1 for r in rows if r[when]["top"] is not None)
        totals[when]["searches"] = len(rows)
    return totals


def measure(
    record: Mapping[str, Any],
    inputs: Inputs,
    gate: Sequence[tuple[str, DecideInput]],
    decide: Decide | None = None,
) -> dict[str, Any]:
    decide = decide if decide is not None else _decide()
    live = {name: {"input": name, **both(inp, decide)} for name, inp, _ in recorded_inputs(record)}
    runs = [{"input": name, **both(inp, decide)} for name, inp in gate]
    return {
        "generated": datetime.now(UTC).date().isoformat(),
        "runner": RUNNER,
        "story": "US-31 (S6-1, D-103)",
        "sources": [_rel(LIVE_RECORD), "tests/fixtures/recorded/gate_*"],
        "us51_searches": list(live.values()),
        "us51_totals": _totals(list(live.values())),
        "gate_runs": runs,
        "gate_totals": _totals(runs),
        "paraphrase": paraphrase(live, inputs),
        "personalisation": personas(record, inputs, decide),
        "early_research": EARLY_RECORDS,
        "targets_moved": False,
    }


def main(argv: Sequence[str] = (), out: Path = OUT, live: Path = LIVE_RECORD) -> int:
    if argv:
        print("python -m evals.unchecked_tier takes no arguments", file=sys.stderr)
        return 2
    record = measure(load_record(live), read_all(), list(gate_inputs()))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes((json.dumps(record, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    p, s = record["paraphrase"], record["personalisation"]
    print(
        f"US-51 searches, products ranked: {record['us51_totals']['before']['ranked']} before, "
        f"{record['us51_totals']['after']['ranked']} with the tier"
    )
    print(
        f"Paraphrase consistency: {p['before']} of {p['of']} before, {p['after']} with the tier (target {p['target']})"
    )
    print(f"Personalisation: {s['before']} of {s['of']} before, {s['after']} with the tier (target {s['target']})")
    print(f"Written: {_rel(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
