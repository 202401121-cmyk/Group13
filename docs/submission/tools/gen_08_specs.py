"""DOC-08's spec generator: every browser test spec, read straight from frontend/e2e/.

It reads each Playwright spec file (`*.spec.ts`) and writes, into docs/submission/08-gui-testing/generated/:

- `spec-summary.tex`: one row per spec file: where it runs, its test declarations and its expect calls;
- `spec-list.tex`: one subsection per spec file: what its header comment says it covers, then each test with the steps
  the code takes (pages opened, shared helpers called, clicks, typing and keys) and what it asserts (its matchers);
- `viewports.tex`: every screen width a spec sets;
- `tools.tex`: the test tools and their versions, from frontend/package-lock.json and the CI log extract;
- `spec-values.tex`: the counts used in sentences.

The parser is small and literal: it finds `test(` and `test.describe(` calls whose first argument is a string, finds
the matching closing bracket (skipping strings, template literals, comments and regular expressions), and counts what
it sees inside. A test inside a loop is listed once, with its title as written (`${...}` shown as [..]).

Run: python docs/submission/tools/gen_08_specs.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import gen_helpers as gh
import stories

GENERATOR = "gen_08_specs.py"
ROOT = stories.repo_root()
DEFAULT_OUT = ROOT / "docs" / "submission" / "08-gui-testing" / "generated"
E2E = "frontend/e2e"
LOCK = "frontend/package-lock.json"
CI_LOG = "docs/submission/08-gui-testing/source/merge-e2e-8cb6d25.txt"
HELPER_FILES = ("frontend/e2e/quality/helpers.ts", "frontend/e2e/quality/layout.ts", "frontend/e2e/merge/flow.ts")
AXE_FILE = "frontend/e2e/quality/helpers.ts"

_DECL_RE = re.compile(r"\btest(\.describe)?\(\s*(?=[\"'`])")
_EXPECT_RE = re.compile(r"\bexpect\b(?:\s*\.\s*(?:soft|poll))?\s*\(")
_MATCHER_RE = re.compile(r"\.(?:not\.)?(to[A-Z]\w*)\(")
_GOTO_RE = re.compile(r"\.goto\(\s*([\"'`])(.*?)\1")
_PRESS_RE = re.compile(r"\.press\(\s*([\"'`])(.+?)\1")
_EXPORT_RE = re.compile(r"^export (?:async )?function (\w+)", re.MULTILINE)
_LOCAL_FN_RE = re.compile(r"^(?:async )?function (\w+)", re.MULTILINE)
_WIDTH_RE = re.compile(r"\bwidth:\s*(\d+)")
_TEMPLATE_RE = re.compile(r"\$\{([^{}]*)\}")
_AXE_CALL_RE = re.compile(r"\b(?:checkRow|axeViolations)\(|new AxeBuilder\(")
_TAGS_RE = re.compile(r"export const AXE_TAGS = \[([^\]]*)\]")
_CHROME_RE = re.compile(r"Chrome for Testing (\S+) \(playwright chromium (v\d+)\) downloaded")
_HEADER_RE = re.compile(r"/\*\*(.*?)\*/", re.DOTALL)
_REGEX_BEFORE = set("(,=:[!&|?{};") | {""}
# JavaScript methods whose names start with "to" but are not Playwright matchers.
_NOT_MATCHERS = frozenset({"toFixed", "toLowerCase", "toString", "toUpperCase", "toISOString", "toLocaleString"})


@dataclass
class Block:
    """One test( or test.describe( call: its title, where it starts and ends in the file, and its line."""

    kind: str  # "test" or "describe"
    title: str
    start: int
    end: int
    line: int
    body: str = ""


@dataclass
class TestInfo:
    """One test as the document lists it."""

    line: int
    title: str
    steps: str
    asserts: str
    expects: int
    runs: str


@dataclass
class SpecFile:
    """One spec file: its path from frontend/e2e/, where it runs, what it covers and its tests."""

    path: str
    runs: str
    covers: str
    tests: list[TestInfo] = field(default_factory=list)
    widths: list[int] = field(default_factory=list)

    @property
    def expects(self) -> int:
        return sum(t.expects for t in self.tests)


# ---------------------------------------------------------------- a small TypeScript scanner


def _skip_string(text: str, i: int) -> int:
    """From an opening ' or " at i, returns the index just after its closing quote."""
    quote = text[i]
    i += 1
    while i < len(text) and text[i] != quote:
        i += 2 if text[i] == "\\" else 1
    return i + 1


def _skip_template(text: str, i: int) -> int:
    """From an opening backtick at i, returns the index just after the closing one, stepping over ${...} parts."""
    i += 1
    while i < len(text) and text[i] != "`":
        if text[i] == "\\":
            i += 2
        elif text.startswith("${", i):
            i = _match(text, i + 1)
        else:
            i += 1
    return i + 1


def _skip_regex(text: str, i: int) -> int:
    """From the opening / of a regular expression at i, returns the index just after its flags."""
    i += 1
    in_class = False
    while i < len(text) and (in_class or text[i] != "/"):
        if text[i] == "\\":
            i += 1
        elif text[i] == "[":
            in_class = True
        elif text[i] == "]":
            in_class = False
        i += 1
    i += 1
    while i < len(text) and text[i].isalpha():
        i += 1
    return i


def _previous_significant(text: str, i: int) -> str:
    j = i - 1
    while j >= 0 and text[j] in " \t\r\n":
        j -= 1
    if j >= 0 and text[j].isalpha():
        start = j
        while start > 0 and text[start - 1].isalpha():
            start -= 1
        return "" if text[start : j + 1] == "return" else text[j]
    return text[j] if j >= 0 else ""


def _match(text: str, i: int) -> int:
    """From an opening bracket at i, returns the index just after its matching closing bracket."""
    depth = 0
    while i < len(text):
        c = text[i]
        if c in "\"'":
            i = _skip_string(text, i)
            continue
        if c == "`":
            i = _skip_template(text, i)
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        if text.startswith("/*", i):
            i = text.index("*/", i) + 2
            continue
        if c == "/" and _previous_significant(text, i) in _REGEX_BEFORE:
            i = _skip_regex(text, i)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError(f"unbalanced brackets from offset {i}")


def _literal(text: str, i: int) -> str:
    """The string or template literal starting at i, without its quotes; ${x} is shown as [x]."""
    end = _skip_template(text, i) if text[i] == "`" else _skip_string(text, i)
    inner = text[i + 1 : end - 1]
    return _TEMPLATE_RE.sub(lambda m: f"[{m.group(1).strip()}]", inner)


def blocks(text: str) -> list[Block]:
    """Every test( and test.describe( call whose first argument is a string, in file order."""
    out: list[Block] = []
    for m in _DECL_RE.finditer(text):
        open_paren = text.index("(", m.start())
        end = _match(text, open_paren)
        kind = "describe" if m.group(1) else "test"
        title = _literal(text, m.end())
        line = text.count("\n", 0, m.start()) + 1
        out.append(Block(kind, title, m.start(), end, line, text[open_paren:end]))
    return out


# ---------------------------------------------------------------- what a test does and checks


def helper_names(root: Path = ROOT) -> list[str]:
    """The shared helpers the specs call (exported from the quality helpers and the merge flow)."""
    names: list[str] = []
    for rel in HELPER_FILES:
        names += _EXPORT_RE.findall((root / rel).read_text(encoding="utf-8"))
    return sorted(set(names))


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def steps_of(body: str, helpers: Sequence[str]) -> str:
    """The steps a test takes, in words: pages opened, helpers called, axe runs, clicks, typing and keys."""
    parts: list[str] = []
    pages = list(dict.fromkeys(_TEMPLATE_RE.sub("…", m.group(2)) for m in _GOTO_RE.finditer(body)))
    if pages:
        parts.append("opens " + ", ".join(pages))
    called = [h for h in helpers if re.search(rf"\b{h}\(", body)]
    if called:
        parts.append("uses " + ", ".join(called))
    axe = len(_AXE_CALL_RE.findall(body))
    if axe:
        parts.append(_plural(axe, "axe call"))
    for word, pattern in (("click", r"\.click\("), ("fill", r"\.fill\("), ("viewport change", r"setViewportSize\(")):
        n = len(re.findall(pattern, body))
        if n:
            parts.append(_plural(n, word))
    keys = list(dict.fromkeys(m.group(2) for m in _PRESS_RE.finditer(body)))
    if keys:
        parts.append("keys " + ", ".join(keys))
    return "; ".join(parts) if parts else "no page steps of its own"


def asserts_of(body: str) -> tuple[int, str]:
    """The number of expect calls, and the matchers used with how often."""
    expects = len(_EXPECT_RE.findall(body))
    matchers = Counter(m for m in _MATCHER_RE.findall(body) if m not in _NOT_MATCHERS)
    shown = ", ".join(f"{name} {n}" for name, n in sorted(matchers.items(), key=lambda kv: (-kv[1], kv[0])))
    return expects, f"{_plural(expects, 'expect call')}" + (f": {shown}" if shown else "")


def where_it_runs(path: str) -> str:
    """Which Playwright set-up runs a spec file, from its folder (see the three configs)."""
    if path.startswith("merge/"):
        return "merge config, in CI on every push to main"
    if path.startswith("live/"):
        return "live config, by hand only (LIVE_E2E=1)"
    if path.startswith("design/"):
        return "mock config, only with SCREENS_DIR set"
    return "mock config (npm run test:e2e), run locally"


def test_runs(title: str, body: str, file_runs: str) -> str:
    """Where one test runs: the timing project for @timing tests, and a note when it can skip itself."""
    runs = "timing project, one worker, after the rest" if "@timing" in title else file_runs
    if "test.skip(" in body:
        runs += "; can skip itself"
    return runs


def header_of(text: str) -> str:
    """The spec's first doc comment, as one paragraph (what the file says it covers)."""
    m = _HEADER_RE.search(text)
    if not m:
        return "The file has no header comment."
    lines = [re.sub(r"^\s*\*\s?", "", ln).strip() for ln in m.group(1).splitlines()]
    return " ".join(ln for ln in lines if ln)


def read_spec(path: Path, rel: str, helpers: Sequence[str]) -> SpecFile:
    text = path.read_text(encoding="utf-8")
    runs = where_it_runs(rel)
    local = [n for n in _LOCAL_FN_RE.findall(text) if n not in helpers]
    known = sorted(set(helpers) | set(local))
    spec = SpecFile(rel, runs, header_of(text), widths=sorted({int(w) for w in _WIDTH_RE.findall(text)}))
    found = blocks(text)
    for b in found:
        if b.kind != "test":
            continue
        outer = [d.title for d in found if d.kind == "describe" and d.start < b.start < d.end]
        title = " › ".join([*outer, b.title])
        expects, asserts = asserts_of(b.body)
        spec.tests.append(
            TestInfo(b.line, title, steps_of(b.body, known), asserts, expects, test_runs(title, b.body, runs))
        )
    return spec


def read_specs(root: Path = ROOT) -> list[SpecFile]:
    helpers = helper_names(root)
    base = root / E2E
    return [read_spec(p, p.relative_to(base).as_posix(), helpers) for p in sorted(base.rglob("*.spec.ts"))]


# ---------------------------------------------------------------- screen sizes

VIEWPORT_SPEC = "frontend/e2e/quality/viewport.spec.ts"
_VIEWPORT_NAME_RE = re.compile(r'\{ name: "([^"]+)", width:')


def joined(items: Sequence[str]) -> str:
    """a, b and c."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def viewport_names(root: Path = ROOT) -> tuple[str, str]:
    """The screen-size spec's widths: the upright ones, and those it turns to landscape."""
    names = _VIEWPORT_NAME_RE.findall((root / VIEWPORT_SPEC).read_text(encoding="utf-8"))
    upright = [n for n in names if "landscape" not in n]
    turned = [n.replace(" landscape", "") for n in names if "landscape" in n]
    return joined(upright), joined(turned)


# ---------------------------------------------------------------- tools and versions


def lock_version(lock: dict[str, object], package: str) -> str:
    packages = lock["packages"]
    assert isinstance(packages, dict)
    entry = packages[f"node_modules/{package}"]
    assert isinstance(entry, dict)
    return str(entry["version"])


def axe_tags(root: Path = ROOT) -> list[str]:
    m = _TAGS_RE.search((root / AXE_FILE).read_text(encoding="utf-8"))
    if not m:
        raise ValueError(f"{AXE_FILE}: AXE_TAGS not found")
    return re.findall(r"\"([^\"]+)\"", m.group(1))


def chrome_version(root: Path = ROOT) -> tuple[str, str]:
    m = _CHROME_RE.search((root / CI_LOG).read_text(encoding="utf-8"))
    if not m:
        raise ValueError(f"{CI_LOG}: no Chrome for Testing line")
    return m.group(1), m.group(2)


def tool_rows(root: Path = ROOT) -> list[list[object]]:
    lock = json.loads((root / LOCK).read_text(encoding="utf-8"))
    package = json.loads((root / "frontend/package.json").read_text(encoding="utf-8"))
    chrome, build = chrome_version(root)
    return [
        ["Playwright (@playwright/test)", lock_version(lock, "@playwright/test"), "Drives the browser; runs the specs"],
        ["@axe-core/playwright", lock_version(lock, "@axe-core/playwright"), "Runs axe inside a Playwright page"],
        ["axe-core", lock_version(lock, "axe-core"), "The accessibility rules; tags " + ", ".join(axe_tags(root))],
        ["web-vitals", lock_version(lock, "web-vitals"), "Measures LCP, CLS and INP in vitals.spec.ts"],
        ["Chrome for Testing", f"{chrome} (Playwright build {build})", "The one browser, in the CI run on sprint-6"],
        ["Node", package["engines"]["node"], "engines.node in frontend/package.json"],
    ]


# ---------------------------------------------------------------- the generated files


def summary_rows(specs: Sequence[SpecFile]) -> list[list[object]]:
    rows: list[list[object]] = [
        [gh.Raw(rf"\src{{{s.path}}}"), s.runs, gh.format_number(len(s.tests)), gh.format_number(s.expects)]
        for s in specs
    ]
    rows.append(
        [
            gh.Raw(r"\textbf{Total}"),
            "",
            gh.format_number(sum(len(s.tests) for s in specs)),
            gh.format_number(sum(s.expects for s in specs)),
        ]
    )
    return rows


def _quotes(text: str) -> str:
    """Straight double quotes become curly ones, in pairs, so titles read as written."""
    out: list[str] = []
    opening = True
    for c in text:
        if c == '"':
            out.append("“" if opening else "”")
            opening = not opening
        else:
            out.append(c)
    return "".join(out)


def spec_list_tex(specs: Sequence[SpecFile]) -> str:
    """One subsubsection per spec file, each with its covers paragraph and one item per test."""
    out = [f"% Generated by docs/submission/tools/{GENERATOR} from {E2E}. Do not edit by hand; rebuild instead."]
    for s in specs:
        anchor = anchor_of(s.path)
        out.append(rf"\subsubsection{{\texorpdfstring{{\src{{{s.path}}}}}{{{s.path}}}}}\label{{08:spec:{anchor}}}")
        out.append(rf"\emph{{Runs:}} {gh.latex_escape(s.runs)}. \emph{{Covers}} (its header comment): ")
        out.append(gh.latex_escape(_quotes(s.covers)) + r"\par")
        if not s.tests:
            out.append(r"\emph{It declares no test of its own.}")
            continue
        out.append(r"\begin{itemize}[leftmargin=*,itemsep=2pt]")
        for t in s.tests:
            out.append(
                rf"\item \textbf{{Line {gh.format_number(t.line)}: {gh.latex_escape(_quotes(t.title))}}}\\"
                rf" \emph{{Steps:}} {gh.latex_escape(_quotes(t.steps))}.\\"
                rf" \emph{{Asserts:}} {gh.latex_escape(t.asserts)}."
                + (rf"\\ \emph{{Runs:}} {gh.latex_escape(t.runs)}." if t.runs != s.runs else "")
            )
        out.append(r"\end{itemize}")
    return "\n".join(out) + "\n"


def viewport_rows(specs: Sequence[SpecFile]) -> list[list[object]]:
    return [[gh.Raw(rf"\src{{{s.path}}}"), ", ".join(str(w) for w in s.widths)] for s in specs if s.widths]


def anchor_of(path: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-")


def coverage_rows(specs: Sequence[SpecFile]) -> list[list[object]]:
    return [
        [gh.Raw(rf"\src{{{s.path}}}"), gh.format_number(len(s.tests)), gh.Raw(rf"\ref{{08:spec:{anchor_of(s.path)}}}")]
        for s in specs
    ]


def generate(out: Path, root: Path = ROOT) -> list[Path]:
    specs = read_specs(root)
    tests = [t for s in specs for t in s.tests]
    all_widths = sorted({w for s in specs for w in s.widths})
    summary = gh.write_table(
        out / "spec-summary.tex",
        ["Spec file (in frontend/e2e/)", "Where it runs", "Tests", "Expect calls"],
        summary_rows(specs),
        caption="Every browser test spec: where it runs, its test declarations and its expect calls.",
        source=E2E,
        label="08:tab:spec-summary",
        generator=GENERATOR,
        colspec="L{0.38\\linewidth} L{0.31\\linewidth} r r",
        long=True,
        note="A test declared inside a loop counts once here; at run time it runs once per value.",
    )
    spec_list = gh.write_text(out / "spec-list.tex", spec_list_tex(specs))
    viewports = gh.write_table(
        out / "viewports.tex",
        ["Spec file (in frontend/e2e/)", "Widths it sets (CSS pixels)"],
        viewport_rows(specs),
        caption="Every screen width a spec sets, from the width values in its code.",
        source=E2E,
        label="08:tab:viewports",
        generator=GENERATOR,
        colspec="L{0.45\\linewidth} L{0.45\\linewidth}",
        long=True,
    )
    tools = gh.write_table(
        out / "tools.tex",
        ["Tool", "Version", "Role"],
        tool_rows(root),
        caption="The browser-test tools and their versions.",
        source=[LOCK, "frontend/package.json", AXE_FILE, CI_LOG],
        label="08:tab:tools",
        generator=GENERATOR,
        colspec="L{0.27\\linewidth} L{0.25\\linewidth} L{0.38\\linewidth}",
    )
    coverage = gh.write_table(
        out / "spec-coverage.tex",
        ["Spec file (in frontend/e2e/)", "Tests", "Section"],
        coverage_rows(specs),
        caption="Every spec file and the section that lists its tests.",
        source=E2E,
        label="08:tab:spec-coverage",
        generator=GENERATOR,
        colspec="L{0.55\\linewidth} r l",
        long=True,
    )
    chrome, _ = chrome_version(root)
    upright, turned = viewport_names(root)
    values = gh.write_values(
        out / "spec-values.tex",
        {
            "08-spec-files": len(specs),
            "08-test-decls": len(tests),
            "08-expect-calls": sum(t.expects for t in tests),
            "08-mock-spec-files": sum(1 for s in specs if s.runs.startswith("mock config (npm")),
            "08-merge-spec-files": sum(1 for s in specs if s.path.startswith("merge/")),
            "08-timing-tests": sum(1 for t in tests if t.runs.startswith("timing")),
            "08-axe-spec-files": sum(1 for s in specs if any("axe call" in t.steps for t in s.tests)),
            "08-width-count": len(all_widths),
            "08-width-min": str(min(all_widths)),
            "08-width-max": str(max(all_widths)),
            "08-axe-tag-count": len(axe_tags(root)),
            "08-chrome": chrome,
            "08-viewport-widths": upright,
            "08-viewport-landscape": turned,
        },
        source=[E2E, AXE_FILE, CI_LOG, VIEWPORT_SPEC],
        generator=GENERATOR,
    )
    return [summary, spec_list, viewports, tools, coverage, values]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
