"""S6-16's replay report (US-14, US-17): what the unit check changes in the five recorded runs.

Each of US-49's recordings (tests/fixtures/recorded/gate_*) is replayed offline twice, as the quality gate replays it
(evals/gate.py): once with the unit check (a claimed value is kept for a criterion only when its unit fits it,
app/extract/parsing.py) and once without it, as on main. The report lists every claimed value whose criterion changed
or that was dropped, every value the shown products end with that changed, and the top picks, before and after.
Nothing is sent anywhere, and the recordings hold made-up requests only.

Run from backend/:  python -m evals.units_replay [--write]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

from app.contracts import SearchResult

from .gate import RECORDED, Replay, no_network, recordings, replay

OUT = Path(__file__).resolve().parent / "results" / "s6-16-units-replay.json"
TOP = 3


@contextmanager
def without_the_check() -> Iterator[None]:
    """Extraction as on main: every claimed value kept for the criterion the model gave it."""
    with mock.patch("app.extract.parsing._fitted", lambda item, *_: item):
        yield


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


def compare(name: str, before: Replay, after: Replay) -> dict[str, Any]:
    """One recording's changes: claims whose criterion changed or that went, final values that changed, top picks."""
    gone = sorted(claims(before) - claims(after))
    came = sorted(claims(after) - claims(before))
    old, new = values(before.result), values(after.result)
    changed = [
        {"product": product, "criterion": key, "before": old.get((product, key)), "after": new.get((product, key))}
        for product, key in sorted(set(old) | set(new))
        if old.get((product, key)) != new.get((product, key))
    ]
    return {
        "recording": name,
        "claims_before": len(claims(before)),
        "claims_after": len(claims(after)),
        "claims_gone": [list(c) for c in gone],
        "claims_moved_in": [list(c) for c in came],
        "values_changed": changed,
        "top_before": top(before.result),
        "top_after": top(after.result),
    }


def run(folders: Sequence[Path] | None = None, replay_one: Callable[[Path], Replay] = replay) -> list[dict[str, Any]]:
    out = []
    with no_network():
        for folder in folders if folders is not None else recordings(RECORDED):
            with without_the_check():
                before = replay_one(folder)
            out.append(compare(folder.name, before, replay_one(folder)))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.units_replay", description="S6-16's replay report")
    parser.add_argument("--write", action="store_true", help=f"write {OUT.name}")
    args = parser.parse_args(argv)
    report = run()
    for row in report:
        print(
            f"{row['recording']}: claims {row['claims_before']} -> {row['claims_after']}, "
            f"{len(row['claims_gone'])} gone, {len(row['claims_moved_in'])} moved in, "
            f"{len(row['values_changed'])} values changed; top {row['top_before']} -> {row['top_after']}"
        )
    if args.write:
        OUT.write_bytes((json.dumps({"recordings": report}, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
