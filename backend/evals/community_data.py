"""The test sentences for US-42 (S6-20, D-110): downloaded by this script, sampled by code, never labelled by hand.

Run from backend/:
    python -m evals.community_data    download both datasets (if not already there) and write the fixture

Two public datasets labelled by people, each checked against its pinned sha256 and read from a git-ignored folder
(evals/interim/community_reading/). Only the small sample is committed, with its sources and licences, in
tests/fixtures/community_reading/sentences.json:

- UCI "Sentiment Labelled Sentences" (Kotzias et al., KDD 2015; CC BY 4.0): Amazon product-review sentences, each
  labelled positive or negative by the dataset's authors ("we manually labelled", arXiv 1411.3128). For negation.
- iSarcasmEval (Abu Farha et al., SemEval-2022 Task 6; MIT licence): English tweets, each labelled sarcastic or not by
  the person who wrote it. Collected before 2022, so no text is machine-written. For sarcasm. A tweet is a person's
  words, so its text is never committed: the fixture keeps its row number and the sha256 of its text, and
  `restore_tweets()` puts the text back from the checked download (the sarcasm part is left out without it).

No Reddit or YouTube text (D-53, D-70), and no sentence or label written or chosen by a person on the team or by a
model (D-55, D-110): the sample is drawn by a seeded shuffle within fixed groups, and the groups are fixed by code
(whether a sentence holds a negator, from config/community_reading.yaml, and its label).

The sample:
- `sentences` (the 40 test sentences): 24 from UCI's Amazon file, 16 with a negation word (8 positive, 8 negative) and
  8 without (4 and 4); 16 from iSarcasmEval's English test file, 8 sarcastic and 8 not.
- `pool` (for the 10 products with known community splits, built by evals/community_reading.py): 64 more UCI Amazon
  sentences, none in the 40, 16 in each group (positive or negative, with or without negation).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import re
import sys
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.verify.reading import ReadingWords, has_negation, load_words

BACKEND = Path(__file__).resolve().parents[1]
INTERIM = BACKEND / "evals" / "interim" / "community_reading"  # git-ignored
FIXTURE = BACKEND / "tests" / "fixtures" / "community_reading" / "sentences.json"
SEED = 4242
POOL_EACH = 16  # pool sentences per group: enough for the 10 products' draws
RETRIEVED = "2026-12-01"

UCI_FILE = "sentiment labelled sentences/amazon_cells_labelled.txt"
ISARCASM_COMMIT = "dfc708b53bde1bb571abfb5692f63231c2232195"


@dataclass(frozen=True)
class Download:
    name: str
    url: str
    sha256: str
    file: str


DOWNLOADS = (
    Download(
        "uci",
        "https://archive.ics.uci.edu/static/public/331/sentiment+labelled+sentences.zip",
        "afc26626d710899948693e1a61405dce197f57ffa719fa1130d346b4cc095343",
        "uci.zip",
    ),
    Download(
        "isarcasm",
        f"https://raw.githubusercontent.com/iabufarha/iSarcasmEval/{ISARCASM_COMMIT}/test/task_A_En_test.csv",
        "0ea25619ca3358ecc8440daac1b9bba4d18455bf5b76d874d8dd6a959e72fc49",
        "task_A_En_test.csv",
    ),
    Download(
        "isarcasm_licence",
        f"https://raw.githubusercontent.com/iabufarha/iSarcasmEval/{ISARCASM_COMMIT}/LICENSE",
        "f956625f01a15c08af3be7d32480d39d8302fc36f52075c484a004e8e849835f",
        "isarcasm_LICENSE",
    ),
)

SOURCES = {
    "uci": {
        "name": "Sentiment Labelled Sentences (UCI Machine Learning Repository, dataset 331)",
        "authors": "Dimitrios Kotzias, Misha Denil, Nando de Freitas, Padhraic Smyth (KDD 2015)",
        "page": "https://archive.ics.uci.edu/dataset/331/sentiment+labelled+sentences",
        "doi": "https://doi.org/10.24432/C57604",
        "file": UCI_FILE,
        "licence": "CC BY 4.0",
        "licence_url": "https://creativecommons.org/licenses/by/4.0/",
        "labels": "positive (1) or negative (0), by the dataset's authors",
        "retrieved": RETRIEVED,
        "sha256": DOWNLOADS[0].sha256,
    },
    "isarcasm": {
        "name": "iSarcasmEval (SemEval-2022 Task 6), English test set for sub-task A",
        "authors": "Ibrahim Abu Farha, Silviu Vlad Oprea, Steven Wilson, Walid Magdy (SemEval 2022)",
        "page": "https://github.com/iabufarha/iSarcasmEval",
        "paper": "https://aclanthology.org/2022.semeval-1.111",
        "file": f"test/task_A_En_test.csv at commit {ISARCASM_COMMIT}",
        "licence": "MIT (Copyright (c) 2022 Ibrahim Abu Farha)",
        "licence_url": f"https://github.com/iabufarha/iSarcasmEval/blob/{ISARCASM_COMMIT}/LICENSE",
        "labels": "sarcastic (1) or not (0), by each text's own author",
        "retrieved": RETRIEVED,
        "sha256": DOWNLOADS[1].sha256,
    },
}
ATTRIBUTION = (
    "UCI sentences: Kotzias et al., 'From Group to Individual Labels using Deep Features', KDD 2015, CC BY 4.0, "
    "sampled unchanged; only surrounding whitespace is trimmed. iSarcasmEval (MIT licence, Copyright (c) 2022 Ibrahim "
    "Abu Farha; the licence text is in 'licence_text'): its texts are people's tweets, so none is committed. Each row "
    "keeps its row number in the pinned file and the sha256 of its text; evals/community_reading.py rebuilds the texts "
    "from the checked download in evals/interim/."
)

# A tweet the sample leaves out: a link, a handle, a line break, too short or too long, or a strong swear word.
_SKIP_WORDS = re.compile(
    r"\b(?:fuck\w*|shit\w*|bitch\w*|cunt\w*|dick\w*|puss\w*|nigg\w*|fag\w*|retard\w*|whore\w*|slut\w*)"
)
MIN_CHARS, MAX_CHARS = 15, 200

Opener = Callable[[str], bytes]


def _fetch(url: str) -> bytes:  # the one network call; tests pass their own opener
    from urllib.request import Request, urlopen

    with urlopen(Request(url, headers={"User-Agent": "shopsense-evals"}), timeout=60) as response:
        data: bytes = response.read()
    return data


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_all(folder: Path, opener: Opener = _fetch) -> dict[str, bytes]:
    """Each download's bytes: from the folder when it is there and its sha256 matches, else fetched and checked."""
    folder.mkdir(parents=True, exist_ok=True)
    out: dict[str, bytes] = {}
    for item in DOWNLOADS:
        path = folder / item.file
        data = path.read_bytes() if path.exists() else b""
        if sha256(data) != item.sha256:
            data = opener(item.url)
            if sha256(data) != item.sha256:
                raise ValueError(f"{item.name}: the download's sha256 is not the pinned one; nothing was written")
            path.write_bytes(data)
        out[item.name] = data
    return out


def read_uci(zipped: bytes) -> list[dict[str, Any]]:
    """The Amazon file's sentences: its line number (from 1), text and label."""
    with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
        text = archive.read(UCI_FILE).decode("utf-8")
    rows = []
    for number, line in enumerate(text.splitlines(), start=1):
        sentence, _, label = line.rpartition("\t")
        if sentence.strip() and label.strip() in ("0", "1"):
            rows.append({"line": number, "text": sentence.strip(), "label": int(label)})
    return rows


def read_isarcasm(data: bytes) -> list[dict[str, Any]]:
    """The test file's texts: its row number (from 1, after the header), text and label."""
    reader = csv.DictReader(io.StringIO(data.decode("utf-8")))
    return [
        {"row": number, "text": row["text"].strip(), "label": int(row["sarcastic"])}
        for number, row in enumerate(reader, start=1)
        if row["text"].strip() and row["sarcastic"] in ("0", "1")
    ]


def usable_tweet(text: str) -> bool:
    lowered = text.casefold()
    return (
        MIN_CHARS <= len(text) <= MAX_CHARS
        and "\n" not in text
        and "http" not in lowered
        and "@" not in text
        and _SKIP_WORDS.search(lowered) is None
    )


def _draw(rows: Sequence[dict[str, Any]], count: int, rng: random.Random) -> list[dict[str, Any]]:
    if len(rows) < count:
        raise ValueError(f"only {len(rows)} rows to draw {count} from")
    return rng.sample(list(rows), count)


def sample(
    uci: Sequence[dict[str, Any]], tweets: Sequence[dict[str, Any]], words: ReadingWords, seed: int = SEED
) -> dict[str, Any]:
    """The 40 test sentences and the 64-sentence pool, drawn by a seeded shuffle within each group."""
    rng = random.Random(seed)
    groups: dict[tuple[int, bool], list[dict[str, Any]]] = {}
    for row in uci:
        groups.setdefault((row["label"], has_negation(row["text"], words)), []).append(row)
    picked: list[dict[str, Any]] = []
    pool: list[dict[str, Any]] = []
    for (label, negated), count in (((1, True), 8), ((0, True), 8), ((1, False), 4), ((0, False), 4)):
        drawn = _draw(groups.get((label, negated), []), count + POOL_EACH, rng)
        picked += [_uci_row(r, negated) for r in drawn[:count]]
        pool += [_uci_row(r, negated) for r in drawn[count:]]
    usable = [t for t in tweets if usable_tweet(t["text"])]
    for label in (1, 0):
        drawn = _draw([t for t in usable if t["label"] == label], 8, rng)
        picked += [
            {
                "task": "sarcasm",
                "source": "isarcasm",
                "at": f"row {t['row']}",
                "row": t["row"],
                "text": t["text"],
                "label": label,
            }
            for t in drawn
        ]
    for number, row in enumerate(picked, start=1):
        row["id"] = f"s{number:02d}"
    for number, row in enumerate(pool, start=1):
        row["id"] = f"p{number:02d}"
    return {"sentences": picked, "pool": pool}


def _uci_row(row: dict[str, Any], negated: bool) -> dict[str, Any]:
    return {
        "task": "sentiment",
        "source": "uci",
        "at": f"line {row['line']}",
        "text": row["text"],
        "label": "positive" if row["label"] == 1 else "negative",
        "negation": negated,
    }


def fixture(drawn: dict[str, Any], licence_text: str, seed: int = SEED) -> dict[str, Any]:
    return {
        "about": (
            "US-42 test sentences (S6-20, D-110), sampled by backend/evals/community_data.py from two public datasets "
            "labelled by people. No Reddit or YouTube text; nothing written or labelled by the team or a model."
        ),
        "seed": seed,
        "sources": SOURCES,
        "attribution": ATTRIBUTION,
        "licence_text": licence_text,
        "sentences": [_kept(r) for r in drawn["sentences"]],
        "pool": [{"id": r.pop("id"), **r} for r in drawn["pool"]],
    }


def text_hash(text: str) -> str:
    return sha256(text.encode("utf-8"))


def _kept(row: dict[str, Any]) -> dict[str, Any]:
    """A row as committed: a tweet keeps its row number and its text's sha256, never its text (it is a person's)."""
    kept = {"id": row["id"], **{k: v for k, v in row.items() if k != "id"}}
    if row["source"] == "isarcasm":
        kept["sha256"] = text_hash(kept.pop("text"))
    return kept


def restore_tweets(rows: Sequence[dict[str, Any]], folder: Path = INTERIM) -> list[dict[str, Any]] | None:
    """The rows with each tweet's text put back from the pinned download in `folder`, or None when it is not there (or
    not the pinned file, or a text no longer matches its hash): the caller then leaves the sarcasm part out."""
    item = next(d for d in DOWNLOADS if d.name == "isarcasm")
    path = folder / item.file
    if not path.is_file():
        return None
    data = path.read_bytes()
    if sha256(data) != item.sha256:
        return None
    texts = {t["row"]: t["text"] for t in read_isarcasm(data)}
    out = []
    for row in rows:
        if row["source"] == "isarcasm":
            text = texts.get(row["row"])
            if text is None or text_hash(text) != row["sha256"]:
                return None
            row = {**row, "text": text}
        out.append(row)
    return out


def main(argv: list[str] | None = None, opener: Opener = _fetch) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.community_data")
    parser.add_argument("--folder", type=Path, default=INTERIM)
    parser.add_argument("--out", type=Path, default=FIXTURE)
    args = parser.parse_args(argv)
    data = fetch_all(args.folder, opener)
    drawn = sample(read_uci(data["uci"]), read_isarcasm(data["isarcasm"]), load_words())
    record = fixture(drawn, data["isarcasm_licence"].decode("utf-8").strip())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"Written: {args.out} ({len(record['sentences'])} sentences, {len(record['pool'])} in the pool)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
