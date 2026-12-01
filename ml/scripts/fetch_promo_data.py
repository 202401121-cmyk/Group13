"""Downloads the promotional-comment datasets (US-36, S6-17) from their official sources into ml/data/raw/<slug>/.

Usage (from the repository root):
  python ml/scripts/fetch_promo_data.py                 every dataset
  python ml/scripts/fetch_promo_data.py --only sms_spam  one of them (repeat --only for more)

Each file must have the SHA-256 pinned here (read on 1 Dec 2026), or it is deleted and refused: a publisher who changes
a file is noticed, never silently trained on. Each file is saved as it arrived, and each zip is unpacked next to it.
Downloads are data: nothing in them is ever run, and an archive member that would land outside its folder (an
absolute path or "..") is refused. The SHA-256 of every file goes in ml/data/checksums.sha256 (paths from the
repository root); lines for other datasets are kept. The licence, version and date of each dataset are in ml/DATA.md
section 10. ml/data/raw/ is git-ignored: raw data is never committed.

Exit codes: 0 done, 1 a download or unpack failed (the others still run).
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from check_labels import use_utf8_stdout

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "ml" / "data" / "raw"
CHECKSUMS = ROOT / "ml" / "data" / "checksums.sha256"
TIMEOUT_S = 120
USER_AGENT = "shopsense-ml-fetch/1.0"  # a generic client name: no person's details are sent

# Hugging Face datasets are read at an exact commit, never "main", so a later change can't alter what we trained on.
WIKISQE_REVISION = "9fd47ad1c8e76ae2f1bc1ac0a302f5240bbb51a1"
WIKISQE_EXPERIMENT_REVISION = "e6a3da39b44df3efa2c75706ccba1dc26dd17076"
POPS_COMMIT = "909a94e5a09d2f5bc48f236c1a12df0a0ca7f875"
_HF = "https://huggingface.co/datasets/ando55"
_UCI = "https://archive.ics.uci.edu/static/public"
_PIN = {
    "youtube.zip": "bd6182891adb3cfc8334b82c062176dfbebc563bf0ba07e31c2645f916865a0a",
    "sms.zip": "1587ea43e58e82b14ff1f5425c88e17f8496bfcdb67a583dbff9eefaf9963ce3",
    "promotion.parquet": "6be025493573ab2398e07a601197047205d2860092719a63c333c6d51d28750d",
    "peacock_term.parquet": "751c38e9ff89b93e3e08d951040a0904aec275714b0444854e23ddbba3e1ea08",
    "marketing_material.parquet": "a9ff8f4b8802354821e34aead8120acd5422de1bbc19cc7c412bc3e10011885f",
    "all_val.parquet": "e21fffb98625d922eeae3c9d91f7107aa176e236e7e8651ebc0f7d5848d46185",
    "all_test.parquet": "faab389b00d692af69466ea13bd786aae3a9e0b6d96e1ee5a0e2b9232871837d",
    "op_spam_v1.4.zip": "e3a61b3709ccaca842aeec7f525e273988cf3b1bab35151712cf89759a6724fa",
    "pops_v1.0.zip": "0e80b3fd4048e496d3600fb691e5be08b3d83cf7964e5790686ae63cca26f5a3",
}


@dataclass(frozen=True)
class Download:
    url: str
    name: str  # the file name it is saved under, inside the dataset's folder
    unpack: bool = False
    sha256: str = ""  # the pinned SHA-256; a download without one is refused


@dataclass(frozen=True)
class Dataset:
    slug: str
    downloads: tuple[Download, ...]


DATASETS: tuple[Dataset, ...] = (
    Dataset(
        "youtube_spam",
        (Download(f"{_UCI}/380/youtube+spam+collection.zip", "youtube.zip", True, _PIN["youtube.zip"]),),
    ),
    Dataset(
        "sms_spam",
        (Download(f"{_UCI}/228/sms+spam+collection.zip", "sms.zip", True, _PIN["sms.zip"]),),
    ),
    Dataset(
        "wikisqe",
        (
            Download(f"{_HF}/WikiSQE/resolve/{WIKISQE_REVISION}/promotion/train.parquet", "promotion.parquet"),
            Download(f"{_HF}/WikiSQE/resolve/{WIKISQE_REVISION}/peacock%20term/train.parquet", "peacock_term.parquet"),
            Download(
                f"{_HF}/WikiSQE/resolve/{WIKISQE_REVISION}/marketing%20material/train.parquet",
                "marketing_material.parquet",
            ),
            # Untagged sentences: the "all" group's label-0 rows (sentences from the same revisions without a tag).
            Download(
                f"{_HF}/WikiSQE_experiment/resolve/{WIKISQE_EXPERIMENT_REVISION}/all/val.parquet", "all_val.parquet"
            ),
            Download(
                f"{_HF}/WikiSQE_experiment/resolve/{WIKISQE_EXPERIMENT_REVISION}/all/test.parquet", "all_test.parquet"
            ),
        ),
    ),
    Dataset("ott_op_spam", (Download("https://myleott.com/op_spam_v1.4.zip", "op_spam_v1.4.zip", True),)),
    Dataset(
        "pops",
        (
            Download(
                f"https://github.com/jacobis/paraphrased-opinion-spam/archive/{POPS_COMMIT}.zip",
                "pops_v1.0.zip",
                True,
            ),
        ),
    ),
)

# Every download carries its pinned SHA-256 (_PIN, by file name).
DATASETS = tuple(
    Dataset(d.slug, tuple(replace(x, sha256=x.sha256 or _PIN[x.name]) for x in d.downloads)) for d in DATASETS
)

Fetch = Callable[[str, Path], None]


class UnsafeArchive(Exception):
    """An archive member would land outside its folder."""


class NotPinned(Exception):
    """A download has no pinned SHA-256, or not the pinned one."""


def http_fetch(url: str, dest: Path) -> None:
    """Saves the URL's bytes to `dest`, through a temporary name, so a broken download never looks finished."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    partial = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response, partial.open("wb") as out:
        while block := response.read(1 << 20):
            out.write(block)
    partial.replace(dest)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _member_path(dest: Path, name: str) -> Path | None:
    """Where an archive member goes, or None for a folder entry. Raises UnsafeArchive for an escaping path."""
    pure = PurePosixPath(name.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts or (pure.parts and ":" in pure.parts[0]):
        raise UnsafeArchive(f"refused archive member {name!r}: it would land outside {dest.name}/")
    if name.endswith("/") or not pure.parts:
        return None
    return dest.joinpath(*pure.parts)


def safe_unpack(archive: Path, dest: Path) -> list[Path]:
    """Every file member, written under `dest` as bytes. Nothing is run; a member that escapes `dest` stops it."""
    written: list[Path] = []
    with zipfile.ZipFile(archive) as zipped:
        members = zipped.infolist()
        targets = [(info, _member_path(dest, info.filename)) for info in members]  # all checked before any write
        for info, target in targets:
            if target is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zipped.read(info))
            written.append(target)
    return written


def fetch_dataset(dataset: Dataset, raw_dir: Path, fetch: Fetch) -> list[Path]:
    """The dataset's files, downloaded into raw_dir/<slug>/ and unpacked. Returns every file there, sorted."""
    folder = raw_dir / dataset.slug
    folder.mkdir(parents=True, exist_ok=True)
    for download in dataset.downloads:
        target = folder / download.name
        fetch(download.url, target)
        if not download.sha256 or sha256_of(target) != download.sha256:
            target.unlink()
            raise NotPinned(f"{download.name} is not the pinned file (its SHA-256 differs, or none is pinned)")
        if download.unpack:
            safe_unpack(target, folder / target.stem)
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.endswith(".part"))


def checksum_lines(files: Iterable[Path], root: Path) -> list[str]:
    return [f"{sha256_of(path)}  {path.relative_to(root).as_posix()}" for path in sorted(files)]


def merge_checksums(existing: str, slugs: Sequence[str], new_lines: Sequence[str]) -> str:
    """The checksum file with these datasets' lines replaced by `new_lines` and every other line kept, in path order."""
    prefixes = tuple(f"ml/data/raw/{slug}/" for slug in slugs)
    kept = [line for line in existing.splitlines() if line.strip() and not line.split("  ", 1)[-1].startswith(prefixes)]
    lines = sorted([*kept, *new_lines], key=lambda line: line.split("  ", 1)[-1])
    return "\n".join(lines) + "\n"


def run(
    slugs: Sequence[str], raw_dir: Path, checksums: Path, root: Path, fetch: Fetch, out: Callable[[str], None]
) -> int:
    chosen = [d for d in DATASETS if not slugs or d.slug in slugs]
    done: list[str] = []
    lines: list[str] = []
    failed = 0
    for dataset in chosen:
        try:
            files = fetch_dataset(dataset, raw_dir, fetch)
        except (OSError, zipfile.BadZipFile, UnsafeArchive, NotPinned) as exc:
            out(f"{dataset.slug}: FAILED ({type(exc).__name__}: {exc})")
            failed += 1
            continue
        found = checksum_lines(files, root)
        out(f"{dataset.slug}: {len(files)} files")
        done.append(dataset.slug)
        lines += found
    if done:
        existing = checksums.read_text(encoding="utf-8") if checksums.exists() else ""
        checksums.write_bytes(merge_checksums(existing, done, lines).encode("utf-8"))
        out(f"checksums written for {', '.join(done)}: {checksums.relative_to(root).as_posix()}")
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_stdout()
    parser = argparse.ArgumentParser(description="Download the US-36 datasets from their official sources.")
    parser.add_argument("--only", action="append", default=[], choices=[d.slug for d in DATASETS])
    args = parser.parse_args(argv)
    return run(args.only, RAW_DIR, CHECKSUMS, ROOT, http_fetch, print)


if __name__ == "__main__":
    sys.exit(main())
