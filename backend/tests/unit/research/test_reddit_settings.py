"""Reddit source settings (US-12) and each category's Reddit settings, in one file (S6-9)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

from app.intake.lexicon import load_lexicon
from app.research.reddit import SubredditConfigError, load_reddit_settings, load_subreddits, subreddits_for
from app.research.reddit.quality import DEFAULT_QUALITY_PATH, load_quality_settings
from app.research.reddit.settings import archive_user_agent
from app.research.reddit.subreddits import DEFAULT_SUBREDDITS_PATH

OFFICIAL = {
    "REDDIT_CLIENT_ID": "fake-client-id",
    "REDDIT_CLIENT_SECRET": "fake-client-secret",
    "REDDIT_USER_AGENT": "script:shopsense:0.1 (by /u/someone)",
}


def test_defaults() -> None:
    s = load_reddit_settings({})
    assert (s.mode, s.archives) == ("archive", ("arctic_shift", "pullpush"))
    assert s.arctic_shift_base_url == "https://arctic-shift.photon-reddit.com"
    assert s.pullpush_base_url == "https://api.pullpush.io"
    assert s.user_salt is None and not s.official_ready


def test_values_from_the_environment() -> None:
    s = load_reddit_settings(
        {
            "REDDIT_SOURCE": "OFF",
            "REDDIT_ARCHIVES": "pullpush, arctic_shift, pullpush",
            "ARCTIC_SHIFT_BASE_URL": "https://arctic.example.test/",
            "REDDIT_USER_SALT": "pepper",
        }
    )
    assert (s.mode, s.archives) == ("off", ("pullpush", "arctic_shift"))
    assert s.arctic_shift_base_url == "https://arctic.example.test"
    assert s.user_salt == "pepper"


def test_bad_values_fall_back_to_the_defaults(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    s = load_reddit_settings(
        {"REDDIT_SOURCE": "scrape", "REDDIT_ARCHIVES": "pushshift", "PULLPUSH_BASE_URL": "http://api.pullpush.io"}
    )
    assert (s.mode, s.archives, s.pullpush_base_url) == (
        "archive",
        ("arctic_shift", "pullpush"),
        "https://api.pullpush.io",
    )
    assert "REDDIT_SOURCE" in caplog.text and "PULLPUSH_BASE_URL" in caplog.text


def test_official_needs_all_three_api_settings_or_uses_the_archives(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    assert load_reddit_settings({"REDDIT_SOURCE": "official", **OFFICIAL}).mode == "official"
    partial = {"REDDIT_SOURCE": "official", "REDDIT_CLIENT_ID": "fake-client-id"}
    assert load_reddit_settings(partial).mode == "archive"
    assert "using the archives instead" in caplog.text


def test_secrets_never_show_in_the_settings_repr(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    s = load_reddit_settings({"REDDIT_SOURCE": "official", "REDDIT_USER_SALT": "pepper-secret", **OFFICIAL})
    for secret in ("pepper-secret", "fake-client-id", "fake-client-secret"):
        assert secret not in repr(s)
        assert secret not in caplog.text


def test_a_missing_salt_is_reported_once_by_name(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    load_reddit_settings({})
    assert caplog.text.count("REDDIT_USER_SALT is not set") == 1


def test_the_archive_user_agent_says_who_we_are() -> None:
    agent = archive_user_agent()
    assert agent.startswith("ShopSense/")
    assert "(IT314 student project; +https://github.com/202401121-cmyk/Group13)" in agent


# --- the subreddit allowlist ---------------------------------------------------------------------


CONFIG = Path(__file__).resolve().parents[3] / "config"
BEFORE = Path(__file__).resolve().parents[2] / "fixtures" / "research" / "reddit_before_migration.json"


def test_every_category_has_subreddits() -> None:
    config = load_subreddits()
    assert set(config.categories) == set(load_lexicon().categories)
    assert all(subreddits_for(c) for c in config.categories)


def test_every_listed_category_still_finds_its_subreddits_and_weights_after_the_move() -> None:
    """S6-9 (#181): the subreddit lists (reddit_subreddits.yaml) and the per-category weights (reddit_quality.yaml)
    moved into config/reddit_categories.yaml. Every category finds the same subreddits, in the same order, with the
    same weights, as before the move (the record was taken from main before it)."""
    before = json.loads(BEFORE.read_text(encoding="utf-8"))
    config = load_subreddits()
    assert {c: config.for_category(c) for c in config.categories} == before["subreddits"]
    assert {c: config.relevance_of(c) for c in config.categories if config.relevance_of(c)} == before["relevance"]
    quality = load_quality_settings()
    assert (quality.relevance.listed, quality.relevance.unknown) == (before["listed"], before["unknown"])


def test_a_categorys_reddit_settings_live_in_one_file() -> None:
    assert DEFAULT_SUBREDDITS_PATH == CONFIG / "reddit_categories.yaml"
    assert not (CONFIG / "reddit_subreddits.yaml").exists()
    quality = DEFAULT_QUALITY_PATH.read_text(encoding="utf-8")
    assert "SuggestALaptop" not in quality  # no category's subreddit is named anywhere else
    assert load_quality_settings() != type(load_quality_settings())()  # the quality file still loads, not defaults


def test_a_new_category_needs_only_its_entry_here(tmp_path: Path) -> None:
    """A category categories.yaml doesn't name is searched on Reddit from its entry here alone: its own subreddits,
    then the shared ones of the family it names. Without a family, its own only."""
    data = _raw()
    data["categories"]["kayak_paddle"] = {"subreddits": ["Kayaking"], "family": "generic"}  # type: ignore[index]
    data["categories"]["sail"] = {"subreddits": ["sailing"], "relevance": {"sailing": 0.8}}  # type: ignore[index]
    config = load_subreddits(_write(tmp_path, data))
    assert config.for_category("kayak_paddle") == ["Kayaking", "IndiaTech", "IndianGaming"]
    assert config.for_category("sail") == ["sailing"]
    assert config.relevance_of("sail") == {"sailing": 0.8}
    assert load_lexicon().family_of("kayak_paddle") is None


def test_a_category_gets_its_own_subreddits_first_then_shared_ones() -> None:
    assert load_subreddits().for_category("laptop") == [
        "SuggestALaptop",
        "laptops",
        "GamingLaptops",
        "IndiaTech",
        "IndianGaming",
    ]
    assert subreddits_for("laptop") == ["SuggestALaptop", "laptops", "GamingLaptops", "IndiaTech"]  # 4 at most
    assert load_subreddits().for_category("mattress") == ["Mattress", "BuyItForLife"]
    assert subreddits_for("kayak_paddle") == []  # a category we have no list for


def test_the_stale_subreddits_are_not_listed() -> None:
    every = load_subreddits().every_subreddit()
    assert "SuggestALaptop" in every and "BuyItForLife" in every  # own and shared
    assert not every & {"webcams", "BluetoothSpeakers", "IndianWatchCommunity", "ceilingfan", "CarSeats"}


def _write(tmp_path: Path, data: object) -> Path:
    path = tmp_path / "subs.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _raw() -> dict[str, object]:
    data: dict[str, object] = yaml.safe_load(DEFAULT_SUBREDDITS_PATH.read_text(encoding="utf-8"))
    return data


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["categories"].pop("laptop"), "missing"),
        (lambda d: d["categories"].update({"laptop": {"subreddits": ["r/laptops"]}}), "not a subreddit name"),
        (lambda d: d["categories"].update({"laptop": {"subreddits": ["laptops", "Laptops"]}}), "listed twice"),
        (lambda d: d["categories"].update({"laptop": {"subreddits": []}}), "at least 1"),
        (lambda d: d["categories"].update({"laptop": ["laptops"]}), "valid dictionary"),  # the old file's shape
        (lambda d: d["shared"][0].update({"families": ["gadgets"]}), "not a product family"),
        (lambda d: d["categories"].update({"kayak": {"subreddits": ["Kayaking"], "family": "gadgets"}}), "family"),
        (lambda d: d["categories"]["laptop"].update({"family": "generic"}), "takes its family from"),
        (lambda d: d["categories"]["laptop"].update({"relevance": {"pics": 0.5}}), "not one of its own"),
        (lambda d: d["categories"]["laptop"].update({"relevance": {"laptops": 0.9, "Laptops": 0.5}}), "two relevance"),
        (lambda d: d["categories"]["laptop"].update({"relevance": {"laptops": 1.5}}), "less than or equal to 1"),
        (lambda d: d["categories"]["laptop"].update({"relevance": {"laptops": -0.1}}), "greater than or equal"),
        (lambda d: d["categories"]["laptop"].update({"relevance": {"laptops": float("nan")}}), "finite"),
        # Nothing here can name an address or a way in: only these keys are taken (D-53).
        (lambda d: d["categories"]["laptop"].update({"url": "https://www.reddit.com/r/laptops.json"}), "Extra"),
        (lambda d: d.update({"endpoint": "https://www.reddit.com/.rss"}), "Extra"),
    ],
    ids=[
        "missing-category",
        "bad-name",
        "duplicate",
        "empty",
        "old-shape",
        "unknown-shared-family",
        "unknown-own-family",
        "family-of-a-known-category",
        "relevance-not-its-own",
        "relevance-twice",
        "relevance-above-1",
        "relevance-below-0",
        "relevance-not-a-number",
        "an-address",
        "an-endpoint",
    ],
)
def test_the_loader_refuses_a_bad_list(tmp_path: Path, change: object, message: str) -> None:
    data = _raw()
    change(data)  # type: ignore[operator]
    with pytest.raises(SubredditConfigError, match=message):
        load_subreddits(_write(tmp_path, data))
