from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

import gen_13_util as u


def test_load_reads_json_gzipped_json_and_yaml(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text('{"x": 1}', encoding="utf-8")
    (tmp_path / "b.json.gz").write_bytes(gzip.compress(json.dumps({"y": 2}).encode("utf-8")))
    (tmp_path / "c.yaml").write_text("z: 3\n", encoding="utf-8")
    assert u.load("a.json", tmp_path) == {"x": 1}
    assert u.load("b.json.gz", tmp_path) == {"y": 2}
    assert u.load("c.yaml", tmp_path) == {"z": 3}
    (tmp_path / "d.md").write_text("hello", encoding="utf-8")
    assert u.text("d.md", tmp_path) == "hello"


def test_numbers_are_plain_text() -> None:
    assert u.num(-1.5, 2) == "\u22121.50"
    assert u.num(1234.5, 1) == "1,234.5"
    assert u.count(-3) == "\u22123"
    assert u.pct(0.123) == "12.3%"
    assert u.pct(0.5, 0) == "50%"
    assert u.interval([0.1, 0.25]) == "[0.100, 0.250]"
    assert u.with_interval(0.5, None) == "0.500"
    assert u.with_interval(0.5, [0.4, 0.6], 2) == "0.50 [0.40, 0.60]"
    assert u.verdict(True) == "met"
    assert u.verdict(False) == "not met"
    assert u.plain(" **bold** `code` *it* ") == "bold code it"


MD = """\
Intro line.

| Name | Size |
|---|---|
| **A** | `1` |
| B | 2 |

After the table.

**Measured** below
| What | Time |
|:--|--:|
| x | 1 s |
Not a table.
"""


def test_md_table_reads_the_body_rows() -> None:
    assert u.md_table(MD, "| Name | Size |") == [["A", "1"], ["B", "2"]]
    assert u.md_table(MD, "Intro line.") == [["A", "1"], ["B", "2"]]
    assert u.md_table(MD, "**Measured**") == [["x", "1 s"]]


def test_md_table_refuses_a_missing_anchor_or_table() -> None:
    with pytest.raises(ValueError, match="no line holds"):
        u.md_table(MD, "nowhere")
    with pytest.raises(ValueError, match="no table follows"):
        u.md_table("anchor\n\ntext only\n", "anchor")


LIST = """\
**Not used.**
- First: a reason
  that goes on.
- Second: short.
After the list.
"""


def test_bullets_join_continuation_lines() -> None:
    assert u.bullets(LIST, "**Not used.**") == ["First: a reason that goes on.", "Second: short."]


def test_bullets_refuse_a_missing_anchor_or_list() -> None:
    with pytest.raises(ValueError, match="no line holds"):
        u.bullets(LIST, "nowhere")
    with pytest.raises(ValueError, match="no list follows"):
        u.bullets("anchor\nplain text\n", "anchor")
    with pytest.raises(ValueError, match="no list follows"):
        u.bullets("anchor\n  indented first\n", "anchor")


def test_first_match() -> None:
    assert u.first_match(r"\d+", "abc 42 x") == "42"
    with pytest.raises(ValueError, match="not found"):
        u.first_match(r"\d+", "none")


def test_own_pairs_reads_the_first_own_entry() -> None:
    record = {"results": [{"dataset": "wdc"}, {"dataset": "own_pairs", "pairs": {"usable": 3}}]}
    assert u.own_pairs(record) == {"usable": 3}


def test_compact_sets_floats_and_longtables_small(tmp_path: Path) -> None:
    common = {"caption": "C.", "source": "x.json", "label": "13:tab:t", "generator": "g.py"}
    path = u.write_table(tmp_path / "t.tex", ["A"], [["1"]], **common)
    text = path.read_text(encoding="utf-8")
    assert "\\centering" + u.SMALL + "\n" in text
    long_path = u.write_table(tmp_path / "l.tex", ["A"], [["1"]], long=True, **common)
    long_text = long_path.read_text(encoding="utf-8")
    assert "{" + u.SMALL + "\n\\begin{longtable}" in long_text
    assert long_text.endswith("\\end{longtable}}\n")
