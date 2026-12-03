"""The test index for the requirements specification (DOC-01).

It lists every automated test in the repository, so the traceability tables can point at real tests and the
generator can prove that each one exists. A test is named by its file and its name:

- Python (pytest): `path/test_x.py::test_name`, or `path/test_x.py::TestClass::test_name` for a method.
- TypeScript (Vitest and Playwright): `path/x.test.ts::title`, where title is the string given to `it(...)` or
  `test(...)`, as written (a template string keeps its `${...}` parts).

Run: python docs/submission/tools/gen_01_tests.py [--json OUT] prints the count, or writes the index as JSON.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import stories

# Where the tests live, as the CI jobs run them (backend, ml, the NLI service, the frontend's Vitest and Playwright
# suites, and the elicitation script's own test).
PY_ROOTS = ("backend/tests", "ml/tests", "nli_service/tests", "scripts")
TS_ROOTS = ("frontend/src", "frontend/e2e")
TS_SUFFIXES = (".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")

# it("title", ...), test("title", ...), it.each(...)("title", ...), test.skip("title", ...). The title is a quoted
# string: "...", '...' or `...`, with backslash escapes.
_TS_TEST = re.compile(
    r"""(?<![\w.])(?:it|test)(?:\.(?:only|skip|fixme|concurrent))?(?:\.each\s*\((?:[^()]|\([^()]*\))*\))?"""
    r"""\s*\(\s*(?P<q>["'`])(?P<title>(?:\\.|(?!(?P=q)).)*)(?P=q)""",
    re.DOTALL,
)
_TS_DESCRIBE = re.compile(r"""(?<![\w.])(?:test\.)?describe(?:\.\w+)?\s*\(""")


@dataclass(frozen=True)
class TestCase:
    """One automated test: its file (from the repository root), its name and its first line."""

    file: str
    name: str
    line: int
    kind: str  # "pytest", "vitest" or "playwright"

    @property
    def ref(self) -> str:
        return f"{self.file}::{self.name}"


def _py_tests(path: Path, rel: str) -> list[TestCase]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    out: list[TestCase] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
            out.append(TestCase(rel, node.name, node.lineno, "pytest"))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and item.name.startswith("test"):
                    out.append(TestCase(rel, f"{node.name}::{item.name}", item.lineno, "pytest"))
    return out


def unescape_title(raw: str) -> str:
    """A TypeScript string literal's text: \\" gives ", \\' gives ', \\\\ gives \\ and \\` gives `."""
    return re.sub(r"\\(.)", r"\1", raw)


def _ts_tests(path: Path, rel: str) -> list[TestCase]:
    text = path.read_text(encoding="utf-8")
    kind = "playwright" if rel.startswith("frontend/e2e/") else "vitest"
    out: list[TestCase] = []
    for m in _TS_TEST.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        out.append(TestCase(rel, unescape_title(m.group("title")), line, kind))
    return out


def _files(root: Path, base: str, match: Iterable[str], *, python: bool) -> list[Path]:
    folder = root / base
    if not folder.is_dir():
        return []
    found: list[Path] = []
    for p in sorted(folder.rglob("*")):
        if "node_modules" in p.parts or not p.is_file():
            continue
        name = p.name
        wanted = name.startswith("test_") and name.endswith(".py") if python else name.endswith(tuple(match))
        if wanted:
            found.append(p)
    return found


def build_index(root: Path | None = None) -> list[TestCase]:
    """Every test under the test folders, in path order."""
    base = root if root is not None else stories.repo_root()
    tests: list[TestCase] = []
    for folder in PY_ROOTS:
        for p in _files(base, folder, (), python=True):
            tests.extend(_py_tests(p, p.relative_to(base).as_posix()))
    for folder in TS_ROOTS:
        for p in _files(base, folder, TS_SUFFIXES, python=False):
            tests.extend(_ts_tests(p, p.relative_to(base).as_posix()))
    return tests


def index_by_ref(tests: Sequence[TestCase]) -> dict[str, TestCase]:
    """The index keyed by `file::name`. When two tests share a name, the first is kept (the ref still exists)."""
    out: dict[str, TestCase] = {}
    for t in tests:
        out.setdefault(t.ref, t)
    return out


def describe_count(root: Path | None = None) -> int:
    """How many describe blocks the TypeScript tests open (reported beside the test count)."""
    base = root if root is not None else stories.repo_root()
    total = 0
    for folder in TS_ROOTS:
        for p in _files(base, folder, TS_SUFFIXES, python=False):
            total += len(_TS_DESCRIBE.findall(p.read_text(encoding="utf-8")))
    return total


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", type=Path, help="write the index to this JSON file")
    args = parser.parse_args(argv)
    tests = build_index()
    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump([asdict(t) for t in tests], f, indent=1, ensure_ascii=False)
            f.write("\n")
    kinds: dict[str, int] = {}
    for t in tests:
        kinds[t.kind] = kinds.get(t.kind, 0) + 1
    print(f"{len(tests)} tests: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
