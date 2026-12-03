"""The criterion-to-evidence map of DOC-07 (system testing): loading it and checking every entry.

The map, docs/submission/07-system-testing/data/criteria-map.yaml, has one entry per acceptance criterion of every story
in backlog/stories.yaml, in the story's order:

    US-01:
      - n: 1                      # the criterion's number in the story (1 = the first)
        technique: BVA            # one of TECHNIQUES
        input: A request of 1,000 characters, then one of 1,001.
        expected: The first starts the interview; the second is refused with a plain message.
        result: pass              # one of RESULTS
        actual: The tests passed in CI on 8cb6d25.
        record: [docs/reviews/sprint-1-verification.md]   # where the actual result is written down
        evidence:
          - test: backend/tests/unit/intake/test_x.py::test_a_name        # a Python test function
          - test: frontend/src/lib/x.test.ts::the exact title it() gives  # a TypeScript test title
          - eval: backend/evals/results/citation.json                     # an evaluation record
          - doc: docs/modules.md                                          # any other file in the repository
          - ci: "46985233791"                                             # a CI run in source/ci-runs.json
          - pr: 207                                                       # a pull request number

What the check enforces (each failure is one line of text, so a run lists every problem at once):
- every criterion of every story has exactly one entry, numbered 1 to M; no unknown story or number;
- every test, evaluation record, record and document named exists in the repository; a Python test name is a
  `def` in its file and a TypeScript title is in its file word for word; a CI run is in the saved CI record;
- every number in `actual` is written in one of its records (so no result is typed from memory), and every number in
  `input` and `expected` is in the criterion, a test file or a record;
- no unquoted value holds " #", which YAML would read as the start of a comment and cut off;
- the results agree with the release check's verdict for the story (docs/reviews/sprint-6-check.md, section 5):
  "met" means every criterion passes, "partly met (N of M)" means exactly N pass, "cancelled" means all are cancelled.

Run: python docs/submission/tools/gen_07_map.py [MAP ...]   (default: the committed map; exit 1 on any problem)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

DOC = "docs/submission/07-system-testing"
MAP_PATH = f"{DOC}/data/criteria-map.yaml"
CI_PATH = f"{DOC}/source/ci-runs.json"

TECHNIQUES = {
    "EP": "Equivalence partitioning",
    "BVA": "Boundary value analysis",
    "DT": "Decision table",
    "ST": "State transition",
    "SC": "Scenario (use case)",
    "MS": "Measurement against a target",
    "IN": "Inspection",
}
RESULTS = ("pass", "fail", "blocked", "unclear", "cancelled")
EVIDENCE_KINDS = ("test", "eval", "doc", "ci", "pr")

# IDs and names hold digits that are not measured numbers: story, requirement, decision, failure and test-case IDs,
# pull request numbers, sprints, paths and code names.
_ID_RE = re.compile(
    r"\b(?:US|FR|NFR|DR|UC|TC|D|P|S\d|F|B|R|L|C|E|S)-?[A-Z]?\d+[a-z]?(?:-[A-Z]?\d+)*\b|#\d+|\b[Ss]print[ -]\d+\b"
    r"|\b[\w./-]*[A-Za-z_][\w./-]*\.(?:py|ts|tsx|json|yaml|yml|md|txt|csv|png)\b"
    r"|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b|\b\d{8,}\b"
)
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_CUT_RE = re.compile(r"^\s*(?:- )?[\w-]+: +(?![\s\"'\[{|>#]).*\s#")


def _norm(token: str) -> str:
    """1,000 and 1000 are the same number, and so are 66990.0 and 66990; 0.50 and 0.5 are compared as written."""
    return re.sub(r"\.0+$", "", token.replace(",", ""))


def numbers_in(text: str) -> set[str]:
    """The numbers written in a text, with IDs, pull request numbers and paths taken out first."""
    return {_norm(m.group(0)) for m in _NUMBER_RE.finditer(_ID_RE.sub(" ", text))}


@cache
def _file_numbers(path: str) -> frozenset[str]:
    p = Path(path)
    if not p.is_file():
        return frozenset()
    text = p.read_text(encoding="utf-8", errors="replace")
    digits = {_norm(m.group(0)) for m in _NUMBER_RE.finditer(text)}
    # A file can write 1_000 (Python) or 1e3; take 1_000 as 1000.
    digits |= {m.group(0).replace("_", "") for m in re.finditer(r"\d+(?:_\d+)+", text)}
    return frozenset(digits)


@cache
def _file_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


@dataclass(frozen=True)
class Evidence:
    kind: str
    value: str

    @property
    def path(self) -> str | None:
        """The repository path this evidence names, if any (a test's file, an evaluation record, a document)."""
        if self.kind == "test":
            return self.value.split("::", 1)[0]
        if self.kind in ("eval", "doc"):
            return self.value
        return None

    @property
    def name(self) -> str | None:
        """A test's name: the Python function or the TypeScript title."""
        if self.kind == "test" and "::" in self.value:
            return self.value.split("::", 1)[1]
        return None


@dataclass(frozen=True)
class Entry:
    story: str
    n: int
    technique: str
    input: str
    expected: str
    result: str
    actual: str
    record: tuple[str, ...]
    evidence: tuple[Evidence, ...]
    note: str = ""

    @property
    def key(self) -> str:
        return f"{self.story} criterion {self.n}"


def _evidence(raw: Any) -> Evidence:
    if not isinstance(raw, dict) or len(raw) != 1:
        raise ValueError(f"evidence item {raw!r} must be one 'kind: value' pair")
    ((kind, value),) = raw.items()
    return Evidence(str(kind), str(value))


def parse(data: Any) -> list[Entry]:
    """The map's entries, in the file's order. Raises ValueError when the shape is wrong (not a mapping of lists)."""
    if not isinstance(data, dict):
        raise ValueError("the map must be a mapping of story IDs to lists of entries")
    out: list[Entry] = []
    for story, items in data.items():
        if not isinstance(items, list):
            raise ValueError(f"{story}: the entries must be a list")
        for raw in items:
            out.append(
                Entry(
                    story=str(story),
                    n=int(raw["n"]),
                    technique=str(raw["technique"]),
                    input=str(raw["input"]).strip(),
                    expected=str(raw["expected"]).strip(),
                    result=str(raw["result"]),
                    actual=str(raw["actual"]).strip(),
                    record=tuple(str(r) for r in raw.get("record") or []),
                    evidence=tuple(_evidence(e) for e in raw.get("evidence") or []),
                    note=str(raw.get("note") or "").strip(),
                )
            )
    return out


def cut_lines(text: str) -> list[int]:
    """The numbers of the lines whose unquoted value holds " #": YAML reads the rest of such a line as a comment, so
    "came with #169" would silently become "came with"."""
    return [i for i, line in enumerate(text.split(chr(10)), start=1) if _CUT_RE.match(line)]


def load(paths: Iterable[str | Path]) -> list[Entry]:
    """Every entry of one or more map files, in order. Raises ValueError when YAML would cut a value short."""
    entries: list[Entry] = []
    for p in paths:
        cut = cut_lines(Path(p).read_text(encoding="utf-8"))
        if cut:
            raise ValueError(f"{p}: put quotes round the value on line(s) {cut}: YAML cuts it at ' #'")
        entries += parse(gh.read_data(p))
    return entries


def ci_runs(root: Path) -> dict[str, Any]:
    """The saved CI record: run ID to its details. Empty when the file is missing."""
    p = root / CI_PATH
    if not p.is_file():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {str(r["databaseId"]): r for r in data["runs"]}


def _python_test_exists(text: str, name: str) -> bool:
    func = name.split("::")[-1]
    return re.search(rf"^\s*(?:async\s+)?def\s+{re.escape(func)}\s*\(", text, re.MULTILINE) is not None


def _ts_test_exists(text: str, title: str) -> bool:
    return any(q + title + q in text for q in ('"', "'", "`"))


def check_evidence(ev: Evidence, root: Path, runs: dict[str, Any]) -> str | None:
    """None when the evidence exists, else what is wrong."""
    if ev.kind not in EVIDENCE_KINDS:
        return f"unknown evidence kind {ev.kind!r}"
    if ev.kind == "ci":
        return None if ev.value in runs else f"CI run {ev.value} is not in {CI_PATH}"
    if ev.kind == "pr":
        return None if ev.value.isdigit() else f"pull request {ev.value!r} is not a number"
    path = ev.path or ""
    file = root / path
    if not file.exists():
        return f"{path} does not exist"
    if ev.kind != "test":
        return None
    name = ev.name
    if name is None:
        return f"test {ev.value!r} has no '::name'"
    text = _file_text(str(file))
    found = _python_test_exists(text, name) if path.endswith(".py") else _ts_test_exists(text, name)
    return None if found else f"{path} has no test {name!r}"


def _number_problems(entry: Entry, criterion: str, root: Path) -> list[str]:
    problems: list[str] = []
    records = [str(root / r) for r in entry.record]
    record_numbers: set[str] = set()
    for r in records:
        record_numbers |= _file_numbers(r)
    for n in sorted(numbers_in(entry.actual) - record_numbers):
        problems.append(f"{entry.key}: the number {n} in 'actual' is in none of its records")
    allowed = set(record_numbers) | numbers_in(criterion) | numbers_in(entry.note)
    for ev in entry.evidence:
        if ev.path is not None:
            allowed |= _file_numbers(str(root / ev.path))
    for field in ("input", "expected"):
        for n in sorted(numbers_in(getattr(entry, field)) - allowed):
            problems.append(
                f"{entry.key}: the number {n} in '{field}' is in neither the criterion, a test nor a record"
            )
    return problems


def expected_passes(status: str | None, total: int) -> int | None:
    """How many criteria the release check's status says pass: all for met, N for partly met (N of M), 0 for not
    met or cancelled. None when the status is missing or not understood."""
    if status is None:
        return None
    m = re.match(r"partly met \((\d+) of (\d+)\)", status)
    if m:
        return int(m.group(1)) if int(m.group(2)) == total else None
    if status.startswith("met"):
        return total
    if status in ("not met", "cancelled"):
        return 0
    return None


def validate(
    entries: Sequence[Entry],
    backlog: stories.Backlog,
    root: Path,
    *,
    complete: bool = True,
) -> list[str]:
    """Every problem with the map, as one line each. `complete` False checks only the stories the map holds."""
    problems: list[str] = []
    runs = ci_runs(root)
    by_story: dict[str, list[Entry]] = {}
    for e in entries:
        by_story.setdefault(e.story, []).append(e)
    known = set(backlog.ids())
    for sid in by_story:
        if sid not in known:
            problems.append(f"{sid} is not a story in {stories.STORIES_PATH}")
    for story in backlog:
        items = by_story.get(story.id)
        if items is None:
            if complete:
                problems.append(f"{story.id} has no entries")
            continue
        numbers = [e.n for e in items]
        wanted = list(range(1, len(story.criteria) + 1))
        if numbers != wanted:
            problems.append(f"{story.id}: entries are numbered {numbers}, not {wanted}")
        for e in items:
            if not 1 <= e.n <= len(story.criteria):
                continue
            criterion = story.criteria[e.n - 1]
            if e.technique not in TECHNIQUES:
                problems.append(f"{e.key}: unknown technique {e.technique!r}")
            if e.result not in RESULTS:
                problems.append(f"{e.key}: unknown result {e.result!r}")
            for field in ("input", "expected", "actual"):
                if not getattr(e, field):
                    problems.append(f"{e.key}: '{field}' is empty")
            if not e.evidence:
                problems.append(f"{e.key}: no evidence")
            if not e.record:
                problems.append(f"{e.key}: no record")
            if CI_PATH in e.record and not any(ev.kind == "ci" for ev in e.evidence):
                problems.append(f"{e.key}: the CI record is a record, but no CI run is in the evidence")
            for r in e.record:
                if not (root / r).is_file():
                    problems.append(f"{e.key}: record {r} does not exist")
            for ev in e.evidence:
                miss = check_evidence(ev, root, runs)
                if miss:
                    problems.append(f"{e.key}: {miss}")
            problems += _number_problems(e, criterion, root)
        passes = sum(1 for e in items if e.result == "pass")
        want = expected_passes(story.status, len(story.criteria))
        if want is None:
            problems.append(f"{story.id}: the release check's status {story.status!r} is not understood")
        elif passes != want:
            problems.append(f"{story.id}: {passes} criteria pass, but the release check says {story.status!r}")
        if story.status == "cancelled" and any(e.result != "cancelled" for e in items):
            problems.append(f"{story.id}: a cancelled story's criteria are all 'cancelled'")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("maps", nargs="*", help="map files (default: the committed map)")
    args = parser.parse_args(argv)
    root = stories.repo_root()
    paths = args.maps or [str(root / MAP_PATH)]
    problems = validate(load(paths), stories.load(), root, complete=not args.maps)
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
