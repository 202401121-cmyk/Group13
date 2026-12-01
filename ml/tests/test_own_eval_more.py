"""L2's last edges: broken or incomplete labelling folders, texts that differ between files, an empty bootstrap, a split
with one side empty, a missing WDC choice, git that cannot run, and the command line without --out. Every pair, family
and label here is SYNTHETIC."""

from __future__ import annotations

import csv
import json
import runpy
import subprocess
import sys
from pathlib import Path

import own_eval
import pytest
from conftest import write_csv
from make_pairs import META_HEADER
from match_metrics import Choice
from pairsets import PairSetError
from test_own_eval import DEV_A, DEV_B, PAIRS, PairSpec, _family, make_tree

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "own_eval.py"
WDC80 = {
    "dataset": "wdc_products",
    "subset": "80cc20rnd000un",
    "text": "title",
    "scorer": "token_set_ratio",
    "threshold": 0.79,
    "dev_f1": 0.322,
}


def _solo(tmp_path: Path, labels: dict[str, str], names: dict[str, str] | None = None) -> Path:
    return make_tree(tmp_path / "labelling", PAIRS, {"solo-1": {"machine-a": labels}}, names)


# --- reading the labels ---------------------------------------------------------------------------------------------


def test_a_label_file_with_errors_stops_the_read_with_them(tmp_path: Path) -> None:
    tree = _solo(tmp_path, {"p0001": "same"})
    broken = tree / "solo-1.machine-a.csv"
    broken.write_text("not,the,header\n", encoding="utf-8")
    with pytest.raises(PairSetError, match=r"solo-1\.machine-a\.csv:1:"):
        own_eval.read_gold(tree)


def test_a_file_whose_rows_name_the_draft_labeller_is_refused(tmp_path: Path) -> None:
    tree = _solo(tmp_path, {"p0001": "same"}, {"machine-a": "proposed-draft"})
    with pytest.raises(PairSetError, match=r"solo-1\.machine-a\.csv: its labeller is proposed-draft"):
        own_eval.read_gold(tree)


def test_a_broken_listings_file_stops_the_read(tmp_path: Path) -> None:
    tree = _solo(tmp_path, {"p0001": "same"})
    (tree / "listings.csv").write_text("not,the,header\n", encoding="utf-8")
    with pytest.raises(PairSetError, match=r"listings\.csv:1:"):
        own_eval.read_gold(tree)


def _meta(tree: Path) -> list[dict[str, str]]:
    with (tree / "batches" / "pairs.meta.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_a_pair_whose_listing_is_not_in_listings_csv_is_refused(tmp_path: Path) -> None:
    tree = _solo(tmp_path, {"p0001": "same"})
    rows = [row | {"left_listing": "l9999"} for row in _meta(tree)]
    write_csv(tree / "batches" / "pairs.meta.csv", META_HEADER, rows)
    with pytest.raises(PairSetError, match=r"pairs\.meta\.csv:2: listing l9999 is not in listings\.csv"):
        own_eval.read_gold(tree)


def test_a_labelled_pair_missing_from_the_meta_file_is_refused(tmp_path: Path) -> None:
    tree = _solo(tmp_path, {"p0001": "same"})
    write_csv(tree / "batches" / "pairs.meta.csv", META_HEADER, [])
    with pytest.raises(PairSetError, match="pair p0001 is not in"):
        own_eval.read_gold(tree)


def test_a_folder_without_label_files_is_refused(tmp_path: Path) -> None:
    tree = _solo(tmp_path, {"p0001": "same"})
    (tree / "solo-1.machine-a.csv").unlink()
    with pytest.raises(PairSetError, match="no label files in"):
        own_eval.read_gold(tree)


def test_a_pair_whose_texts_differ_between_files_is_dropped(tmp_path: Path) -> None:
    both = {"p0001": "same", "p0003": "different"}
    labels = {"solo-1": {"machine-a": both, "machine-b": both}}
    tree = make_tree(tmp_path / "labelling", PAIRS, labels)
    second = tree / "solo-1.machine-b.csv"
    second.write_text(
        second.read_text(encoding="utf-8").replace("Nova Book 14 (16 GB)", "Nova Book 14 (16 GB) Grey"),
        encoding="utf-8",
    )
    gold = own_eval.read_gold(tree)
    assert [p.pair_id for p in gold.pairs] == ["p0003"]
    assert gold.dropped == {"unsure": 0, "labellers disagree": 0, "texts differ": 1}


def test_one_agreement_file_has_no_kappa(tmp_path: Path) -> None:
    tree = make_tree(tmp_path / "labelling", PAIRS, {"agree-1": {"machine-a": {"p0001": "same"}}})
    assert own_eval.agreement_kappa(tree) is None


# --- the numbers ----------------------------------------------------------------------------------------------------


def test_the_bootstrap_of_no_outcomes_has_no_interval() -> None:
    intervals = own_eval.bootstrap([], resamples=20, seed=1)
    assert intervals == {metric: own_eval.Interval(None, None, 20) for metric in own_eval.METRICS}


def test_a_split_with_no_test_side_is_refused(tmp_path: Path) -> None:
    labels = {"solo-1": {"machine-a": {"p0001": "same", "p0002": "variant", "p0003": "different"}}}
    gold = own_eval.read_gold(make_tree(tmp_path / "labelling", PAIRS, labels))
    assert {f for p in gold.pairs for f in p.families} == {DEV_A, DEV_B}
    with pytest.raises(PairSetError, match="the split by family left one side empty"):
        own_eval.evaluate_own(gold, Choice("ratio", 50, 0.5), resamples=5, seed=1)


@pytest.mark.parametrize("content", [None, "{not json", json.dumps({"results": [{"dataset": "abt_buy"}]})])
def test_without_a_wdc_80_title_result_there_is_no_choice(tmp_path: Path, content: str | None) -> None:
    path = tmp_path / "matching_baseline.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(PairSetError, match="no WDC 80cc20rnd000un title result to read"):
        own_eval.wdc80_choice(path)


@pytest.mark.parametrize("error", [OSError("no git here"), subprocess.TimeoutExpired("git", 10)])
def test_the_commit_is_unknown_when_git_cannot_answer(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fail(*args: object, **kwargs: object) -> object:
        raise error

    monkeypatch.setattr(subprocess, "run", fail)  # own_eval calls subprocess.run through the module
    assert own_eval.current_commit() == "unknown"


# --- the command line -----------------------------------------------------------------------------------------------


def test_a_folder_without_listings_exits_2_and_names_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree = _solo(tmp_path, {"p0001": "same"})
    (tree / "listings.csv").unlink()
    assert own_eval.main(["--labels", str(tree)]) == 2
    assert f"Missing file: {tree / 'listings.csv'}" in capsys.readouterr().out


def _gate_tree(tmp_path: Path) -> Path:
    """160 pairs over four dev and four test families; agree-1 labelled alike by both machines, so the gate passes."""
    families = [_family("dev", i) for i in range(4)] + [_family("test", i) for i in range(4)]
    kinds = ["same", "variant", "different", "different", "unsure"]
    pairs: dict[str, PairSpec] = {}
    chosen: dict[str, str] = {}
    for i in range(160):
        pair_id, family, kind = f"p{i + 1:04d}", families[i % 8], kinds[i % 5]
        right = {"same": f"Syn Model {i} (16 GB)", "variant": f"Syn Model {i} 8GB"}.get(kind, f"Other Thing {i}")
        pairs[pair_id] = (f"Syn Model {i} 16GB", right, family, family, "same_family_cross_source")
        chosen[pair_id] = kind
    agree = dict(list(chosen.items())[:50])
    labels = {
        "agree-1": {"machine-a": agree, "machine-b": agree},
        "solo-1": {"machine-a": dict(list(chosen.items())[50:])},
    }
    return make_tree(tmp_path / "labelling", pairs, labels)


def test_a_missing_wdc_choice_after_the_gate_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    tree = _gate_tree(tmp_path)
    missing = tmp_path / "nowhere.json"
    assert own_eval.main(["--labels", str(tree), "--results", str(missing)]) == 1
    out = capsys.readouterr().out
    assert "usable pairs 128" in out
    assert "error: " in out and "no WDC 80cc20rnd000un title result to read" in out


def test_without_out_the_report_is_printed_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree = _gate_tree(tmp_path)
    results = tmp_path / "matching_baseline.json"
    results.write_text(json.dumps({"results": [WDC80]}), encoding="utf-8")
    assert own_eval.main(["--labels", str(tree), "--results", str(results)]) == 0
    out = capsys.readouterr().out
    assert "At the threshold chosen on dev" in out
    assert "Wrote" not in out
    assert json.loads(results.read_text(encoding="utf-8")) == {"results": [WDC80]}


def test_the_script_exits_with_main_s_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tree = _solo(tmp_path, {"p0001": "same"})
    monkeypatch.setattr(sys, "argv", ["own_eval.py", "--labels", str(tree)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 1  # one labelled pair and no agreement batch: the gate refuses
    assert "Refused: agree-1 has no four-class kappa" in capsys.readouterr().out
