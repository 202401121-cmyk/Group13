"""The stage-pair labels (evals/pairs.py): draft rows are never labels, and a variant beside a different is mixed."""

from __future__ import annotations

from pathlib import Path

from evals import pairs

HEADER = "pair_id,left_title,right_title,category,product_family,label,labeller,labelled_at,notes\n"


def test_a_draft_row_is_skipped_and_a_variant_beside_a_different_is_mixed(tmp_path: Path) -> None:
    (tmp_path / "batches").mkdir()
    (tmp_path / "batches" / "agree-2.pairs.csv").write_text("pair_id\n", encoding="utf-8")
    (tmp_path / "agree-2.machine-a.csv").write_text(
        HEADER
        + "p1,Vela X1,Vela X1 Pro,phone,vela,variant,Machine A,2026-11-10,\n"
        + "p2,Kite 3,Kite 3 Max,phone,kite,same,Proposed-Draft,2026-11-10,\n",
        encoding="utf-8",
    )
    (tmp_path / "agree-2.machine-b.csv").write_text(
        HEADER + "p1,Vela X1,Vela X1 Pro,phone,vela,different,Machine B,2026-11-10,\n", encoding="utf-8"
    )
    found, dropped = pairs.load_pairs(tmp_path)
    assert [(p.pair_id, p.kind) for p in found] == [("p1", "mixed")]  # p2 was only a draft: never a label
    assert dropped == {"unsure": 0, "labellers disagree": 0, "texts differ": 0}


def test_kinds_follow_the_labels() -> None:
    assert pairs._kind(["same", "same"]) == "same"
    assert pairs._kind(["variant", "variant"]) == "variant"
    assert pairs._kind(["different"]) == "different"
    assert pairs._kind(["different", "variant"]) == "mixed"
