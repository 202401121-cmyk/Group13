"""S6-16's replay report (US-14, US-17): what the unit check changes in the five recorded runs.

Each of US-49's recordings (tests/fixtures/recorded/gate_*) is replayed offline twice, as the quality gate replays it
(evals/gate.py): once with the unit check (a claimed value is kept for a criterion only when its unit fits it,
app/extract/parsing.py) and once without it, as before S6-16. The report lists every claimed value whose criterion
changed or that was dropped, every value the shown products end with that changed, and the top picks, before and after.
Nothing is sent anywhere, and the recordings hold made-up requests only.

With --capacity it is S6-18's report (D-108): each recording is replayed with the unit check both times, first with its
recorded rubric (as S6-16 left it), then with the criteria its category's fixed set has gained since (battery_capacity
for a phone or a laptop) added at their default weights, so a value in mAh read as a battery life can move to it.

Run from backend/:  python -m evals.units_replay [--capacity] [--write]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

from app.contracts import Rubric, SearchResult, WeightedCriterion, normalize
from app.criteria.fallback import fallback_criteria

from .gate import RECORDED, Replay, no_network, recordings, replay

OUT = Path(__file__).resolve().parent / "results" / "s6-16-units-replay.json"
OUT_CAPACITY = Path(__file__).resolve().parent / "results" / "s6-18-battery-capacity-replay.json"
TOP = 3


@contextmanager
def without_the_check() -> Iterator[None]:
    """Extraction as on main: every claimed value kept for the criterion the model gave it."""
    with mock.patch("app.extract.parsing._fitted", lambda item, *_: item):
        yield


def with_the_sets_new_criteria(rubric: Rubric) -> Rubric:
    """A rubric built on its category's fixed set, with each criterion the set has gained since (S6-18:
    battery_capacity), at the criterion's default weight, as a shopper who skips its question gets it; every share
    worked out again. A rubric with a key the set lacks was generated, so it gets nothing: the set doesn't reach it."""
    have = {w.key for w in rubric.weights}
    fixed = fallback_criteria(rubric.category).criteria
    new = [c for c in fixed if c.key not in have]
    if not new or not have <= {c.key for c in fixed}:
        return rubric
    rows = [w.model_dump() for w in rubric.weights]
    rows += [
        WeightedCriterion(key=c.key, weight=c.default_weight, normalized=0, origin="default").model_dump() for c in new
    ]
    shares = normalize({row["key"]: row["weight"] for row in rows})
    return Rubric.model_validate(
        {**rubric.model_dump(), "weights": [{**r, "normalized": shares[r["key"]]} for r in rows]}
    )


def claims(rp: Replay) -> set[tuple[str, str, str, str]]:
    """Each claimed value as (product, criterion, value, unit): text only, from the recorded pages."""
    return {
        (c.product_mention, c.criterion_key or "", str(c.value), c.unit or "")
        for result in rp.results
        for c in result.claims
        if c.value is not None
    }


def values(result: SearchResult) -> dict[tuple[str, str], str]:
    """The value each shown product ends with on each criterion, by product name."""
    names = {s.product.id: s.product.name for s in result.products}
    return {
        (names[s.product.id], v.criterion_key): str(v.value)
        for s in result.products
        for v in s.values
        if v.value is not None
    }


def top(result: SearchResult) -> list[str]:
    names = {s.product.id: s.product.name for s in result.products}
    ranked = result.decision.ranked if result.decision is not None else []
    return [names.get(r.product_id, r.product_id) for r in ranked[:TOP]]


RANKS = 10  # S6-18's record: the first ranks, before and after, with what orders them


def ranking(result: SearchResult, also: Collection[str] = ()) -> list[dict[str, Any]]:
    """The first RANKS ranked products and any named in `also`: rank, score, coverage, confidence and chance of being
    first, which decide orders by (then score, coverage and id)."""
    names = {s.product.id: s.product.name for s in result.products}
    ranked = result.decision.ranked if result.decision is not None else []
    return [
        {
            "product": names.get(r.product_id, r.product_id),
            "rank": r.rank,
            "score": r.score,
            "coverage": r.coverage,
            "confidence": r.confidence,
            "chance_first": r.chance_first,
        }
        for r in ranked
        if r.rank <= RANKS or names.get(r.product_id) in also
    ]


def compare(name: str, before: Replay, after: Replay, detail: bool = False) -> dict[str, Any]:
    """One recording's changes: claims whose criterion changed or that went, final values that changed, top picks.
    With `detail` (S6-18), each side's first ranks and the products whose values changed, with what orders them."""
    gone = sorted(claims(before) - claims(after))
    came = sorted(claims(after) - claims(before))
    old, new = values(before.result), values(after.result)
    changed = [
        {"product": product, "criterion": key, "before": old.get((product, key)), "after": new.get((product, key))}
        for product, key in sorted(set(old) | set(new))
        if old.get((product, key)) != new.get((product, key))
    ]
    row: dict[str, Any] = {
        "recording": name,
        "claims_before": len(claims(before)),
        "claims_after": len(claims(after)),
        "claims_gone": [list(c) for c in gone],
        "claims_moved_in": [list(c) for c in came],
        "values_changed": changed,
        "top_before": top(before.result),
        "top_after": top(after.result),
    }
    if detail:
        touched = {str(v["product"]) for v in changed}
        row["ranks_before"] = ranking(before.result, touched)
        row["ranks_after"] = ranking(after.result, touched)
    return row


def run(
    folders: Sequence[Path] | None = None, replay_one: Callable[..., Replay] = replay, capacity: bool = False
) -> list[dict[str, Any]]:
    """S6-16's report: without the unit check, then with it. With `capacity`, S6-18's: the recorded rubric, then the
    rubric with its set's new criteria, the unit check on both times."""
    out = []
    with no_network():
        for folder in folders if folders is not None else recordings(RECORDED):
            if capacity:
                before, after = replay_one(folder), replay_one(folder, rubric=with_the_sets_new_criteria)
            else:
                with without_the_check():
                    before = replay_one(folder)
                after = replay_one(folder)
            out.append(compare(folder.name, before, after, detail=capacity))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.units_replay", description="S6-16's replay report")
    parser.add_argument("--write", action="store_true", help=f"write {OUT.name} ({OUT_CAPACITY.name} with --capacity)")
    parser.add_argument("--capacity", action="store_true", help="S6-18: the recordings with battery_capacity added")
    args = parser.parse_args(argv)
    report = run(capacity=args.capacity)
    for row in report:
        print(
            f"{row['recording']}: claims {row['claims_before']} -> {row['claims_after']}, "
            f"{len(row['claims_gone'])} gone, {len(row['claims_moved_in'])} moved in, "
            f"{len(row['values_changed'])} values changed; top {row['top_before']} -> {row['top_after']}"
        )
    if args.write:
        (OUT_CAPACITY if args.capacity else OUT).write_bytes(
            (json.dumps({"recordings": report}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
