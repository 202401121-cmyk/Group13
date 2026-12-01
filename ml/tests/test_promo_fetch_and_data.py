"""US-36 (S6-17): the download script and the data loaders, on made-up files only. No network."""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections import Counter
from pathlib import Path

import fetch_promo_data as fetch
import promo_data
import pytest
from fetch_promo_data import (
    DATASETS,
    Dataset,
    Download,
    NotPinned,
    UnsafeArchive,
    checksum_lines,
    fetch_dataset,
    http_fetch,
    merge_checksums,
    run,
    safe_unpack,
)
from promo_data import (
    MissingData,
    assign_splits,
    groups_of,
    load_ott,
    load_pops,
    load_sms,
    load_wikisqe,
    load_youtube,
    near_duplicate_sets,
    split_of,
)
from promo_features import near_duplicates, normalise, similarity
from promo_raw import AUTHOR, write_raw

OFFICIAL = ("https://archive.ics.uci.edu/", "https://huggingface.co/datasets/ando55/", "https://myleott.com/")


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zipped:
        for name, data in members.items():
            zipped.writestr(name, data)
    return path


# --- downloading -----------------------------------------------------------------------------------------------------


def test_every_download_is_from_its_official_source_at_a_pinned_version() -> None:
    assert [d.slug for d in DATASETS] == ["youtube_spam", "sms_spam", "wikisqe", "ott_op_spam", "pops"]
    for dataset in DATASETS:
        for download in dataset.downloads:
            pops = download.url.startswith("https://github.com/jacobis/paraphrased-opinion-spam/archive/")
            assert download.url.startswith(OFFICIAL) or pops
            if "huggingface.co" in download.url or pops:
                assert re.search(r"/[0-9a-f]{40}(/|\.zip)", download.url), download.url  # a commit, never "main"


def test_a_dataset_is_saved_and_unpacked_in_its_own_folder(tmp_path: Path) -> None:
    source = _zip(tmp_path / "source.zip", {"inner/a.csv": b"x,y\n", "inner/": b""})

    def fake(url: str, dest: Path) -> None:
        dest.write_bytes(source.read_bytes())

    pin = hashlib.sha256(source.read_bytes()).hexdigest()
    dataset = Dataset("made_up", (Download("https://example.org/d.zip", "d.zip", True, pin),))
    files = fetch_dataset(dataset, tmp_path / "raw", fake)
    assert sorted(f.relative_to(tmp_path / "raw").as_posix() for f in files) == [
        "made_up/d.zip",
        "made_up/d/inner/a.csv",
    ]


@pytest.mark.parametrize("name", ["../evil.txt", "/abs.txt", "C:evil.txt", "a/../../evil.txt"])
def test_an_archive_member_that_escapes_its_folder_is_refused_before_anything_is_written(
    tmp_path: Path, name: str
) -> None:
    archive = _zip(tmp_path / "bad.zip", {"ok.txt": b"fine", name: b"bad"})
    with pytest.raises(UnsafeArchive):
        safe_unpack(archive, tmp_path / "out")
    assert not (tmp_path / "out" / "ok.txt").exists()


def test_http_fetch_saves_through_a_partial_name(tmp_path: Path) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"bytes")
    dest = tmp_path / "dest.bin"
    http_fetch(source.as_uri(), dest)
    assert dest.read_bytes() == b"bytes" and not (tmp_path / "dest.bin.part").exists()


def test_checksums_replace_only_the_fetched_datasets_lines() -> None:
    existing = "aa  ml/data/raw/abt_buy/Abt.csv\nbb  ml/data/raw/sms_spam/old.txt\n\n"
    merged = merge_checksums(existing, ["sms_spam"], ["cc  ml/data/raw/sms_spam/new.txt"])
    assert merged == "aa  ml/data/raw/abt_buy/Abt.csv\ncc  ml/data/raw/sms_spam/new.txt\n"


def test_run_writes_checksums_and_reports_a_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pin = hashlib.sha256(b"abc").hexdigest()
    made = (
        Dataset("good", (Download("https://example.org/a.txt", "a.txt", sha256=pin),)),
        Dataset("bad", (Download("x", "b", sha256=pin),)),
    )
    monkeypatch.setattr(fetch, "DATASETS", made)

    def fake(url: str, dest: Path) -> None:
        if url == "x":
            raise OSError("offline")
        dest.write_bytes(b"abc")

    lines: list[str] = []
    checksums = tmp_path / "checksums.sha256"
    assert run([], tmp_path / "raw", checksums, tmp_path, fake, lines.append) == 1
    assert "bad: FAILED (OSError: offline)" in lines
    assert (
        checksums.read_text(encoding="utf-8")
        == checksum_lines([tmp_path / "raw" / "good" / "a.txt"], tmp_path)[0] + "\n"
    )
    assert run(["bad"], tmp_path / "raw", checksums, tmp_path, fake, lines.append) == 1  # nothing new to write


def test_a_file_that_is_not_the_pinned_one_is_deleted_and_refused(tmp_path: Path) -> None:
    def fake(url: str, dest: Path) -> None:
        dest.write_bytes(b"changed by the publisher")

    for pin in ("0" * 64, ""):  # another file, or none pinned at all
        dataset = Dataset("made_up", (Download("https://example.org/a.txt", "a.txt", sha256=pin),))
        with pytest.raises(NotPinned):
            fetch_dataset(dataset, tmp_path / "raw", fake)
        assert not (tmp_path / "raw" / "made_up" / "a.txt").exists()


def test_every_real_download_has_its_pin() -> None:
    assert all(len(d.sha256) == 64 for dataset in DATASETS for d in dataset.downloads)


def test_main_downloads_only_what_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []

    def fake_run(slugs: list[str], *rest: object) -> int:
        asked.append(list(slugs))
        return 0

    monkeypatch.setattr(fetch, "run", fake_run)
    assert fetch.main(["--only", "sms_spam"]) == 0 and asked == [["sms_spam"]]


# --- loading and splitting -------------------------------------------------------------------------------------------


def test_youtube_is_split_by_video_and_no_author_is_read(tmp_path: Path) -> None:
    items = load_youtube(write_raw(tmp_path))
    by_video = Counter((i.group, i.split) for i in items)
    assert {g for g, s in by_video if s == "test"} == {"Youtube04-Eminem", "Youtube05-Shakira"}
    assert {g for g, s in by_video if s == "train"} == {"Youtube01-Psy", "Youtube02-KatyPerry", "Youtube03-LMFAO"}
    assert all(AUTHOR not in repr(i) for i in items)


def test_sms_and_wikisqe_split_by_near_duplicate_group(tmp_path: Path) -> None:
    raw = write_raw(tmp_path)
    sms = load_sms(raw)
    assert len(sms) == 56 and sum(i.label for i in sms) == 32  # the line that is not a row is skipped
    splits_by_group: dict[str, set[str]] = {}
    for item in sms:
        splits_by_group.setdefault(item.group, set()).add(item.split)
    assert all(len(s) == 1 for s in splits_by_group.values())  # a copy never sits on two sides
    wiki = load_wikisqe(raw)
    assert sum(i.label for i in wiki) == 40 and sum(1 - i.label for i in wiki) == 40  # an equal untagged sample
    assert assign_splits(sms) == assign_splits(sms)  # the same files always give the same split


def test_split_of_uses_70_15_15_buckets() -> None:
    counts = Counter(split_of(f"key {i}") for i in range(3000))
    assert 0.65 < counts["train"] / 3000 < 0.75 and 0.11 < counts["val"] / 3000 < 0.19


def test_the_stress_sets_pair_deceptive_with_truthful_reviews(tmp_path: Path) -> None:
    raw = write_raw(tmp_path)
    ott, pops = load_ott(raw), load_pops(raw)
    assert Counter(i.label for i in ott) == Counter({1: 8, 0: 6}) and {i.split for i in ott} == {"stress"}
    assert Counter(i.label for i in pops) == Counter({1: 8, 0: 6}) and {i.dataset for i in pops} == {"pops"}


def test_missing_files_say_how_to_get_them(tmp_path: Path) -> None:
    for load in (load_youtube, load_sms, load_ott, load_pops):
        with pytest.raises(MissingData, match=r"fetch_promo_data\.py"):
            load(tmp_path)


def test_the_fast_near_duplicates_equal_the_apps_pair_by_pair_ones() -> None:
    texts = ["Great laptop!", "great laptop!!", "", "", "awful screen", "Great  laptop"]
    normalised = [normalise(t) for t in texts]
    scores, sizes = near_duplicates(normalised)
    pairwise = [max(similarity(a, b) for j, b in enumerate(normalised) if j != i) for i, a in enumerate(normalised)]
    assert scores == pairwise
    items = near_duplicate_sets([promo_data.Item(t, 0, "youtube", "v", "train") for t in texts])
    assert [i.near_duplicate for i in items] == scores
    groups = groups_of(normalised)
    assert [groups.count(g) for g in groups] == sizes
