"""US-42 (S6-20, D-110): the test sentences are downloaded by a script, checked against pinned hashes, sampled by code
and committed with their sources and licences (evals/community_data.py). No network here: a fake opener stands in, and
every sentence it serves is made up for the test."""

from __future__ import annotations

import io
import json
import random
import runpy
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from evals import community_data as cd
from evals.community_data import Download

FIXTURE = json.loads(cd.FIXTURE.read_text(encoding="utf-8"))


# --- the committed fixture --------------------------------------------------------------------------------------------


def test_the_fixture_holds_40_sentences_covering_negation_and_sarcasm() -> None:
    rows = FIXTURE["sentences"]
    assert len(rows) == 40 and [r["id"] for r in rows] == [f"s{n:02d}" for n in range(1, 41)]
    sentiment = [r for r in rows if r["task"] == "sentiment"]
    sarcasm = [r for r in rows if r["task"] == "sarcasm"]
    assert Counter((r["label"], r["negation"]) for r in sentiment) == {
        ("positive", True): 8,
        ("negative", True): 8,
        ("positive", False): 4,
        ("negative", False): 4,
    }
    assert Counter(r["label"] for r in sarcasm) == {1: 8, 0: 8}
    assert {r["source"] for r in sentiment} == {"uci"} and {r["source"] for r in sarcasm} == {"isarcasm"}


def test_the_pool_is_apart_from_the_40_and_even_across_its_groups() -> None:
    pool = FIXTURE["pool"]
    assert len(pool) == 64 and Counter((r["label"], r["negation"]) for r in pool) == {
        ("positive", True): 16,
        ("negative", True): 16,
        ("positive", False): 16,
        ("negative", False): 16,
    }
    assert not {r["at"] for r in pool} & {r["at"] for r in FIXTURE["sentences"] if r["source"] == "uci"}


def test_the_fixture_names_its_sources_licences_and_dates_and_no_reddit_or_youtube() -> None:
    sources = FIXTURE["sources"]
    assert sources["uci"]["licence"] == "CC BY 4.0" and sources["isarcasm"]["licence"].startswith("MIT")
    assert all(s["retrieved"] == cd.RETRIEVED and len(s["sha256"]) == 64 for s in sources.values())
    assert FIXTURE["licence_text"].startswith("MIT License") and "Ibrahim Abu Farha" in FIXTURE["attribution"]
    links = json.dumps(
        [[v for k, v in s.items() if k in ("page", "paper", "doi", "licence_url")] for s in sources.values()]
    )
    assert "reddit" not in links.casefold() and "youtube" not in links.casefold()
    assert {s["source"] for s in [*FIXTURE["sentences"], *FIXTURE["pool"]]} == {"uci", "isarcasm"}
    tweets = [r for r in FIXTURE["sentences"] if r["source"] == "isarcasm"]
    assert all("text" not in r and len(r["sha256"]) == 64 and r["at"] == f"row {r['row']}" for r in tweets)


# --- the script, with a fake opener -----------------------------------------------------------------------------------


def _zip(lines: list[str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(cd.UCI_FILE, "\n".join(lines) + "\n")
    return buffer.getvalue()


def _uci_lines() -> list[str]:
    lines = []
    for n in range(24):
        lines.append(f"This case is not bad, model {n}.\t1")
        lines.append(f"This case is not good, model {n}.\t0")
    for n in range(20):
        lines.append(f"Great sound on model {n}.\t1")
        lines.append(f"Poor sound on model {n}.\t0")
    return [*lines, "a line with no label", "\t1"]


def _tweets() -> bytes:
    rows = ["text,sarcastic"]
    rows += [f'"Oh great, another made-up delay number {n}.",1' for n in range(9)]
    rows += [f'"A made-up plain sentence number {n}.",0' for n in range(9)]
    rows += ['"@someone a handle is left out",1', '"see http://example.test",0', '"short",0', '"",1', '"bad label",x']
    return ("\n".join(rows) + "\n").encode("utf-8")


FAKE = {"uci": _zip(_uci_lines()), "isarcasm": _tweets(), "isarcasm_licence": b"MIT License\n\nMade-up licence text.\n"}


@pytest.fixture
def fake_downloads(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    downloads = tuple(
        Download(name, f"https://data.example/{name}", cd.sha256(data), f"{name}.bin") for name, data in FAKE.items()
    )
    monkeypatch.setattr(cd, "DOWNLOADS", downloads)
    return {d.url: FAKE[d.name] for d in downloads}


def test_downloads_are_fetched_once_checked_and_then_read_from_the_folder(
    tmp_path: Path, fake_downloads: dict[str, bytes]
) -> None:
    asked: list[str] = []

    def opener(url: str) -> bytes:
        asked.append(url)
        return fake_downloads[url]

    assert cd.fetch_all(tmp_path, opener) == FAKE
    assert len(asked) == 3
    assert cd.fetch_all(tmp_path, opener) == FAKE and len(asked) == 3  # the folder's files, checked, no new fetch


def test_a_download_whose_hash_is_not_pinned_is_refused_and_not_written(
    tmp_path: Path, fake_downloads: dict[str, bytes]
) -> None:
    with pytest.raises(ValueError, match="uci: the download's sha256 is not the pinned one"):
        cd.fetch_all(tmp_path, lambda url: b"something else")
    assert list(tmp_path.iterdir()) == []


def test_the_files_are_read_and_bad_rows_left_out() -> None:
    uci = cd.read_uci(FAKE["uci"])
    assert len(uci) == 88 and uci[0] == {"line": 1, "text": "This case is not bad, model 0.", "label": 1}
    tweets = cd.read_isarcasm(FAKE["isarcasm"])
    assert len(tweets) == 21 and tweets[0]["label"] == 1 and tweets[0]["row"] == 1


@pytest.mark.parametrize(
    ("text", "usable"),
    [
        ("A plain made-up sentence.", True),
        ("short", False),
        ("x" * 201, False),
        ("two\nlines here at least", False),
        ("see https://example.test now", False),
        ("hello @someone made up", False),
        ("a made-up shitty sentence", False),
    ],
)
def test_a_tweet_is_left_out_for_a_link_a_handle_a_break_its_length_or_a_swear_word(text: str, usable: bool) -> None:
    assert cd.usable_tweet(text) is usable


def test_the_sample_is_seeded_and_refuses_a_group_too_small() -> None:
    words = cd.load_words()
    first = cd.sample(cd.read_uci(FAKE["uci"]), cd.read_isarcasm(FAKE["isarcasm"]), words)
    again = cd.sample(cd.read_uci(FAKE["uci"]), cd.read_isarcasm(FAKE["isarcasm"]), words)
    assert first == again and len(first["sentences"]) == 40 and len(first["pool"]) == 64
    with pytest.raises(ValueError, match="only 2 rows to draw 3 from"):
        cd._draw([{}, {}], 3, random.Random(1))


def test_tweets_are_committed_as_a_row_and_a_hash_and_put_back_from_the_download(
    tmp_path: Path, fake_downloads: dict[str, bytes]
) -> None:
    drawn = cd.sample(cd.read_uci(FAKE["uci"]), cd.read_isarcasm(FAKE["isarcasm"]), cd.load_words())
    kept = cd.fixture(drawn, "MIT License")["sentences"]
    tweets = [r for r in kept if r["source"] == "isarcasm"]
    assert tweets and all("text" not in r for r in tweets)
    assert cd.restore_tweets(kept, tmp_path) is None  # no download: the caller leaves the sarcasm part out
    (tmp_path / "isarcasm.bin").write_bytes(b"not the pinned file")
    assert cd.restore_tweets(kept, tmp_path) is None
    (tmp_path / "isarcasm.bin").write_bytes(FAKE["isarcasm"])
    restored = cd.restore_tweets(kept, tmp_path)
    assert restored is not None and [r["id"] for r in restored] == [r["id"] for r in kept]
    texts = {t["row"]: t["text"] for t in cd.read_isarcasm(FAKE["isarcasm"])}
    assert all(r["text"] == texts[r["row"]] for r in restored if r["source"] == "isarcasm")
    changed = [{**r, "sha256": "0" * 64} if r["source"] == "isarcasm" else r for r in kept]
    assert cd.restore_tweets(changed, tmp_path) is None  # a text that no longer matches its hash
    missing = [{**r, "row": 99999} if r["source"] == "isarcasm" else r for r in kept]
    assert cd.restore_tweets(missing, tmp_path) is None


def test_main_writes_the_fixture_from_the_downloads(
    tmp_path: Path, fake_downloads: dict[str, bytes], capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out" / "sentences.json"
    assert cd.main(["--folder", str(tmp_path / "raw"), "--out", str(out)], opener=fake_downloads.__getitem__) == 0
    written: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    assert written["licence_text"] == "MIT License\n\nMade-up licence text."
    assert [r["id"] for r in written["pool"]][:2] == ["p01", "p02"] and written["seed"] == cd.SEED
    assert "40 sentences, 64 in the pool" in capsys.readouterr().out


def test_the_one_network_call_goes_through_urlopen(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response(io.BytesIO):
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    seen: list[Any] = []

    def urlopen(request: Any, timeout: float) -> Response:
        seen.append((request.full_url, request.get_header("User-agent"), timeout))
        return Response(b"bytes")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert cd._fetch("https://data.example/x") == b"bytes"
    assert seen == [("https://data.example/x", "shopsense-evals", 60)]


def test_it_runs_as_a_module(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("sys.argv", ["community_data", "--help"])
    with pytest.raises(SystemExit) as done:
        runpy.run_module("evals.community_data", run_name="__main__")
    assert done.value.code == 0 and "--folder" in capsys.readouterr().out
