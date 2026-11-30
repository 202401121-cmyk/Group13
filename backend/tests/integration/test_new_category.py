"""US-35 criterion 1 (#80, DECIDED 2): a brand-new category works end to end with no code change.

The category is a pressure washer, which no config file, module or test names (the first test proves it). Fake
providers stand at the edges only (tests/integration/pressure_washer.py); intake, criteria, the interview, the
rubric, research, extraction, matching, verification, enrichment, ranking, the explanation and commerce are all the
real modules, run as the API and the runner run them.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs

from app.contracts import PERSONAL_TASKS, DataClass, LLMTask, SourceType, StageStatus
from app.criteria.fallback import load_fallback_sets
from app.intake.lexicon import load_lexicon
from app.pipeline import SAMPLE_NOTE
from tests.integration import pressure_washer as pw

BACKEND = Path(__file__).resolve().parents[2]
NEW_WORDS = re.compile(r"pressure[ _-]?washer", re.IGNORECASE)
WORLD = BACKEND / "tests" / "integration" / "pressure_washer.py"


def _ours(path: Path) -> bool:
    """This story's own made-up world, and the tests that run it: the only places that may name the category."""
    return path.resolve() == WORLD.resolve() or "tests.integration import pressure_washer" in path.read_text(
        encoding="utf-8", errors="replace"
    )


def _named_in(folder: Path, pattern: str) -> list[str]:
    return sorted(
        str(path.relative_to(BACKEND))
        for path in folder.rglob(pattern)
        if not _ours(path) and NEW_WORDS.search(path.read_text(encoding="utf-8", errors="replace"))
    )


def test_the_category_is_new_to_every_config_module_and_test() -> None:
    assert _named_in(BACKEND / "config", "*.yaml") == []
    assert _named_in(BACKEND / "app", "*.py") == []
    assert _named_in(BACKEND / "tests", "*.py") == []
    lexicon = load_lexicon()
    assert lexicon.lookup("pressure washer") is None and lexicon.family_of(pw.SLUG) is None
    sets = yaml.safe_load((BACKEND / "config" / "criteria_fallback.yaml").read_text(encoding="utf-8"))
    assert pw.SLUG not in sets["categories"] and pw.SLUG not in sets["families"]


def test_a_new_category_runs_end_to_end_with_no_code_change(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    world = pw.new_world(monkeypatch, tmp_path)
    before = pw.presearch(world.llm)

    # Intake names it from the shopper's own words; criteria are written for it; the interview builds its rubric.
    assert (before.intent.category, before.intent.category_label, before.intent.detected_by) == (
        pw.SLUG,
        pw.LABEL,
        "llm",
    )
    assert before.criteria.category == pw.SLUG and before.criteria.source == "generated"
    assert [c.key for c in before.criteria.criteria] == pw.KEYS
    rubric = before.step.rubric
    assert rubric is not None and rubric.category == pw.SLUG
    assert {w.key for w in rubric.weights} == set(pw.KEYS)
    assert {w.origin for w in rubric.weights} == {"answered", "skipped"}

    result = pw.search(world, before)

    # Research found the two review pages and the thread, extraction read them, and the ranking is the sources' own.
    assert {r.stage: r.status for r in result.stage_reports} == dict.fromkeys(
        [r.stage for r in result.stage_reports], StageStatus.OK
    )
    assert len(result.stage_reports) == 8
    found = world.spies["research"].outputs[0].sources
    assert sorted({s.site or "" for s in found if s.type is SourceType.REVIEW_SITE}) == sorted(pw.SITES)
    assert world.web.asked(pw.ARCHIVE) == []  # as config stands, no subreddit for it: Reddit is never asked
    assert {s.site for s in result.sources} - {s.site for s in found} == {"madeupstore.example"}  # enrich's listings
    assert pw.ranked_names(result) == pw.SHOWN
    assert result.decision is not None and all(r.score is not None for r in result.decision.ranked)
    assert result.decision.ranked[0].label == "best_match"
    # The budget the shopper typed is read for a category it has never seen: the store prices decide who passes.
    assert [pw.names(result)[f.product_id] for f in result.decision.filtered] == [pw.OVER_BUDGET]
    assert not result.partial and not result.llm_unavailable
    assert SAMPLE_NOTE not in (result.coverage_note or "")  # real modules all the way: never labelled a sample
    assert {e.product_id for e in result.explanations} == {r.product_id for r in result.decision.ranked}
    assert result.commerce is not None
    assert {o.listing_title.split(" High")[0] for o in result.commerce.offers} == set(pw.SHOWN)


def test_with_no_criteria_from_the_llm_the_generic_set_carries_the_new_category(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    generic = [c.key for c in load_fallback_sets()["generic"].criteria]
    world = pw.new_world(monkeypatch, tmp_path, down=frozenset({LLMTask.GENERATE_CRITERIA}), keys=generic)
    before = pw.presearch(world.llm)

    assert before.criteria.category == pw.SLUG and before.criteria.source == "fallback"
    assert [c.key for c in before.criteria.criteria] == generic
    result = pw.search(world, before)
    assert pw.ranked_names(result) == pw.SHOWN
    assert result.decision is not None and all(r.score is not None for r in result.decision.ranked)


def test_the_new_category_keeps_the_data_class_rules(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The shopper's words go out as private, Reddit text as reddit and review pages as public (D-51), whatever the
    category: nothing about these rules depends on a category being known."""
    world = pw.new_world(monkeypatch, tmp_path, reddit=True)  # with a subreddit, so a thread is read too
    pw.search(world, pw.presearch(world.llm))

    sent = {(call.task, call.data_class) for call in world.llm.calls}
    for task in PERSONAL_TASKS:
        assert {c for t, c in sent if t is task} <= {DataClass.PRIVATE}
    extraction = [call for call in world.llm.calls if call.task is LLMTask.EXTRACT_CLAIMS]
    reddit = [call for call in extraction if pw.THREAD_TITLE in call.user]
    assert reddit and {call.data_class for call in reddit} == {DataClass.REDDIT}
    assert {call.data_class for call in extraction if call not in reddit} == {DataClass.PUBLIC}


def test_added_to_reddit_categories_yaml_alone_reddit_joins_with_no_code_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """As config stands the new category has no subreddit, so Reddit adds nothing (the main test). With its entry in a
    copy of reddit_categories.yaml, its one Reddit file (S6-9, #181), and categories.yaml untouched, its thread is
    found, read and counted, with the same ranking."""
    world = pw.new_world(monkeypatch, tmp_path, reddit=True)
    assert load_lexicon().family_of(pw.SLUG) is None  # categories.yaml still doesn't name it
    result = pw.search(world, pw.presearch(world.llm))
    assert pw.ranked_names(result) == pw.SHOWN
    found = world.spies["research"].outputs[0].sources
    assert [s.community for s in found if s.type is SourceType.REDDIT] == [f"r/{pw.SUBREDDIT}"]
