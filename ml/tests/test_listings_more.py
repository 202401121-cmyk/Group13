"""Reading and writing the hand-collected listings (ML-1): a file that cannot be read is reported with its line and
never crashes the check, and a web address that cannot be parsed is refused, never opened or cleaned. Every row and
address here is synthetic."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import LISTINGS_HEADER
from listings import FileBusy, clean_url, is_reddit_url, is_web_url, read_table, replace_file, url_problem

HEADER_LINE = ",".join(LISTINGS_HEADER) + "\n"
BROKEN_URL = "https://[shop-a.example/p/1"  # an unclosed IPv6 bracket: urlsplit raises ValueError


def test_a_missing_file_is_reported_on_line_1(tmp_path: Path) -> None:
    table = read_table(tmp_path / "missing.csv", LISTINGS_HEADER)
    assert table.errors == [f"{tmp_path / 'missing.csv'}:1: file not found"]
    assert table.rows == []


def test_a_folder_given_as_the_file_is_reported_on_line_1(tmp_path: Path) -> None:
    table = read_table(tmp_path, LISTINGS_HEADER)
    [error] = table.errors
    assert error.startswith(f"{tmp_path}:1: cannot read the file (")
    assert table.rows == []


def test_text_that_is_not_utf8_is_reported_on_its_own_line(tmp_path: Path) -> None:
    path = tmp_path / "listings.csv"
    path.write_bytes(HEADER_LINE.encode() + b"l0001,title,Nova Book 14 \xa354,990\n")
    table = read_table(path, LISTINGS_HEADER)
    assert table.errors == [f'{path}:2: the file is not UTF-8 text; save it as "CSV UTF-8"']
    assert table.rows == []


def test_an_empty_file_is_reported_as_missing_its_header(tmp_path: Path) -> None:
    path = tmp_path / "listings.csv"
    path.write_bytes(b"")
    table = read_table(path, LISTINGS_HEADER)
    assert table.errors == [f"{path}:1: the file is empty; the first line must be the header"]


def test_a_cell_too_long_for_the_csv_module_stops_the_read_at_its_line(tmp_path: Path) -> None:
    path = tmp_path / "listings.csv"
    good = "l0001,title,Nova Book 14,shop-a,https://shop-a.example/p/1,nova-book,laptop,Alex\n"
    huge = '"' + "x" * 200_000 + '"'
    path.write_text(HEADER_LINE + good + f"l0002,title,{huge},shop-a,,nova-book,laptop,Alex\n", encoding="utf-8")
    table = read_table(path, LISTINGS_HEADER)
    [error] = table.errors
    assert error.startswith(f"{path}:3: this line cannot be read as CSV (")
    assert [line for line, _ in table.rows] == [2]  # the lines before it were still read


@pytest.mark.parametrize("url", [BROKEN_URL, "https:///p/1", "https://shop-a.example/p/1 2"])
def test_an_address_with_no_readable_host_is_not_a_web_address(url: str) -> None:
    assert url_problem(url) == f"url {url!r} is not a valid web address"
    assert not is_web_url(url)


def test_an_address_that_cannot_be_parsed_is_not_reddit_and_is_never_cleaned() -> None:
    assert is_reddit_url(BROKEN_URL) is False
    assert clean_url(BROKEN_URL) == BROKEN_URL  # left exactly as written; the check reports it instead


def test_with_no_tries_the_save_is_refused_and_no_temporary_file_is_left(tmp_path: Path) -> None:
    """Bug found in S6-4 R1: with tries=0 nothing was swapped in and nothing said so. It now refuses with FileBusy,
    as the docstring promises."""
    path = tmp_path / "listings.csv"
    path.write_bytes(b"old\n")
    with pytest.raises(FileBusy, match="no attempt was allowed"):
        replace_file(path, b"new\n", tries=0)
    assert path.read_bytes() == b"old\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["listings.csv"]
