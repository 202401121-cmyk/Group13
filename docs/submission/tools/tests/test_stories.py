from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import STATUS_MD, STORIES_YAML, git

import stories


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    stories.load.cache_clear()


def _tree(tmp_path: Path, *, status: bool = True) -> Path:
    (tmp_path / "backlog").mkdir()
    (tmp_path / "backlog" / "stories.yaml").write_text(STORIES_YAML, encoding="utf-8")
    if status:
        (tmp_path / "docs" / "reviews").mkdir(parents=True)
        (tmp_path / "docs" / "reviews" / "sprint-6-check.md").write_text(STATUS_MD, encoding="utf-8")
    return tmp_path


def test_repo_root_holds_the_backlog() -> None:
    assert (stories.repo_root() / "backlog" / "stories.yaml").is_file()


def test_load_reads_stories_epics_owners_and_status(tmp_path: Path) -> None:
    backlog = stories.load(root=str(_tree(tmp_path)))
    assert len(backlog) == 3
    assert backlog.ids() == ["US-01", "US-02", "US-03"]
    assert [s.id for s in backlog] == backlog.ids()
    assert backlog.epics == {1: "Finding Things", 2: "Checking Things", 3: "Keeping Score"}
    assert backlog.source == "backlog/stories.yaml"
    assert backlog.status_source == "docs/reviews/sprint-6-check.md"
    first = backlog.get("US-01")
    assert first.front == "As a shopper, I want to type a request, so that I can start."
    assert first.req == ("FR-01",)
    assert first.criteria == ("One box", "It works")
    assert (first.owner, first.status, first.lead_owner) == ("Ann Lee", "met", "Ann Lee")
    assert first.evidence == "Check 1: 2 of 2 PASS"
    assert first.number == 1
    second = backlog.get("US-02")
    assert second.ml is True and second.req == ()
    assert (second.owner, second.status, second.lead_owner) == (None, None, None)
    third = backlog.get("US-03")
    assert third.lead_owner == "Ben Roy"
    assert third.evidence == "A pipe | inside"
    assert third.req == ()


def test_groupings_and_points(tmp_path: Path) -> None:
    backlog = stories.load(root=str(_tree(tmp_path)))
    assert {k: [s.id for s in v] for k, v in backlog.by_epic().items()} == {1: ["US-01", "US-03"], 2: ["US-02"]}
    assert list(backlog.by_sprint()) == [1, 2]
    assert {k: [s.id for s in v] for k, v in backlog.by_owner().items()} == {
        "Ann Lee": ["US-01"],
        "Ben Roy (with Ann Lee)": ["US-03"],
    }
    assert backlog.points() == 16
    assert backlog.points("core") == 13
    assert backlog.points("stretch") == 0
    assert stories.missing_from_status(backlog) == ["US-02"]


def test_get_refuses_an_unknown_id(tmp_path: Path) -> None:
    backlog = stories.load(root=str(_tree(tmp_path)))
    with pytest.raises(KeyError, match="US-99"):
        backlog.get("US-99")


def test_load_is_cached(tmp_path: Path) -> None:
    root = str(_tree(tmp_path))
    assert stories.load(root=root) is stories.load(root=root)


def test_load_without_a_status_file(tmp_path: Path) -> None:
    backlog = stories.load(root=str(_tree(tmp_path, status=False)))
    assert backlog.status_source is None
    assert stories.missing_from_status(backlog) == ["US-01", "US-02", "US-03"]


def test_load_without_a_backlog_fails(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="under"):
        stories.load(root=str(tmp_path))


def test_load_at_a_commit(make_repo: Callable[[dict[str, str]], Path]) -> None:
    repo = make_repo({"backlog/stories.yaml": STORIES_YAML})
    (repo / "backlog" / "stories.yaml").write_text("stories: []\n", encoding="utf-8")
    backlog = stories.load(commit="v1", root=str(repo))
    assert len(backlog) == 3
    assert backlog.source == "backlog/stories.yaml at v1"
    assert backlog.status_source is None
    with pytest.raises(FileNotFoundError, match="at nope"):
        stories.load(commit="nope", root=str(repo))


def test_load_at_a_commit_with_status(make_repo: Callable[[dict[str, str]], Path]) -> None:
    repo = make_repo({"backlog/stories.yaml": STORIES_YAML, "docs/reviews/sprint-6-check.md": STATUS_MD})
    git(repo, "rm", "-q", "docs/reviews/sprint-6-check.md")
    assert stories.load(commit="v1", root=str(repo)).get("US-01").status == "met"


def test_parse_epics_without_a_list() -> None:
    assert stories.parse_epics("# no epics here\nstories: []\n") == {}
    assert stories.parse_epics("# EPICs: 1 A · 2 B") == {1: "A", 2: "B"}


HEAD = "## 5. Story status\n| ID | Story | Owner | Status | Evidence |\n"


def test_parse_status_table_errors() -> None:
    with pytest.raises(ValueError, match=r"no '## 5\. Story status' section"):
        stories.parse_status_table("# nothing\n")
    with pytest.raises(ValueError, match="no status table"):
        stories.parse_status_table("## 5. Story status\n\nNo table.\n")
    with pytest.raises(ValueError, match="has 3 cells"):
        stories.parse_status_table(HEAD + "| US-01 | a | b |\n")


def test_parse_status_table_runs_to_the_end_of_the_file() -> None:
    text = HEAD + "|:--|--|--|--|--|\n| US-01 | a | b | met | e |"
    assert stories.parse_status_table(text)["US-01"].status == "met"


def test_the_real_backlog_has_a_status_for_every_story() -> None:
    backlog = stories.load()
    assert len(backlog) > 0
    assert stories.missing_from_status(backlog) == []
    assert len(backlog.epics) == 6
