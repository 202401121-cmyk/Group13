"""US-51's inputs, written by people (D-55, by-hand job 3): evals/briefs/ paraphrases.yaml, personas.yaml, twenty.yaml.

Each file is checked as it is read, and every problem is named: a missing file, an empty written_by, a repeated id, a
category not in the list, a persona with no level for one of the smartphone keys (Om, 27 Nov 2026: an error naming the
persona and the key, never a silent "medium"), or fewer entries than a measure uses.

The team wrote more than the counts the targets are judged on (Om, 27 Nov 2026). The measures use the first entries in
file order: pairs p01 to p10 (PAIRS_USED), the first five personas (PERSONAS_USED) and briefs b01 to b20 (BRIEFS_USED).
The rest stay in the files, kept for Sprint 6's final study, and the report lists them as written but not run.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs

from app.contracts import ROUGH_LEVEL_WEIGHTS, CriteriaInput, CriteriaSet
from app.criteria.fallback import fallback_set

from .interview_sim import ADDED_AFTER_MEASURING
from .run_baselines import BACKEND

BRIEFS_DIR = BACKEND / "evals" / "briefs"
PARAPHRASES = BRIEFS_DIR / "paraphrases.yaml"
PERSONAS = BRIEFS_DIR / "personas.yaml"
TWENTY = BRIEFS_DIR / "twenty.yaml"
PAIRS_USED = 10
PERSONAS_USED = 5
BRIEFS_USED = 20
PAIR_CATEGORIES = ("smartphone", "air_fryer", "laptop", "smartwatch", "earbuds", "headphones")
SHARED_CATEGORY = (
    "smartphone"  # the personas' shared brief uses this fixed criteria set (config/criteria_fallback.yaml)
)
NOT_AT_ALL = "not_at_all"
LEVEL_WEIGHTS: dict[str, float] = {level.value: weight for level, weight in ROUGH_LEVEL_WEIGHTS.items()} | {
    NOT_AT_ALL: 0.0
}  # the interview's own buttons (US-08), and 0


class InputError(ValueError):
    """A by-hand file can't be used as it is. The message names the file and what is wrong."""


@dataclass(frozen=True)
class Pair:
    id: str
    category: str
    a: str
    b: str


@dataclass(frozen=True)
class Persona:
    id: str
    priorities: str
    weights: dict[str, float]  # every smartphone key, from its level

    @property
    def all_zero(self) -> bool:
        return all(weight == 0 for weight in self.weights.values())


@dataclass(frozen=True)
class Brief:
    id: str
    category: str
    unseen: bool
    request: str


@dataclass(frozen=True)
class Inputs:
    pairs: list[Pair]  # the ones measured
    pairs_unused: list[str]
    pairs_written_by: list[str]
    shared_brief: str
    personas: list[Persona]
    personas_unused: list[str]
    personas_written_by: list[str]
    briefs: list[Brief]
    briefs_unused: list[str]
    briefs_written_by: list[str]


def shared_criteria() -> CriteriaSet:
    """The shared brief's fixed criteria: the smartphone set in config/criteria_fallback.yaml, as the personas were
    written for it (27 Nov 2026). A key the set gained since (S6-18's battery_capacity, ADDED_AFTER_MEASURING) has no
    persona's level, and a level is never filled in silently, so it stays out until the personas' authors give one."""
    full = fallback_set(CriteriaInput(category=SHARED_CATEGORY, category_label="Smartphone"))
    kept = [c.model_dump() for c in full.criteria if c.key not in ADDED_AFTER_MEASURING]
    return CriteriaSet.model_validate({**full.model_dump(), "criteria": kept})


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise InputError(f"{path.name}: not found")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise InputError(f"{path.name}: not a YAML mapping")
    written = data.get("written_by")
    if not isinstance(written, list) or not written or not all(isinstance(n, str) and n.strip() for n in written):
        raise InputError(f"{path.name}: written_by must name who wrote it")
    return data


def _text(path: Path, where: str, entry: Mapping[str, Any], key: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{path.name}: {where} has no {key}")
    return value.strip()


def _entries(path: Path, data: Mapping[str, Any], key: str, used: int) -> list[Mapping[str, Any]]:
    entries = data.get(key)
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise InputError(f"{path.name}: {key} must be a list of entries")
    if len(entries) < used:
        raise InputError(f"{path.name}: {len(entries)} {key}, and the measure uses {used}")
    ids = [str(e.get("id", "")) for e in entries]
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise InputError(f"{path.name}: repeated id {', '.join(repeated)}")
    return list(entries)


def read_pairs(path: Path = PARAPHRASES) -> tuple[list[Pair], list[str], list[str]]:
    """The measured pairs, the ids of the rest, and who wrote them."""
    data = _read(path)
    pairs: list[Pair] = []
    for at, entry in enumerate(_entries(path, data, "pairs", PAIRS_USED)):
        where = f"pair {entry.get('id') or at + 1}"
        category = _text(path, where, entry, "category")
        if category not in PAIR_CATEGORIES:
            raise InputError(f"{path.name}: {where}: category {category!r} is not one of {', '.join(PAIR_CATEGORIES)}")
        pairs.append(
            Pair(
                _text(path, where, entry, "id"),
                category,
                _text(path, where, entry, "a"),
                _text(path, where, entry, "b"),
            )
        )
    return pairs[:PAIRS_USED], [p.id for p in pairs[PAIRS_USED:]], list(data["written_by"])


def read_personas(
    path: Path = PERSONAS, keys: Sequence[str] | None = None
) -> tuple[str, list[Persona], list[str], list[str]]:
    """The shared brief, the measured personas, the ids of the rest, and who wrote them. Every persona gives a level
    for every key; a missing one is an error naming the persona and the key."""
    shared, personas, written_by = read_every_persona(path, keys)
    return shared, personas[:PERSONAS_USED], [p.id for p in personas[PERSONAS_USED:]], written_by


def read_every_persona(
    path: Path = PERSONAS, keys: Sequence[str] | None = None
) -> tuple[str, list[Persona], list[str]]:
    """The shared brief, every persona in file order, checked as read_personas checks them, and who wrote them. S6-11
    reports the picks of all of them; the measure is judged on the first PERSONAS_USED only."""
    data = _read(path)
    shared = data.get("shared_brief")
    if not isinstance(shared, str) or not shared.strip():
        raise InputError(f"{path.name}: shared_brief is empty")
    wanted = list(keys) if keys is not None else [c.key for c in shared_criteria().criteria]
    personas: list[Persona] = []
    for at, entry in enumerate(_entries(path, data, "personas", PERSONAS_USED)):
        where = f"persona {entry.get('id') or at + 1}"
        levels = entry.get("levels")
        if not isinstance(levels, dict):
            raise InputError(f"{path.name}: {where} has no levels")
        missing = [key for key in wanted if key not in levels]
        if missing:
            raise InputError(f"{path.name}: {where} has no level for {', '.join(missing)}")
        unknown = sorted(str(key) for key in levels if key not in wanted)
        if unknown:
            raise InputError(f"{path.name}: {where}: {', '.join(unknown)} is not a smartphone key")
        bad = sorted(f"{key}: {levels[key]!r}" for key in wanted if levels[key] not in LEVEL_WEIGHTS)
        if bad:
            raise InputError(f"{path.name}: {where}: unknown level ({'; '.join(bad)}), use {', '.join(LEVEL_WEIGHTS)}")
        weights = {key: LEVEL_WEIGHTS[levels[key]] for key in wanted}
        personas.append(Persona(_text(path, where, entry, "id"), _text(path, where, entry, "priorities"), weights))
    return shared.strip(), personas, list(data["written_by"])


def read_briefs(path: Path = TWENTY) -> tuple[list[Brief], list[str], list[str]]:
    """The 20 briefs used, the ids of the rest, and who wrote them."""
    data = _read(path)
    briefs: list[Brief] = []
    for at, entry in enumerate(_entries(path, data, "briefs", BRIEFS_USED)):
        where = f"brief {entry.get('id') or at + 1}"
        unseen = entry.get("unseen")
        if not isinstance(unseen, bool):
            raise InputError(f"{path.name}: {where}: unseen must be true or false")
        briefs.append(
            Brief(
                _text(path, where, entry, "id"),
                _text(path, where, entry, "category"),
                unseen,
                _text(path, where, entry, "request"),
            )
        )
    return briefs[:BRIEFS_USED], [b.id for b in briefs[BRIEFS_USED:]], list(data["written_by"])


def read_all(paraphrases: Path = PARAPHRASES, personas: Path = PERSONAS, twenty: Path = TWENTY) -> Inputs:
    pairs, pairs_unused, pairs_by = read_pairs(paraphrases)
    shared, chosen, personas_unused, personas_by = read_personas(personas)
    briefs, briefs_unused, briefs_by = read_briefs(twenty)
    return Inputs(
        pairs, pairs_unused, pairs_by, shared, chosen, personas_unused, personas_by, briefs, briefs_unused, briefs_by
    )
