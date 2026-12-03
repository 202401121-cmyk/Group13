"""DOC-05's generator (the design document): every number and table the document prints, read from the code.

It reads constants, enums and literal types from the backend and frontend source at the commit the clone holds (tag
sprint-6), config files, docs/modules.md, backlog/stories.yaml and the document's own Mermaid class diagrams, and writes
into docs/submission/05-design/generated/:
- values.tex: the numbers used in sentences (time limits, breaker counts, waits, limits);
- stages.tex: each stage's input, output, fallback and time limit (docs/modules.md);
- usecases.tex: the use cases, each with its pages, routes and stories;
- states.tex: every state type in the code that a state diagram draws, with its values;
- contracts.tex: every contract class, and the class diagram that draws it.

Run: python docs/submission/tools/gen_05_design.py [--out DIR] [--root DIR]
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

GENERATOR = "gen_05_design.py"
DOC = Path("docs") / "submission" / "05-design"
DEFAULT_ROOT = stories.repo_root()
DEFAULT_OUT = DEFAULT_ROOT / DOC / "generated"

# Source files, relative to the repository root.
COMMON = "backend/app/contracts/common.py"
PIPELINE_CONTRACT = "backend/app/contracts/pipeline.py"
INTERVIEW_CONTRACT = "backend/app/contracts/interview.py"
SHARE_CONTRACT = "backend/app/contracts/share.py"
BREAKER = "backend/app/db/breaker.py"
HEALTH = "backend/app/llm/health.py"
RUNS = "backend/app/api/search_runs.py"
RUN_LIMITS = "backend/app/search_run_limits.py"
SESSIONS = "backend/app/api/sessions.py"
NLI_REMOTE = "backend/app/explain/nli_remote.py"
EARLY = "backend/app/early_search.py"
SIMULATION = "backend/app/decide/simulation.py"
SCORING = "backend/app/decide/scoring.py"
AUTH_KEYS = "backend/app/auth/keys.py"
DB_SETTINGS = "backend/app/db/settings.py"
RESULTS_TYPES = "frontend/src/lib/results/types.ts"
LIVE_ADAPTER = "frontend/src/lib/results/liveAdapter.ts"
MACHINE = "frontend/src/lib/results/machine.ts"
FETCH_STREAM = "frontend/src/lib/results/fetchStream.ts"
RATE_LIMITS = "backend/config/rate_limits.yaml"
MEMORY = "backend/config/memory.yaml"
NLI = "backend/config/nli.yaml"
MODULES = "docs/modules.md"
CONTRACTS_DIR = "backend/app/contracts"
DIAGRAMS = DOC / "diagrams"

STAGES = (
    "intake",
    "criteria",
    "interview",
    "research",
    "extract",
    "match",
    "verify",
    "enrich",
    "decide",
    "explain",
    "commerce",
)

# Class diagrams, by file, and the figure label each one is shown under.
CLASS_FIGURES = {
    "class-presearch.mmd": "05:fig:class-presearch",
    "class-search.mmd": "05:fig:class-search",
    "class-account.mmd": "05:fig:class-account",
    "class-decide.mmd": "05:fig:class-decide",
}


# DOC-01's use-case list, copied unchanged so the two documents agree.
USE_CASES = DOC / "source" / "use-cases.yaml"
ACTORS = {"guest": "Guest shopper", "user": "Signed-in shopper", "member": "Team member"}

# The pages and routes that carry each use case, read from the code at tag sprint-6.
CARRIERS: dict[str, tuple[str, str]] = {
    "UC-01": (
        "index.tsx, research.tsx, s.$sessionId.brief.tsx",
        ("POST /api/presearch/intake, POST /api/presearch/{session_id}/criteria, POST /api/search/runs"),
    ),
    "UC-02": (
        "s.$sessionId.questions.tsx",
        ("POST /api/presearch/{session_id}/interview/start, /reply, /back; POST /api/presearch/{session_id}/rubric"),
    ),
    "UC-03": (
        "s.$sessionId.questions.tsx",
        "POST /api/presearch/{session_id}/interview/reply",
    ),
    "UC-04": (
        "s.$sessionId.results.tsx (ResultsView, RerankPanel)",
        "GET /api/search/runs/{search_id}; re-ranking runs in the browser",
    ),
    "UC-05": (
        "ResultsView (SourceDrawer)",
        "GET /api/search/runs/{search_id}/evidence, GET /api/me/searches/{search_id}/evidence",
    ),
    "UC-06": (
        "ResultsView (CompareView)",
        "none: in the browser",
    ),
    "UC-07": (
        "ResultsView (ExportBar)",
        "none: CSV and print to PDF in the browser",
    ),
    "UC-08": (
        "my-searches.$searchId.tsx (SharePanel), shared.$token.tsx",
        "POST and DELETE /api/me/searches/{search_id}/share, GET /api/share/{token}",
    ),
    "UC-09": (
        "my-searches.index.tsx, my-searches.$searchId.tsx",
        "GET /api/me/searches, GET /api/me/searches/{search_id}",
    ),
    "UC-10": (
        "account.tsx (MemorySection); s.$sessionId.questions.tsx",
        (
            "GET, PATCH and DELETE /api/me/preferences, GET /api/me/preferences/export, POST "
            "/api/presearch/{session_id}/interview/forget"
        ),
    ),
    "UC-11": (
        "sign-in.tsx, AccountMenu",
        "Supabase Auth in the browser; GET /api/me",
    ),
    "UC-12": (
        "account.tsx (DeleteAccountDialog), account_.deleted.tsx",
        "DELETE /api/me",
    ),
    "UC-13": (
        "s.$sessionId.results.tsx",
        ("GET /api/search/runs/{search_id}/events with last_event_id, GET /api/search/runs/{search_id}"),
    ),
    "UC-14": (
        "none: the command line",
        "none: backend/app/cli.py",
    ),
}


# --- reading the source ---------------------------------------------------------------------------------------------


def read(root: Path, rel: str | Path) -> str:
    return (root / rel).read_text(encoding="utf-8")


def _number(node: ast.expr) -> float:
    """A number literal, or + - * / of number literals (such as 2 * 60 * 60). Anything else is refused."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp):
        left, right = _number(node.left), _number(node.right)
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Div):
            return left / right
    raise ValueError(f"not a plain number: {ast.dump(node)}")


def py_constant(text: str, name: str) -> float:
    """A module-level constant such as `NAME = 30`, `NAME: float = 150` or `A, NAME = 1.0, 2.0`."""
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z_][\w, ]*?)\s*(?::\s*[^=]+)?=\s*(.+?)\s*(?:#.*)?$", line)
        if not m:
            continue
        names = [n.strip() for n in m.group(1).split(",")]
        if name not in names:
            continue
        expr = ast.parse(m.group(2), mode="eval").body
        if len(names) > 1:
            if not isinstance(expr, ast.Tuple) or len(expr.elts) != len(names):
                raise ValueError(f"{name}: the values don't match the names")
            expr = expr.elts[names.index(name)]
        return _number(expr)
    raise KeyError(f"constant {name} not found")


def py_default(text: str, name: str) -> float:
    """A parameter's default, such as `max_failures: int = 3`."""
    m = re.search(rf"\b{re.escape(name)}\s*:\s*[\w\[\]| ]+=\s*([0-9_.]+)", text)
    if not m:
        raise KeyError(f"default of {name} not found")
    return _number(ast.parse(m.group(1), mode="eval").body)


def ts_constant(text: str, name: str) -> float | list[float]:
    """`export const NAME = 60_000;` or `export const NAME = [1_000, 2_000] as const;`."""
    m = re.search(rf"export const {re.escape(name)}\s*=\s*([^;]+);", text)
    if not m:
        raise KeyError(f"constant {name} not found")
    raw = m.group(1).replace("as const", "").strip()
    if raw.startswith("["):
        return [float(v.replace("_", "")) for v in raw.strip("[]").split(",") if v.strip()]
    return float(raw.replace("_", ""))


def enum_values(text: str, cls: str) -> list[str]:
    """The string values of `class cls(StrEnum)`, in order."""
    m = re.search(rf"^class {re.escape(cls)}\(\w+\):\n((?:    .*\n|\n)+)", text, re.MULTILINE)
    if not m:
        raise KeyError(f"enum {cls} not found")
    return re.findall(r'^    [A-Z_]+ = "([^"]+)"', m.group(1), re.MULTILINE)


def literal_values(text: str, name: str) -> list[str]:
    """The values of `name = Literal[...]` or of a field `name: Literal[...]`, in order."""
    m = re.search(rf"\b{re.escape(name)}\s*[:=]\s*Literal\[(.*?)\]", text, re.DOTALL)
    if not m:
        raise KeyError(f"literal {name} not found")
    return re.findall(r'"([^"]+)"', m.group(1))


def ts_union(text: str, name: str) -> list[str]:
    """The string values of `export type name = "a" | "b";`."""
    m = re.search(rf"export type {re.escape(name)}\s*=\s*([^;]+);", text)
    if not m:
        raise KeyError(f"type {name} not found")
    return re.findall(r'"([^"]+)"', m.group(1))


def ts_statuses(text: str, name: str) -> list[str]:
    """The `status:` values of a TypeScript union of objects, such as ResearchState, in order, each once."""
    m = re.search(rf"export type {re.escape(name)}\s*=(.*?);\n\n", text, re.DOTALL)
    if not m:
        raise KeyError(f"type {name} not found")
    return list(dict.fromkeys(re.findall(r'status: "([^"]+)"', m.group(1))))


def stage_limits(text: str) -> dict[str, float]:
    """STAGE_TIME_LIMITS_S, by stage name."""
    found = dict(re.findall(r"StageName\.([A-Z]+):\s*([0-9.]+)", text))
    return {k.lower(): float(v) for k, v in found.items()}


def module_rows(text: str) -> list[list[str]]:
    """The stage rows of docs/modules.md's table: module, code, input, output, fallback, time limit."""
    rows: list[list[str]] = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 7 and cells[0] in STAGES:
            rows.append(cells[:6])
    return rows


def contract_classes(root: Path) -> list[tuple[str, str]]:
    """Every (file name, class) whose class inherits Contract, by file then line."""
    found: list[tuple[str, str]] = []
    for path in sorted((root / CONTRACTS_DIR).glob("*.py")):
        for cls in re.findall(r"^class (\w+)\(Contract\):", path.read_text(encoding="utf-8"), re.MULTILINE):
            found.append((path.name, cls))
    return found


def drawn_classes(root: Path) -> dict[str, list[str]]:
    """Each class the class diagrams draw, with the figure labels that draw it."""
    drawn: dict[str, list[str]] = {}
    for name, label in CLASS_FIGURES.items():
        text = read(root, DIAGRAMS / name)
        for cls in dict.fromkeys(re.findall(r"^\s*class (\w+)", text, re.MULTILINE)):
            drawn.setdefault(cls, []).append(label)
    return drawn


def seconds(value: float) -> str:
    """A number of seconds as the document prints it: 1.5, 30, 150."""
    return gh.format_number(int(value)) if float(value).is_integer() else gh.format_number(value)


def joined(parts: Sequence[str]) -> str:
    """1, 2 and 3."""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def breakable(text: str) -> gh.Raw:
    """Escaped text that may break after a slash, a dot or an underscore, so paths and routes fit narrow columns."""
    out = gh.latex_escape(text)
    for mark in ("/", ".", r"\_"):
        out = out.replace(mark, mark + r"\allowbreak{}")
    return gh.Raw(re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", r"\\allowbreak{}", out))


# --- the outputs ----------------------------------------------------------------------------------------------------


def values(root: Path) -> tuple[dict[str, object], list[str]]:
    common, runs, limits = read(root, COMMON), read(root, RUNS), read(root, RUN_LIMITS)
    health, breaker, sessions = read(root, HEALTH), read(root, BREAKER), read(root, SESSIONS)
    nli_remote, early, interview = read(root, NLI_REMOTE), read(root, EARLY), read(root, INTERVIEW_CONTRACT)
    types, adapter = read(root, RESULTS_TYPES), read(root, LIVE_ADAPTER)
    rate = gh.read_data(root / RATE_LIMITS)
    memory = gh.read_data(root / MEMORY)
    nli = gh.read_data(root / NLI)
    lim = stage_limits(common)
    waits = ts_constant(adapter, "RECONNECT_WAITS_MS")
    assert isinstance(waits, list)
    contracts = contract_classes(root)
    drawn = drawn_classes(root)
    out: dict[str, object] = {
        "05-search-limit-s": seconds(py_constant(common, "SEARCH_TIME_LIMIT_S")),
        "05-stage-count": len(lim),
        "05-search-stage-count": len(lim) - 3,
        "05-schema-version": re.search(r'SCHEMA_VERSION = "([^"]+)"', common).group(1),  # type: ignore[union-attr]
        "05-db-max-failures": seconds(py_default(breaker, "max_failures")),
        "05-db-cooldown-s": seconds(py_default(breaker, "cooldown_s")),
        "05-cool-min-s": seconds(py_constant(health, "COOLDOWN_MIN_S")),
        "05-cool-max-s": seconds(py_constant(health, "COOLDOWN_MAX_S")),
        "05-cool-default-s": seconds(py_constant(health, "DEFAULT_COOLDOWN_S")),
        "05-cool-failures": seconds(py_constant(health, "FAILURES_BEFORE_COOLDOWN")),
        "05-cool-window-s": seconds(py_constant(health, "FAILURE_WINDOW_S")),
        "05-cool-not-found-min": seconds(py_constant(health, "MODEL_NOT_FOUND_COOLDOWN_S") / 60),
        "05-reconnect-waits-s": joined([seconds(w / 1000) for w in waits]),
        "05-reconnect-tries": seconds(float(ts_constant(adapter, "RECONNECT_TRIES"))),  # type: ignore[arg-type]
        "05-quiet-s": seconds(float(ts_constant(types, "QUIET_AFTER_MS")) / 1000),  # type: ignore[arg-type]
        "05-page-limit-s": seconds(float(ts_constant(types, "RESEARCH_TIMEOUT_MS")) / 1000),  # type: ignore[arg-type]
        "05-workers": seconds(py_constant(runs, "DEFAULT_WORKERS")),
        "05-retry-after-s": seconds(py_constant(runs, "RETRY_AFTER_SECONDS")),
        "05-max-events": seconds(py_constant(read(root, PIPELINE_CONTRACT), "MAX_RUN_EVENTS")),
        "05-max-kept": seconds(py_constant(runs, "DEFAULT_MAX_KEPT")),
        "05-keep-min": seconds(py_constant(limits, "DEFAULT_KEEP_MINUTES")),
        "05-sweep-min": seconds(py_constant(limits, "SWEEP_EVERY_S") / 60),
        "05-session-ttl-h": seconds(py_constant(sessions, "SESSION_TTL_S") / 3600),
        "05-max-sessions": seconds(py_constant(sessions, "MAX_SESSIONS")),
        "05-max-questions": seconds(py_constant(interview, "MAX_QUESTIONS")),
        "05-max-unclear": seconds(py_constant(interview, "MAX_UNCLEAR_PER_QUESTION")),
        "05-memory-share-s": seconds(float(memory["time_share_s"])),
        "05-memory-top-k": seconds(float(memory["top_k"])),
        "05-rate-window-s": seconds(float(rate["window_seconds"])),
        "05-rate-searches": seconds(float(rate["searches_per_window"])),
        "05-rate-requests": seconds(float(rate["requests_per_window"])),
        "05-share-days": seconds(py_constant(read(root, SHARE_CONTRACT), "SHARE_DAYS")),
        "05-nli-call-s": seconds(py_constant(nli_remote, "CALL_TIMEOUT_S")),
        "05-nli-pairs": seconds(py_constant(nli_remote, "MAX_PAIRS")),
        "05-nli-wake-min": seconds(py_constant(nli_remote, "WAKE_EVERY_S") / 60),
        "05-nli-check-s": seconds(float(nli["time_limit_s"])),
        "05-nli-quoted-words": seconds(float(nli["quoted_words"])),
        "05-nli-threshold": gh.format_number(float(nli["threshold"])),
        "05-early-read-s": seconds(py_constant(early, "EARLY_READ_S")),
        "05-simulations": seconds(py_constant(read(root, SIMULATION), "SIMULATIONS")),
        "05-max-ranked": seconds(py_constant(read(root, SCORING), "MAX_RANKED")),
        "05-key-deadline-s": seconds(py_constant(read(root, AUTH_KEYS), "FETCH_DEADLINE_S")),
        "05-usecase-count": len(use_cases(root)),
        "05-contract-count": len(contracts),
        "05-contract-drawn": sum(1 for _, cls in contracts if cls in drawn),
    }
    for stage, limit in lim.items():
        out[f"05-limit-{stage}-s"] = seconds(limit)
    sources = [
        COMMON,
        PIPELINE_CONTRACT,
        BREAKER,
        HEALTH,
        RUNS,
        RUN_LIMITS,
        SESSIONS,
        INTERVIEW_CONTRACT,
        SHARE_CONTRACT,
        NLI_REMOTE,
    ]
    sources += [EARLY, SIMULATION, SCORING, AUTH_KEYS, RESULTS_TYPES, LIVE_ADAPTER, RATE_LIMITS, MEMORY, NLI]
    sources += [CONTRACTS_DIR, str(DIAGRAMS).replace("\\", "/")]
    return out, sources


def state_rows(root: Path) -> list[list[object]]:
    """Each state type in the code that a state diagram draws: figure, type, file, values."""
    pipeline, interview = read(root, PIPELINE_CONTRACT), read(root, INTERVIEW_CONTRACT)
    machine, common = read(root, MACHINE), read(root, COMMON)
    found = [
        ("05:fig:state-run", "SearchRunStatus", PIPELINE_CONTRACT, enum_values(pipeline, "SearchRunStatus")),
        ("05:fig:state-run", "StageName", COMMON, enum_values(common, "StageName")),
        ("05:fig:state-run", "ProgressEvent.status", PIPELINE_CONTRACT, literal_values(pipeline, "status")),
        ("05:fig:state-session", "StepKind", INTERVIEW_CONTRACT, literal_values(interview, "StepKind")),
        ("05:fig:state-question", "AskedQuestion.status", INTERVIEW_CONTRACT, literal_values(interview, "status")),
        ("05:fig:state-db-breaker", "BreakerState", BREAKER, literal_values(read(root, BREAKER), "BreakerState")),
        ("05:fig:state-provider", "HealthState", HEALTH, literal_values(read(root, HEALTH), "HealthState")),
        ("05:fig:state-stream", "Connection", MACHINE, ts_union(machine, "Connection")),
        ("05:fig:state-stream", "ResearchState.status", MACHINE, ts_statuses(machine, "ResearchState")),
        ("05:fig:state-stream", "readyState", FETCH_STREAM, _ready_states(read(root, FETCH_STREAM))),
    ]
    return [
        [gh.Raw(rf"\ref{{{fig}}}"), gh.Raw(rf"\code{{{name}}}"), gh.Raw(rf"\src{{{path}}}"), ", ".join(vals)]
        for fig, name, path, vals in found
    ]


def _ready_states(text: str) -> list[str]:
    return re.findall(r"^export const ([A-Z]+) = \d+;", text, re.MULTILINE)


def use_cases(root: Path) -> list[dict[str, Any]]:
    """DOC-01's use cases. Raises ValueError when they and the carriers in this file differ."""
    cases: list[dict[str, Any]] = gh.read_data(root / USE_CASES)
    ids = [c["id"] for c in cases]
    if ids != list(CARRIERS):
        raise ValueError(f"use cases differ from the carriers: {sorted(set(ids) ^ set(CARRIERS))}")
    return cases


def use_case_rows(cases: Sequence[dict[str, Any]], backlog: stories.Backlog) -> list[list[object]]:
    known = {s.id for s in backlog}
    rows: list[list[object]] = []
    for uc in cases:
        missing = [s for s in uc["stories"] if s not in known]
        if missing:
            raise ValueError(f"{uc['id']} names stories not in the backlog: {missing}")
        story_cells = gh.Raw(", ".join(rf"\story{{{s}}}" for s in uc["stories"]))
        actors = ", ".join(ACTORS[a] for a in uc["actors"])
        pages, routes = CARRIERS[uc["id"]]
        rows.append(
            [gh.Raw(rf"\usecase{{{uc['id']}}}"), uc["name"], actors, breakable(pages), breakable(routes), story_cells]
        )
    return rows


def contract_rows(root: Path) -> list[list[object]]:
    drawn = drawn_classes(root)
    rows: list[list[object]] = []
    for file, cls in contract_classes(root):
        figs = drawn.get(cls, [])
        where = gh.Raw(", ".join(rf"\ref{{{f}}}" for f in figs)) if figs else "not drawn"
        rows.append([file, gh.Raw(rf"\code{{{cls}}}"), where])
    return rows


def generate(out: Path, root: Path, backlog: stories.Backlog) -> list[Path]:
    written: list[Path] = []
    vals, sources = values(root)
    written.append(gh.write_values(out / "values.tex", vals, source=sources, generator=GENERATOR))
    written.append(
        gh.write_table(
            out / "stages.tex",
            ["Stage", "Code", "Input", "Output", "Fallback", "Time limit"],
            [[breakable(c) for c in row] for row in module_rows(read(root, MODULES))],
            caption="Each stage's contracts, fallback and time limit, in the order they run.",
            source=MODULES,
            label="05:tab:stages",
            generator=GENERATOR,
            colspec=r"L{0.09\linewidth} L{0.11\linewidth} L{0.13\linewidth} L{0.14\linewidth} "
            r"L{0.27\linewidth} L{0.08\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "usecases.tex",
            ["ID", "Goal", "Actors", "Pages (frontend/src/routes, components)", "Routes", "Stories"],
            use_case_rows(use_cases(root), backlog),
            caption="The use cases, with the pages, routes and stories that carry each one.",
            source=[USE_CASES.as_posix(), "frontend/src/routes", "backend/app/api"],
            label="05:tab:usecases",
            generator=GENERATOR,
            colspec=r"L{0.07\linewidth} L{0.11\linewidth} L{0.11\linewidth} L{0.18\linewidth} "
            r"L{0.23\linewidth} L{0.09\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "states.tex",
            ["Figure", "Type in the code", "File", "Values"],
            state_rows(root),
            caption="The state types the state diagrams draw, with their values as the code lists them.",
            source=[PIPELINE_CONTRACT, COMMON, INTERVIEW_CONTRACT, BREAKER, HEALTH, MACHINE, FETCH_STREAM],
            label="05:tab:states",
            generator=GENERATOR,
            colspec=r"L{0.08\linewidth} L{0.22\linewidth} L{0.27\linewidth} L{0.28\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "contracts.tex",
            ["File", "Contract class", "Drawn in"],
            contract_rows(root),
            caption="Every contract class, and the class diagram that draws it.",
            source=[CONTRACTS_DIR, str(DIAGRAMS).replace("\\", "/")],
            label="05:tab:contracts",
            generator=GENERATOR,
            colspec=r"L{0.22\linewidth} L{0.39\linewidth} L{0.26\linewidth}",
            long=True,
        )
    )
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="the repository root to read")
    args = parser.parse_args(argv)
    for path in generate(args.out, args.root, stories.load(root=str(args.root))):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
