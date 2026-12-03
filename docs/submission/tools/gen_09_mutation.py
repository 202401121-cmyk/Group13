"""DOC-09's generator: every number in the mutation-testing document, from the files it was measured in.

Sources (paths from the repository root):
- docs/testing/mutation-report.md: S6-6's final run (per module, run times, and every survivor with its class);
- docs/testing/mutation-first-run.json: S6-6's first run (per module, and every survivor);
- docs/testing/mutation-classes.yaml: the class people gave each survivor;
- backend/pyproject.toml, frontend/package.json, frontend/stryker.config.json, .github/workflows/nightly.yml: the
  tools, their versions, what they mutate and which tests they run;
- the new test files S6-6 added, and the mutated modules' own docstrings;
- docs/submission/09-mutation-testing/source/: saved GitHub records (PR #202 and #201, and the only nightly run with
  a mutation job, with the report it uploaded), and raw-counts.json, the counts of the raw tool results (the nightly
  artifact's mutmut .meta files and Stryker JSON, and the Stryker JSON left on the laptop of S6-6's final run);
- backend/scripts/mutation_report.py: how a raw mutmut exit code or Stryker status counts.

It writes the tables and values.tex into docs/submission/09-mutation-testing/generated/.
Run: python docs/submission/tools/gen_09_mutation.py [--root DIR] [--out DIR]
Once, to count the downloaded raw results (they are too large to commit):
  python docs/submission/tools/gen_09_mutation.py --extract-raw META_DIR NIGHTLY_JSON LAPTOP_JSON
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import re
import sys
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

GENERATOR = "gen_09_mutation.py"
DOC = "docs/submission/09-mutation-testing"
REPORT = "docs/testing/mutation-report.md"
FIRST = "docs/testing/mutation-first-run.json"
CLASSES = "docs/testing/mutation-classes.yaml"
PYPROJECT = "backend/pyproject.toml"
PACKAGE = "frontend/package.json"
STRYKER = "frontend/stryker.config.json"
NIGHTLY_YML = ".github/workflows/nightly.yml"
NIGHTLY_ID = "46930330636"
NIGHTLY_REPORT = f"{DOC}/source/nightly-{NIGHTLY_ID}-mutation-report.md"
NIGHTLY_RUN = f"{DOC}/source/nightly-{NIGHTLY_ID}-run.json"
NIGHTLY_RUNS = f"{DOC}/source/nightly-runs.json"
PR202 = f"{DOC}/source/pr-202.json"
PR201 = f"{DOC}/source/pr-201.json"
RAW = f"{DOC}/source/raw-counts.json"
SCRIPT = "backend/scripts/mutation_report.py"
DEFAULT_OUT = stories.repo_root() / DOC / "generated"

# The test files S6-6 added to kill survivors (git show --stat 3bd2d70).
NEW_TESTS = (
    "backend/tests/unit/decide/test_rules_mutants.py",
    "backend/tests/unit/decide/test_scoring_mutants.py",
    "backend/tests/unit/verify/test_combine_mutants.py",
    "backend/tests/unit/verify/test_verify_mutants.py",
    "backend/tests/unit/commerce/test_matching_mutants.py",
    "frontend/src/lib/results/refilter.mutants-a.test.ts",
    "frontend/src/lib/results/refilter.mutants-b.test.ts",
    "frontend/src/lib/results/rerank.mutants.test.ts",
)
# The worked examples (ids as in mutation-first-run.json): three killed by a new test, three equivalent.
KILLED_EXAMPLES = (
    "app.commerce.matching.x__another_edition__mutmut_12",
    "app.decide.rules.x__value_text__mutmut_1",
    "src/lib/results/refilter.ts:664:60-664:72:ArithmeticOperator:MAX_HINT + 3",
)
EQUIVALENT_EXAMPLES = (
    "app.commerce.matching.x__find__mutmut_11",
    "app.decide.decision.x_decide_with_notes__mutmut_68",
    'src/lib/results/refilter.ts:657:19-657:21:StringLiteral:"Stryker was here!"',
)
CLASS_ORDER = (
    "killed by a new test",
    "equivalent",
    "equivalent, timed out this run",
    "classed equivalent, but killed now",
    "not classified",
    "not run this time",
)
TARGET = 0.80  # P-60, approved in D-108

_PIPE = re.compile(r"(?<!\\)\|")
_SPAN = re.compile(r"(`+) ?(.*?) ?\1(?!`)")
_BREAK_AFTER = re.compile(r"(\\_|[/.,(\[:])")
_MUTATION = re.compile(r"^(?:([A-Za-z]+): )?(\S.*?) → (\S.*)$")


@dataclass(frozen=True)
class Survivor:
    """One row of a report's survivor table."""

    module: str
    line: str
    mutation: str
    cls: str
    detail: str


@dataclass(frozen=True)
class Report:
    """What a mutation-report.md holds: counts per module (in its order), run times and the survivors."""

    modules: dict[str, dict[str, int]]
    first_scores: dict[str, str]
    seconds: tuple[int, int]
    survivors: list[Survivor]


# --- reading ----------------------------------------------------------------------------------------------------------


def cells(line: str) -> list[str]:
    """A Markdown table row's cells, with an escaped pipe kept as a pipe."""
    return [c.strip().replace("\\|", "|") for c in _PIPE.split(line.strip())[1:-1]]


def ratio(counts: Mapping[str, int]) -> float:
    """The score both tools use: killed and timed out over all that ran (other left out)."""
    ran = counts["killed"] + counts["survived"] + counts["timed_out"]
    return round((counts["killed"] + counts["timed_out"]) / ran, 4)


def pct(value: float) -> gh.Raw:
    return gh.Raw(gh.format_percent(value, 1))


def read_report(text: str) -> Report:
    """Parses a report written by backend/scripts/mutation_report.py. Each module's score is checked against its
    counts, so a table that does not add up stops the build."""
    seconds = re.search(r"Run time: mutmut (\d+) s, Stryker (\d+) s\.", text)
    if seconds is None:
        raise ValueError("the report gives no run time")
    modules: dict[str, dict[str, int]] = {}
    first: dict[str, str] = {}
    survivors: list[Survivor] = []
    for line in text.splitlines():
        if not line.startswith(("| app/", "| src/")):
            continue
        row = cells(line)
        if len(row) == 9:
            counts = dict(zip(("mutants", "killed", "survived", "timed_out", "other"), map(int, row[1:6]), strict=True))
            if f"{ratio(counts):.1%}" != row[6]:
                raise ValueError(f"{row[0]}: the score {row[6]} does not match its counts")
            modules[row[0]] = counts
            first[row[0]] = row[7]
        else:
            survivors.append(Survivor(*row))
    return Report(modules, first, (int(seconds[1]), int(seconds[2])), survivors)


def read_text(root: Path, path: str) -> str:
    return (root / path).read_text(encoding="utf-8")


def read_json(root: Path, path: str) -> Any:
    return json.loads(read_text(root, path))


def docstring_line(root: Path, module: str) -> str:
    """The first sentence of a mutated module's own description (its docstring, or its first doc comment)."""
    if module.startswith("src/"):
        lines = [line.strip().lstrip("/*").strip() for line in read_text(root, f"frontend/{module}").splitlines()]
        start = next(i for i, line in enumerate(lines) if line)
    else:
        path = f"backend/{module}" + ("/__init__.py" if not module.endswith(".py") else "")
        lines = (ast.get_docstring(ast.parse(read_text(root, path))) or "").splitlines()
        start = 0
    paragraph = " ".join(lines[start : lines.index("", start) if "" in lines[start:] else len(lines)])
    return paragraph.split(": ")[0] if ": " in paragraph else paragraph.split(". ")[0].rstrip(".")


def count_tests(root: Path, path: str) -> tuple[int, int]:
    """Test functions in a Python file, or it() cases and it.each() tables in a TypeScript one."""
    text = read_text(root, path)
    if path.endswith(".py"):
        tree = ast.parse(text)
        return sum(1 for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")), 0
    return len(re.findall(r"\bit\(", text)), len(re.findall(r"\bit\.each\(", text))


def pr_facts(body: str) -> dict[str, str]:
    """The figures PR #202's description gives that no file holds: the first runs' times, the laptop's workers and
    the commit the final scores were measured on."""
    first = re.search(r"first runs took ([\d,]+) s and ([\d,]+) s", body)
    workers = re.search(r"\((\d+) workers\)", body)
    measured = re.search(r"measured on ([0-9a-f]{7})", body)
    if first is None or workers is None or measured is None:
        raise ValueError("PR #202's description no longer gives the first runs' times, workers and commit")
    return {
        "mutmut": first[1].replace(",", ""),
        "stryker": first[2].replace(",", ""),
        "workers": workers[1],
        "commit": measured[1],
    }


def step_seconds(run: Mapping[str, Any], job: str, step: str) -> int:
    for j in run["jobs"]:
        if j["name"] == job:
            for s in j["steps"]:
                if s["name"] == step:
                    start = datetime.fromisoformat(s["startedAt"].replace("Z", "+00:00"))
                    end = datetime.fromisoformat(s["completedAt"].replace("Z", "+00:00"))
                    return int((end - start).total_seconds())
    raise ValueError(f"the run has no step {step!r} in job {job!r}")


def pinned(pyproject: Mapping[str, Any], package: Mapping[str, Any]) -> dict[str, str]:
    """The tools' exact versions: mutmut from the backend's dev dependencies, Stryker from the frontend's."""
    deps = pyproject["project"]["optional-dependencies"]["dev"]
    dev = package["devDependencies"]
    return {
        "mutmut": next(d.split("==")[1] for d in deps if d.startswith("mutmut==")),
        "core": dev["@stryker-mutator/core"],
        "runner": dev["@stryker-mutator/vitest-runner"],
    }


# --- raw results ------------------------------------------------------------------------------------------------------


def stryker_mutants(path: Path) -> dict[tuple[str, str, str, str], str]:
    """Each mutant's status in a Stryker JSON report, known by file, place, mutator and replacement."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        (
            file.replace("\\", "/"),
            json.dumps(m["location"], sort_keys=True),
            m["mutatorName"],
            m.get("replacement", ""),
        ): m["status"]
        for file, entry in data["files"].items()
        for m in entry["mutants"]
    }


def by_file(mutants: Mapping[tuple[str, str, str, str], str]) -> dict[str, dict[str, int]]:
    found: dict[str, Counter[str]] = {}
    for key, status in mutants.items():
        found.setdefault(key[0], Counter())[status] += 1
    return {f: dict(sorted(c.items())) for f, c in sorted(found.items())}


def extract_raw(meta_dir: Path, nightly_json: Path, laptop_json: Path) -> dict[str, Any]:
    """The counts of the raw results: mutmut's exit codes a file (the nightly artifact's .meta files), Stryker's
    statuses a file (nightly and laptop), and each Stryker mutant's pair of outcomes, laptop then nightly."""
    meta = {
        p.relative_to(meta_dir).as_posix().removesuffix(".meta"): dict(
            sorted(
                Counter(str(c) for c in json.loads(p.read_text(encoding="utf-8"))["exit_code_by_key"].values()).items()
            )
        )
        for p in sorted(meta_dir.rglob("*.py.meta"))
    }
    nightly = stryker_mutants(nightly_json)
    laptop = stryker_mutants(laptop_json)
    if set(nightly) != set(laptop):
        raise ValueError("the two Stryker reports do not hold the same mutants")
    pairs = Counter((key[0], laptop[key], nightly[key]) for key in laptop)
    return {
        "nightly_mutmut_exit_codes": meta,
        "nightly_stryker": by_file(nightly),
        "laptop_stryker": by_file(laptop),
        "laptop_to_nightly": [[*key, n] for key, n in sorted(pairs.items())],
        "sha256": {
            "nightly_stryker": hashlib.sha256(nightly_json.read_bytes()).hexdigest(),
            "laptop_stryker": hashlib.sha256(laptop_json.read_bytes()).hexdigest(),
        },
    }


def report_script(root: Path) -> Any:
    """The project's report script, loaded so raw results count here exactly as they do there."""
    spec = importlib.util.spec_from_file_location("ss_mutation_report", root / SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def raw_modules(raw: Mapping[str, Any], script: Any) -> tuple[dict[str, Counter[str]], ...]:
    """Per module counts from the raw results: nightly mutmut, nightly Stryker, laptop Stryker."""
    mutmut: dict[str, Counter[str]] = {}
    for file, codes in raw["nightly_mutmut_exit_codes"].items():
        for code, n in codes.items():
            mutmut.setdefault(script.module_of(file), Counter())[script.mutmut_status(int(code))] += n
    found = [mutmut]
    for run in ("nightly_stryker", "laptop_stryker"):
        modules: dict[str, Counter[str]] = {}
        for file, statuses in raw[run].items():
            for status, n in statuses.items():
                modules.setdefault(file, Counter())[script.STRYKER_STATUS.get(status, "other")] += n
        found.append(modules)
    return tuple(found)


def agreed_total(raw: Mapping[str, Counter[str]], report: Report, what: str) -> int:
    """The mutants in a set of raw results, once every module's counts match the report's."""
    for module, counts in raw.items():
        expected = {k: v for k, v in report.modules[module].items() if k != "mutants" and v}
        if dict(counts) != expected:
            raise ValueError(f"{what}: the raw results of {module} do not match its report")
    return sum(sum(c.values()) for c in raw.values())


def require_all_equivalent(report: Report, module: str) -> None:
    """The document says every survivor of this module is classed equivalent: stop the build if that is not so."""
    classed = sum(1 for s in report.survivors if s.module == module and s.cls.startswith("equivalent"))
    if classed != report.modules[module]["survived"]:
        raise ValueError(f"not every survivor of {module} is classed equivalent")


# --- LaTeX ------------------------------------------------------------------------------------------------------------


def tt(text: str) -> str:
    """Code in the code font, breakable after _ / . , ( [ : so a long line wraps in a narrow column."""
    return r"\texttt{" + _BREAK_AFTER.sub(r"\1\\allowbreak{}", gh.latex_escape(text)) + "}"


def unfence(span: str) -> str | None:
    """The code inside a Markdown code span, or None when the text is not one (the report's "(nothing)" or
    "(removed)"). The first run's report fenced every span with one backtick, even code that holds backticks; later
    ones use a longer fence and a space inside. A span of backticks alone is code of one backtick fewer each side."""
    if not (span.startswith("`") and span.endswith("`")):
        return None
    if set(span) == {"`"}:
        return span[1:-1]
    n = min(len(span) - len(span.lstrip("`")), len(span) - len(span.rstrip("`")))
    inner = span[n:-n]
    return inner[1:-1] if n > 1 and inner.startswith(" ") and inner.endswith(" ") else inner


def code_cell(span: str) -> str:
    inner = unfence(span)
    if inner is None:
        return r"\textit{" + gh.latex_escape(span) + "}"
    return tt(inner) if inner else r"\textit{(empty)}"


def mutation(text: str) -> gh.Raw:
    """A report's mutation, "[Mutator: ]`before` → `after`", as the code before, an arrow and the code after."""
    m = _MUTATION.match(text)
    if m is None:
        return inline(text)
    prefix = gh.latex_escape(m[1]) + ": " if m[1] else ""
    return gh.Raw(prefix + code_cell(m[2]) + r" $\rightarrow$ " + code_cell(m[3]))


def inline(text: str) -> gh.Raw:
    """Report text with Markdown code spans (`x`) as code, and its arrow as an arrow; the rest escaped."""
    out: list[str] = []
    at = 0
    for m in _SPAN.finditer(text):
        out.append(gh.latex_escape(text[at : m.start()]))
        out.append(tt(m[2]) if m[2] else r"\textit{(empty)}")
        at = m.end()
    out.append(gh.latex_escape(text[at:]))
    return gh.Raw("".join(out).replace("→", r"$\rightarrow$"))


def right(width: float) -> str:
    """A right-aligned column of a set width, whose header may wrap."""
    return r">{\raggedleft\arraybackslash}p{" + str(width) + r"\linewidth}"


def test_file(detail: str) -> str:
    """The file of a named test: path::name (pytest) or path > group > case (Vitest)."""
    return re.split(r"::| > ", detail, maxsplit=1)[0]


# --- tables -----------------------------------------------------------------------------------------------------------


def result_rows(modules: Mapping[str, Mapping[str, int]], order: Sequence[str]) -> list[list[object]]:
    rows: list[list[object]] = []
    row: list[object]
    total = Counter[str]()
    for module in order:
        c = modules[module]
        total.update(c)
        row = [gh.Raw(tt(module)), *(gh.format_number(c[k]) for k in COUNT_KEYS), pct(ratio(c))]
        rows.append(row)
    row = [gh.Raw(r"\textbf{All modules}"), *(gh.format_number(total[k]) for k in COUNT_KEYS), pct(ratio(total))]
    rows.append(row)
    return rows


COUNT_KEYS = ("mutants", "killed", "survived", "timed_out", "other")
RESULT_HEADERS = ["Module", "Mutants", "Killed", "Survived", "Timed out", "Other", "Score"]
RESULT_SPEC = "L{0.28\\linewidth} r r r r r r"


def class_rows(survivors: Sequence[Survivor], order: Sequence[str], classes: Sequence[str]) -> list[list[object]]:
    by_module: dict[str, Counter[str]] = {m: Counter() for m in order}
    for s in survivors:
        by_module[s.module][s.cls] += 1
    rows: list[list[object]] = []
    row: list[object]
    for module in order:
        c = by_module[module]
        row = [gh.Raw(tt(module)), *(gh.format_number(c[k]) for k in classes), gh.format_number(sum(c.values()))]
        rows.append(row)
    total = Counter(s.cls for s in survivors)
    row = [gh.Raw(r"\textbf{All modules}"), *(gh.format_number(total[k]) for k in classes)]
    rows.append([*row, gh.format_number(len(survivors))])
    return rows


def present_classes(survivors: Sequence[Survivor]) -> list[str]:
    found = {s.cls for s in survivors}
    unknown = found - set(CLASS_ORDER)
    if unknown:
        raise ValueError(f"a class the generator does not know: {sorted(unknown)}")
    return [c for c in CLASS_ORDER if c in found]


def example_rows(
    ids: Sequence[str],
    expect: str,
    first: Mapping[str, Any],
    given: Mapping[str, Mapping[str, str]],
    final: Report,
) -> list[list[object]]:
    """One row per worked example: where it is, the mutation, and the test that kills it or why it is equivalent.
    Each must be classed `expect` (or that, timed out) in the final run, so an example never shows a stale class."""
    by_id = {s["id"]: s for s in first["survivors"]}
    final_class = {(s.module, s.line, " ".join(s.mutation.split())): s.cls for s in final.survivors}
    rows: list[list[object]] = []
    for ident in ids:
        s = by_id[ident]
        entry = given[ident]
        cls = final_class[(s["module"], str(s["line"]), " ".join(s["mutation"].split()))]
        if not cls.startswith(expect):
            raise ValueError(f"{ident} is {cls!r} in the final run, not {expect!r}")
        detail = next(iter(entry.values()))
        where = gh.Raw(tt(s["module"]) + r"\newline line " + gh.format_number(s["line"]))
        what = gh.Raw(tt(detail)) if "killed_by" in entry else inline(detail)
        rows.append([where, mutation(s["mutation"]), what])
    return rows


# --- the whole document -----------------------------------------------------------------------------------------------


def generate(out: Path, root: Path, backlog: stories.Backlog) -> list[Path]:
    final = read_report(read_text(root, REPORT))
    nightly = read_report(read_text(root, NIGHTLY_REPORT))
    first = read_json(root, FIRST)
    given = gh.read_data(root / CLASSES)
    pr = read_json(root, PR202)
    pr201 = read_json(root, PR201)
    facts = pr_facts(pr["body"])
    run = read_json(root, NIGHTLY_RUN)
    runs = read_json(root, NIGHTLY_RUNS)
    pyproject = tomllib.loads(read_text(root, PYPROJECT))
    config = pyproject["tool"]["mutmut"]
    stryker = read_json(root, STRYKER)
    versions = pinned(pyproject, read_json(root, PACKAGE))
    workflow = gh.read_data(root / NIGHTLY_YML)
    order = list(final.modules)
    written: list[Path] = []

    def table(
        name: str, headers: list[str], rows: list[list[object]], caption: str, source: str | list[str], **kw: Any
    ) -> None:
        written.append(
            gh.write_table(
                out / f"{name}.tex",
                headers,
                rows,
                caption=caption,
                source=source,
                label=f"09:tab:{name}",
                generator=GENERATOR,
                **kw,
            )
        )

    # Tools and what they mutate.
    table(
        "tools",
        ["Tool", "Version", "Code", "Settings", "Files it mutates"],
        [
            [
                "mutmut",
                versions["mutmut"],
                "backend (Python)",
                gh.Raw(r"\src{" + PYPROJECT + r"}, \texttt{[tool.mutmut]}"),
                gh.Raw(r"\newline ".join(tt(p) for p in config["only_mutate"])),
            ],
            [
                "Stryker (core and Vitest runner)",
                f"{versions['core']} and {versions['runner']}",
                "frontend (TypeScript)",
                gh.Raw(r"\src{" + STRYKER + "}"),
                gh.Raw(r"\newline ".join(tt(p) for p in stryker["mutate"])),
            ],
        ],
        "The mutation tools, their pinned versions and the files each mutates.",
        [PYPROJECT, PACKAGE, STRYKER],
        colspec="L{0.14\\linewidth} L{0.1\\linewidth} L{0.11\\linewidth} L{0.22\\linewidth} L{0.29\\linewidth}",
    )
    table(
        "modules",
        ["Module", "Tool", "What it does (its own description)"],
        [[gh.Raw(tt(m)), "Stryker" if m.startswith("src/") else "mutmut", docstring_line(root, m)] for m in order],
        "The mutated modules, as the report groups them, each with the first words of its own description.",
        [REPORT, "backend/app/", "frontend/src/lib/results/"],
        colspec="L{0.3\\linewidth} L{0.1\\linewidth} L{0.5\\linewidth}",
    )
    args = config["pytest_add_cli_args"]
    left_out = [a.split("=", 1) for a in args if a.startswith(("--ignore=", "--deselect="))]
    table(
        "tests-used",
        ["Tool", "Tests it runs", "How it picks them"],
        [
            [
                "mutmut",
                gh.Raw(r"\newline ".join(tt(p) for p in config["pytest_add_cli_args_test_selection"])),
                gh.Raw(
                    "pytest with "
                    + tt(" ".join(args[args.index("-m") : args.index("-m") + 2]))
                    + ", less the tests in Table~\\ref{09:tab:left-out}"
                ),
            ],
            [
                "Stryker",
                gh.Raw("the Vitest tests of " + tt(stryker["vitest"]["configFile"])),
                gh.Raw(
                    tt("coverageAnalysis: " + stryker["coverageAnalysis"])
                    + " and "
                    + tt("related: " + json.dumps(stryker["vitest"]["related"]))
                    + ": each mutant runs only the tests that reach it"
                ),
            ],
        ],
        "The tests each tool runs against its mutants.",
        [PYPROJECT, STRYKER],
        colspec="L{0.1\\linewidth} L{0.42\\linewidth} L{0.38\\linewidth}",
    )
    table(
        "left-out",
        ["How", "Test"],
        [["file left out" if flag == "--ignore" else "test left out", gh.Raw(tt(test))] for flag, test in left_out],
        "Tests left out of the mutmut run only; each still runs in CI.",
        PYPROJECT,
        colspec="L{0.16\\linewidth} L{0.76\\linewidth}",
    )
    counts = {p: count_tests(root, p) for p in NEW_TESTS}
    table(
        "new-tests",
        ["Test file (added by S6-6)", "Tests", "Table-driven groups"],
        [
            [gh.Raw(tt(p)), gh.format_number(n), gh.format_number(tables) if p.endswith(".ts") else "-"]
            for p, (n, tables) in counts.items()
        ],
        "The test files S6-6 added to kill survivors. Tests counts test functions (Python) or it() cases "
        "(TypeScript); table-driven groups counts it.each() calls, each of which runs one case per table row.",
        list(NEW_TESTS),
        colspec="L{0.6\\linewidth} r r",
    )

    # Run times.
    mutmut_s = step_seconds(run, "mutation", "mutmut (backend)")
    stryker_s = step_seconds(run, "mutation", "Stryker (frontend)")
    if (mutmut_s, stryker_s) != nightly.seconds:
        raise ValueError("the nightly run's step times differ from the times its report gives")
    sha = run["headSha"][:7]
    runs_on = workflow["jobs"]["mutation"]["runs-on"]
    table(
        "run-times",
        ["Run", "Machine", "Code measured", "mutmut (s)", "Stryker (s)"],
        [
            [
                "S6-6 first run",
                gh.Raw(r"not stated in PR~\#202"),
                gh.Raw(r"not recorded"),
                gh.format_number(int(facts["mutmut"])),
                gh.format_number(int(facts["stryker"])),
            ],
            [
                "S6-6 final run",
                f"Windows laptop, {facts['workers']} workers",
                gh.Raw(r"\texttt{" + facts["commit"] + "}"),
                gh.format_number(final.seconds[0]),
                gh.format_number(final.seconds[1]),
            ],
            [
                f"Nightly run {NIGHTLY_ID}",
                gh.Raw(r"GitHub Actions, \texttt{" + gh.latex_escape(runs_on) + "}"),
                gh.Raw(r"\texttt{" + sha + "}"),
                gh.format_number(mutmut_s),
                gh.format_number(stryker_s),
            ],
        ],
        "How long each tool took in each run on record.",
        [PR202, REPORT, NIGHTLY_RUN, NIGHTLY_YML],
        colspec="L{0.22\\linewidth} L{0.26\\linewidth} L{0.14\\linewidth} r r",
    )

    # Results per module.
    first_modules = {m: first["modules"][m] for m in order}
    table(
        "first-run",
        RESULT_HEADERS,
        result_rows(first_modules, order),
        "S6-6's first run, per module, before any new test.",
        FIRST,
        colspec=RESULT_SPEC,
    )
    table(
        "final-run",
        RESULT_HEADERS,
        result_rows(final.modules, order),
        "S6-6's final run, per module, with the new tests.",
        REPORT,
        colspec=RESULT_SPEC,
    )
    table(
        "nightly-run",
        RESULT_HEADERS,
        result_rows(nightly.modules, order),
        f"The nightly run {NIGHTLY_ID} on GitHub Actions, per module, at commit {sha}.",
        NIGHTLY_REPORT,
        colspec=RESULT_SPEC,
    )

    # The raw results behind the reports.
    raw = read_json(root, RAW)
    night_mutmut, night_stryker, laptop_stryker = raw_modules(raw, report_script(root))
    raw_totals = {
        "final-stryker": agreed_total(laptop_stryker, final, "the laptop's Stryker report"),
        "nightly-mutmut": agreed_total(night_mutmut, nightly, "the nightly mutmut files"),
        "nightly-stryker": agreed_total(night_stryker, nightly, "the nightly Stryker report"),
    }
    for module in ("app/commerce/matching.py", *(m for m in order if m.startswith("src/"))):
        require_all_equivalent(nightly, module)
    none = gh.Raw(r"\notmeasured{raw results not kept}")

    def checked(run: str, tool: str, what: str, key: str) -> list[object]:
        return [run, tool, what, gh.format_number(raw_totals[key]), "yes"]

    table(
        "raw-check",
        ["Run", "Tool", "Raw results read", "Mutants", "Match the report"],
        [
            ["First run", "both", none, "-", "-"],
            ["Final run", "mutmut", none, "-", "-"],
            checked("Final run", "Stryker", "JSON report left on the laptop", "final-stryker"),
            checked("Nightly run", "mutmut", ".meta files of the run's artifact", "nightly-mutmut"),
            checked("Nightly run", "Stryker", "JSON report of the run's artifact", "nightly-stryker"),
        ],
        "The raw tool results that could still be read, counted again and compared with each run's report, module "
        "by module.",
        [RAW, REPORT, NIGHTLY_REPORT],
        colspec="L{0.14\\linewidth} L{0.1\\linewidth} L{0.4\\linewidth} r L{0.12\\linewidth}",
    )
    pairs = Counter[tuple[str, str]]()
    pair_rows: list[list[object]] = []
    for file, before, after, n in raw["laptop_to_nightly"]:
        pairs[before, after] += n
        pair_rows.append([gh.Raw(tt(file)), before, after, gh.format_number(n)])
    table(
        "laptop-nightly",
        ["File", "On the laptop (final run)", "On Linux (nightly run)", "Mutants"],
        pair_rows,
        "Each Stryker mutant's outcome in the final run and in the nightly run, on the same mutants (Stryker's own "
        "status names).",
        RAW,
        colspec="L{0.32\\linewidth} L{0.2\\linewidth} L{0.2\\linewidth} r",
    )
    new_files = ("app/verify/community.py", "app/verify/reading.py")
    new_file_survivors = sum(raw["nightly_mutmut_exit_codes"][f].get("0", 0) for f in new_files)

    # Survivors by class.
    final_classes = present_classes(final.survivors)
    table(
        "classes-final",
        ["Module", *[c[0].upper() + c[1:] for c in final_classes], "All"],
        class_rows(final.survivors, order, final_classes),
        "Every survivor of the first run, and every new one, by its class in the final run.",
        REPORT,
        colspec="L{0.3\\linewidth} " + " ".join([right(0.13)] * len(final_classes)) + " r",
    )
    killers = Counter(test_file(s.detail) for s in final.survivors if s.cls == "killed by a new test")
    table(
        "killers",
        ["Test file", "Survivors it kills"],
        [
            [gh.Raw(tt(f)), gh.format_number(n)]
            for f, n in sorted(killers.items(), key=lambda kv: (kv[0].endswith(".ts"), kv[0]))
        ],
        "The survivors killed by a new test, by the file of the test named for each.",
        REPORT,
        colspec="L{0.7\\linewidth} r",
    )
    nightly_classes = present_classes(nightly.survivors)
    table(
        "classes-nightly",
        ["Module", *[c[0].upper() + c[1:] for c in nightly_classes], "All"],
        class_rows(nightly.survivors, order, nightly_classes),
        f"The same survivors, and every new one, by their class in the nightly run {NIGHTLY_ID}.",
        NIGHTLY_REPORT,
        colspec="L{0.15\\linewidth} " + " ".join([right(0.12)] * len(nightly_classes)) + " r",
    )
    disputed = [s for s in nightly.survivors if s.cls == "classed equivalent, but killed now"]
    table(
        "disputed",
        ["Module, line", "Mutation", "Why it was classed equivalent"],
        [[gh.Raw(tt(s.module) + r"\newline line " + s.line), mutation(s.mutation), inline(s.detail)] for s in disputed],
        "Survivors classed equivalent that a test killed in the nightly run.",
        [NIGHTLY_REPORT, CLASSES],
        note=f"Line numbers are those of commit {sha}, the code the nightly run measured.",
        colspec="L{0.16\\linewidth} L{0.3\\linewidth} L{0.44\\linewidth}",
    )

    # Worked examples.
    example_spec = "L{0.15\\linewidth} L{0.33\\linewidth} L{0.42\\linewidth}"
    example_note = (
        f"Line numbers are those of the code S6-6 measured (commit {facts['commit']}); some have moved since. "
        "For a Stryker mutant the left side is the whole line and the right side is what replaces the changed part."
    )
    table(
        "examples-killed",
        ["Module, line", "Mutation", "The new test that kills it"],
        example_rows(KILLED_EXAMPLES, "killed by a new test", first, given, final),
        "Worked examples: survivors of the first run, each with the new test that kills it.",
        [FIRST, CLASSES, REPORT],
        colspec=example_spec,
        long=True,
        note=example_note,
    )
    table(
        "examples-equivalent",
        ["Module, line", "Mutation", "Why it cannot change behaviour"],
        example_rows(EQUIVALENT_EXAMPLES, "equivalent", first, given, final),
        "Worked examples: equivalent survivors, each with the reason recorded for it.",
        [FIRST, CLASSES, REPORT],
        colspec=example_spec,
        long=True,
        note=example_note,
    )

    # Against the aim.
    def verdict(c: Mapping[str, int]) -> gh.Raw:
        return gh.Raw(pct(ratio(c)) + (" (met)" if ratio(c) >= TARGET else " (not met)"))

    table(
        "aim",
        ["Module", "First run", "Final run", "Nightly run"],
        [
            [gh.Raw(tt(m)), verdict(first_modules[m]), verdict(final.modules[m]), verdict(nightly.modules[m])]
            for m in order
        ],
        f"Each module's score against the aim of {TARGET:.0%} (P-60, approved in D-108).",
        [FIRST, REPORT, NIGHTLY_REPORT],
        colspec="L{0.34\\linewidth} L{0.18\\linewidth} L{0.18\\linewidth} L{0.18\\linewidth}",
    )

    # Values for sentences.
    first_total = Counter[str]()
    for c in first_modules.values():
        first_total.update(c)
    final_total = Counter[str]()
    for c in final.modules.values():
        final_total.update(c)
    final_counts = Counter(s.cls for s in final.survivors)
    nightly_counts = Counter(s.cls for s in nightly.survivors)
    entries = Counter(next(iter(e)) for e in given.values())
    merged = datetime.fromisoformat(pr["mergedAt"].replace("Z", "+00:00"))
    later = [r for r in runs if datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00")) > merged]
    met = {
        "first": sum(1 for c in first_modules.values() if ratio(c) >= TARGET),
        "final": sum(1 for c in final.modules.values() if ratio(c) >= TARGET),
        "nightly": sum(1 for c in nightly.modules.values() if ratio(c) >= TARGET),
    }
    lowest_first = min(order, key=lambda m: ratio(first_modules[m]))
    lowest_final = min(order, key=lambda m: ratio(final.modules[m]))
    lowest_nightly = min(order, key=lambda m: ratio(nightly.modules[m]))
    matching = "app/commerce/matching.py"
    us32 = backlog.get("US-32")
    py_tests = sum(counts[p][0] for p in NEW_TESTS if p.endswith(".py"))
    ts_tests = sum(counts[p][0] for p in NEW_TESTS if p.endswith(".ts"))
    ts_tables = sum(counts[p][1] for p in NEW_TESTS if p.endswith(".ts"))
    values: dict[str, object] = {
        "09-mutmut-version": versions["mutmut"],
        "09-stryker-version": versions["core"],
        "09-module-count": len(order),
        "09-first-mutmut-s": int(facts["mutmut"]),
        "09-first-stryker-s": int(facts["stryker"]),
        "09-final-mutmut-s": final.seconds[0],
        "09-final-stryker-s": final.seconds[1],
        "09-final-mutmut-min": round(final.seconds[0] / 60),
        "09-final-stryker-min": round(final.seconds[1] / 60),
        "09-nightly-mutmut-s": mutmut_s,
        "09-nightly-stryker-s": stryker_s,
        "09-nightly-mutmut-min": round(mutmut_s / 60),
        "09-nightly-stryker-min": round(stryker_s / 60),
        "09-speed-ratio": round(final.seconds[0] / mutmut_s),
        "09-workers": int(facts["workers"]),
        "09-measured-commit": gh.Raw(r"\texttt{" + facts["commit"] + "}"),
        "09-nightly-id": gh.Raw(NIGHTLY_ID),
        "09-nightly-commit": gh.Raw(r"\texttt{" + sha + "}"),
        "09-nightly-date": gh.format_date(run["createdAt"][:10]),
        "09-nightly-timeout-min": int(workflow["jobs"]["mutation"]["timeout-minutes"]),
        "09-nightly-runs-after": len(later),
        "09-pr202-merged": gh.format_date(pr["mergedAt"][:10]),
        "09-pr201-merged": gh.format_date(pr201["mergedAt"][:10]),
        "09-first-mutants": first_total["mutants"],
        "09-first-survived": first_total["survived"],
        "09-first-score": pct(ratio(first_total)),
        "09-first-lowest": gh.Raw(tt(lowest_first)),
        "09-first-lowest-score": pct(ratio(first_modules[lowest_first])),
        "09-first-met": met["first"],
        "09-final-mutants": final_total["mutants"],
        "09-final-survived": final_total["survived"],
        "09-final-timed-out": final_total["timed_out"],
        "09-final-score": pct(ratio(final_total)),
        "09-final-lowest": gh.Raw(tt(lowest_final)),
        "09-final-lowest-score": pct(ratio(final.modules[lowest_final])),
        "09-final-met": met["final"],
        "09-nightly-mutants": sum(c["mutants"] for c in nightly.modules.values()),
        "09-nightly-lowest": gh.Raw(tt(lowest_nightly)),
        "09-nightly-lowest-score": pct(ratio(nightly.modules[lowest_nightly])),
        "09-nightly-met": met["nightly"],
        "09-survivor-rows": len(final.survivors),
        "09-new-survivors": len(final.survivors) - len(first["survivors"]),
        "09-killed-new": final_counts["killed by a new test"],
        "09-equivalent": final_counts["equivalent"],
        "09-equivalent-timed-out": final_counts["equivalent, timed out this run"],
        "09-equivalent-all": final_counts["equivalent"] + final_counts["equivalent, timed out this run"],
        "09-killer-files": len(killers),
        "09-class-entries": len(given),
        "09-class-killed-by": entries["killed_by"],
        "09-class-equivalent": entries["equivalent"],
        "09-nightly-rows": len(nightly.survivors),
        "09-nightly-unclassified": nightly_counts["not classified"],
        "09-nightly-not-run": nightly_counts["not run this time"],
        "09-nightly-disputed": nightly_counts["classed equivalent, but killed now"],
        "09-nightly-verify-mutants": nightly.modules["app/verify"]["mutants"],
        "09-final-verify-mutants": final.modules["app/verify"]["mutants"],
        "09-matching-mutants": final.modules[matching]["mutants"],
        "09-matching-timed-out": final.modules[matching]["timed_out"],
        "09-matching-nightly-timed-out": nightly.modules[matching]["timed_out"],
        "09-stryker-mutants": raw_totals["nightly-stryker"],
        "09-timeout-survived": pairs["Timeout", "Survived"],
        "09-timeout-killed": pairs["Timeout", "Killed"],
        "09-matching-nightly-survived": nightly.modules[matching]["survived"],
        "09-new-file-survivors": new_file_survivors,
        "09-class-no-row": len(set(given) - {s["id"] for s in first["survivors"]})
        - (len(final.survivors) - len(first["survivors"])),
        "09-first-timed-out": first_total["timed_out"],
        "09-py-tests": py_tests,
        "09-ts-tests": ts_tests,
        "09-ts-tables": ts_tables,
        "09-target": gh.Raw(gh.format_percent(TARGET, 0)),
        "09-us32-title": us32.title,
        "09-us32-status": us32.status or "no status",
    }
    written.append(
        gh.write_values(
            out / "values.tex",
            values,
            source=[
                REPORT,
                FIRST,
                CLASSES,
                PYPROJECT,
                PACKAGE,
                NIGHTLY_YML,
                PR202,
                PR201,
                NIGHTLY_RUN,
                NIGHTLY_RUNS,
                RAW,
            ],
            generator=GENERATOR,
        )
    )
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=stories.repo_root(), help="the repository root")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    parser.add_argument(
        "--extract-raw",
        type=Path,
        nargs=3,
        metavar=("META_DIR", "NIGHTLY_JSON", "LAPTOP_JSON"),
        help="count raw results",
    )
    args = parser.parse_args(argv)
    if args.extract_raw:
        target = args.root / RAW
        target.write_bytes((json.dumps(extract_raw(*args.extract_raw), indent=1) + "\n").encode("utf-8"))
        print(f"wrote {target}")
        return 0
    for path in generate(args.out, args.root, stories.load(root=str(args.root))):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
