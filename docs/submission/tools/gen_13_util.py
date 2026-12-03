"""Shared helpers for DOC-13's generators (machine learning: model cards, data sheet and evaluation report).

Every DOC-13 number is read from a committed record: the model records in ml/results/, the evaluation records in
backend/evals/results/, the floors in backend/evals/thresholds.yaml, the configuration in backend/config/, and the
tables of ml/MODELS.md and ml/DATA.md where no record holds the number. Nothing is retrained or run again.
"""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

ROOT = stories.repo_root()
OUT = ROOT / "docs" / "submission" / "13-ml" / "generated"

_MD_MARKS = re.compile(r"\*\*|`|\*")


def load(rel: str, root: Path = ROOT) -> Any:
    """Reads a JSON, gzipped JSON or YAML record by its path from the repository root."""
    path = root / rel
    if rel.endswith(".json.gz"):
        return json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
    return gh.read_data(path)


def text(rel: str, root: Path = ROOT) -> str:
    """Reads a text file (Markdown or CSV) by its path from the repository root."""
    return (root / rel).read_text(encoding="utf-8")


def _plain_minus(formatted: str) -> str:
    """format_number writes a minus as LaTeX; DOC-13's cells are escaped text, so it uses the Unicode minus sign."""
    return formatted.replace("\\textminus{}", "−")


def num(value: float, decimals: int) -> str:
    """A number with a fixed count of decimals, formatted as every document formats numbers (plain text)."""
    return _plain_minus(gh.format_number(value, decimals))


def count(value: int) -> str:
    """A whole number, with commas between thousands."""
    return _plain_minus(gh.format_number(value))


def pct(value: float, decimals: int = 1) -> str:
    """A fraction of 1 as a percentage, as plain text (12.3%): the table and value writers escape the sign."""
    return num(value * 100, decimals) + "%"


def interval(bounds: Sequence[float], decimals: int = 3) -> str:
    """A 95% interval as [low, high]."""
    return f"[{num(bounds[0], decimals)}, {num(bounds[1], decimals)}]"


def with_interval(value: float, bounds: Sequence[float] | None, decimals: int = 3) -> str:
    """A value followed by its interval, or the value alone when the record holds no interval."""
    if bounds is None:
        return num(value, decimals)
    return f"{num(value, decimals)} {interval(bounds, decimals)}"


def verdict(met: bool) -> str:
    """The words every DOC-13 table uses for a target."""
    return "met" if met else "not met"


def plain(cell: str) -> str:
    """A Markdown table cell without its bold, italic and code marks."""
    return _MD_MARKS.sub("", cell).strip()


def md_table(markdown: str, anchor: str) -> list[list[str]]:
    """The first Markdown table at or after the first line holding `anchor` (that line may be the table's header): its
    body rows (no header, no rule), each a list of plain cells. Raises ValueError when the anchor or the table is
    missing, so a moved table stops the build."""
    lines = markdown.splitlines()
    start = next((i for i, line in enumerate(lines) if anchor in line), None)
    if start is None:
        raise ValueError(f"no line holds {anchor!r}")
    rows: list[list[str]] = []
    in_table = False
    for line in lines[start:]:
        stripped = line.strip()
        if stripped.startswith("|"):
            in_table = True
            cells = [plain(c) for c in stripped.strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):
                rows.append(cells)
        elif in_table:
            break
    if not rows:
        raise ValueError(f"no table follows {anchor!r}")
    return rows[1:]


def bullets(markdown: str, anchor: str) -> list[str]:
    """The Markdown list right after the first line holding `anchor`, each item as one line of plain text (an
    indented line continues the item before it). Raises ValueError when the anchor or the list is missing."""
    lines = markdown.splitlines()
    start = next((i for i, line in enumerate(lines) if anchor in line), None)
    if start is None:
        raise ValueError(f"no line holds {anchor!r}")
    items: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("- "):
            items.append(plain(line[2:]))
        elif line.startswith("  ") and items:
            items[-1] = f"{items[-1]} {plain(line)}"
        else:
            break
    if not items:
        raise ValueError(f"no list follows {anchor!r}")
    return items


def first_match(pattern: str, haystack: str) -> str:
    """The first match of a regular expression, or ValueError when there is none."""
    found = re.search(pattern, haystack)
    if found is None:
        raise ValueError(f"{pattern!r} not found")
    return found.group(0)


LICENCE_RE = r"CC BY(?:-NC)?(?:-SA)? \d\.\d"


def own_pairs(baseline: Any) -> Any:
    """The pair counts of our own labelled pairs, from the fuzzy baseline's record
    (ml/results/matching_baseline.json)."""
    entry = next(r for r in baseline["results"] if r["dataset"] == "own_pairs")
    return entry["pairs"]


SMALL = r"\small\setlength{\tabcolsep}{3pt}"


def compact(table: str) -> str:
    """A generated table set small, with narrow column gaps, so DOC-13's wide tables fit the page. A floating table
    gets the setting inside its float (a float resets the font); a longtable is wrapped in a group."""
    if r"\begin{longtable}" in table:
        return table.replace(r"\begin{longtable}", "{" + SMALL + "\n" + r"\begin{longtable}", 1).rstrip("\n") + "}\n"
    return table.replace("\\centering\n", "\\centering" + SMALL + "\n", 1)


def write_table(path: Path, headers: Sequence[str], rows: Sequence[Sequence[object]], **kwargs: Any) -> Path:
    """gen_helpers.write_table, set compact (see compact)."""
    return gh.write_text(path, compact(gh.table_tex(headers, rows, **kwargs)))
