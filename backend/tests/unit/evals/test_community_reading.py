"""US-42 (S6-20): the eval on the 40 labelled sentences and the 10 products with known community splits
(evals/community_reading.py). Offline; the record holds ids, labels and counts, never a sentence."""

from __future__ import annotations

import json
import runpy
from pathlib import Path
from typing import Any

import pytest

from app.verify.reading import load_words
from app.verify.trust import default_trust_table
from evals import community_reading as cr
from evals import thresholds

WORDS = load_words()
FIXTURE = cr.load_fixture()


def test_the_record_s_measures_have_floors_on_the_after_values_only() -> None:
    record = json.loads(cr.OUT.read_text(encoding="utf-8"))
    ids = {m["id"]: m["status"] for m in record["measures"]}
    assert ids["community.sentences.all_accuracy_after"] == "measured"
    assert ids["community.sentences.all_accuracy_before"] == "baseline"
    floors = thresholds.load(thresholds.THRESHOLDS).measures
    assert {i for i, status in ids.items() if status == "measured"} <= set(floors)
    assert not {i for i, status in ids.items() if status == "baseline"} & set(floors)
    assert cr.OUT in thresholds.RECORDS
    text = json.dumps(record)
    assert not any(r["text"] in text for r in [*FIXTURE["sentences"], *FIXTURE["pool"]] if "text" in r)


def test_the_committed_record_is_what_the_eval_gives_now() -> None:
    """With the download (a developer's machine) every measure; without it (CI) the UCI ones, which never need it."""
    record = json.loads(cr.OUT.read_text(encoding="utf-8"))
    found = cr.run(FIXTURE, WORDS, default_trust_table())
    assert record["notes"] == [] and found["products"] == record["products"]
    committed = {m["id"]: m for m in record["measures"]}
    assert all(committed[m["id"]] == m for m in found["measures"])
    assert "about_products" in record and record["first_measurement"]["products_right"] == {"before": 7, "after": 9}


def test_without_the_download_the_sarcasm_part_is_left_out_with_a_note(tmp_path: Path) -> None:
    found = cr.run(FIXTURE, WORDS, default_trust_table(), folder=tmp_path)
    assert found["notes"] == [cr.SKIPPED]
    ids = {m["id"] for m in found["measures"]}
    assert "community.sentences.sentiment_accuracy_after" in ids and "community.products.labels_right_after" in ids
    assert not {i for i in ids if "sarcasm" in i or ".all_" in i}
    assert set(found["sentences"]) == {"sentiment", "negation", "rows"}


def test_a_sentence_is_judged_on_its_polarity_or_its_sarcasm() -> None:
    praise = {"task": "sentiment", "text": "Not bad at all.", "label": "positive", "negation": True}
    assert cr.judge(praise, WORDS, rules=True) and not cr.judge(praise, WORDS, rules=False)
    sarcastic = {"task": "sarcasm", "text": "Yeah right, another delay.", "label": 1}
    assert cr.judge(sarcastic, WORDS, rules=True) and not cr.judge(sarcastic, WORDS, rules=False)


def test_the_ten_products_are_built_from_the_pool_in_order() -> None:
    built = cr.build_products(FIXTURE["pool"], WORDS)
    assert [b.product for b in built] == list(cr.PRODUCTS)
    used = [c.quote for b in built for c in b.truth.claims]
    assert len(used) == len(set(used))  # each pool sentence is one post, once
    first = built[0]
    assert [c.polarity for c in first.truth.claims] == ["positive"] * 3
    assert {s.site for s in first.truth.sources} == {"test-alpha.example", "test-beta.example"}
    assert all(s.type.value == "web_search" and "/forum/" in str(s.url) for b in built for s in b.truth.sources)


def test_the_story_s_cases_come_out_as_known() -> None:
    rows = {
        r["product"][:3]: r
        for r in cr.product_scores(cr.build_products(FIXTURE["pool"], WORDS), WORDS, default_trust_table())
    }
    assert rows["P04"]["known"] == rows["P04"]["after"] == "split" != rows["P04"]["before"]
    assert rows["P05"]["known"] == rows["P05"]["after"] == "consistent" != rows["P05"]["before"]
    assert rows["P06"]["after"] == "single_source" and rows["P08"]["after"] == cr.NONE


def test_measures_name_each_group_before_and_after() -> None:
    sentences = {
        name: {"n": 4, "right_before": 1, "right_after": 3} for name in ("all", "sentiment", "negation", "sarcasm")
    }
    products = [{"known": "split", "before": "consistent", "after": "split"}]
    found = {m["id"]: m for m in cr.measures(sentences, products)}
    assert found["community.sentences.sarcasm_accuracy_after"]["value"] == 0.75
    assert found["community.products.labels_right_before"]["value"] == 0
    assert found["community.products.labels_right_after"]["status"] == "measured"
    assert found["community.sentences.sarcasm_accuracy_after"]["least"] == 0.25  # never floored below before
    assert "never says sarcastic scores 0.5" in found["community.sentences.sarcasm_accuracy_after"]["detail"]
    assert "least" not in found["community.sentences.sarcasm_accuracy_before"]
    assert found["community.products.labels_right_after"]["least"] == 1.0  # the after value, being under 8
    worse = {"sentiment": {"n": 4, "right_before": 3, "right_after": 2}}
    lower = {m["id"]: m for m in cr.measures(worse, [])}["community.sentences.sentiment_accuracy_after"]
    assert lower["least"] == 0.5  # after below before: the floor follows the after value, and the report says so


def test_a_floor_is_never_below_the_value_before() -> None:
    record = json.loads(cr.OUT.read_text(encoding="utf-8"))
    measured = {m["id"]: m["value"] for m in record["measures"]}
    floors = thresholds.load(thresholds.THRESHOLDS).measures
    for name in ("all", "sentiment", "negation", "sarcasm"):
        before = measured[f"community.sentences.{name}_accuracy_before"]
        after = measured[f"community.sentences.{name}_accuracy_after"]
        assert floors[f"community.sentences.{name}_accuracy_after"].floor >= min(before, after)
    assert floors["community.products.labels_right_after"].floor >= 8
    rule = thresholds.rule_for({"id": "x.count", "unit": "count", "detail": "d", "least": 7.0, "value": 9})
    assert thresholds.floor_for(rule, 9) == 8.0 and "never below 7" in rule.margin
    rule = thresholds.rule_for({"id": "x.count", "unit": "count", "detail": "d", "least": 9.0, "value": 9})
    assert thresholds.floor_for(rule, 9) == 9.0


def test_main_writes_the_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "us42.json"
    assert cr.main(["--out", str(out)]) == 0
    record: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    assert record["story"] == "US-42 (S6-20, D-110)" and len(record["products"]) == 10
    assert "Written:" in capsys.readouterr().out


def test_it_runs_as_a_module(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("sys.argv", ["community_reading", "--help"])
    with pytest.raises(SystemExit) as done:
        runpy.run_module("evals.community_reading", run_name="__main__")
    assert done.value.code == 0 and "--fixture" in capsys.readouterr().out
