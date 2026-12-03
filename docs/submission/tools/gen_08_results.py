"""DOC-08's results generator: what the browser tests showed, from recorded runs only (nothing is re-measured).

It writes, into docs/submission/08-gui-testing/generated/:

- `merge-tests.tex`: each merge-suite test with its time in the CI run on sprint-6 and in the release check's two runs;
- `axe-rows.tex`: every page and state the final journeys run axe on, light and dark, with its result;
- `mock-runs.tex`: every recorded full run of the mock suite (it is not in CI), with its counts;
- `flaky.tex`: the known flaky tests, what happened, the fix and where each stands;
- `performance.tex` and `bundle.tex`: INP, LCP, the re-rank, fonts and first-load JavaScript, against their budgets;
- `screens.tex`: the saved screenshots of every screen (docs/design/ui/), by width and theme;
- `result-values.tex`: the numbers used in sentences.

Sources: the CI log extract and run list in docs/submission/08-gui-testing/source/, the pull request descriptions saved
there (gh pr view), the release checks in docs/reviews/, docs/frontend-design.md, docs/usability-test.md, the specs.

Run: python docs/submission/tools/gen_08_results.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import gen_08_specs as specs
import gen_helpers as gh
import stories

GENERATOR = "gen_08_results.py"
ROOT = stories.repo_root()
DEFAULT_OUT = ROOT / "docs" / "submission" / "08-gui-testing" / "generated"
SRC = "docs/submission/08-gui-testing/source"
CI_LOG = f"{SRC}/merge-e2e-8cb6d25.txt"
RUNS = f"{SRC}/merge-e2e-runs.json"
RUN_1 = "docs/reviews/sprint-6-check/e2e-merge-run-1.txt"
RUN_2 = "docs/reviews/sprint-6-check/e2e-merge-run-2.txt"
CHECK_2 = "docs/reviews/sprint-2-check.md"
CHECK_5 = "docs/reviews/sprint-5-check.md"
CHECK_6 = "docs/reviews/sprint-6-check.md"
DESIGN = "docs/frontend-design.md"
UI = "docs/design/ui"
USABILITY = "docs/usability-test.md"
VITALS = "frontend/e2e/quality/vitals.spec.ts"
RERANK = "frontend/e2e/quality/rerank.spec.ts"
BUNDLE = "frontend/e2e/quality/bundle.spec.ts"
LAYOUT = "frontend/e2e/quality/layout.ts"
COMMIT = "sprint-6"

_TEST_RE = re.compile(r"(?:ok|✓)\s+\d+ \[chromium\] › e2e[\\/](\S+?):(\d+):\d+ › (.+) \(([\d.]+)s\)\s*$")
_TOTAL_RE = re.compile(r"(\d+) passed \(([\d.]+)m\)")
_A11Y_RE = re.compile(r"\[a11y\] (\w), (.+?) \| (light|dark) \| (.+?)\s*$")
_COUNT_RE = re.compile(r"(\d[\d,]*) (passed|failed|skipped|did not run)")


def read(root: Path, rel: str) -> str:
    return (root / rel).read_text(encoding="utf-8")


def pr_body(root: Path, number: int) -> str:
    return str(json.loads(read(root, f"{SRC}/pr-{number}.json"))["body"])


def pr_merged(root: Path, number: int) -> str:
    return gh.format_date(str(json.loads(read(root, f"{SRC}/pr-{number}.json"))["mergedAt"]))


def find(pattern: str, text: str, where: str, flags: int = 0) -> re.Match[str]:
    """The first match of a pattern, or a clear error naming the source: a source that changed must stop the build."""
    m = re.search(pattern, text, flags)
    if not m:
        raise ValueError(f"{where}: no match for {pattern!r}")
    return m


# ---------------------------------------------------------------- the merge suite: CI and the release check


@dataclass(frozen=True)
class MergeRun:
    tests: dict[str, float]  # "spec:line" -> seconds
    titles: dict[str, str]
    passed: int
    minutes: float
    axe: list[tuple[str, str, str, str]]  # journey, page, theme, result


def parse_merge_log(text: str, where: str) -> MergeRun:
    tests: dict[str, float] = {}
    titles: dict[str, str] = {}
    axe: list[tuple[str, str, str, str]] = []
    for line in text.splitlines():
        t = _TEST_RE.search(line)
        if t:
            key = f"{t.group(1).replace(chr(92), '/')}:{t.group(2)}"
            tests[key] = float(t.group(4))
            titles[key] = t.group(3)
        a = _A11Y_RE.search(line)
        if a:
            axe.append((a.group(1), a.group(2), a.group(3), a.group(4)))
    total = find(_TOTAL_RE.pattern, text, where)
    return MergeRun(tests, titles, int(total.group(1)), float(total.group(2)), axe)


def merge_rows(ci: MergeRun, run1: MergeRun, run2: MergeRun) -> list[list[object]]:
    return [
        [
            gh.Raw(rf"\src{{{key}}}"),
            ci.titles[key],
            gh.format_number(ci.tests[key], 1),
            gh.format_number(run1.tests[key], 1),
            gh.format_number(run2.tests[key], 1),
        ]
        for key in ci.tests
    ]


def axe_rows(ci: MergeRun, run1: MergeRun, run2: MergeRun) -> list[list[object]]:
    """One row per page or state: the journey, the page, light and dark in CI, and both release-check runs."""
    local = {(j, p, t): r for j, p, t, r in run1.axe + run2.axe if r != "pass"}
    rows: list[list[object]] = []
    seen: dict[tuple[str, str], dict[str, str]] = {}
    for journey, page, theme, result in ci.axe:
        seen.setdefault((journey, page), {})[theme] = result
    for (journey, page), by_theme in seen.items():
        bad = [t for t in ("light", "dark") if (journey, page, t) in local]
        rows.append(
            [
                journey,
                page,
                by_theme.get("light", "not run"),
                by_theme.get("dark", "not run"),
                "pass in both" if not bad else "violations: " + ", ".join(bad),
            ]
        )
    return rows


def merge_runs(root: Path) -> dict[str, object]:
    runs = json.loads(read(root, RUNS))
    on_tag = [r for r in runs if r["headSha"].startswith("8cb6d25")]
    dates = sorted(r["createdAt"] for r in runs)
    return {
        "08-merge-runs": len(runs),
        "08-merge-success": sum(1 for r in runs if r["conclusion"] == "success"),
        "08-merge-first": gh.format_date(dates[0]),
        "08-merge-last": gh.format_date(dates[-1]),
        "08-merge-tag-run": str(on_tag[0]["databaseId"]),
    }


# ---------------------------------------------------------------- the mock suite: recorded full runs


@dataclass(frozen=True)
class RecordedRun:
    label: str
    source: str
    row_start: str  # the Markdown table row starts with this text
    cell: int  # which cell holds the result (1 is the first)


MOCK_RUNS = (
    RecordedRun("Sprint 2 check, the counted run", CHECK_2, "| Frontend end-to-end, mock |", 3),
    RecordedRun("Sprint 2 check, re-check alone on the machine", CHECK_2, "| The whole mock suite, once, alone", 3),
    RecordedRun("Sprint 2 check, integration re-check", CHECK_2, "| Frontend end-to-end, mock, alone on the", 3),
    RecordedRun("Sprint 5 check, the counted run", CHECK_5, "| Frontend browser suite, mock mode", 3),
    RecordedRun("PR #165 (US-33), final full run", f"{SRC}/pr-165.json", "| `npm run test:e2e` (mock) |", 2),
    RecordedRun("PR #185 (US-23)", f"{SRC}/pr-185.json", "| e2e (`npm run test:e2e`, mock mode) |", 2),
    RecordedRun("PR #210 (US-33 redesign)", f"{SRC}/pr-210.json", "| Browser tests (axe AA", 3),
)


def result_cell(root: Path, run: RecordedRun) -> str:
    text = read(root, run.source)
    if run.source.endswith(".json"):
        text = str(json.loads(text)["body"])
    row = next((ln for ln in text.splitlines() if ln.startswith(run.row_start)), None)
    if row is None:
        raise ValueError(f"{run.source}: no row starting {run.row_start!r}")
    cell = row.split("|")[run.cell].strip()
    return cell.split(". ")[0]  # the first sentence only: later ones talk about other runs


def counts(cell: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for n, kind in _COUNT_RE.findall(cell):
        found.setdefault(kind, int(n.replace(",", "")))
    return found


KINDS = ("passed", "failed", "skipped", "did not run")


def mock_rows(root: Path) -> list[list[object]]:
    rows: list[list[object]] = []
    for run in MOCK_RUNS:
        c = counts(result_cell(root, run))
        row: list[object] = [run.label]
        rows.append(
            row
            + [
                gh.format_number(c[k]) if k in c else "not given"
                for k in ("passed", "failed", "skipped", "did not run")
            ]
            + [gh.Raw(rf"\src{{{run.source}}}")]
        )
    return rows


# ---------------------------------------------------------------- flaky tests


def last_change(root: Path, rel: str) -> str:
    """The last commit at the tag that changed a file: short hash and date."""
    out = subprocess.run(
        ["git", "-C", str(root), "log", "-1", "--format=%h %cs", COMMIT, "--", rel],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return f"{out[0]} ({gh.format_date(out[1])})"


def line_of(spec_list: Sequence[specs.SpecFile], path: str, title_part: str) -> str:
    spec = next(s for s in spec_list if s.path == path)
    test = next(t for t in spec.tests if title_part in t.title)
    return f"{path}:{test.line}"


def flaky_rows(root: Path, spec_list: Sequence[specs.SpecFile]) -> list[list[object]]:
    check2 = read(root, CHECK_2)
    check5 = read(root, CHECK_5)
    pr165 = pr_body(root, 165)
    pr185 = pr_body(root, 185)
    fps = find(r"measured (\d+) frames a\s+second against at least (\d+)", check2, CHECK_2)
    refps = find(r"\| (\d+) frames a second at normal CPU speed, against at least", check2, CHECK_2)
    load = find(r"INP median (\d+) ms, re-rank ([\d.]+)[–-]([\d.]+) s", pr165, "pr-165")
    retries = find(r"retries: (\d+)", read(root, RERANK), RERANK)
    clock = find(r"`(clock\.pauseAt: Cannot fast-forward to the past)`", check5, CHECK_5)
    timeout = find(r"It timed out at (\d+) s", check5, CHECK_5)
    focus = find(r"not focused\s+within (\d+) s", check5, CHECK_5)
    find(r"clock\.pauseAt: Cannot fast-forward to the past", pr185, "pr-185")
    memory = "frontend/e2e/quality/memory.spec.ts"
    account = "frontend/e2e/quality/account.spec.ts"
    return [
        [
            gh.Raw(rf"\src{{{line_of(spec_list, 'quality/motion.spec.ts', 'typing is never dropped')}}}"),
            f"Sprint 2 check (F-5): {fps.group(1)} frames a second against at least {fps.group(2)}, on a busy laptop.",
            "#76 starts measuring once the page has settled (network idle, fonts loaded); the threshold is unchanged.",
            f"Fixed: the re-check measured {refps.group(1)} frames a second.",
        ],
        [
            gh.Raw(r"the two @timing tests (\src{quality/vitals.spec.ts}, \src{quality/rerank.spec.ts})"),
            f"In a full parallel run, other browsers took the CPU: INP median {load.group(1)} ms and a 50-product "
            f"re-rank of {load.group(2)} to {load.group(3)} s; alone they pass.",
            "#165 moves them to their own project, run after the rest on one worker; INP is the median of 5 runs; "
            f"the re-rank test has retries set to {retries.group(1)}, and a retried pass is reported as flaky.",
            "Fixed in its own project. When any other test fails, the timing project does not run (Sprint 5 check).",
        ],
        [
            gh.Raw(rf"\src{{{line_of(spec_list, 'quality/memory.spec.ts', 'the list, a change, Undo')}}}"),
            "On a busy machine axe outlasted the 5-second Undo and the test timed out (#165). Later: "
            f"{clock.group(1)} in the Sprint 5 check (S5-F7) and in #185's run.",
            "#165 holds the page clock still while axe runs.",
            f"Open: no fix recorded after S5-F7. Last change to the file at {COMMIT}: {last_change(root, memory)}.",
        ],
        [
            gh.Raw(
                rf"\src{{{line_of(spec_list, 'quality/memory.spec.ts', 'a priority changes with its number box')}}}"
            ),
            f"Sprint 5 check (S5-F7): the Change button was not focused within {focus.group(1)} s, in the full run "
            "only.",
            "None recorded.",
            f"Open: no fix recorded. Last change to the file at {COMMIT}: {last_change(root, memory)}.",
        ],
        [
            gh.Raw(
                rf"\src{{{line_of(spec_list, 'quality/account.spec.ts', 'signed in: My searches, a saved result')}}}"
            ),
            f"Sprint 5 check (S5-F7): timed out at {timeout.group(1)} s in the full run only.",
            "None recorded.",
            f"Open: no fix recorded. Last change to the file at {COMMIT}: {last_change(root, account)}.",
        ],
    ]


# ---------------------------------------------------------------- performance seen by the user


def perf_rows(root: Path) -> list[list[object]]:
    pr210 = pr_body(root, 210)
    vitals = read(root, VITALS)
    inp_lcp = find(r"\| INP, LCP \| (\d+) ms, ([\d,]+) ms \| (\d+) ms, ([\d,]+) ms \|", pr210, "pr-210")
    rerank = find(r"\| Re-rank of 50 products, CPU slowed 4× \| ([\d–-]+) ms \| about ([\d,]+) ms", pr210, "pr-210")
    lcp_budget = find(r"expect\.soft\(v\.LCP!\)\.toBeLessThanOrEqual\(([\d_]+)\)", vitals, VITALS)
    inp_budget = find(r'expect\(median, "median INP of 5 runs"\)\.toBeLessThanOrEqual\((\d+)\)', vitals, VITALS)
    rerank_budget = find(r"const BUDGET_MS = ([\d_]+);", read(root, RERANK), RERANK)
    fonts = find(r"downloads\s+about (\d+) KB of fonts, under the (\d+) KB budget", read(root, DESIGN), DESIGN)
    return [
        [
            "INP, questions page, CPU slowed 4×",
            f"{inp_budget.group(1)} ms (median of 5)",
            f"{inp_lcp.group(1)} ms",
            f"{inp_lcp.group(3)} ms",
        ],
        [
            "LCP, home page, CPU slowed 4×",
            f"{gh.format_number(int(lcp_budget.group(1).replace('_', '')))} ms",
            f"{inp_lcp.group(2)} ms",
            f"{inp_lcp.group(4)} ms",
        ],
        [
            "Re-rank of 50 products, CPU slowed 4×",
            f"{gh.format_number(int(rerank_budget.group(1).replace('_', '')))} ms",
            f"{rerank.group(1)} ms",
            f"about {rerank.group(2)} ms",
        ],
        ["Fonts downloaded by the home page", f"{fonts.group(2)} KB", "not recorded", f"about {fonts.group(1)} KB"],
    ]


def bundle_rows(root: Path) -> list[list[object]]:
    budget = find(r"const BUDGET_KB = (\d+);", read(root, BUNDLE), BUNDLE).group(1)
    line210 = find(r"\(budget 170 KB, unchanged\):\*\* (.+?)\.\s*$", pr_body(root, 210), "pr-210", re.MULTILINE)
    line212 = find(r"\*\*Bundle \(budget 170 KB\):\*\* (.+?)\.\s*$", pr_body(root, 212), "pr-212", re.MULTILINE)
    after = dict(_routes(line212.group(1)))
    return [
        [route, f"{kb} KB", f"{after[route]} KB" if route in after else "not recorded", f"{budget} KB"]
        for route, kb in _routes(line210.group(1))
    ]


_ROUTE_ALIASES = {"shared page": "shared"}


def _routes(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for part in text.split(", "):
        m = find(r"^(.+?) ([\d.]+)(?: KB)?$", part.strip(), "a bundle list")
        out.append((_ROUTE_ALIASES.get(m.group(1), m.group(1)), m.group(2)))
    return out


# ---------------------------------------------------------------- screenshots and usability


def screen_rows(root: Path) -> tuple[list[list[object]], int]:
    files = sorted(p.name for p in (root / UI).glob("*.webp"))
    found: dict[str, set[str]] = {}
    for name in files:
        m = find(r"^(.+)-(\d+)-(light|dark)\.webp$", name, UI)
        found.setdefault(m.group(1), set()).add(f"{m.group(2)}-{m.group(3)}")
    cols = ("390-light", "390-dark", "1440-light", "1440-dark")
    rows: list[list[object]] = [
        [screen, *("yes" if c in have else "no" for c in cols)] for screen, have in found.items()
    ]
    return rows, len(files)


def usability(root: Path) -> tuple[int, int]:
    """How many of the testers T1 to T5 have any result written in docs/usability-test.md."""
    rows = [ln for ln in read(root, USABILITY).splitlines() if re.match(r"^\| T\d \|", ln)]
    filled = sum(1 for ln in rows if any(c.strip() for c in ln.split("|")[2:-1]))
    return len(rows), filled


# ---------------------------------------------------------------- the generated files


def generate(out: Path, root: Path = ROOT) -> list[Path]:
    ci = parse_merge_log(read(root, CI_LOG), CI_LOG)
    run1 = parse_merge_log(read(root, RUN_1), RUN_1)
    run2 = parse_merge_log(read(root, RUN_2), RUN_2)
    spec_list = specs.read_specs(root)
    screens, ui_files = screen_rows(root)
    testers, filled = usability(root)
    backlog = stories.load(root=str(root))
    written = [
        gh.write_table(
            out / "merge-tests.tex",
            ["Test (spec:line)", "Title", "CI (s)", "Run 1 (s)", "Run 2 (s)"],
            merge_rows(ci, run1, run2),
            caption="The merge suite's tests and their times: in CI on sprint-6, and in the release check's two runs.",
            source=[CI_LOG, RUN_1, RUN_2],
            label="08:tab:merge-tests",
            generator=GENERATOR,
            colspec="L{0.22\\linewidth} L{0.41\\linewidth} r r r",
        ),
        gh.write_table(
            out / "axe-rows.tex",
            ["Journey", "Page or state", "Light (CI)", "Dark (CI)", "Release check runs"],
            axe_rows(ci, run1, run2),
            caption="axe on every page and state of the four final journeys.",
            source=[CI_LOG, RUN_1, RUN_2],
            label="08:tab:axe-rows",
            generator=GENERATOR,
            colspec="c L{0.36\\linewidth} l l L{0.2\\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "mock-runs.tex",
            ["Recorded run", "Passed", "Failed", "Skipped", "Did not run", "Where it is recorded"],
            mock_rows(root),
            caption="Every recorded full run of the mock-mode suite (CI does not run it).",
            source=[CHECK_2, CHECK_5, f"{SRC}/pr-165.json", f"{SRC}/pr-185.json", f"{SRC}/pr-210.json"],
            label="08:tab:mock-runs",
            generator=GENERATOR,
            colspec="L{0.21\\linewidth} r r r r L{0.24\\linewidth}",
            note='"not given": the record does not state that count.',
        ),
        gh.write_table(
            out / "flaky.tex",
            ["Test", "What happened", "Fix", "Where it stands"],
            flaky_rows(root, spec_list),
            caption="Known flaky browser tests and their fixes.",
            source=[CHECK_2, CHECK_5, f"{SRC}/pr-165.json", f"{SRC}/pr-185.json", RERANK],
            label="08:tab:flaky",
            generator=GENERATOR,
            colspec="L{0.19\\linewidth} L{0.26\\linewidth} L{0.23\\linewidth} L{0.19\\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "performance.tex",
            ["Measure", "Budget (in the spec)", "Before #210", "After #210"],
            perf_rows(root),
            caption="Speed seen by the user, from the redesign's record, against the budgets in the specs.",
            source=[f"{SRC}/pr-210.json", DESIGN, VITALS, RERANK],
            label="08:tab:performance",
            generator=GENERATOR,
            colspec="L{0.36\\linewidth} L{0.2\\linewidth} l l",
        ),
        gh.write_table(
            out / "bundle.tex",
            ["Route", "After #210", "After #212", "Budget"],
            bundle_rows(root),
            caption="First-load JavaScript, gzipped, per route, against the budget in the bundle spec.",
            source=[f"{SRC}/pr-210.json", f"{SRC}/pr-212.json", BUNDLE],
            label="08:tab:bundle",
            generator=GENERATOR,
            colspec="l r r r",
        ),
        gh.write_table(
            out / "screens.tex",
            ["Screen", "390 light", "390 dark", "1440 light", "1440 dark"],
            screens,
            caption="Saved screenshots of every screen after the redesign, by width and theme.",
            source=UI,
            label="08:tab:screens",
            generator=GENERATOR,
            colspec="l c c c c",
            long=True,
        ),
    ]
    us33 = backlog.get("US-33")
    contrast = find(
        r"Every pair of text and surface is at least ([\d.]+:1), and every control's\s+edge at least ([\d.]+:1)",
        read(root, DESIGN),
        DESIGN,
    )
    widths = sorted(
        {
            int(r)
            for r in re.findall(r"-(\d+)-(?:light|dark)\.webp", " ".join(p.name for p in (root / UI).glob("*.webp")))
        }
    )
    last_mock = counts(result_cell(root, MOCK_RUNS[-1]))["passed"]
    min_target = find(r"export const MIN_TARGET = (\d+);", read(root, LAYOUT), LAYOUT).group(1)
    values: dict[str, object] = {
        **merge_runs(root),
        "08-ci-passed": ci.passed,
        "08-ci-minutes": gh.format_number(ci.minutes, 1),
        "08-ci-tests": len(ci.tests),
        "08-run1-passed": run1.passed,
        "08-run2-passed": run2.passed,
        "08-axe-rows": len(ci.axe),
        "08-axe-pages": len({(j, p) for j, p, _, _ in ci.axe}),
        "08-axe-fails": sum(1 for *_, r in ci.axe + run1.axe + run2.axe if r != "pass"),
        "08-run-axe-rows": len(run1.axe),
        "08-ui-files": ui_files,
        "08-ui-screens": len(screens),
        "08-testers": testers,
        "08-testers-filled": filled,
        "08-us33-status": us33.status or "",
        "08-min-target": min_target,
        "08-text-contrast": contrast.group(1),
        "08-edge-contrast": contrast.group(2),
        "08-ui-widths": " and ".join(str(w) for w in widths),
        "08-journeys": sum(1 for k in ci.tests if k.startswith("merge/final-journeys")),
        "08-last-mock-passed": last_mock,
        "08-pr165-merged": pr_merged(root, 165),
        "08-pr210-merged": pr_merged(root, 210),
        "08-pr212-merged": pr_merged(root, 212),
    }
    written.append(
        gh.write_values(
            out / "result-values.tex",
            values,
            source=[CI_LOG, RUNS, RUN_1, RUN_2, UI, USABILITY, CHECK_6, LAYOUT, SRC],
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
