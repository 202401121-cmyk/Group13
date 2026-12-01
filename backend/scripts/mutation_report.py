"""The mutation testing report (S6-6, D-98, P-60, US-32): docs/testing/mutation-report.md, from the tools' own results.

Run from backend/, after both tools have run (docs/testing/mutation.md):
    python -m scripts.mutation_report --first-run   keeps the first run's survivors (mutation-first-run.json)
    python -m scripts.mutation_report               writes the report

It reads only what the tools wrote:
- mutmut (backend): for each mutated file, backend/mutants/<file>.meta (each mutant's exit code, and the span of the
  source it changes) and backend/mutants/<file> (the original function and each mutant of it, side by side);
- Stryker (frontend): frontend/reports/mutation/mutation.json, in the mutation-testing-report schema;
- docs/testing/mutation-classes.yaml: the class given to each survivor of the first run, written by people. Either the
  new test that kills it (`killed_by`), or `equivalent` with the reason it cannot change behaviour.

The report gives, per module, the mutants, killed, survived, timed out and the score (killed and timed out over all
that ran), first run and now; then every survivor of the first run with its line, its mutation and its class. A
survivor named as killed that still survives says so, and a survivor with no class is listed as not classified. P-60's
80% is shown beside each module's score, met or not met; it is never a gate.
"""

from __future__ import annotations

import argparse
import ast
import difflib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs

BACKEND = Path(__file__).resolve().parents[1]
REPOSITORY = BACKEND.parent
MUTANTS = BACKEND / "mutants"
STRYKER_JSON = REPOSITORY / "frontend" / "reports" / "mutation" / "mutation.json"
DOCS = REPOSITORY / "docs" / "testing"
CLASSES = DOCS / "mutation-classes.yaml"
FIRST_RUN = DOCS / "mutation-first-run.json"
REPORT = DOCS / "mutation-report.md"
TARGET = 0.80  # P-60: 80% or more a module, reported, never a gate

# The modules the report is kept by (S6-6 DECIDED 1): each mutated file, with app/verify as one.
BACKEND_MODULES = {
    "app/decide/rules.py": "app/decide/rules.py",
    "app/decide/scoring.py": "app/decide/scoring.py",
    "app/decide/decision.py": "app/decide/decision.py",
    "app/decide/variants.py": "app/decide/variants.py",
    "app/verify/": "app/verify",
    "app/commerce/matching.py": "app/commerce/matching.py",
}
FRONTEND_MODULES = ("src/lib/results/rerank.ts", "src/lib/results/refilter.ts")

# mutmut's exit codes (mutmut/stats.py, 3.9.0), as the four counts the report keeps. Anything else is "other".
MUTMUT_STATUS = {1: "killed", 3: "killed", 37: "killed", 0: "survived", 5: "survived", 33: "survived"}
MUTMUT_TIMEOUT = {36, -24, 24, 152, 255}
# Stryker's statuses (mutation-testing-report-schema): no test covering a mutant is a survivor too.
STRYKER_STATUS = {"Killed": "killed", "Survived": "survived", "NoCoverage": "survived", "Timeout": "timed_out"}


@dataclass(frozen=True)
class Mutant:
    """One mutant: where it is, what it changes, and how the tests answered."""

    id: str
    module: str
    file: str
    line: int
    mutation: str
    status: str  # killed, survived, timed_out or other


# --- reading mutmut ---------------------------------------------------------------------------------------------------


def mutmut_status(exit_code: int | None) -> str:
    if exit_code in MUTMUT_TIMEOUT:
        return "timed_out"
    return MUTMUT_STATUS.get(exit_code, "other") if exit_code is not None else "other"


def module_of(file: str) -> str | None:
    """The report's module for a backend file, or None for a file outside S6-6's scope."""
    for prefix, module in BACKEND_MODULES.items():
        if file == prefix or (prefix.endswith("/") and file.startswith(prefix)):
            return module
    return None


def _functions(source: str) -> dict[str, str]:
    """Every function's source in a module, by name (methods by their own name too)."""
    lines = source.splitlines()
    found: dict[str, str] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):  # by line, as a mutated copy holds thousands
            found[node.name] = "\n".join(lines[node.lineno - 1 : node.end_lineno])
    return found


def code(text: str) -> str:
    """Text as a Markdown code span that holds any backticks in it: a fence one backtick longer than the longest run
    inside, with a space each side when the text starts or ends with one. Empty text is shown as (nothing)."""
    if not text:
        return "(nothing)"
    fence = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def change(original: str, mutated: str) -> str:
    """The mutation as one line: the first original line that differs, and what it became."""
    before = [line.strip() for line in original.splitlines()[1:]]  # the def lines differ by name only
    after = [line.strip() for line in mutated.splitlines()[1:]]
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=before, b=after, autojunk=False).get_opcodes():
        if tag != "equal":
            old = " ".join(before[i1:i2]) or "(nothing)"
            new = " ".join(after[j1:j2]) or "(removed)"
            return f"{code(old)} → {code(new)}"
    return "(no change in the function's text)"


def read_mutmut(mutants: Path = MUTANTS) -> list[Mutant]:
    """Every mutant mutmut ran in the S6-6 files, from its meta files and its mutated copies."""
    found: list[Mutant] = []
    for meta_path in sorted(mutants.rglob("*.py.meta")):
        file = meta_path.relative_to(mutants).as_posix().removesuffix(".meta")
        module = module_of(file)
        if module is None:
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        functions = _functions((mutants / file).read_text(encoding="utf-8"))
        for key, exit_code in sorted(meta["exit_code_by_key"].items()):
            name = key.rpartition(".")[2]
            original = functions.get(name.rpartition("__mutmut_")[0] + "__mutmut_orig", "")
            span = meta["source_span_by_key"].get(key)
            mutation = change(original, functions.get(name, ""))
            found.append(Mutant(key, module, file, int(span[0]) if span else 0, mutation, mutmut_status(exit_code)))
    return found


# --- reading Stryker --------------------------------------------------------------------------------------------------


def read_stryker(report: Path = STRYKER_JSON) -> list[Mutant]:
    """Every mutant Stryker ran, from its JSON report. Its ids change from run to run, so a mutant is known by its
    place and its change: file, where it starts and ends (line and column), mutator and replacement. Two mutants can
    start at one place with the same replacement and differ only in how much they replace."""
    if not report.exists():
        return []
    data = json.loads(report.read_text(encoding="utf-8"))
    found: list[Mutant] = []
    for file, entry in sorted(data["files"].items()):
        name = file.replace("\\", "/")
        module = next((m for m in FRONTEND_MODULES if name.endswith(m)), None)
        if module is None:
            continue
        lines = entry.get("source", "").splitlines()
        for m in entry["mutants"]:
            start, end = m["location"]["start"], m["location"].get("end", m["location"]["start"])
            line, column = int(start["line"]), int(start["column"])
            where = f"{line}:{column}-{int(end['line'])}:{int(end['column'])}"
            replacement = str(m.get("replacement", ""))
            original = lines[line - 1].strip() if 0 < line <= len(lines) else ""
            ident = f"{module}:{where}:{m['mutatorName']}:{replacement}"
            mutation = f"{m['mutatorName']}: {code(original)} → {code(replacement)}"
            found.append(Mutant(ident, module, module, line, mutation, STRYKER_STATUS.get(m["status"], "other")))
    return found


# --- the numbers ------------------------------------------------------------------------------------------------------


def tally(mutants: Sequence[Mutant]) -> dict[str, dict[str, Any]]:
    """Per module: mutants, killed, survived, timed out, other, and the score (killed and timed out over all that
    ran, "other" left out: mutmut's skipped or suspicious, Stryker's compile errors)."""
    modules: dict[str, dict[str, Any]] = {}
    for m in mutants:
        counts = modules.setdefault(m.module, {"mutants": 0, "killed": 0, "survived": 0, "timed_out": 0, "other": 0})
        counts["mutants"] += 1
        counts[m.status] += 1
    for counts in modules.values():
        ran = counts["killed"] + counts["survived"] + counts["timed_out"]
        counts["score"] = round((counts["killed"] + counts["timed_out"]) / ran, 4) if ran else None
    return modules


def classes(path: Path = CLASSES) -> dict[str, dict[str, str]]:
    """The class people gave each survivor: {"killed_by": test} or {"equivalent": reason}."""
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    found: dict[str, dict[str, str]] = {}
    for key, entry in data.items():
        if not isinstance(entry, dict) or len(entry) != 1 or next(iter(entry)) not in ("killed_by", "equivalent"):
            raise ValueError(f"{path.name}: {key} needs exactly one of killed_by or equivalent")
        found[str(key)] = {k: str(v) for k, v in entry.items()}
    return found


def survivor_rows(
    first: Sequence[Mapping[str, Any]], now: Sequence[Mutant], given: Mapping[str, Mapping[str, str]]
) -> list[dict[str, Any]]:
    """Every survivor of the first run, then any new one, each with its class, checked against this run: a mutant
    named as killed that still survives says so, as does one called equivalent that a test now kills. A mutant this
    run didn't check (its tool not run, or stopped before it) is said not to have run."""
    status_now = {m.id: m.status for m in now}
    rows: list[dict[str, Any]] = []
    new = [asdict(m) for m in now if m.status == "survived" and m.id not in {s["id"] for s in first}]
    for survivor in [*first, *new]:
        entry = given.get(survivor["id"], {})
        still = status_now.get(survivor["id"])
        detail = next(iter(entry.values()), "")
        if still is None or still == "other":
            cls = "not run this time"
        elif "equivalent" in entry and still == "killed":
            cls = "classed equivalent, but killed now"
        elif "equivalent" in entry and still == "timed_out":  # slower is not another result: the class stands
            cls = "equivalent, timed out this run"
        elif "equivalent" in entry:
            cls = "equivalent"
        elif "killed_by" in entry and still in ("killed", "timed_out"):
            cls = "killed by a new test"
        elif "killed_by" in entry:
            cls = "named as killed, but it still survives"
        elif still in ("killed", "timed_out"):
            cls = "killed now, test not named"
        else:
            cls = "not classified"
        rows.append({**{k: survivor[k] for k in ("id", "module", "line", "mutation")}, "class": cls, "detail": detail})
    return rows


def first_run(mutants: Sequence[Mutant]) -> dict[str, Any]:
    """What the first run leaves: its numbers per module, and every survivor."""
    return {
        "modules": tally(mutants),
        "survivors": [asdict(m) for m in mutants if m.status == "survived"],
    }


# --- the report -------------------------------------------------------------------------------------------------------


def _score(counts: Mapping[str, Any] | None) -> str:
    if not counts or counts.get("score") is None:
        return "-"
    return f"{counts['score']:.1%}"


def markdown(
    first: Mapping[str, Any],
    now: Sequence[Mutant],
    given: Mapping[str, Mapping[str, str]],
    seconds: Mapping[str, int | None],
) -> str:
    """The report people read: the numbers per module, first run and now, then every survivor with its class."""
    modules = tally(now)
    rows = survivor_rows(first.get("survivors", []), now, given)
    lines = [
        "# Mutation testing report (S6-6, US-32)",
        "",
        "Generated by `python -m scripts.mutation_report` from mutmut's and Stryker's results. Do not edit by hand.",
        "How to run the tools: [mutation.md](mutation.md).",
        "",
        f"Run time: mutmut {_cell(seconds.get('mutmut'))} s, Stryker {_cell(seconds.get('stryker'))} s.",
        "",
        "The score is killed and timed out over every mutant that ran. P-60's 80% is reported, never a gate.",
        "",
        "| Module | Mutants | Killed | Survived | Timed out | Other | Score | First run | 80% |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    order = [*BACKEND_MODULES.values(), *FRONTEND_MODULES]
    for module in order:
        c = modules.get(module)
        if c is None:
            lines.append(f"| {module} | not run | | | | | | {_score(first.get('modules', {}).get(module))} | |")
            continue
        met = "met" if c["score"] is not None and c["score"] >= TARGET else "not met"
        lines.append(
            f"| {module} | {c['mutants']} | {c['killed']} | {c['survived']} | {c['timed_out']} | {c['other']} | "
            f"{_score(c)} | {_score(first.get('modules', {}).get(module))} | {met} |"
        )
    counts = {cls: sum(1 for r in rows if r["class"] == cls) for cls in dict.fromkeys(r["class"] for r in rows)}
    lines += [
        "",
        "## Survivors",
        "",
        "Every mutant that survived the first run, and any new survivor, with its class: killed by a new test (named), "
        "or equivalent (it cannot change behaviour, with the reason).",
        "",
        "In all: " + (", ".join(f"{n} {cls}" for cls, n in counts.items()) or "none") + ".",
        "",
        "| Module | Line | Mutation | Class | Test or reason |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {r['module']} | {r['line']} | {_md(r['mutation'])} | {r['class']} | {_md(r['detail']) or '-'} |"
        for r in sorted(
            rows, key=lambda r: (order.index(r["module"]) if r["module"] in order else 99, r["line"], r["id"])
        )
    ]
    return "\n".join(lines) + "\n"


def _cell(value: Any) -> str:
    return "-" if value is None else str(value)


def _md(text: str) -> str:
    """A table cell: no line breaks, and a pipe kept as text."""
    return " ".join(text.split()).replace("|", "\\|")


def main(
    argv: Sequence[str] | None = None,
    mutants: Path = MUTANTS,
    stryker: Path = STRYKER_JSON,
    classes_path: Path = CLASSES,
    first_path: Path = FIRST_RUN,
    report: Path = REPORT,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.mutation_report", description=(__doc__ or "").splitlines()[0]
    )
    parser.add_argument("--first-run", action="store_true", help="keep this run's survivors as the first run's")
    parser.add_argument("--mutmut-seconds", type=int, default=None, help="how long mutmut's run took")
    parser.add_argument("--stryker-seconds", type=int, default=None, help="how long Stryker's run took")
    args = parser.parse_args(argv)
    now = [*read_mutmut(mutants), *read_stryker(stryker)]
    if not now:
        print("No mutation results found: run mutmut (backend/) and Stryker (frontend/) first.", file=sys.stderr)
        return 1
    if args.first_run:
        first_path.parent.mkdir(parents=True, exist_ok=True)
        first_path.write_bytes((json.dumps(first_run(now), indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        print(f"Kept the first run: {sum(1 for m in now if m.status == 'survived')} survivors")
        return 0
    first = json.loads(first_path.read_text(encoding="utf-8")) if first_path.exists() else first_run(now)
    seconds = {"mutmut": args.mutmut_seconds, "stryker": args.stryker_seconds}
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_bytes(markdown(first, now, classes(classes_path), seconds).encode("utf-8"))
    for module, c in tally(now).items():
        print(f"{module}: {c['mutants']} mutants, score {_score(c)}")
    print(f"Written: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
