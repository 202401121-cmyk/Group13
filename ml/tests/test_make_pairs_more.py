"""Seeded batches of pairs (ML-1): every request that cannot be met is refused before anything is written, and the
command line reports it plainly. Every listing here is synthetic (ml/examples)."""

from __future__ import annotations

import runpy
from pathlib import Path

import make_pairs
import pytest
from conftest import LISTINGS_HEADER, example_listing_rows, write_csv
from make_pairs import META_FILE, META_HEADER, PairingError, main, make_batch

SCRIPT = Path(make_pairs.__file__)


@pytest.mark.parametrize("batch", ["Agree-1", "agree_1", "agree-", ""])
def test_a_batch_name_that_is_not_lowercase_words_and_digits_is_refused(
    example_listings: Path, tmp_path: Path, batch: str
) -> None:
    with pytest.raises(PairingError, match="must be lowercase words and digits joined by -"):
        make_batch([example_listings], batch, seed=101, out_dir=tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("overlap", [-1, 10, 11])
def test_an_overlap_outside_the_batch_is_refused(example_listings: Path, tmp_path: Path, overlap: int) -> None:
    with pytest.raises(PairingError, match=f"--overlap must be from 0 to 9, not {overlap}"):
        make_batch([example_listings], "agree-1", seed=101, out_dir=tmp_path / "out", size=10, overlap=overlap)
    assert not (tmp_path / "out").exists()


def test_pair_ids_that_would_pass_p9999_are_refused(example_listings: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    last = {"batch": "solo-9", "pair_id": "p9995", "left_listing": "l0001", "right_listing": "l0002"}
    meta = write_csv(out / META_FILE, META_HEADER, [{**last, "stratum": "random", "seed": "1", "overlap_of": ""}])
    before = meta.read_bytes()
    with pytest.raises(PairingError, match="pair ids would pass p9999"):
        make_batch([example_listings], "agree-1", seed=101, out_dir=out, size=5)
    assert meta.read_bytes() == before
    assert not (out / "agree-1.pairs.csv").exists()


def test_the_same_listing_id_in_two_files_is_refused(example_listings: Path, tmp_path: Path) -> None:
    again = write_csv(tmp_path / "again.csv", LISTINGS_HEADER, example_listing_rows()[:1])
    with pytest.raises(PairingError, match="the same listing_id appears in two listings files"):
        make_batch([example_listings, again], "agree-1", seed=101, out_dir=tmp_path / "out")


def test_a_damaged_meta_file_is_refused(example_listings: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / META_FILE).write_text("batch,pair_id\nagree-1,p0001\n", encoding="utf-8")
    with pytest.raises(PairingError, match="is damaged; restore it from git"):
        make_batch([example_listings], "agree-2", seed=101, out_dir=out)
    assert not (out / "agree-2.pairs.csv").exists()


def test_a_repeat_from_a_missing_batch_file_is_refused(example_listings: Path, tmp_path: Path) -> None:
    make_batch([example_listings], "agree-1", seed=101, out_dir=tmp_path, size=10)
    (tmp_path / "agree-1.pairs.csv").unlink()
    meta_before = (tmp_path / META_FILE).read_bytes()
    with pytest.raises(PairingError, match=r"agree-1\.pairs\.csv is missing or damaged, so pair p00"):
        make_batch([example_listings], "agree-2", seed=102, out_dir=tmp_path, size=10, overlap=1)
    assert (tmp_path / META_FILE).read_bytes() == meta_before
    assert not (tmp_path / "agree-2.pairs.csv").exists()


def test_the_command_line_makes_a_batch_and_says_where_it_is(
    example_listings: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    assert main([str(example_listings), "--batch", "agree-1", "--seed", "101", "--size", "10", "--dir", str(out)]) == 0
    code = main(
        [
            str(example_listings),
            "--batch",
            "agree-2",
            "--seed",
            "102",
            "--size",
            "10",
            "--overlap",
            "2",
            "--overlap-from",
            "agree-1",
            "--dir",
            str(out),
        ]
    )
    printed = capsys.readouterr().out
    assert code == 0
    assert "Made agree-1: 10 pairs (10 new, 0 repeated from earlier batches)." in printed
    assert "Made agree-2: 10 pairs (8 new, 2 repeated from earlier batches)." in printed
    assert f"  to label: {out / 'agree-2.pairs.csv'}" in printed
    assert f"  hidden:   {out / META_FILE} (for the evaluation; labellers never open it)" in printed
    assert f"Label it:   python ml/scripts/label_pairs.py {out / 'agree-2.pairs.csv'} --labeller <name>" in printed
    assert (out / "agree-2.pairs.csv").is_file()


def test_the_command_line_reports_a_batch_it_cannot_make(
    example_listings: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main([str(example_listings), "--batch", "agree-1", "--seed", "1", "--overlap", "1", "--dir", str(tmp_path)])
    assert code == 1
    assert capsys.readouterr().out == (
        "Cannot make agree-1: --overlap repeats pairs from earlier batches, but there is no earlier batch yet\n"
    )
    assert not (tmp_path / "agree-1.pairs.csv").exists()


def test_run_as_a_script_it_exits_with_the_result(
    example_listings: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = ["make_pairs.py", str(example_listings), "--batch", "agree-1", "--seed", "101", "--size", "10"]
    monkeypatch.setattr("sys.argv", [*argv, "--dir", str(tmp_path / "out")])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    assert "Made agree-1: 10 pairs" in capsys.readouterr().out
    assert (tmp_path / "out" / "agree-1.pairs.csv").is_file()
