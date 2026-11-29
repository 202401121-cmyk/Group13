"""US-35 (#80, DECIDED 1): what moved from the code to configuration, and that the configuration now decides it.

- config/stores.yaml `generic_name_words`: the words store matching skips because they only say what kind of product
  something is. They were eight words written in app/commerce/matching.py, for laptops and phones only. A new
  category's word is now added in the file, and its listings match with no code change.

(research.yaml's `web_search`, the other move, is in test_provider_swaps.py.) Every product and listing is made up.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs

from app.commerce import links, matching
from app.contracts import Product
from tests.integration import pressure_washer as pw

WASHER = Product(id="prd_aquajet_140_pressure_washer", name=f"{pw.TOP} Pressure Washer", brand="AquaJet")
TITLE = f"{pw.TOP} High Pressure Washer for Car and Bike, 1600 W"  # the made-up world's listing


@pytest.fixture(autouse=True)
def _fresh_reads() -> None:
    matching._filler_at.cache_clear()
    links.load_stores.cache_clear()


def _stores_copy(tmp_path: Path, words: list[str] | None) -> Path:
    raw = yaml.safe_load(matching.STORES_PATH.read_text(encoding="utf-8"))
    if words is None:
        raw.pop("generic_name_words")
    else:
        raw["generic_name_words"] = words
    path = tmp_path / "stores.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


def test_the_words_moved_to_stores_yaml_unchanged() -> None:
    assert matching.filler_words() == matching.DEFAULT_FILLER
    assert links.load_stores()  # the store list still reads beside the new key


def test_a_new_categorys_word_added_in_stores_yaml_lets_its_listing_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not matching.accepts(
        WASHER, TITLE
    )  # "High" sits inside the name as written: another product, for all we know

    path = _stores_copy(tmp_path, [*sorted(matching.DEFAULT_FILLER), "pressure washer"])
    monkeypatch.setattr(matching, "STORES_PATH", path)
    assert matching.filler_words() == matching.DEFAULT_FILLER | {"pressure", "washer"}
    assert matching.accepts(WASHER, TITLE)
    assert not matching.accepts(WASHER, "AquaJet 140 Pressure Washer Hose, 10 m (Renewed)")  # the other rules hold


@pytest.mark.parametrize("words", [None, []])
def test_a_missing_or_empty_list_keeps_the_built_in_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, words: list[str] | None
) -> None:
    monkeypatch.setattr(matching, "STORES_PATH", _stores_copy(tmp_path, words))
    assert matching.filler_words() == matching.DEFAULT_FILLER
    assert "generic_name_words could not be read" in caplog.text


def test_an_unreadable_file_keeps_the_built_in_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(matching, "STORES_PATH", tmp_path / "missing.yaml")
    assert matching.filler_words() == matching.DEFAULT_FILLER


@pytest.mark.parametrize("words", ["laptop, phone", ["laptop", 15]])
def test_a_slip_in_the_words_never_loses_the_store_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: object
) -> None:
    path = _stores_copy(tmp_path, words)  # type: ignore[arg-type]
    monkeypatch.setattr(matching, "STORES_PATH", path)
    assert len(links.load_stores(path)) == len(links.load_stores())  # every known store is still known
    assert matching.filler_words() == matching.DEFAULT_FILLER
