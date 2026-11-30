"""S3-4: the candidate-pairs tool end to end, on its own files. Every title, listing and search here is SYNTHETIC."""

from __future__ import annotations

import csv
import json
import runpy
from pathlib import Path

import candidates
import pairsets
import pytest
from conftest import write_csv

LISTING_COLUMNS = ("listing_id", "kind", "text", "source", "url", "product_family", "category", "added_by")
LISTING_ROWS = [
    ("l0001", "title", "Syn Nova Book 14 (16GB, Silver)", "shop-a", "nova-book", "laptop"),
    ("l0002", "title", "Syn Nova Book 15 (16GB, Silver)", "shop-b", "nova-book-15", "laptop"),
    ("l0003", "mention", "Syn Nova Book 14", "forum-x", "nova-book", "laptop"),
    ("l0004", "title", "Syn Orion Play 15 Gaming Laptop", "shop-a", "orion-play", "laptop"),
]
SCRIPT = Path(candidates.__file__)


def _listings_file(path: Path) -> Path:
    rows = [
        {
            "listing_id": listing_id,
            "kind": kind,
            "text": text,
            "source": source,
            "url": f"https://{source}.example/p/{listing_id}",
            "product_family": family,
            "category": category,
            "added_by": "Alex",
        }
        for listing_id, kind, text, source, family, category in LISTING_ROWS
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_csv(path, LISTING_COLUMNS, rows)


def _recording(folder: Path, titles: list[tuple[str, str]]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    organic = [{"title": title, "link": link} for title, link in titles]
    (folder / "serper.json").write_text(json.dumps([{"response_body": {"organic": organic}}]), encoding="utf-8")
    return folder


def _batch(path: Path, left: str, right: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["pair_id", "left_text", "right_text"])
        writer.writerow(["p0001", left, right])
    return path


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_read_listings_keeps_only_the_titles(tmp_path: Path) -> None:
    found = candidates.read_listings(_listings_file(tmp_path / "listings.csv"))
    assert [item.listing_id for item in found] == ["l0001", "l0002", "l0004"]  # the mention is not a title
    assert found[0] == candidates.Listing(
        "l0001", "Syn Nova Book 14 (16GB, Silver)", "nova-book", "laptop", "https://shop-a.example/p/l0001"
    )


def test_existing_pairs_are_read_from_every_batch_either_way_round(tmp_path: Path) -> None:
    _batch(tmp_path / "agree-1.pairs.csv", "Syn Nova Book 14", "Syn Orion Play 15")
    _batch(tmp_path / "solo-1.pairs.csv", "Syn Kettle Pro", "Syn Kettle Max")
    (tmp_path / "notes.csv").write_text("not,a,batch\n", encoding="utf-8")
    done = candidates.existing_pairs(tmp_path)
    assert done == {
        candidates.pair_key("Syn Orion Play 15", "Syn Nova Book 14"),
        candidates.pair_key("Syn Kettle Max", "Syn Kettle Pro"),
    }


def test_a_folder_without_a_recorded_search_gives_no_mentions(tmp_path: Path) -> None:
    assert candidates.mentions_from_recording(tmp_path) == []


def test_a_mention_gets_every_listing_when_there_are_fewer_than_asked() -> None:
    listings = [candidates.Listing("l1", "Syn Nova Book 14", "nova-book", "laptop", "https://shop.example/1")]
    mention = candidates.Mention("Syn Nova Book 14 review", "review_site", "https://reviews.example/nova")
    found = candidates.candidate_pairs([mention], listings, set(), seed=3, per_mention=3)
    assert [(p.left_text, p.right_text, p.right_id) for p in found] == [
        ("Syn Nova Book 14 review", "Syn Nova Book 14", "l1")
    ]


def test_main_writes_candidates_from_the_named_recording_and_never_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    listings = _listings_file(tmp_path / "listings.csv")
    read = candidates.read_listings
    monkeypatch.setattr(candidates, "read_listings", lambda: read(listings))
    monkeypatch.setattr(candidates, "existing_pairs", lambda: set())
    run = _recording(tmp_path / "run", [("Syn Nova Book 14 review", "https://www.digit.in/nova")])
    out = tmp_path / "out.csv"
    code = candidates.main(["--recording", str(run), "--out", str(out), "--per-mention", "1", "--hard", "1"])
    assert code == 0
    rows = _rows(out)
    assert [row["kind"] for row in rows] == ["mention_vs_title", "hard_different"]
    assert rows[0]["left_text"] == "Syn Nova Book 14 review"
    assert all("label" not in row for row in rows)
    assert "1 web and review-site mentions, 2 candidate pairs written to" in capsys.readouterr().out


def test_run_as_a_script_it_reads_every_recording_and_skips_pairs_already_in_a_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ml = tmp_path / "ml"
    _listings_file(ml / "labelling" / "listings.csv")
    _batch(
        ml / "labelling" / "batches" / "agree-1.pairs.csv",
        "Syn Nova Book 14 (16GB, Silver)",
        "Syn Nova Book 15 (16GB, Silver)",
    )
    recorded = tmp_path / "backend" / "tests" / "fixtures" / "recorded"
    _recording(recorded / "run-a", [("Syn Orion Play 15 review", "https://reviews.example/orion")])
    (recorded / "readme.txt").parent.mkdir(parents=True, exist_ok=True)
    (recorded / "readme.txt").write_text("not a recording\n", encoding="utf-8")
    monkeypatch.setattr(pairsets, "ML_DIR", ml)  # the script's paths are made from it when it runs
    monkeypatch.setattr("sys.argv", ["candidates.py", "--per-mention", "1", "--hard", "5"])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    rows = _rows(ml / "labelling" / "candidates.csv")
    assert rows[0]["kind"] == "mention_vs_title" and rows[0]["left_text"] == "Syn Orion Play 15 review"
    hard = {frozenset((row["left_text"], row["right_text"])) for row in rows if row["kind"] == "hard_different"}
    assert frozenset(("Syn Nova Book 14 (16GB, Silver)", "Syn Nova Book 15 (16GB, Silver)")) not in hard
    assert hard  # the other different-family pairs are still mined
    assert "1 web and review-site mentions" in capsys.readouterr().out
