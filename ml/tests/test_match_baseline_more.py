"""The fuzzy baseline's last edges: dev splits with nothing to choose on, brand + title beating title alone, one
labelling file, a run without our pairs, an old results file of another shape and the script entry point. Every record
is made up."""

from __future__ import annotations

import gzip
import hashlib
import json
import runpy
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from conftest import write_csv
from match_baseline import kept_own_pairs, main
from pairsets import wdc_subsets
from test_pairsets_more import wdc_record, write_wdc

ML = Path(__file__).resolve().parents[1]
SCRIPT = ML / "scripts" / "match_baseline.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _run(argv: Sequence[str | Path], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main([str(arg) for arg in argv])
    return code, capsys.readouterr().out


def _empty_wdc80_dev(raw: Path) -> None:
    subset = next(s for s in wdc_subsets(raw, [80]) if s.name == "80cc20rnd000un")
    with gzip.open(subset.dev_file, "wt", encoding="utf-8"):
        pass  # no pairs at all: no threshold has a defined F1


def test_a_wdc_dev_split_with_no_pairs_is_an_error(raw_tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _empty_wdc80_dev(raw_tree)
    code, out = _run(["wdc", "--level", "80", "--raw-dir", raw_tree], capsys)
    assert code == 1
    assert "error: WDC 80cc20rnd000un: no threshold gives a defined F1 on the dev split" in out


def test_own_pairs_need_a_wdc_80_choice(raw_tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _empty_wdc80_dev(raw_tree)
    code, out = _run(["own", FIXTURES / "own_labeller_a.csv", "--raw-dir", raw_tree], capsys)
    assert code == 1
    assert "error: WDC 80cc20rnd000un: no threshold gives a defined F1 on the dev split" in out


def test_one_labelling_file_reports_only_the_unsure_it_dropped(
    raw_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(["own", FIXTURES / "own_labeller_a.csv", "--raw-dir", raw_tree], capsys)
    assert code == 0, out
    note = next(line for line in out.splitlines() if "pairs kept; dropped:" in line)
    assert note.rstrip().endswith("unsure")
    assert "labellers disagree" not in out


def _test_side_id(prefix: str, n: int) -> str:
    """The n-th made-up id whose sha256 puts it on the Leipzig test side (odd first byte)."""
    ids = (f"{prefix}{i}" for i in range(1000))
    return [i for i in ids if hashlib.sha256(i.encode("utf-8")).digest()[0] % 2 == 1][n]


def test_a_leipzig_set_with_no_dev_records_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "raw" / "abt_buy"
    folder.mkdir(parents=True)
    left = [_test_side_id("a", n) for n in range(3)]
    write_csv(folder / "Abt.csv", ["id", "name"], [{"id": i, "name": f"Zorbix Pad {i}"} for i in left])
    write_csv(folder / "Buy.csv", ["id", "name"], [{"id": f"b{n}", "name": f"Zorbix Pad {n}"} for n in range(3)])
    write_csv(folder / "abt_buy_perfectMapping.csv", ["idAbt", "idBuy"], [{"idAbt": left[0], "idBuy": "b0"}])
    code, out = _run(["abt_buy", "--raw-dir", tmp_path / "raw"], capsys)
    assert code == 1
    assert "error: abt_buy: no threshold gives a defined F1 on the dev split" in out


def test_brand_and_title_get_a_row_when_they_beat_title_alone_on_dev(
    raw_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The non-match has the same title on both sides; only its brands (Zorbix, Hexel) tell it apart."""
    match = wdc_record("1#2", "Zorbix Pad 7", "Zorbix Pad 7", 1)
    other = wdc_record("3#4", "Zorbix Slate 9", "Hexel Slate 9", 0, hard=True) | {"title_left": "Slate 9"}
    lines = [json.dumps(match), json.dumps(other | {"title_right": "Slate 9"})]
    for subset in wdc_subsets(raw_tree, [80]):
        write_wdc(subset.dev_file, lines)
        write_wdc(subset.test_file, lines)
    code, out = _run(["wdc", "--level", "80", "--raw-dir", raw_tree], capsys)
    assert code == 0, out
    assert out.count("brand + title beat title alone on dev (F1 1.000 vs 0.667)") == 3
    assert "done: wdc_products 80cc20rnd100un" in out


def test_all_without_our_pairs_scores_only_the_public_sets(
    raw_tree: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_file = tmp_path / "results.json"
    code, out = _run(["all", "--raw-dir", raw_tree, "--out", out_file], capsys)
    assert code == 0, out
    results = json.loads(out_file.read_text(encoding="utf-8"))["results"]
    assert {r["dataset"] for r in results} == {"wdc_products", "abt_buy", "amazon_google"}


@pytest.mark.parametrize("earlier", [{"results": {"dataset": "own_pairs"}}, ["own_pairs"], {"other": 1}])
def test_an_earlier_file_of_another_shape_keeps_nothing(tmp_path: Path, earlier: object) -> None:
    path = tmp_path / "results.json"
    path.write_text(json.dumps(earlier), encoding="utf-8")
    assert kept_own_pairs(path) == []


def test_the_script_exits_with_main_s_code(
    raw_tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["match_baseline.py", "abt_buy", "--raw-dir", str(raw_tree)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    assert "abt_buy  all pairs" in capsys.readouterr().out
