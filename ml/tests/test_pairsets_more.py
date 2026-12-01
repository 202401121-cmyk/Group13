"""Pair-set readers' last edges: blank WDC lines, records that are not objects or have bad labels, and Leipzig ids
that repeat. Every record is made up."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest
from pairsets import WDC_KEYS, PairSetError, load_leipzig, load_wdc


def wdc_record(pair_id: str, left: str, right: str, label: int, *, hard: bool = False) -> dict[str, object]:
    """One made-up WDC line with every key; brands are the first word of each title."""
    record: dict[str, object] = dict.fromkeys(WDC_KEYS)
    record |= {"title_left": left, "title_right": right, "brand_left": left.split()[0]}
    record |= {"brand_right": right.split()[0], "pair_id": pair_id, "label": label, "is_hard_negative": hard}
    return record


def write_wdc(path: Path, lines: list[str]) -> Path:
    with gzip.open(path, "wt", encoding="utf-8") as file:
        file.write("".join(f"{line}\n" for line in lines))
    return path


def test_blank_lines_in_a_wdc_file_are_skipped(tmp_path: Path) -> None:
    first = json.dumps(wdc_record("1#2", "Zorbix Pad 7", "Zorbix Pad 7 Grey", 1))
    second = json.dumps(wdc_record("3#4", "Quillon Buds", "Hexel Buds", 0, hard=True))
    pairs = load_wdc(write_wdc(tmp_path / "x.json.gz", [first, "   ", "", second]), "dev")
    assert [(p.pair_id, p.label, p.is_hard_negative) for p in pairs] == [("1#2", True, False), ("3#4", False, True)]


def test_a_wdc_line_that_is_not_an_object_is_refused_with_its_line(tmp_path: Path) -> None:
    path = write_wdc(tmp_path / "x.json.gz", [json.dumps(wdc_record("1#2", "A b", "A c", 1)), "[1, 2]"])
    with pytest.raises(PairSetError, match=r"x\.json\.gz:2: each line must be a JSON object"):
        load_wdc(path, "test")


@pytest.mark.parametrize(("label", "hard"), [(2, False), (1, "no")])
def test_a_wdc_label_or_hard_flag_out_of_range_is_refused(tmp_path: Path, label: object, hard: object) -> None:
    record = wdc_record("1#2", "A b", "A c", 1) | {"label": label, "is_hard_negative": hard}
    path = write_wdc(tmp_path / "x.json.gz", [json.dumps(record)])
    with pytest.raises(PairSetError, match=r"x\.json\.gz:1: label must be 0 or 1 and is_hard_negative true or false"):
        load_wdc(path, "dev")


def test_a_leipzig_file_with_a_repeated_id_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "abt_buy"
    folder.mkdir()
    (folder / "Abt.csv").write_text("id,name\nx1,Zorbix Pad\nx1,Zorbix Pad 2\n", encoding="latin-1")
    (folder / "Buy.csv").write_text("id,name\ny1,Zorbix Pad\n", encoding="latin-1")
    (folder / "abt_buy_perfectMapping.csv").write_text("idAbt,idBuy\n", encoding="latin-1")
    with pytest.raises(PairSetError, match=r"Abt\.csv: ids are not unique"):
        load_leipzig(tmp_path, "abt_buy")
