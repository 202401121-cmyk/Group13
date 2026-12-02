"""List every line left out of coverage, with its reason, and refuse a marker that gives none (US-32, D-106).

    python -m scripts.coverage_exclusions          # writes docs/testing/coverage-exclusions.md
    python -m scripts.coverage_exclusions --check  # writes nothing; also fails when that file is out of date

The gates are 100% of lines and branches (backend, ml) and 100% of lines (frontend), so a line no input can reach is
marked in the code instead of tested. Only one form of each marker counts, and it must say why:

- Python: the coverage pragma, "no cover" for lines or "no branch" for a branch never taken, followed by
  " - unreachable: <reason>" (backend/pyproject.toml excludes only that form);
- TypeScript: a v8 hint, `next`, `if`, `else` or `start`, written as a block comment and followed by
  " -- unreachable: <reason>". The vitest transform keeps a comment before a statement, a property or a branch of
  `a ? b : c`, but drops one before `a ?? b`; a guard inside such an expression is kept between a reasoned `start` and
  a bare `stop`, which read source lines. A `stop` with no `start` open, or a `start` never stopped, fails.

A marker in any other form (a bare pragma, a v8, c8 or istanbul hint with no reason) fails this script, so nothing is
left out of coverage without a reason anyone can read. The folders scanned are the code the gates measure.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOTS = ("backend/app", "backend/evals", "backend/scripts", "ml/scripts", "frontend/src")
GENERATED = ("frontend/src/types/contracts/", "frontend/src/routeTree.gen.ts")  # git-ignored or generated: not ours
OUTPUT = "docs/testing/coverage-exclusions.md"
PYTHON = frozenset({".py"})
SCRIPT = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})

# The marker words are split so that this file holds no marker of its own.
_PRAGMA = "pr" + "agma"
PY_ANY = re.compile(r"#\s*" + _PRAGMA + r"\s*:?\s*no\s*(?:cover|branch)", re.IGNORECASE)
PY_REASONED = re.compile(r"# " + _PRAGMA + r": no (?P<kind>cover|branch) - unreachable: (?P<reason>\S.*?)\s*$")
TS_ANY = re.compile(r"\b(?:v8|c8|istanbul)\s+" + "ig" + r"nore\b", re.IGNORECASE)
TS_REASONED = re.compile(
    r"/\* v8 " + "ig" + r"nore (?P<kind>next|if|else|start) -- unreachable: (?P<reason>\S.*?)\s*\*/"
)
TS_STOP = re.compile(r"/\* v8 " + "ig" + r"nore stop \*/")
LEFT_OUT = {  # what each marker leaves out, as the list names it
    "cover": "the line",
    "branch": "one branch",
    "next": "the next node",
    "if": "the if branch",
    "else": "the else branch",
    "start": "the lines to the stop",
}


@dataclass(frozen=True, order=True)
class Marker:
    path: str  # from the repository root, with forward slashes
    line: int
    reason: str | None  # None: the marker gives no reason, in the one form that counts
    kind: str = ""  # a key of LEFT_OUT; empty when there is no reason


def markers_in(path: str, text: str) -> list[Marker]:
    """Every marker in one file's text. Python files are read for the pragma, script files for ignore hints."""
    suffix = Path(path).suffix
    if suffix in PYTHON:
        return [
            Marker(path, number, match["reason"], match["kind"]) if match else Marker(path, number, None)
            for number, line in enumerate(text.splitlines(), start=1)
            if PY_ANY.search(line)
            for match in [PY_REASONED.search(line)]
        ]
    if suffix not in SCRIPT:
        return []
    found: list[Marker] = []
    open_start: int | None = None  # the line of a reasoned start not stopped yet
    for number, line in enumerate(text.splitlines(), start=1):
        if not TS_ANY.search(line):
            continue
        if TS_STOP.search(line) and open_start is not None:
            open_start = None  # closes the range: listed at its start, not here
            continue
        match = TS_REASONED.search(line)
        if match is None or open_start is not None:  # no reason, a stray stop, or a start inside a start
            found.append(Marker(path, number, None))
            continue
        found.append(Marker(path, number, match["reason"], match["kind"]))
        if match["kind"] == "start":
            open_start = number
    if open_start is not None:
        found.append(Marker(path, open_start, None))  # never stopped: the rest of the file would be left out
    return found


def source_files(root: Path, roots: Iterable[str] = ROOTS) -> list[Path]:
    files: list[Path] = []
    for folder in roots:
        base = root / folder
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            relative = path.relative_to(root).as_posix()
            if not path.is_file() or path.suffix not in PYTHON | SCRIPT:
                continue
            if "node_modules" in path.parts or "__pycache__" in path.parts:
                continue
            if any(relative == skip or relative.startswith(skip) for skip in GENERATED):
                continue
            files.append(path)
    return sorted(files)


def scan(root: Path, roots: Iterable[str] = ROOTS) -> list[Marker]:
    found: list[Marker] = []
    for path in source_files(root, roots):
        found += markers_in(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
    return sorted(found, key=lambda m: (m.path, m.line))


def _cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|")


def render(markers: Sequence[Marker]) -> str:
    """The Markdown list: one row per marker, sorted by file and line. Deterministic: no dates, no counts of runs."""
    lines = [
        "# Coverage exclusions",
        "",
        "Generated by `python -m scripts.coverage_exclusions` (from backend/). Do not edit it by hand: CI runs it",
        "with `--check` and fails when this file is out of date (US-32, D-106).",
        "",
        "The coverage gates are 100%. A line or branch that no input can reach is kept (a guard is never removed to",
        "reach coverage) and marked in the code with the reason it can't be reached. Each marker is listed here.",
        "",
    ]
    if not markers:
        return "\n".join([*lines, "No line is left out of coverage.", ""])
    lines += ["| File | Line | Left out | Why no input can reach it |", "|---|---|---|---|"]
    lines += [f"| `{m.path}` | {m.line} | {LEFT_OUT[m.kind]} | {_cell(m.reason or '')} |" for m in markers]
    return "\n".join([*lines, ""])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.coverage_exclusions", description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; fail when the list is out of date")
    parser.add_argument("--root", type=Path, default=REPO, help="the repository root (default: this checkout)")
    args = parser.parse_args(argv)
    root: Path = args.root
    markers = scan(root)
    bare = [m for m in markers if m.reason is None]
    if bare:
        print("Coverage markers without a reason (write '- unreachable: <why>' or '-- unreachable: <why>'):")
        print("\n".join(f"- {m.path}:{m.line}" for m in bare))
        return 1
    content = render(markers)
    output = root / OUTPUT
    if args.check:
        current = output.read_text(encoding="utf-8") if output.is_file() else None
        if current != content:
            print(f"{OUTPUT} is out of date. Run 'python -m scripts.coverage_exclusions' and commit it.")
            return 1
        print(f"{OUTPUT} is up to date: {len(markers)} marker(s), each with its reason.")
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    print(f"Wrote {OUTPUT}: {len(markers)} marker(s), each with its reason.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
