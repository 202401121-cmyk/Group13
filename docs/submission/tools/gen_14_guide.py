"""DOC-14's generator: the tables and numbers of the installation and user guide.

It reads, from the repository root:
- `.env.example` and `frontend/.env.example`: every variable name, its group and the comment above it (never a value);
- `render.yaml`: the two Render services and the variables each one takes;
- `supabase/migrations/`: the migrations, in the order they run;
- `backend/pyproject.toml`, `frontend/package.json`, `.github/workflows/ci.yml`: the versions to install;
- `backend/config/rate_limits.yaml`: the search limit a notice talks about;
- `docs/submission/14-guide/source/clean-run.json`: what ran on a clean clone of the tag, and its results;
- `docs/submission/14-guide/source/ci-sprint-6.json`: the CI runs on the tagged commit;
- `docs/submission/14-guide/source/coverage-map.yaml` with `backlog/stories.yaml` and the release check (stories.py):
  the coverage tables.

It writes .tex files into docs/submission/14-guide/generated/.
Run: python docs/submission/tools/gen_14_guide.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

GENERATOR = "gen_14_guide.py"
ROOT = stories.repo_root()
DOC = "docs/submission/14-guide"
DEFAULT_OUT = ROOT / DOC / "generated"

ENV_ROOT = ".env.example"
ENV_FRONT = "frontend/.env.example"
RENDER = "render.yaml"
MIGRATIONS = "supabase/migrations"
PYPROJECT = "backend/pyproject.toml"
PACKAGE = "frontend/package.json"
CI = ".github/workflows/ci.yml"
RATE = "backend/config/rate_limits.yaml"
CLEAN = f"{DOC}/source/clean-run.json"
CI_RECORD = f"{DOC}/source/ci-sprint-6.json"
COVERAGE = f"{DOC}/source/coverage-map.yaml"
SETUP = "docs/setup.md"
DEPLOY = "docs/deploy.md"
DATABASE = "docs/database.md"
RESEARCH = "backend/config/research.yaml"
INTERVIEW = "backend/app/contracts/interview.py"
SHARE = "backend/app/contracts/share.py"
REQUEST_TYPES = "frontend/src/lib/request/types.ts"
RESULTS_VIEW = "frontend/src/components/results/ResultsView.tsx"
RESULTS_ROUTE = "frontend/src/routes/s.$sessionId.results.tsx"
RESULT_TYPES = "frontend/src/lib/results/types.ts"
LIVE = "frontend/src/lib/results/liveAdapter.ts"
CLIENT = "frontend/src/lib/api/client.ts"
PRIMITIVES = "frontend/src/components/results/primitives.tsx"
SEARCH_RUNS = "backend/app/api/search_runs.py"
SEARCH_WAIT = "frontend/src/lib/results/searchWait.ts"
PROMO = "frontend/src/lib/results/promotional.ts"

# What the shopper may read when something goes wrong: (file, pattern with the message as group 1, when it shows,
# what to do). The message is copied from the code, so the guide can't misquote it.
NOTICES: tuple[tuple[str, str, str, str], ...] = (
    (CLIENT, r'limited:\s*\n?\s*"([^"]+)"', "The search limit is reached.", "Wait for the count-down, then try again."),
    (
        SEARCH_WAIT,
        r'^/\*\* "(You can search again in \d+ seconds\.)" \*/',
        "Under a search-limit message; the number counts down.",
        "Wait until it reaches zero.",
    ),
    (
        SEARCH_RUNS,
        r'^BUSY = "([^"]+)"',
        "As many searches as the server allows are already running.",
        "Try again in a moment.",
    ),
    (
        RESULTS_ROUTE,
        r'quiet: "([^"]+)"',
        "No progress news has arrived for a while.",
        "Press \u201cReload the result\u201d.",
    ),
    (
        RESULTS_ROUTE,
        r'unreachable: "([^"]+)"',
        "Reloading the result failed too.",
        "Check your connection, then reload again.",
    ),
    (
        RESULTS_ROUTE,
        r'\? "(We lost the connection while researching\. [^"]+)"',
        "The progress stream could not be opened again.",
        "Check your connection and start the research again.",
    ),
    (CLIENT, r'network: "([^"]+)"', "The server could not be reached.", "Check your connection and try again."),
    (CLIENT, r'timeout: "([^"]+)"', "A call took too long.", "Try again."),
    (CLIENT, r'expired: "([^"]+)"', "The session is gone.", "Start a new search."),
    (CLIENT, r'server: "([^"]+)"', "The server hit an error.", "Try again."),
    (
        PRIMITIVES,
        r'LLM_UNAVAILABLE_TEXT =\s*\n\s*"([^"]+)"',
        "Every AI service failed.",
        "Press \u201cTry again\u201d later.",
    ),
    (
        PRIMITIVES,
        r"^\s*(This result isn't saved\.[^\n]+?gone\.)",
        "The result could not be saved, or the database is off.",
        "Save it as a PDF or CSV file if you want to keep it.",
    ),
    (
        PROMO,
        r'PROMOTIONAL_LABEL = "([^"]+)"',
        "On a quote that may be advertising.",
        "Read the reason shown with it and judge the quote with care.",
    ),
)

# Numbers the user guide states, each read from the code: value name, file, pattern with the number as group 1.
CODE_NUMBERS: tuple[tuple[str, str, str], ...] = (
    ("14-max-questions", INTERVIEW, r"^MAX_QUESTIONS = (\d+)"),
    ("14-max-unclear", INTERVIEW, r"^MAX_UNCLEAR_PER_QUESTION = (\d+)"),
    ("14-max-request", REQUEST_TYPES, r"MAX_REQUEST_LENGTH = (\d+)"),
    ("14-max-compare", RESULTS_VIEW, r"MAX_COMPARE = (\d+)"),
    ("14-share-days", SHARE, r"^SHARE_DAYS = (\d+)"),
    ("14-quiet-ms", RESULT_TYPES, r"QUIET_AFTER_MS = ([\d_]+)"),
    ("14-reconnect-tries", LIVE, r"RECONNECT_TRIES = (\d+)"),
    ("14-spin-down-minutes", DEPLOY, r"spins down after \*\*(\d+) minutes"),
    ("14-free-hours", DEPLOY, r"\*\*(\d+) free instance hours\*\*"),
    ("14-free-mb", DEPLOY, r"`free` plan is \*\*0\.1 CPU and (\d+) MB\*\*"),
    ("14-pg-major", DATABASE, r"It is \*\*(\d+)\*\*; the tests use the same"),
    ("14-pause-days", DATABASE, r"paused after (\d+) days"),
)


def code_match(text: str, pattern: str, where: str) -> str:
    """Group 1 of the first match; a missing one stops the generator, so a changed source can't pass unnoticed."""
    m = re.search(pattern, text, re.M)
    if m is None:
        raise ValueError(f"{where}: nothing matches {pattern!r}")
    return m.group(1)


def notice_rows(read: Callable[[str], str]) -> list[list[object]]:
    rows: list[list[object]] = []
    for path, pattern, when, do in NOTICES:
        rows.append([code_match(read(path), pattern, path), when, do])
    return rows


_CELL = re.compile(r"(?<!\\)\|")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def md_cell(text: str) -> gh.Raw:
    """One Markdown table cell as LaTeX: links keep their words, `code` is set in typewriter, bold marks go."""
    plain = _LINK.sub(r"\1", text.strip().replace("\\|", "|")).replace("**", "")
    parts = plain.split("`")
    out = [rf"\texttt{{{gh.latex_escape(p)}}}" if i % 2 else gh.latex_escape(p) for i, p in enumerate(parts)]
    return gh.Raw("".join(out))


def md_table(text: str, heading: str) -> list[list[str]]:
    """The body rows of the first Markdown table under the heading line."""
    lines = text.splitlines()
    if heading not in lines:
        raise ValueError(f"no heading {heading!r}")
    table: list[str] = []
    for line in lines[lines.index(heading) + 1 :]:
        if line.startswith("|"):
            table.append(line)
        elif table or line.startswith("## "):
            break
    if len(table) < 3:
        raise ValueError(f"no table under {heading!r}")
    return [[c.strip() for c in _CELL.split(row.strip().strip("|"))] for row in table[2:]]


_HEADER = re.compile(r"^#\s*---\s*(?P<name>.+?)\s*-*\s*$")
_VAR = re.compile(r"^(?P<key>[A-Z][A-Z0-9_]*)=(?P<value>.*)$")


@dataclass(frozen=True)
class EnvVar:
    name: str
    group: str
    has_value: bool
    note: str


def parse_env(text: str) -> list[EnvVar]:
    """The variables of a .env.example, each with its group (the last `# --- name ---` line) and the comment lines
    just above it. The value itself is never kept: only whether the example fills one in."""
    out: list[EnvVar] = []
    group = ""
    notes: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        header = _HEADER.match(line)
        if header:
            group, notes = header.group("name"), []
        elif line.startswith("#"):
            notes.append(line.lstrip("#").strip())
        elif m := _VAR.match(line):
            out.append(EnvVar(m.group("key"), group, bool(m.group("value").strip()), " ".join(notes)))
            notes = []
        else:
            notes = []
    return out


def breakable(text: str) -> str:
    """The text escaped for LaTeX, free to break after the marks that split paths, names and addresses."""
    parts = re.split(r"(?<=[/_.:,?=])", text)
    return r"\allowbreak{}".join(gh.latex_escape(p) for p in parts)


def env_rows(variables: Sequence[EnvVar], *, with_group: bool) -> list[list[object]]:
    rows: list[list[object]] = []
    for v in variables:
        name = gh.Raw(rf"\texttt{{{breakable(v.name)}}}")
        filled = "a default" if v.has_value else "empty"
        note = v.note or "No comment in the file."
        rows.append([name, v.group, filled, note] if with_group else [name, filled, note])
    return rows


def render_rows(blueprint: dict[str, Any]) -> tuple[list[list[object]], list[list[object]]]:
    """(services, variables): one row per service, and one per variable with how it gets its value."""
    services: list[list[object]] = []
    variables: list[list[object]] = []
    for s in blueprint["services"]:
        env = s.get("envVars", [])
        services.append(
            [
                s["name"],
                gh.Raw(rf"\src{{{s['rootDir']}/}}"),
                s["plan"],
                s["region"],
                s["healthCheckPath"],
                gh.format_number(len(env)),
            ]
        )
        for e in env:
            how = f"set in the file: {e['value']}" if "value" in e else "entered in the dashboard (sync: false)"
            variables.append([s["name"], gh.Raw(rf"\texttt{{{breakable(e['key'])}}}"), how])
    return services, variables


def migration_rows(names: Sequence[str]) -> list[list[object]]:
    rows: list[list[object]] = []
    for i, name in enumerate(sorted(n for n in names if n.endswith(".sql")), start=1):
        stamp, _, rest = name.partition("_")
        day = f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}"
        rows.append(
            [
                gh.format_number(i),
                gh.Raw(rf"\src{{{name}}}"),
                gh.format_date(day),
                gh.Raw(breakable(rest.removesuffix(".sql"))),
            ]
        )
    return rows


def clean_rows(record: dict[str, Any]) -> list[list[object]]:
    return [
        [
            gh.format_number(i),
            gh.Raw(rf"\texttt{{{breakable(s['command'])}}}"),
            gh.format_number(s["exit_code"]),
            gh.format_number(s["seconds"]),
            gh.Raw(breakable(s["result"])),
        ]
        for i, s in enumerate(record["steps"], start=1)
    ]


def _minutes(start: str, end: str) -> float:
    from datetime import datetime

    a = datetime.fromisoformat(start.replace("Z", "+00:00"))
    b = datetime.fromisoformat(end.replace("Z", "+00:00"))
    return (b - a).total_seconds() / 60


def ci_rows(record: dict[str, Any]) -> list[list[object]]:
    rows: list[list[object]] = []
    for run in record["runs"]:
        for job in run["jobs"]:
            rows.append(
                [
                    run["workflow"],
                    gh.Raw(rf"\texttt{{{gh.latex_escape(job['name'])}}}"),
                    job["conclusion"],
                    gh.format_number(len(job["steps"])),
                    gh.format_number(_minutes(job["started_at"], job["completed_at"]), 1),
                ]
            )
    return rows


def ci_line_rows(record: dict[str, Any]) -> list[list[object]]:
    return [[r["job"], gh.Raw(rf"\texttt{{{gh.latex_escape(r['line'])}}}")] for r in record["summary_lines"]]


def ci_line(record: dict[str, Any], job: str, pattern: str) -> re.Match[str]:
    """The first summary line of a job matching the pattern; a missing one stops the generator."""
    for r in record["summary_lines"]:
        if r["job"] == job and (m := re.search(pattern, r["line"])):
            return m
    raise ValueError(f"{CI_RECORD}: no {job} line matches {pattern!r}")


def coverage_rows(cmap: dict[str, Any]) -> list[list[object]]:
    return [[item["item"], gh.Raw(rf"Section~\ref{{{item['section']}}}")] for item in cmap["items"]]


def story_rows(cmap: dict[str, Any], backlog: stories.Backlog) -> list[list[object]]:
    by_id = {s.id: s for s in backlog}
    rows: list[list[object]] = []
    for sid, section in cmap["stories"].items():
        story = by_id[sid]
        rows.append(
            [
                gh.Raw(rf"\story{{{sid}}}"),
                story.title,
                story.status or "no status in the release check",
                gh.Raw(rf"Section~\ref{{{section}}}"),
            ]
        )
    return rows


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def generate(out: Path, backlog: stories.Backlog) -> list[Path]:
    written: list[Path] = []
    root_env = parse_env(_read(ENV_ROOT))
    front_env = parse_env(_read(ENV_FRONT))
    written.append(
        gh.write_table(
            out / "env-root.tex",
            ["Variable", "Group", "In the example", "Where the value comes from (the file's own note)"],
            env_rows(root_env, with_group=True),
            caption="Every variable in the root .env.example, by group. No value is shown.",
            source=ENV_ROOT,
            label="14:tab:env-root",
            generator=GENERATOR,
            colspec="L{0.25\\linewidth} L{0.14\\linewidth} L{0.08\\linewidth} L{0.43\\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "env-frontend.tex",
            ["Variable", "In the example", "Where the value comes from (the file's own note)"],
            env_rows(front_env, with_group=False),
            caption="The frontend's variables, in frontend/.env.example.",
            source=ENV_FRONT,
            label="14:tab:env-frontend",
            generator=GENERATOR,
            colspec="L{0.32\\linewidth} L{0.1\\linewidth} L{0.48\\linewidth}",
        )
    )

    blueprint = gh.read_data(ROOT / RENDER)
    services, render_vars = render_rows(blueprint)
    written.append(
        gh.write_table(
            out / "render-services.tex",
            ["Service", "Folder", "Plan", "Region", "Health check", "Variables"],
            services,
            caption="The two Render services the Blueprint describes.",
            source=RENDER,
            label="14:tab:render-services",
            generator=GENERATOR,
            colspec="l l l l l r",
        )
    )
    written.append(
        gh.write_table(
            out / "render-vars.tex",
            ["Service", "Variable", "How it gets its value"],
            render_vars,
            caption="Every variable each Render service takes. Secrets are entered only in Render's dashboard.",
            source=RENDER,
            label="14:tab:render-vars",
            generator=GENERATOR,
            colspec="L{0.3\\linewidth} L{0.3\\linewidth} L{0.32\\linewidth}",
            long=True,
        )
    )

    names = sorted(p.name for p in (ROOT / MIGRATIONS).iterdir())
    migrations = migration_rows(names)
    written.append(
        gh.write_table(
            out / "migrations.tex",
            ["Order", "File", "Dated", "What it is called"],
            migrations,
            caption="The database migrations, in the order they run.",
            source=MIGRATIONS + "/",
            label="14:tab:migrations",
            generator=GENERATOR,
            colspec="r L{0.5\\linewidth} l L{0.2\\linewidth}",
        )
    )

    clean = json.loads(_read(CLEAN))
    written.append(
        gh.write_table(
            out / "clean-run.tex",
            ["Step", "Command", "Exit", "Seconds", "Result"],
            clean_rows(clean),
            caption="Every step run on a clean clone of tag sprint-6, with no .env file.",
            source=CLEAN,
            label="14:tab:clean-run",
            generator=GENERATOR,
            colspec="r L{0.34\\linewidth} r r L{0.36\\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "doctor.tex",
            ["Check", "Status", "Detail"],
            [r.split(" | ", 2) for r in clean["doctor_rows"]],
            caption="What scripts/doctor.py printed on the clean clone.",
            source=CLEAN,
            label="14:tab:doctor",
            generator=GENERATOR,
            colspec="L{0.25\\linewidth} l L{0.55\\linewidth}",
        )
    )

    ci = json.loads(_read(CI_RECORD))
    written.append(
        gh.write_table(
            out / "ci-jobs.tex",
            ["Workflow", "Job", "Result", "Steps", "Minutes"],
            ci_rows(ci),
            caption="The CI jobs on the tagged commit.",
            source=CI_RECORD,
            label="14:tab:ci-jobs",
            generator=GENERATOR,
            colspec="l l l r r",
        )
    )
    written.append(
        gh.write_table(
            out / "ci-lines.tex",
            ["Job", "Line from its log"],
            ci_line_rows(ci),
            caption="The summary lines of the CI logs on the tagged commit.",
            source=CI_RECORD,
            label="14:tab:ci-lines",
            generator=GENERATOR,
            colspec="L{0.28\\linewidth} L{0.62\\linewidth}",
        )
    )

    cmap = gh.read_data(ROOT / COVERAGE)
    written.append(
        gh.write_table(
            out / "coverage-items.tex",
            ["What the guide must cover", "Where"],
            coverage_rows(cmap),
            caption="Each item this document must cover, and the section that covers it.",
            source=COVERAGE,
            label="14:tab:coverage-items",
            generator=GENERATOR,
            colspec="L{0.7\\linewidth} l",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "coverage-stories.tex",
            ["Story", "Title", "Final status", "Where"],
            story_rows(cmap, backlog),
            caption="The stories the guide describes, with their final status in the release check.",
            source=[COVERAGE, stories.STORIES_PATH, stories.STATUS_PATH],
            label="14:tab:coverage-stories",
            generator=GENERATOR,
            colspec="l L{0.36\\linewidth} L{0.26\\linewidth} l",
            long=True,
        )
    )

    trouble = [[md_cell(c) for c in row] for row in md_table(_read(SETUP), "## 8. Troubleshooting")]
    written.append(
        gh.write_table(
            out / "troubleshooting.tex",
            ["Problem", "What to do"],
            trouble,
            caption="Common problems and their fixes, copied from the set-up guide.",
            source=SETUP,
            label="14:tab:trouble",
            generator=GENERATOR,
            colspec="L{0.3\\linewidth} L{0.62\\linewidth}",
            long=True,
        )
    )
    notices = notice_rows(_read)
    written.append(
        gh.write_table(
            out / "notices.tex",
            ["What you read", "When it appears", "What to do"],
            notices,
            caption="What the notices mean. The words in the first column are copied from the code.",
            source=sorted({n[0] for n in NOTICES}),
            label="14:tab:notices",
            generator=GENERATOR,
            colspec="L{0.4\\linewidth} L{0.25\\linewidth} L{0.25\\linewidth}",
            long=True,
        )
    )

    pyproject = _read(PYPROJECT)
    requires = re.search(r'^requires-python\s*=\s*"([^"]+)"', pyproject, re.M)
    package = json.loads(_read(PACKAGE))
    ci_yaml = gh.read_data(ROOT / CI)
    ci_python = ci_yaml["jobs"]["backend"]["steps"][1]["with"]["python-version"]
    rate = gh.read_data(ROOT / RATE)
    run = {s["name"]: s for s in clean["steps"]}
    by_group = {v.group for v in root_env}
    if requires is None:
        raise ValueError(f"{PYPROJECT}: no requires-python")
    values: dict[str, object] = {
        "14-python-requires": requires.group(1),
        "14-ci-python": ci_python,
        "14-node-engines": package["engines"]["node"],
        "14-env-root-count": len(root_env),
        "14-env-root-groups": len(by_group),
        "14-env-root-filled": sum(1 for v in root_env if v.has_value),
        "14-env-front-count": len(front_env),
        "14-render-services": len(services),
        "14-render-vars-backend": len(blueprint["services"][0].get("envVars", [])),
        "14-render-vars-nli": len(blueprint["services"][1].get("envVars", [])),
        "14-migration-count": len(migrations),
        "14-rate-searches": rate["searches_per_window"],
        "14-rate-requests": rate["requests_per_window"],
        "14-rate-window": rate["window_seconds"],
        "14-clean-commit": clean["commit"][:7],
        "14-clean-machine": clean["machine"],
        "14-clean-steps": len(clean["steps"]),
        "14-clean-failed": sum(1 for s in clean["steps"] if s["exit_code"] != 0),
        "14-clean-changed": clean["tracked_files_changed_after_run"],
        "14-clean-date": gh.format_datetime(clean["steps"][0]["finished_utc"]),
        "14-pytest-passed": clean["pytest"]["passed"],
        "14-pytest-skipped": clean["pytest"]["skipped"],
        "14-pytest-failed": clean["pytest"]["failures"] + clean["pytest"]["errors"],
        "14-pytest-minutes": gh.format_number(clean["pytest"]["seconds"] / 60, 1),
        "14-pip-minutes": gh.format_number(run["pip-install"]["seconds"] / 60, 1),
        "14-npm-ci-minutes": gh.format_number(run["npm-ci"]["seconds"] / 60, 1),
        "14-health": gh.Raw(breakable(run["api-health"]["result"])),
        "14-doctor-ok": sum(1 for r in clean["doctor_rows"] if r.split(" | ")[1] == "OK"),
        "14-doctor-warn": sum(1 for r in clean["doctor_rows"] if r.split(" | ")[1] == "WARN"),
        "14-doctor-fail": sum(1 for r in clean["doctor_rows"] if r.split(" | ")[1] == "FAIL"),
        "14-vitest-files": int(ci_line(ci, "frontend", r"Test Files\s+(\d+) passed").group(1)),
        "14-vitest-tests": int(ci_line(ci, "frontend", r"Tests\s+(\d+) passed").group(1)),
        "14-mypy-files": int(ci_line(ci, "backend", r"found in (\d+) source files").group(1)),
        "14-ml-passed": int(ci_line(ci, "ml", r"(\d+) passed").group(1)),
        "14-ml-skipped": int(ci_line(ci, "ml", r"(\d+) skipped").group(1)),
        "14-e2e-passed": int(ci_line(ci, "merge-e2e", r"(\d+) passed").group(1)),
        "14-nli-coverage": ci_line(ci, "backend: citation service", r"Total coverage: ([\d.]+)%").group(1),
        "14-ci-jobs": sum(len(r["jobs"]) for r in ci["runs"]),
        "14-ci-success": sum(1 for r in ci["runs"] for j in r["jobs"] if j["conclusion"] == "success"),
        "14-ci-date": gh.format_date(ci["runs"][0]["created_at"]),
        "14-coverage-items": len(cmap["items"]),
        "14-coverage-stories": len(cmap["stories"]),
    }
    for name, path, pattern in CODE_NUMBERS:
        values[name] = int(code_match(_read(path), pattern, path).replace("_", ""))
    values["14-quiet-seconds"] = int(str(values.pop("14-quiet-ms"))) // 1000
    waits = code_match(_read(LIVE), r"RECONNECT_WAITS_MS = \[([\d_, ]+)\]", LIVE)
    seconds = [str(int(w.strip().replace("_", "")) // 1000) for w in waits.split(",")]
    values["14-reconnect-waits"] = ", ".join(seconds[:-1]) + " then " + seconds[-1]
    serper = gh.read_data(ROOT / RESEARCH)["caps"]["serper"]
    values["14-serper-per-search"] = serper["per_search"]
    values["14-serper-per-day"] = serper["per_day"]
    values["14-notices"] = len(notices)
    values["14-trouble-rows"] = len(trouble)
    extra = clean.get("layers", {})
    for key, value in extra.items():
        values[f"14-{key}"] = gh.Raw(breakable(value)) if key == "db-health" else value
    values["14-clean-last-date"] = gh.format_datetime(clean["steps"][-1]["finished_utc"])
    written.append(
        gh.write_values(
            out / "values.tex",
            values,
            source=[
                ENV_ROOT,
                ENV_FRONT,
                RENDER,
                MIGRATIONS + "/",
                PYPROJECT,
                PACKAGE,
                CI,
                RATE,
                RESEARCH,
                SETUP,
                CLEAN,
                CI_RECORD,
                COVERAGE,
                *sorted({c[1] for c in CODE_NUMBERS}),
            ],
            generator=GENERATOR,
        )
    )
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, stories.load()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
