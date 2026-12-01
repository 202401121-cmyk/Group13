"""The listings checker (ML-1): --fix skips what it cannot fix, a header-only file is left as it is, and the script
runs as a file. Every listing here is synthetic."""

from __future__ import annotations

import runpy
from pathlib import Path

import check_listings
import pytest
from check_listings import fix_file, main
from conftest import LISTINGS_HEADER, write_csv

SCRIPT = Path(check_listings.__file__)
GOOD = {
    "listing_id": "l0001",
    "kind": "title",
    "text": "Nova Book 14 (16GB RAM, 512GB SSD, Silver)",
    "source": "shop-a",
    "url": "https://shop-a.example/p/nova-book-14?utm_source=feed",
    "product_family": "nova-book",
    "category": "laptop",
    "added_by": "Alex",
}


def test_a_file_with_only_its_header_has_nothing_to_fix(tmp_path: Path) -> None:
    path = write_csv(tmp_path / "listings.csv", LISTINGS_HEADER, [])
    before = path.read_bytes()
    assert fix_file(path) == []
    assert path.read_bytes() == before


def test_fix_skips_a_missing_file_and_the_check_reports_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = write_csv(tmp_path / "listings.csv", LISTINGS_HEADER, [GOOD])
    missing = tmp_path / "missing.csv"
    code = main([str(missing), str(good), "--fix"])
    out = capsys.readouterr().out
    assert code == 1
    assert not missing.exists()  # --fix never creates a file
    assert f"{missing}:1: file not found" in out
    assert f"{good}:2: {GOOD['url']} -> https://shop-a.example/p/nova-book-14" in out  # the other file is still fixed
    assert "utm_source" not in good.read_text(encoding="utf-8")


def test_run_as_a_script_it_exits_with_the_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    good = write_csv(tmp_path / "listings.csv", LISTINGS_HEADER, [GOOD])
    monkeypatch.setattr("sys.argv", ["check_listings.py", str(good)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    assert "OK: 1 file, no errors." in capsys.readouterr().out
