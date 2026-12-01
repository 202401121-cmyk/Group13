"""US-51's by-hand inputs (S5-13, D-55): read and checked, every problem named. The files written here are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

from evals import us51_inputs as inputs

KEYS = [c.key for c in inputs.shared_criteria().criteria]


def _write(path: Path, data: Any) -> Path:
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def _pairs(n: int = 12) -> list[dict[str, str]]:
    return [
        {"id": f"p{i:02}", "category": "laptop", "a": f"made-up a {i}", "b": f"made-up b {i}"} for i in range(1, n + 1)
    ]


def _persona(pid: str, level: str = "medium", **levels: str) -> dict[str, Any]:
    return {"id": pid, "priorities": f"a made-up {pid}", "levels": {key: level for key in KEYS} | levels}


def _briefs(n: int = 22) -> list[dict[str, Any]]:
    return [
        {"id": f"b{i:02}", "category": "laptop", "unseen": False, "request": f"made-up {i}"} for i in range(1, n + 1)
    ]


def test_the_teams_files_give_the_measured_entries_and_list_the_rest() -> None:
    found = inputs.read_all()
    assert [p.id for p in found.pairs] == [f"p{i:02}" for i in range(1, 11)]
    assert found.pairs_unused[0] == "p11" and len(found.personas) == 5 and len(found.briefs) == 20
    assert found.briefs_unused[0] == "b21" and found.pairs_written_by and found.shared_brief
    assert all(set(p.weights) == set(KEYS) for p in found.personas)


def test_pairs_are_read_in_file_order_and_checked(tmp_path: Path) -> None:
    pairs, unused, by = inputs.read_pairs(_write(tmp_path / "p.yaml", {"written_by": ["A Writer"], "pairs": _pairs()}))
    assert len(pairs) == 10 and unused == ["p11", "p12"] and by == ["A Writer"]
    assert pairs[0] == inputs.Pair("p01", "laptop", "made-up a 1", "made-up b 1")


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"pairs": _pairs()}, "written_by must name who wrote it"),
        ({"written_by": [], "pairs": _pairs()}, "written_by must name who wrote it"),
        ({"written_by": ["A"], "pairs": "none"}, "pairs must be a list of entries"),
        ({"written_by": ["A"], "pairs": _pairs(9)}, "9 pairs, and the measure uses 10"),
        ({"written_by": ["A"], "pairs": _pairs() + _pairs(1)}, "repeated id p01"),
        ({"written_by": ["A"], "pairs": [{**_pairs(1)[0], "category": "kettle"}, *_pairs()[1:]]}, "category 'kettle'"),
        ({"written_by": ["A"], "pairs": [{**_pairs(1)[0], "b": " "}, *_pairs()[1:]]}, "pair p01 has no b"),
        (["not", "a", "mapping"], "not a YAML mapping"),
    ],
)
def test_a_problem_in_the_pairs_is_named(tmp_path: Path, data: Any, said: str) -> None:
    with pytest.raises(inputs.InputError, match=said):
        inputs.read_pairs(_write(tmp_path / "p.yaml", data))


def test_a_missing_file_is_named(tmp_path: Path) -> None:
    with pytest.raises(inputs.InputError, match=r"none.yaml: not found"):
        inputs.read_pairs(tmp_path / "none.yaml")


def test_personas_give_a_weight_for_every_key_from_their_levels(tmp_path: Path) -> None:
    data = {
        "written_by": ["A"],
        "shared_brief": "a made-up phone brief",
        "personas": [_persona(f"x{i}") for i in range(4)] + [_persona("zero", "not_at_all"), _persona("extra")],
    }
    shared, chosen, unused, _ = inputs.read_personas(_write(tmp_path / "s.yaml", data))
    assert shared == "a made-up phone brief" and unused == ["extra"] and len(chosen) == 5
    assert chosen[0].weights == dict.fromkeys(KEYS, 5.0) and not chosen[0].all_zero
    assert chosen[4].all_zero  # kept, never dropped: the report lists it with the all-zero note
    highs = [_persona(f"y{i}", "high", camera_quality="low") for i in range(5)]
    high = inputs.read_personas(_write(tmp_path / "h.yaml", {**data, "personas": highs}))
    assert high[1][0].weights["camera_quality"] == 2.0 and high[1][0].weights["battery_life"] == 8.0


def test_a_persona_missing_a_key_is_an_error_naming_the_persona_and_the_key(tmp_path: Path) -> None:
    short = _persona("photographer")
    del short["levels"]["battery_life"]
    data = {"written_by": ["A"], "shared_brief": "brief", "personas": [short] + [_persona(f"x{i}") for i in range(4)]}
    with pytest.raises(inputs.InputError, match="persona photographer has no level for battery_life"):
        inputs.read_personas(_write(tmp_path / "s.yaml", data))


@pytest.mark.parametrize(
    ("first", "said"),
    [
        ({"id": "odd", "priorities": "x", "levels": "high"}, "persona odd has no levels"),
        (_persona("odd", storage_size="high"), "storage_size is not a smartphone key"),
        (_persona("odd", camera_quality="very"), "unknown level \\(camera_quality: 'very'\\)"),
        ({**_persona("odd"), "priorities": ""}, "persona odd has no priorities"),
    ],
)
def test_a_problem_in_a_persona_is_named(tmp_path: Path, first: dict[str, Any], said: str) -> None:
    data = {"written_by": ["A"], "shared_brief": "brief", "personas": [first] + [_persona(f"x{i}") for i in range(4)]}
    with pytest.raises(inputs.InputError, match=said):
        inputs.read_personas(_write(tmp_path / "s.yaml", data))


def test_an_empty_shared_brief_is_named(tmp_path: Path) -> None:
    data = {"written_by": ["A"], "shared_brief": "", "personas": [_persona(f"x{i}") for i in range(5)]}
    with pytest.raises(inputs.InputError, match="shared_brief is empty"):
        inputs.read_personas(_write(tmp_path / "s.yaml", data))


def test_briefs_are_read_and_unseen_must_be_true_or_false(tmp_path: Path) -> None:
    briefs, unused, _ = inputs.read_briefs(_write(tmp_path / "t.yaml", {"written_by": ["A"], "briefs": _briefs()}))
    assert len(briefs) == 20 and unused == ["b21", "b22"] and briefs[0].unseen is False
    bad = [{**_briefs(1)[0], "unseen": "yes"}, *_briefs()[1:]]
    with pytest.raises(inputs.InputError, match="brief b01: unseen must be true or false"):
        inputs.read_briefs(_write(tmp_path / "u.yaml", {"written_by": ["A"], "briefs": bad}))


def test_every_persona_is_read_in_file_order_and_the_measure_takes_the_first_five(tmp_path: Path) -> None:
    data = {
        "written_by": ["A", "B"],
        "shared_brief": "  a made-up phone brief  ",
        "personas": [_persona(f"x{i}") for i in range(5)] + [_persona("extra", "high"), _persona("more", "low")],
    }
    path = _write(tmp_path / "s.yaml", data)
    shared, every, by = inputs.read_every_persona(path)
    assert shared == "a made-up phone brief" and by == ["A", "B"]
    assert [p.id for p in every] == ["x0", "x1", "x2", "x3", "x4", "extra", "more"]
    assert every[5].weights == dict.fromkeys(KEYS, 8.0) and every[6].weights == dict.fromkeys(KEYS, 2.0)
    _, judged, unused, _ = inputs.read_personas(path)
    assert judged == every[:5] and unused == ["extra", "more"]


def test_every_persona_is_checked_as_the_judged_ones_are(tmp_path: Path) -> None:
    late = _persona("seventh")
    del late["levels"]["battery_life"]
    data = {"written_by": ["A"], "shared_brief": "brief", "personas": [_persona(f"x{i}") for i in range(6)] + [late]}
    path = _write(tmp_path / "s.yaml", data)
    with pytest.raises(inputs.InputError, match="persona seventh has no level for battery_life"):
        inputs.read_every_persona(path)
    with pytest.raises(inputs.InputError, match="persona seventh"):  # past the first five, and still an error
        inputs.read_personas(path)


def test_the_teams_file_gives_every_persona_with_the_judged_five_first() -> None:
    shared, every, by = inputs.read_every_persona()
    found = inputs.read_all()
    assert shared == found.shared_brief and by == found.personas_written_by
    assert every[:5] == found.personas and [p.id for p in every[5:]] == found.personas_unused


def test_the_shared_brief_leaves_out_keys_no_persona_has_a_level_for_yet() -> None:
    """S6-18 added battery_capacity to the smartphone set after the personas were written: never filled in silently."""
    from app.criteria.fallback import fallback_criteria

    assert "battery_capacity" in {c.key for c in fallback_criteria("smartphone").criteria}
    assert "battery_capacity" in inputs.ADDED_AFTER_MEASURING
    assert "battery_capacity" not in KEYS and len(KEYS) == 8
    _, personas, _ = inputs.read_every_persona()  # the committed file reads, with a level for every key it uses
    assert personas and all(set(p.weights) >= set(KEYS) for p in personas)
