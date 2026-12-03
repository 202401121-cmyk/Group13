"""DOC-06's generator: every table, listing and number of the unit testing document.

Sources (all in the repository, or saved under docs/submission/06-unit-testing/source/):
- source/ci-46985233791.txt: the steps of CI run 46985233791 (commit 8cb6d25) the document uses, from `gh run view
  --log`, and the merge browser test of run 46985233743;
- source/collect-*.txt: `pytest --collect-only` per file, for the backend (all tests and each marker), ml and the
  citation service; source/playwright-*.txt: `playwright test --list` for each browser suite;
- source/static-backend.json, source/static-ml.json: statements and branches per file (gen_06_snapshot.py);
- source/nli-windows.txt: the citation service's coverage on Windows;
- docs/testing/coverage-exclusions.md, backend/pyproject.toml, backend/scripts/check_coverage.py,
  frontend/vitest.config.ts, frontend/package-lock.json, nli_service/pyproject.toml, .github/workflows/ci.yml,
  backend/tests/golden/, README.md, docs/setup.md, docs/database.md, and the code the listings quote.

Run: python docs/submission/tools/gen_06_unit_testing.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import gen_helpers as gh
import stories

GENERATOR = "gen_06_unit_testing.py"
ROOT = stories.repo_root()
DOC = "docs/submission/06-unit-testing"
SRC = f"{DOC}/source"
DEFAULT_OUT = ROOT / DOC / "generated"

CI_RUN = "46985233791"
E2E_RUN = "46985233743"
CI_FILE = f"{SRC}/ci-{CI_RUN}.txt"
STATIC_BACKEND = f"{SRC}/static-backend.json"
STATIC_ML = f"{SRC}/static-ml.json"
NLI_WINDOWS = f"{SRC}/nli-windows.txt"
EXCLUSIONS = "docs/testing/coverage-exclusions.md"
CHECK_COVERAGE = "backend/scripts/check_coverage.py"
BACKEND_TOML = "backend/pyproject.toml"
NLI_TOML = "nli_service/pyproject.toml"
VITEST_CONFIG = "frontend/vitest.config.ts"
LOCKFILE = "frontend/package-lock.json"
CI_YML = ".github/workflows/ci.yml"
GOLDEN = "backend/tests/golden"

COLLECT = {name: f"{SRC}/collect-backend-{name}.txt" for name in ("all", "ci", "timing", "db", "slow", "live")}
SLOW_TIMING = f"{SRC}/collect-backend-slow-timing.txt"  # collected with -m "slow and timing"
COLLECT_ML = f"{SRC}/collect-ml.txt"
COLLECT_NLI = f"{SRC}/collect-nli.txt"
PLAYWRIGHT = {name: f"{SRC}/playwright-{name}.txt" for name in ("mock", "merge", "live")}

# The backend's test layers: the folders of backend/tests, in the order the document explains them.
BACKEND_LAYERS = (
    ("Unit", "unit", "Each function and class on its own, with fakes for providers, clock and stores"),
    ("Contract", "contract", "Every stage's input and output keeps the shared, frozen contract models"),
    ("Golden", "golden", "Saved broken model output gives the right shape or a clean fallback"),
    ("Fault", "faults", "Each fallback: a stage that fails or times out still lets the search finish"),
    ("Integration", "integration", "Tables, row security and limits on a real Postgres; module boundaries"),
    ("Worst case", "worst_case", "One test per row of the worst-case table, on a fake stack"),
    ("Live", "live", "Real outside services, run by hand only"),
)

STORY_IDS = ("US-32", "US-48", "US-50")


class SourceError(ValueError):
    """A source file is not in the form this generator reads."""


def need(condition: bool, message: str) -> None:
    if not condition:
        raise SourceError(message)


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


# ---------------------------------------------------------------- parsing the saved sources


def parse_collect(text: str) -> dict[str, int]:
    """`pytest --collect-only -qq` output: one `path: count` line per test file."""
    found = {m[1]: int(m[2]) for m in re.finditer(r"^(\S+\.py): (\d+)$", text, re.MULTILINE)}
    need(bool(found), "no 'file: count' lines in the collect output")
    return found


def ci_sections(text: str) -> dict[str, list[str]]:
    """The saved CI excerpt, split at its '=== job | step' headers."""
    sections: dict[str, list[str]] = {}
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("=== "):
            current = sections.setdefault(line[4:], [])
        else:
            current.append(line)
    return sections


def section(sections: dict[str, list[str]], start: str) -> list[str]:
    matches = [lines for title, lines in sections.items() if title.startswith(start)]
    need(len(matches) == 1, f"expected one CI section starting {start!r}, found {len(matches)}")
    return matches[0]


def header(sections: dict[str, list[str]], start: str) -> str:
    matches = [title for title in sections if title.startswith(start)]
    need(len(matches) == 1, f"expected one CI header starting {start!r}, found {len(matches)}")
    return matches[0]


def progress(lines: Iterable[str]) -> Counter[str]:
    """pytest's -q progress marks: '.' passed, 's' skipped, 'F' failed, 'E' error, 'x' and 'X' expected failures."""
    marks: Counter[str] = Counter()
    for line in lines:
        m = re.match(r"^([.sFExX]+)(\s+\[\s*\d+%\])?$", line.strip())
        if m:
            marks.update(m[1])
    return marks


def coverage_total(lines: Iterable[str]) -> tuple[int, int, int, int]:
    """coverage.py's TOTAL row: statements, missed, branches, partial branches."""
    for line in lines:
        m = re.match(r"^TOTAL\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+\d+%", line)
        if m:
            return int(m[1]), int(m[2]), int(m[3]), int(m[4])
    raise SourceError("no TOTAL row in the coverage report")


def coverage_rows(lines: Iterable[str]) -> dict[str, tuple[int, int, int, int, str]]:
    """coverage.py's per-file rows: statements, missed, branches, partial branches, cover."""
    rows: dict[str, tuple[int, int, int, int, str]] = {}
    for line in lines:
        m = re.match(r"^(\S+\.py)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+%)", line)
        if m:
            rows[m[1]] = (int(m[2]), int(m[3]), int(m[4]), int(m[5]), m[6])
    need(bool(rows), "no per-file rows in the coverage report")
    return rows


def gate_rows(lines: Iterable[str]) -> dict[str, tuple[int, int, int]]:
    """scripts/check_coverage.py's lines: module, statements run, statements, gate."""
    rows = {
        m[1]: (int(m[2]), int(m[3]), int(m[4]))
        for line in lines
        for m in [re.match(r"^(\S+)\s+[\d.]+%\s+\((\d+) of (\d+) statements, gate (\d+)%\)$", line)]
        if m
    }
    need(bool(rows), "no module lines in the coverage gates' output")
    return rows


def installed(lines: Iterable[str]) -> dict[str, str]:
    """pip's 'Successfully installed a-1.0 b-2.0' line, as {package: version}."""
    for line in lines:
        if line.startswith("Successfully installed "):
            return {name: version for name, _, version in (item.rpartition("-") for item in line.split()[2:])}
    raise SourceError("no 'Successfully installed' line")


@dataclass(frozen=True)
class VitestRun:
    files: dict[str, int]  # test file: tests
    file_total: int
    test_total: int
    coverage: list[tuple[str, int, list[str]]]  # (name as printed, indent, the four percentages)


def parse_vitest(lines: Sequence[str]) -> VitestRun:
    files: dict[str, int] = {}
    file_total = test_total = -1
    table: list[tuple[str, int, list[str]]] = []
    for line in lines:
        m = re.match(r"^ [✓] (src/\S+) \((\d+) tests?\)", line)
        if m:
            files[m[1]] = int(m[2])
        m = re.match(r"^\s*Test Files\s+(\d+) passed \((\d+)\)", line)
        if m:
            file_total = int(m[2])
        m = re.match(r"^\s*Tests\s+(\d+) passed \((\d+)\)", line)
        if m:
            test_total = int(m[2])
        cells = [c.rstrip() for c in line.split("|")]
        if len(cells) == 6 and re.match(r"^[\d.]+$", cells[1].strip()):
            name = cells[0]
            table.append((name.strip(), len(name) - len(name.lstrip()), [c.strip() for c in cells[1:5]]))
    need(file_total == len(files) and test_total == sum(files.values()), "Vitest's totals don't match its files")
    need(bool(table), "no coverage table in the Vitest output")
    return VitestRun(files, file_total, test_total, table)


def resolve_folder(printed: str, folders: Iterable[str]) -> str:
    """Vitest cuts long names to '...tail': the one folder under frontend/ that ends with that tail."""
    if not printed.startswith("..."):
        return printed
    tail = printed[3:]
    matches = [f for f in folders if f.endswith(tail)]
    need(len(matches) == 1, f"{printed!r} matches {len(matches)} folders")
    return matches[0]


def playwright_list(text: str, leave_out: tuple[str, ...] = ()) -> tuple[int, int]:
    """`playwright test --list`: (tests, files), leaving out the spec folders named (they skip themselves there)."""
    specs = re.findall(r"^  \[[\w-]+\] › (\S+?\.spec\.ts):\d+:\d+ › ", text, re.MULTILINE)
    total = re.search(r"Total: (\d+) tests? in (\d+) files?", text)
    need(total is not None and int(total[1]) == len(specs), "the Playwright list's lines don't match its total")
    kept = [s for s in specs if not s.startswith(leave_out)]
    return len(kept), len(set(kept))


@dataclass(frozen=True)
class Exclusion:
    path: str
    line: int
    left_out: str
    reason: str


def parse_exclusions(text: str) -> list[Exclusion]:
    rows = [
        Exclusion(m[1], int(m[2]), m[3].strip(), m[4].strip().replace("\\|", "|"))
        for m in re.finditer(r"^\| `([^`]+)` \| (\d+) \| ([^|]+) \| (.+) \|$", text, re.MULTILINE)
    ]
    need(bool(rows), "no rows in the exclusions table")
    return rows


def area(path: str) -> str:
    for prefix, name in (("backend/", "Backend"), ("frontend/", "Frontend"), ("ml/", "ML")):
        if path.startswith(prefix):
            return name
    raise SourceError(f"{path}: not in backend/, frontend/ or ml/")


def backend_module(path: str) -> str:
    """The module a file counts under, as scripts/check_coverage.py groups them: app/llm, app/pipeline.py, evals."""
    parts = path.split("/")
    return "/".join(parts[:2]) if parts[0] == "app" else parts[0]


def core_modules(text: str) -> list[str]:
    block = re.search(r"CORE_MODULES = \((.*?)\n\)", text, re.DOTALL)
    need(block is not None, "no CORE_MODULES in check_coverage.py")
    assert block is not None
    return re.findall(r'"([^"]+)"', block[1])


def setting(pattern: str, text: str, what: str) -> str:
    m = re.search(pattern, text)
    need(m is not None, f"no {what}")
    assert m is not None
    return m[1]


# ---------------------------------------------------------------- listings


@dataclass(frozen=True)
class Excerpt:
    name: str
    path: str
    start: str  # text on the first line (its first match)
    end: str  # text on the last line (its first match at or after the start); "" for the file's last line
    caption: str
    language: str = ""
    back: int = 0  # lines before the start line to include too


EXCERPTS = (
    Excerpt(
        "breaker-code",
        "backend/app/db/breaker.py",
        "    def allow(self) -> bool:",
        "",
        "The circuit breaker's decisions: a closed breaker, an open one, the one trial call, and the two ways to open.",
        "Python",
    ),
    Excerpt(
        "breaker-test",
        "backend/tests/unit/db/test_breaker.py",
        "class FakeClock:",
        "    clock.now += 1.0\n    assert breaker.allow() is True",
        "The breaker's tests, on a fake clock: opening, resetting, the trial call and a failed trial.",
        "Python",
    ),
    Excerpt(
        "cap-code",
        "backend/app/research/capping.py",
        "def cap_text(text: str, max_tokens: int) -> str:",
        "    return words[0] if len(words) == 2 else piece",
        "Cutting a page to its token cap: each way out is one path.",
        "Python",
    ),
    Excerpt(
        "cap-test",
        "backend/tests/unit/research/test_cleaning.py",
        "def test_a_page_over_the_cap_is_cut_at_a_paragraph_boundary() -> None:",
        "    assert set(capped) == {RUPEE}\n    assert estimate_tokens(capped) <= 100",
        "Tests for the cut paths: at a paragraph, a sentence, a word, and inside one long word.",
        "Python",
    ),
    Excerpt(
        "stage-code",
        "backend/app/pipeline.py",
        "    error: Exception",
        "    return output, _report(stage.name, status, start, reason)",
        "How a stage's error or time-out reaches its fallback.",
        "Python",
    ),
    Excerpt(
        "stage-test",
        "backend/tests/faults/intake/test_intake_fallback.py",
        "class _CrashingLLM:",
        "    assert intent.budget is not None",
        "A fault test: intake's model call crashes, and the keyword rules answer.",
        "Python",
    ),
    Excerpt(
        "retry-code",
        "backend/app/llm/client.py",
        "def should_retry(outcome: AttemptOutcome, retries_done: int) -> bool:",
        "    return outcome ==",
        "Which failed attempts are tried again on the same model.",
        "Python",
    ),
    Excerpt(
        "retry-cond",
        "backend/tests/unit/llm/test_client.py",
        '    assert should_retry("invalid_output", 0)',
        '    assert not should_retry("rate_limited", 0)',
        "Both parts of the retry condition, each made false on its own.",
        "Python",
    ),
    Excerpt(
        "fake-adapter",
        "backend/tests/fakes/llm.py",
        "    def call(",
        "        return RawCompletion(",
        "The fake provider: scripted replies or failures, with every call recorded.",
        "Python",
    ),
    Excerpt(
        "retry-test",
        "backend/tests/unit/llm/test_client.py",
        '        (RateLimited, "rate_limited", 1),',
        '    assert _records(client) == [*[(Provider.GROQ, outcome, "as_is")] * sent',
        "Each kind of provider failure, on fake providers.",
        "Python",
        back=3,
    ),
    Excerpt(
        "exclude-config",
        "backend/pyproject.toml",
        "exclude_lines = [",
        "partial_branches = [",
        "What coverage.py may leave out in the backend: reasoned markers and four kinds of line that never run.",
    ),
    Excerpt(
        "golden-raw",
        "backend/tests/golden/intake/cases/cut-off.raw",
        "",
        "",
        "A golden case: a model answer cut off in the middle (the whole file).",
    ),
    Excerpt(
        "golden-expected",
        "backend/tests/golden/intake/cases/cut-off.expected.json",
        "",
        "",
        "What must come of it: the keyword rules' answer (the whole file).",
    ),
    Excerpt(
        "golden-test",
        "backend/tests/golden/test_golden_cases.py",
        '@pytest.mark.parametrize("case"',
        "",
        "The one test that runs every golden case through its parser.",
        "Python",
    ),
    Excerpt(
        "wait-code",
        "frontend/src/lib/results/searchWait.ts",
        "export function holdSearches(",
        "  tick();\n}",
        "How long the browser holds the search buttons after the backend says to wait.",
    ),
    Excerpt(
        "wait-test",
        "frontend/src/test/search-wait.test.tsx",
        'describe("the wait", () => {',
        "    expect(searchWaitSeconds()).toBe(1);\n  });\n});",
        "The Vitest tests on the edges of the wait, on a fake clock.",
    ),
)


def excerpt_lines(excerpt: Excerpt) -> tuple[int, list[str]]:
    """(first line number, lines) of an excerpt, found by its anchor texts."""
    lines = (ROOT / excerpt.path).read_text(encoding="utf-8").splitlines()
    first = 0
    if excerpt.start:
        starts = [i for i, line in enumerate(lines) if excerpt.start in line]
        need(bool(starts), f"{excerpt.path}: no line holds {excerpt.start!r}")
        first = starts[0] - excerpt.back
    last = len(lines) - 1
    if excerpt.end:
        text = "\n".join(lines)
        at = text.find(excerpt.end, sum(len(line) + 1 for line in lines[:first]))
        need(at >= 0, f"{excerpt.path}: no {excerpt.end!r} after line {first + 1}")
        last = text.count("\n", 0, at + len(excerpt.end))
    return first + 1, lines[first : last + 1]


def listing_tex(excerpt: Excerpt) -> str:
    start, lines = excerpt_lines(excerpt)
    end = start + len(lines) - 1
    where = gh.Raw(rf"\src{{{excerpt.path}}}")
    span = f"line {start}" if start == end else f"lines {start} to {end}"
    caption = f"{gh.latex_escape(excerpt.caption)} Source: {where}, {span}."
    options = [f"firstnumber={start}", f"caption={{{caption}}}", f"label={{06:lst:{excerpt.name}}}"]
    if excerpt.language:
        options.insert(0, f"language={excerpt.language}")
    head = f"% Generated by docs/submission/tools/{GENERATOR} from {excerpt.path}. Do not edit by hand.\n"
    return head + "\\begin{lstlisting}[" + ",".join(options) + "]\n" + "\n".join(lines) + "\n\\end{lstlisting}\n"


def code_block(path: str, after: str) -> list[str]:
    """The lines of the first ```bash block after the line holding `after`, in a Markdown file."""
    lines = read(path).splitlines()
    marks = [i for i, line in enumerate(lines) if after in line]
    need(bool(marks), f"{path}: no line holds {after!r}")
    opening = next(i for i in range(marks[0], len(lines)) if lines[i].startswith("```"))
    closing = next(i for i in range(opening + 1, len(lines)) if lines[i].startswith("```"))
    return lines[opening + 1 : closing]


RUN_BLOCKS = (
    ("run-ci", "README.md", "## Tests and checks", "The commands CI runs, and the browser tests run by hand."),
    ("run-backend", "docs/setup.md", "## 9. Test without the internet", "The backend's runs, one per need."),
    ("run-db", "docs/database.md", "You need Docker.", "The database tests on a throwaway Postgres with pgvector."),
)


def run_block_tex(name: str, path: str, after: str, caption: str) -> str:
    lines = code_block(path, after)
    full = f"{gh.latex_escape(caption)} Source: \\src{{{path}}}."
    head = f"% Generated by docs/submission/tools/{GENERATOR} from {path}. Do not edit by hand.\n"
    return (
        head
        + f"\\begin{{lstlisting}}[language=bash,numbers=none,caption={{{full}}},label={{06:lst:{name}}}]\n"
        + "\n".join(lines)
        + "\n\\end{lstlisting}\n"
    )


# ---------------------------------------------------------------- the document's tables and values


def pct(part: int, whole: int) -> str:
    return gh.format_percent(part / whole, 2) if whole else "n/a"


def write(out: Path, name: str, headers: Sequence[str], rows: Sequence[Sequence[object]], **kwargs: object) -> Path:
    return gh.write_table(out / f"{name}.tex", headers, rows, label=f"06:tab:{name}", generator=GENERATOR, **kwargs)


def generate(out: Path) -> list[Path]:
    written: list[Path] = []
    values: dict[str, object] = {}
    n = gh.format_number

    # ---- the CI run
    ci = ci_sections(read(CI_FILE))
    backend_cov = section(ci, 'backend | pytest -q -m "not live and not timing"')
    timing = section(ci, 'backend | pytest -q -m "timing and not live"')
    gates_out = section(ci, "backend | python -m scripts.check_coverage")
    excl_out = section(ci, "backend | python -m scripts.coverage_exclusions")
    nli_out = section(ci, "backend | python -m venv")
    ml_out = section(ci, "ml | python -m pytest")
    fe_out = section(ci, "frontend | npm test")
    e2e_out = section(ci, "merge-e2e |")
    py_version = setting(r"CPython \(([\d.]+)\)", header(ci, "backend | setup-python"), "Python version")
    node_version = setting(r"node: v([\d.]+)", header(ci, "frontend | setup-node"), "Node version")
    backend_pkgs = installed(section(ci, "backend | pip install"))
    nli_pkgs = installed(nli_out)

    # ---- backend test counts
    collected = {name: parse_collect(read(path)) for name, path in COLLECT.items()}
    totals = {name: sum(files.values()) for name, files in collected.items()}
    need(totals["all"] == totals["ci"] + totals["timing"] + totals["live"], "marker counts don't add up")
    slow_timing = sum(parse_collect(read(SLOW_TIMING)).values())
    need(0 < slow_timing <= min(totals["slow"], totals["timing"]), "the slow timing tests don't fit")
    cov_marks = progress(backend_cov)
    timing_marks = progress(timing)
    need(sum(cov_marks.values()) == totals["ci"], "CI's coverage step ran another number of tests than collected")
    need(sum(timing_marks.values()) == totals["timing"], "CI's timing step ran another number of tests than collected")
    need(set(cov_marks) <= {".", "s"} and set(timing_marks) <= {".", "s"}, "a CI test did not pass")

    ml_files = parse_collect(read(COLLECT_ML))
    nli_files = parse_collect(read(COLLECT_NLI))
    ml_marks = progress(ml_out)
    nli_marks = progress(nli_out)
    need(sum(ml_marks.values()) == sum(ml_files.values()), "ml: CI ran another number of tests than collected")
    need(sum(nli_marks.values()) == sum(nli_files.values()), "nli: CI ran another number of tests than collected")
    vitest = parse_vitest(fe_out)
    # The mock list also holds the merge and live specs, which skip themselves without MERGE_E2E or LIVE_E2E.
    pw = {name: playwright_list(read(path), ("merge/", "live/")) for name, path in PLAYWRIGHT.items()}
    merge_passed = int(setting(r"(?m)^\s*(\d+) passed \(", "\n".join(e2e_out), "the merge browser test's result"))
    need(merge_passed == pw["merge"][0], "the merge browser test ran another number of tests than listed")

    def layer_files(folder: str) -> dict[str, int]:
        return {f: c for f, c in collected["all"].items() if f.startswith(f"tests/{folder}/")}

    layer_rows: list[list[object]] = []
    for label, folder, proves in BACKEND_LAYERS:
        files = layer_files(folder)
        need(bool(files), f"no collected tests in tests/{folder}")
        layer_rows.append(
            [
                f"Backend: {label}",
                gh.Raw(rf"\src{{backend/tests/{folder}/}}"),
                n(len(files)),
                n(sum(files.values())),
                proves,
            ]
        )
    need(sum(int(str(r[3]).replace(",", "")) for r in layer_rows) == totals["all"], "a backend test is in no layer")
    layer_rows += [
        [
            "ML scripts",
            gh.Raw(r"\src{ml/tests/}"),
            n(len(ml_files)),
            n(sum(ml_files.values())),
            "The labelling, agreement, data and evaluation scripts of the ML workspace",
        ],
        [
            "Citation service",
            gh.Raw(r"\src{nli_service/tests/}"),
            n(len(nli_files)),
            n(sum(nli_files.values())),
            "The NLI service's model wrapper, memory counters and web routes, with a fake model",
        ],
        [
            "Frontend: unit and component",
            gh.Raw(r"\src{frontend/src/}"),
            n(vitest.file_total),
            n(vitest.test_total),
            "Functions, state machines, adapters and React screens in jsdom, with fetch replaced",
        ],
        [
            "Frontend: browser, mock mode",
            gh.Raw(r"\src{frontend/e2e/}"),
            n(pw["mock"][1]),
            n(pw["mock"][0]),
            "The built app in a real browser on sample data, with an accessibility check on each page; run by hand",
        ],
        [
            "Frontend: browser, on every merge",
            gh.Raw(r"\src{frontend/e2e/merge/}"),
            n(pw["merge"][1]),
            n(pw["merge"][0]),
            "Request to results against the backend's fake stack (US-50)",
        ],
        [
            "Frontend: browser, live",
            gh.Raw(r"\src{frontend/e2e/live/}"),
            n(pw["live"][1]),
            n(pw["live"][0]),
            "The full flow against the real backend, run by hand only",
        ],
    ]
    written.append(
        write(
            out,
            "layers",
            ["Layer", "Folder", "Files", "Tests", "What it proves"],
            layer_rows,
            caption="Test layers, with the test files and tests in each.",
            source=[COLLECT["all"], COLLECT_ML, COLLECT_NLI, CI_FILE, *PLAYWRIGHT.values()],
            note=(
                "Mock mode counts the specs under frontend/e2e/ except merge/ and live/: those are listed in the "
                "same run but skip themselves unless MERGE_E2E or LIVE_E2E is set."
            ),
            colspec="L{0.2\\linewidth} L{0.2\\linewidth} r r L{0.34\\linewidth}",
        )
    )

    unit: Counter[str] = Counter()
    unit_files: Counter[str] = Counter()
    for f, c in layer_files("unit").items():
        parts = f.split("/")
        package = parts[2] if len(parts) > 3 else "(top level)"
        unit[package] += c
        unit_files[package] += 1
    written.append(
        write(
            out,
            "unit-packages",
            ["Folder under backend/tests/unit/", "Files", "Tests"],
            [[p, n(unit_files[p]), n(unit[p])] for p in sorted(unit)],
            caption="Backend unit tests per package.",
            source=COLLECT["all"],
            colspec="l r r",
        )
    )

    marker_rows = [
        [
            gh.Raw(r"\texttt{not live and not timing}"),
            n(totals["ci"]),
            "Tests with coverage",
            f"{n(cov_marks['.'])} passed, {n(cov_marks['s'])} skipped",
        ],
        [
            gh.Raw(r"\texttt{timing and not live}"),
            n(totals["timing"]),
            "Timing tests, no coverage",
            f"{n(timing_marks['.'])} passed",
        ],
        [gh.Raw(r"\texttt{db}"), n(totals["db"]), "Inside the coverage step, on Postgres", "with the step"],
        [
            gh.Raw(r"\texttt{slow}"),
            n(totals["slow"]),
            f"Inside the coverage step; {n(slow_timing)} also timed, in the timing step",
            "with the steps",
        ],
        [gh.Raw(r"\texttt{live}"), n(totals["live"]), "Never", "not run"],
        ["All backend tests", n(totals["all"]), "", ""],
    ]
    written.append(
        write(
            out,
            "markers",
            ["Selection (-m)", "Tests", "CI step", "Result in CI"],
            marker_rows,
            caption=f"Backend tests per pytest marker, and how CI run {CI_RUN} ran them.",
            source=[*COLLECT.values(), SLOW_TIMING, CI_FILE],
            colspec="l r L{0.3\\linewidth} L{0.22\\linewidth}",
        )
    )

    fe_groups: Counter[str] = Counter()
    fe_group_files: Counter[str] = Counter()
    for f, c in vitest.files.items():
        folder = f.rsplit("/", 1)[0]
        fe_groups[folder] += c
        fe_group_files[folder] += 1
    written.append(
        write(
            out,
            "frontend-tests",
            ["Folder", "Test files", "Tests"],
            [[gh.Raw(rf"\src{{frontend/{g}/}}"), n(fe_group_files[g]), n(fe_groups[g])] for g in sorted(fe_groups)],
            caption=f"Frontend Vitest tests per folder, as CI run {CI_RUN} reported them.",
            source=CI_FILE,
            colspec="l r r",
        )
    )

    golden_rows: list[list[object]] = []
    golden_total = 0
    for parser in sorted(p.name for p in (ROOT / GOLDEN).iterdir() if (p / "cases").is_dir()):
        cases = sorted((ROOT / GOLDEN / parser / "cases").glob("*.expected.json"))
        kinds = Counter(json.loads(c.read_text(encoding="utf-8"))["outcome"] for c in cases)
        golden_total += len(cases)
        golden_rows.append([parser, n(len(cases)), n(kinds["canonical"]), n(kinds["fallback"])])
    written.append(
        write(
            out,
            "golden",
            ["Parser", "Cases", "Canonical shape", "Clean fallback"],
            golden_rows,
            caption="Golden cases per parser, by the outcome each must give.",
            source=f"{GOLDEN}/",
            colspec="l r r r",
        )
    )

    # ---- tools
    lock = json.loads(read(LOCKFILE))["packages"]

    def npm(name: str) -> str:
        return str(lock[f"node_modules/{name}"]["version"])

    tool_rows = [
        ["Python", py_version, "The backend, ML and citation service tests", f"CI log, run {CI_RUN}"],
        [
            "pytest",
            backend_pkgs["pytest"],
            "Runs every Python test; markers pick the CI steps",
            f"CI log, run {CI_RUN}",
        ],
        ["pytest-cov", backend_pkgs["pytest-cov"], "Connects pytest to coverage.py", f"CI log, run {CI_RUN}"],
        ["coverage.py", backend_pkgs["coverage"], "Line and branch coverage, the exclusions", f"CI log, run {CI_RUN}"],
        ["Node.js", node_version, "Runs the frontend tests", f"CI log, run {CI_RUN}"],
        ["Vitest", npm("vitest"), "Runs the frontend unit and component tests", LOCKFILE],
        [
            "@vitest/coverage-v8",
            npm("@vitest/coverage-v8"),
            "Frontend coverage from V8, the JavaScript engine",
            LOCKFILE,
        ],
        ["jsdom", npm("jsdom"), "A browser page in memory for component tests", LOCKFILE],
        [
            "@testing-library/react",
            npm("@testing-library/react"),
            "Draws components and finds them as a user would",
            LOCKFILE,
        ],
        ["Playwright (@playwright/test)", npm("@playwright/test"), "Real-browser tests", LOCKFILE],
        ["@axe-core/playwright", npm("@axe-core/playwright"), "The accessibility check in browser tests", LOCKFILE],
    ]
    written.append(
        write(
            out,
            "tools",
            ["Tool", "Version", "Used for", "Where the version is read"],
            tool_rows,
            caption="Test tools and their exact versions.",
            source=[CI_FILE, LOCKFILE],
            colspec="L{0.22\\linewidth} l L{0.38\\linewidth} L{0.2\\linewidth}",
        )
    )
    need(
        nli_pkgs["pytest"] == backend_pkgs["pytest"] and nli_pkgs["coverage"] == backend_pkgs["coverage"],
        "the citation service's pytest or coverage version differs from the backend's",
    )

    # ---- backend coverage
    static = json.loads(read(STATIC_BACKEND))["files"]
    total = coverage_total(backend_cov)
    stmts = sum(v["statements"] for v in static.values())
    branches = sum(v["branches"] for v in static.values())
    need((stmts, branches) == (total[0], total[2]), "the snapshot's totals differ from CI's TOTAL row")
    need(total[1] == 0 and total[3] == 0, "CI's backend TOTAL shows missed lines or branches")
    gates = gate_rows(gates_out)
    cores = core_modules(read(CHECK_COVERAGE))
    modules: dict[str, list[int]] = {}
    for path, counts in static.items():
        m = modules.setdefault(backend_module(path), [0, 0, 0])
        m[0] += 1
        m[1] += counts["statements"]
        m[2] += counts["branches"]
    order = [*cores, "app/decide"]
    order += sorted(set(modules) - set(order))
    overall = tomllib.loads(read(BACKEND_TOML))["tool"]["coverage"]["report"]["fail_under"]
    cov_rows: list[list[object]] = []
    for module in order:
        file_count, s, b = modules[module]
        if module in gates:
            run, of, gate = gates[module]
            need(of == s and run == s, f"{module}: CI's gate counted {run} of {of}, the snapshot {s}")
            gate_text = f"{gate}% (module)"
        else:
            gate_text = f"{overall}% (overall)"
        cov_rows.append([gh.Raw(rf"\src{{backend/{module}}}"), n(file_count), n(s), n(b), gate_text])
    cov_rows.append(["Total", n(len(static)), n(stmts), n(branches), ""])
    written.append(
        write(
            out,
            "backend-coverage",
            ["Module", "Files", "Statements", "Branches", "Gate"],
            cov_rows,
            long=True,
            caption=(
                f"Backend coverage per module. CI run {CI_RUN} ran every statement and both ways of every "
                "branch: its report shows no missed line and no partial branch."
            ),
            source=[STATIC_BACKEND, CI_FILE],
            colspec="l r r r l",
        )
    )

    ml_static = json.loads(read(STATIC_ML))["files"]
    ml_total = coverage_total(ml_out)
    ml_stmts = sum(v["statements"] for v in ml_static.values())
    ml_branches = sum(v["branches"] for v in ml_static.values())
    need((ml_stmts, ml_branches) == (ml_total[0], ml_total[2]), "ml: the snapshot differs from CI's TOTAL")
    need(ml_total[1] == 0 and ml_total[3] == 0, "ml: CI's TOTAL shows missed lines or branches")
    ml_rows: list[list[object]] = [
        [gh.Raw(rf"\src{{{p}}}"), n(v["statements"]), n(v["branches"])] for p, v in sorted(ml_static.items())
    ]
    ml_rows.append(["Total", n(ml_stmts), n(ml_branches)])
    written.append(
        write(
            out,
            "ml-coverage",
            ["File", "Statements", "Branches"],
            ml_rows,
            long=True,
            caption=f"ML scripts' coverage per file: all run, every branch both ways, in CI run {CI_RUN}.",
            source=[STATIC_ML, CI_FILE],
            colspec="l r r",
        )
    )

    nli_linux = coverage_rows(nli_out)
    nli_windows = coverage_rows(read(NLI_WINDOWS).splitlines())
    need(set(nli_linux) == set(nli_windows), "the citation service's files differ between the two reports")
    nli_rows: list[list[object]] = []
    for f in sorted(nli_linux):
        s, miss, b, _part, cover = nli_linux[f]
        nli_rows.append(
            [gh.Raw(rf"\src{{nli_service/{f}}}"), n(s), n(b), f"{cover} ({n(miss)} missed)", nli_windows[f][4]]
        )
    nli_total = coverage_total(nli_out)
    nli_win_total = coverage_total(read(NLI_WINDOWS).splitlines())
    written.append(
        write(
            out,
            "nli-coverage",
            ["File", "Statements", "Branches", "Linux (CI)", "Windows (local)"],
            nli_rows,
            long=True,
            caption="The citation service's coverage per file, on Linux in CI and on Windows.",
            source=[CI_FILE, NLI_WINDOWS],
            colspec="l r r l l",
        )
    )

    folders = sorted(
        p.relative_to(ROOT / "frontend").as_posix() for p in (ROOT / "frontend" / "src").rglob("*") if p.is_dir()
    )
    fe_rows: list[list[object]] = []
    below: list[list[object]] = []
    folder_name = ""
    for printed, indent, cells in vitest.coverage:
        if printed == "All files":
            fe_all = cells
            continue
        if indent == 1:
            folder_name = resolve_folder(printed, folders)
            fe_rows.append([gh.Raw(rf"\src{{frontend/{folder_name}/}}"), *[f"{c}%" for c in cells]])
        elif any(c != "100" for c in cells):
            below.append([gh.Raw(rf"\src{{frontend/{folder_name}/{printed}}}"), *[f"{c}%" for c in cells]])
    fe_rows.append(["All files", *[f"{c}%" for c in fe_all]])
    written.append(
        write(
            out,
            "frontend-coverage",
            ["Folder", "Statements", "Branches", "Functions", "Lines"],
            fe_rows,
            long=True,
            caption=f"Frontend coverage per folder, from Vitest's v8 report in CI run {CI_RUN}.",
            source=CI_FILE,
            colspec="l r r r r",
        )
    )
    written.append(
        write(
            out,
            "frontend-below",
            ["File", "Statements", "Branches", "Functions", "Lines"],
            below,
            long=True,
            caption="The only frontend files under 100% on any counter.",
            source=CI_FILE,
            colspec="l r r r r",
        )
    )

    # ---- the gates
    backend_toml = tomllib.loads(read(BACKEND_TOML))
    nli_toml = tomllib.loads(read(NLI_TOML))
    check_text = read(CHECK_COVERAGE)
    vitest_text = read(VITEST_CONFIG)
    ci_text = read(CI_YML)
    thresholds = {
        k: setting(rf"\b{k}: ([\d.]+),", vitest_text, f"vitest {k}")
        for k in ("lines", "statements", "branches", "functions")
    }
    core_gate = setting(r"CORE_GATE = (\d+)", check_text, "CORE_GATE")
    decide_gate = setting(r"DECIDE_GATE = (\d+)", check_text, "DECIDE_GATE")
    ml_gate = setting(r"--cov-fail-under=(\d+)", ci_text, "the ml job's fail-under")
    gate_rows_out = [
        [
            "Backend overall (app, evals, scripts)",
            gh.Raw(rf"\src{{{BACKEND_TOML}}}"),
            gh.Raw(r"\texttt{fail\_under}, with \texttt{branch = true}"),
            f"{backend_toml['tool']['coverage']['report']['fail_under']}%",
        ],
        ["Backend core modules", gh.Raw(rf"\src{{{CHECK_COVERAGE}}}"), gh.Raw(r"\texttt{CORE\_GATE}"), f"{core_gate}%"],
        [
            gh.Raw(r"Backend \src{app/decide/}"),
            gh.Raw(rf"\src{{{CHECK_COVERAGE}}}"),
            gh.Raw(r"\texttt{DECIDE\_GATE}"),
            f"{decide_gate}%",
        ],
        [
            "ML scripts",
            gh.Raw(rf"\src{{{CI_YML}}}"),
            gh.Raw(r"\texttt{-{}-cov-branch -{}-cov-fail-under}"),
            f"{ml_gate}%",
        ],
        [
            "Citation service",
            gh.Raw(rf"\src{{{NLI_TOML}}}"),
            gh.Raw(r"\texttt{fail\_under}, with \texttt{branch = true}"),
            f"{nli_toml['tool']['coverage']['report']['fail_under']}%",
        ],
        *[
            ["Frontend", gh.Raw(rf"\src{{{VITEST_CONFIG}}}"), gh.Raw(rf"\texttt{{thresholds.{k}}}"), f"{v}%"]
            for k, v in thresholds.items()
        ],
    ]
    written.append(
        write(
            out,
            "gates",
            ["What", "Where", "Setting", "Gate"],
            gate_rows_out,
            caption="The coverage gates CI enforces, as set at the commit described.",
            source=[BACKEND_TOML, CHECK_COVERAGE, CI_YML, NLI_TOML, VITEST_CONFIG],
            colspec="L{0.24\\linewidth} L{0.31\\linewidth} L{0.27\\linewidth} r",
        )
    )
    functions_note = re.search(
        r"\(([\d,]+) of ([\d,]+) functions: (.+?)\)",
        " ".join(line.strip().lstrip("/ ") for line in vitest_text.splitlines()),
    )
    need(functions_note is not None, "no 'N of M functions' note in vitest.config.ts")
    assert functions_note is not None

    # ---- exclusions
    exclusions = parse_exclusions(read(EXCLUSIONS))
    checked = int(setting(r"up to date: (\d+) marker", "\n".join(excl_out), "the exclusions check's count"))
    need(checked == len(exclusions), "CI's exclusions count differs from the table")
    written.append(
        write(
            out,
            "exclusions",
            ["File", "Line", "Left out", "Why no input can reach it"],
            [[gh.Raw(rf"\src{{{e.path}}}"), n(e.line), e.left_out, e.reason] for e in exclusions],
            long=True,
            caption="Every line or branch left out of coverage, with its reason.",
            source=EXCLUSIONS,
            colspec="L{0.33\\linewidth} r L{0.15\\linewidth} L{0.35\\linewidth}",
        )
    )
    by_area: dict[str, Counter[str]] = {}
    for e in exclusions:
        by_area.setdefault(area(e.path), Counter())[e.left_out] += 1
    left_out = sorted({e.left_out for e in exclusions})
    areas = sorted(by_area)
    written.append(
        write(
            out,
            "exclusion-summary",
            ["What a marker leaves out", *areas, "All"],
            [[k, *[n(by_area[a][k]) for a in areas], n(sum(c[k] for c in by_area.values()))] for k in left_out]
            + [["All markers", *[n(sum(by_area[a].values())) for a in areas], n(len(exclusions))]],
            caption="Exclusion markers by what each leaves out and by area.",
            source=EXCLUSIONS,
            colspec="l" + " r" * (len(areas) + 1),
        )
    )

    # ---- the testing stories
    backlog = stories.load()
    written.append(
        write(
            out,
            "stories",
            ["Story", "Title", "Owner", "Final status", "The release check's evidence"],
            [
                [
                    gh.Raw(rf"\story{{{s.id}}}"),
                    s.title,
                    s.owner or "",
                    s.status or "",
                    (s.evidence or "").replace("`", ""),
                ]
                for s in (backlog.get(i) for i in STORY_IDS)
            ],
            caption="The stories about testing, with the release check's final status and evidence.",
            source=[stories.STORIES_PATH, stories.STATUS_PATH],
            colspec="l L{0.14\\linewidth} L{0.11\\linewidth} L{0.11\\linewidth} L{0.44\\linewidth}",
        )
    )

    # ---- listings
    for excerpt in EXCERPTS:
        written.append(gh.write_text(out / f"lst-{excerpt.name}.tex", listing_tex(excerpt)))
    for name, path, after, caption in RUN_BLOCKS:
        written.append(gh.write_text(out / f"lst-{name}.tex", run_block_tex(name, path, after, caption)))

    # ---- values for sentences
    values.update(
        {
            "06-ci-run": gh.Raw(CI_RUN),
            "06-e2e-run": gh.Raw(E2E_RUN),
            "06-backend-tests": totals["all"],
            "06-backend-files": len(collected["all"]),
            "06-backend-ci-tests": totals["ci"],
            "06-backend-ci-passed": cov_marks["."],
            "06-backend-ci-skipped": cov_marks["s"],
            "06-timing-tests": totals["timing"],
            "06-db-tests": totals["db"],
            "06-slow-tests": totals["slow"],
            "06-live-tests": totals["live"],
            "06-ml-tests": sum(ml_files.values()),
            "06-ml-files": len(ml_files),
            "06-ml-passed": ml_marks["."],
            "06-ml-skipped": ml_marks["s"],
            "06-nli-tests": sum(nli_files.values()),
            "06-nli-passed": nli_marks["."],
            "06-nli-skipped": nli_marks["s"],
            "06-fe-files": vitest.file_total,
            "06-fe-tests": vitest.test_total,
            "06-pw-mock": pw["mock"][0],
            "06-pw-mock-files": pw["mock"][1],
            "06-pw-merge": pw["merge"][0],
            "06-pw-live": pw["live"][0],
            "06-golden-cases": golden_total,
            "06-golden-parsers": len(golden_rows),
            "06-all-tests": totals["all"]
            + sum(ml_files.values())
            + sum(nli_files.values())
            + vitest.test_total
            + pw["mock"][0]
            + pw["merge"][0]
            + pw["live"][0],
            "06-backend-statements": stmts,
            "06-backend-branches": branches,
            "06-backend-modules": len(order),
            "06-backend-py-files": len(static),
            "06-core-modules": len(cores),
            "06-ml-statements": ml_stmts,
            "06-ml-branches": ml_branches,
            "06-ml-py-files": len(ml_static),
            "06-nli-linux": gh.Raw(
                gh.format_percent(
                    float(setting(r"Total coverage: ([\d.]+)%", "\n".join(nli_out), "nli total")), 2, ratio=False
                )
            ),
            "06-nli-linux-missed": nli_total[1],
            "06-nli-windows-missed": nli_win_total[1],
            "06-nli-statements": nli_total[0],
            "06-nli-branches": nli_total[2],
            "06-fe-functions": gh.Raw(f"{fe_all[2]}" + r"\,\%"),
            "06-fe-functions-run": int(functions_note[1].replace(",", "")),
            "06-fe-functions-all": int(functions_note[2].replace(",", "")),
            "06-fe-functions-why": functions_note[3],
            "06-fe-below": len(below),
            "06-exclusions": len(exclusions),
            "06-exclusions-backend": sum(by_area["Backend"].values()),
            "06-exclusions-frontend": sum(by_area["Frontend"].values()),
            "06-exclusions-ml": sum(by_area["ML"].values()),
            "06-python": gh.Raw(py_version),
            "06-node": gh.Raw(node_version),
            "06-pytest": gh.Raw(backend_pkgs["pytest"]),
            "06-coverage": gh.Raw(backend_pkgs["coverage"]),
            "06-vitest": gh.Raw(npm("vitest")),
            "06-playwright": gh.Raw(npm("@playwright/test")),
            "06-merge-passed": merge_passed,
            "06-unit-packages": len(unit),
            "06-gate-backend": gh.Raw(f"{overall}" + r"\,\%"),
            "06-gate-core": gh.Raw(f"{core_gate}" + r"\,\%"),
            "06-gate-ml": gh.Raw(f"{ml_gate}" + r"\,\%"),
            "06-gate-nli": gh.Raw(f"{nli_toml['tool']['coverage']['report']['fail_under']}" + r"\,\%"),
            "06-gate-fe-lines": gh.Raw(f"{thresholds['lines']}" + r"\,\%"),
            "06-gate-fe-functions": gh.Raw(f"{thresholds['functions']}" + r"\,\%"),
        }
    )
    written.append(
        gh.write_values(
            out / "values.tex",
            values,
            source=[
                CI_FILE,
                *COLLECT.values(),
                COLLECT_ML,
                COLLECT_NLI,
                *PLAYWRIGHT.values(),
                STATIC_BACKEND,
                STATIC_ML,
                NLI_WINDOWS,
                EXCLUSIONS,
                LOCKFILE,
                VITEST_CONFIG,
                f"{GOLDEN}/",
            ],
            generator=GENERATOR,
        )
    )
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
