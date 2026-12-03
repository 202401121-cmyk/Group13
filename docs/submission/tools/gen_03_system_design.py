"""The system design's generator (DOC-03): every table, every number in a sentence and the ER diagram of
docs/submission/03-system-design/, written from the code, config, migrations, docs and saved evidence.

Nothing here is typed as a fact: each value is read from a file in the repository (or from the document's own
`source/` folder, for evidence that is not in the repository, such as the OpenAPI export and the CI run records).
Each table's caption names the files it was read from.

Run: python docs/submission/tools/gen_03_system_design.py [--root DIR] [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

import gen_03_parse as p
import gen_helpers as gh
import stories

GENERATOR = "gen_03_system_design.py"
DOC = "docs/submission/03-system-design"
DEFAULT_ROOT = stories.repo_root()
Raw = gh.Raw

# Every source path, relative to the repository root.
COMMON = "backend/app/contracts/common.py"
MODULES_MD = "docs/modules.md"
MODELS = "backend/config/models.yaml"
RESEARCH = "backend/config/research.yaml"
RATE_LIMITS = "backend/config/rate_limits.yaml"
NLI_YAML = "backend/config/nli.yaml"
MEMORY_YAML = "backend/config/memory.yaml"
LLM_CONTRACT = "backend/app/contracts/llm.py"
HEALTH = "backend/app/llm/health.py"
CLIENT = "backend/app/llm/client.py"
BREAKER = "backend/app/db/breaker.py"
DB_SETTINGS = "backend/app/db/settings.py"
RUNS = "backend/app/api/search_runs.py"
RUN_LIMITS = "backend/app/search_run_limits.py"
EARLY = "backend/app/early_search.py"
REDDIT_CACHE = "backend/app/research/reddit/cache.py"
RESEARCH_CACHE = "backend/app/research/cache.py"
SESSIONS = "backend/app/api/sessions.py"
SHARE = "backend/app/api/share.py"
SHARE_CONTRACT = "backend/app/contracts/share.py"
AUTH_KEYS = "backend/app/auth/keys.py"
AUTH_VERIFY = "backend/app/auth/verify.py"
NLI_REMOTE = "backend/app/explain/nli_remote.py"
PIPELINE = "backend/app/pipeline.py"
FE_INTERVIEW = "frontend/src/lib/interview/types.ts"
FE_RESULTS = "frontend/src/lib/results/types.ts"
FE_LIVE = "frontend/src/lib/results/liveAdapter.ts"
SPEED = "backend/evals/results/speed.json"
MIGRATIONS = "supabase/migrations"
OPENAPI = f"{DOC}/source/openapi.json"
CI_RUNS = f"{DOC}/source/ci-runs-8cb6d25.json"
RELEASE = "docs/reviews/sprint-6-check.md"
STAGING_HEALTH = "docs/reviews/sprint-6-check/c3-staging-health.txt"
DRILLS = "docs/drills.md"
API_SETUP = "docs/api-setup.md"
DEPLOY = "docs/deploy.md"
RENDER = "render.yaml"
ENV_EXAMPLE = ".env.example"
FE_ENV_EXAMPLE = "frontend/.env.example"
CI_YML = ".github/workflows/ci.yml"
PACKAGE = "frontend/package.json"
PACKAGE_LOCK = "frontend/package-lock.json"
PYPROJECT = "backend/pyproject.toml"
NLI_REQS = "nli_service/requirements.txt"
ML_REQS = "ml/requirements.txt"
ENRICH_CONTRACT = "backend/app/contracts/enrich.py"
ENRICH_BATCH = "backend/app/enrich/batch.py"
ENRICH_FACTS = "backend/app/enrich/facts.py"
COMMERCE = "backend/app/commerce/stage.py"
DATABASE_MD = "docs/database.md"
REGISTER = "docs/submission/common/sources/decision-register.md"

# Folders whose files count as "the code" when looking for the decisions it cites.
CODE_DIRS = ("backend/app", "backend/config", "frontend/src", "nli_service", "supabase")
CODE_FILES = ("render.yaml",)
CODE_SUFFIXES = {".py", ".ts", ".tsx", ".yaml", ".yml", ".sql", ".toml", ".json"}
# A decision whose register text names the hosted project itself (its reference and address): listed by ID only.
NAMED_ONLY = {"D-29"}


# --------------------------------------------------------------------------------------------- small formatters


def num(value: float) -> str:
    """A number as the documents write it: a whole number without decimals, else as few decimals as it has."""
    if float(value).is_integer():
        return gh.format_number(int(value))
    return gh.format_number(round(float(value), 3))


def duration(seconds: float) -> str:
    """Seconds as words: 23 hours 1 minute 14 seconds."""
    left = round(seconds)
    parts = []
    for size, name in ((3600, "hour"), (60, "minute"), (1, "second")):
        n, left = divmod(left, size)
        if n:
            parts.append(f"{n} {name}{'' if n == 1 else 's'}")
    return " ".join(parts) if parts else "0 seconds"


def leading_number(text: str) -> float:
    m = re.match(r"\s*([\d.]+)", text)
    if m is None:
        raise ValueError(f"no number at the start of {text!r}")
    return float(m.group(1))


def mark(summary: dict[str, Any], prefix: str, suffix: str = "s") -> str:
    """The threshold a summary key names, such as 5 in turns_within_5s or 90 in p90_seconds."""
    for key in summary:
        m = re.fullmatch(rf"{prefix}(\d+){suffix}", key)
        if m:
            return m.group(1)
    raise ValueError(f"no key {prefix}<n>{suffix} in the summary")


def rel(root: Path, path: str) -> Path:
    return root / path


def path_cell(text: str) -> Raw:
    """A path, route or package name that may break across lines inside a narrow column."""
    return Raw(rf"\src{{{text}}}")


def code_cell(text: str) -> Raw:
    """A code name: it may break after . / - _, and check_names.py checks it against the code."""
    return Raw(rf"\code{{{gh.latex_escape(text)}}}")


# --------------------------------------------------------------------------------------------- values for sentences


def serve_limit_s(root: Path) -> float:
    """The Reddit cache's serve limit at the defaults, computed as serve_limit() does (app/research/reddit/cache.py)."""
    rc = p.py_constants(rel(root, REDDIT_CACHE))
    common = p.py_constants(rel(root, COMMON))
    dbs = p.py_constants(rel(root, DB_SETTINGS))
    lim = p.py_constants(rel(root, RUN_LIMITS))
    return float(
        rc["DEFAULT_TTL"]
        - lim["EARLY_KEEP_S"]
        - common["SEARCH_TIME_LIMIT_S"]
        - (dbs["DEFAULT_SAVE_TIMEOUT_S"] + dbs["SAVE_GRACE_S"])
        - lim["DEFAULT_KEEP_MINUTES"] * 60
        - lim["SWEEP_EVERY_S"]
        - rc["SERVE_MARGIN"]
    )


def openapi_ops(root: Path) -> list[tuple[str, str, dict[str, Any]]]:
    api = json.loads(rel(root, OPENAPI).read_text(encoding="utf-8"))
    return [(m.upper(), path, op) for path, ops in api["paths"].items() for m, op in ops.items()]


def status_counts(root: Path) -> dict[str, int]:
    """How many stories the release check calls met, partly met, not met and cancelled (section 5)."""
    backlog = stories.load(root=str(root))
    counts = {"met": 0, "partly": 0, "not": 0, "cancelled": 0}
    for s in backlog:
        status = (s.status or "").lower()
        if status.startswith("partly"):
            counts["partly"] += 1
        elif status.startswith("not met"):
            counts["not"] += 1
        elif status.startswith("cancelled"):
            counts["cancelled"] += 1
        elif status.startswith("met"):
            counts["met"] += 1
    return counts


def values(root: Path) -> dict[str, object]:
    common = p.py_constants(rel(root, COMMON))
    limits = common["STAGE_TIME_LIMITS_S"]
    dbs = p.py_constants(rel(root, DB_SETTINGS))
    brk = p.init_defaults(rel(root, BREAKER), "CircuitBreaker")
    health = p.py_constants(rel(root, HEALTH))
    client = p.py_constants(rel(root, CLIENT))
    runs = p.py_constants(rel(root, RUNS))
    lim = p.py_constants(rel(root, RUN_LIMITS))
    early = p.py_constants(rel(root, EARLY))
    rc = p.py_constants(rel(root, REDDIT_CACHE))
    research_cache = p.py_constants(rel(root, RESEARCH_CACHE))
    sessions = p.py_constants(rel(root, SESSIONS))
    share = p.py_constants(rel(root, SHARE_CONTRACT))
    keys = p.py_constants(rel(root, AUTH_KEYS))
    verify = p.py_constants(rel(root, AUTH_VERIFY))
    nli_remote = p.py_constants(rel(root, NLI_REMOTE))
    pipeline = p.py_constants(rel(root, PIPELINE))
    rate = gh.read_data(rel(root, RATE_LIMITS))
    research = gh.read_data(rel(root, RESEARCH))
    models = gh.read_data(rel(root, MODELS))
    nli = gh.read_data(rel(root, NLI_YAML))
    memory = gh.read_data(rel(root, MEMORY_YAML))
    fe = {
        **p.ts_constants(rel(root, FE_INTERVIEW)),
        **p.ts_constants(rel(root, FE_RESULTS)),
        **p.ts_constants(rel(root, FE_LIVE)),
    }
    speed = gh.read_data(rel(root, SPEED))
    ops = openapi_ops(root)
    api = json.loads(rel(root, OPENAPI).read_text(encoding="utf-8"))
    counts = status_counts(root)
    release = rel(root, RELEASE).read_text(encoding="utf-8")
    timed = re.search(r"steps 1-2 and 4-9 took (\d+) minute (\d+) seconds", release)
    if timed is None:
        raise ValueError(f"{RELEASE}: the timed staging search was not found")
    staging = json.loads(rel(root, STAGING_HEALTH).read_text(encoding="utf-8").splitlines()[1])
    render = yaml.safe_load(rel(root, RENDER).read_text(encoding="utf-8"))
    plan_mb = re.search(r"plan: free\s+#\s*(\d+) MB", rel(root, RENDER).read_text(encoding="utf-8"))
    if plan_mb is None:
        raise ValueError(f"{RENDER}: the free plan's memory was not found")
    tables = p.read_migrations(rel(root, MIGRATIONS))
    groq = next(pr for pr in models["providers"] if pr["name"] == "groq")
    s, t = speed["summary"], speed["typed"]["summary"]
    worst = [r for rows in p.md_tables(rel(root, DRILLS)) for r in rows if "Test" in r and "Row" in r]
    serve = serve_limit_s(root)
    ci = json.loads(rel(root, CI_RUNS).read_text(encoding="utf-8"))
    return {
        **{f"03-limit-{k}": num(v) for k, v in limits.items()},
        "03-search-limit": num(common["SEARCH_TIME_LIMIT_S"]),
        "03-stage-count": len(limits),
        "03-db-timeout": num(dbs["DEFAULT_TIMEOUT_S"]),
        "03-db-save-timeout": num(dbs["DEFAULT_SAVE_TIMEOUT_S"]),
        "03-db-save-min": num(dbs["MIN_SAVE_TIMEOUT_S"]),
        "03-db-save-max": num(dbs["MAX_SAVE_TIMEOUT_S"]),
        "03-save-grace": num(dbs["SAVE_GRACE_S"]),
        "03-longest-run": num(common["SEARCH_TIME_LIMIT_S"] + dbs["MAX_SAVE_TIMEOUT_S"] + dbs["SAVE_GRACE_S"]),
        "03-breaker-failures": num(brk["max_failures"]),
        "03-breaker-cooldown": num(brk["cooldown_s"]),
        "03-llm-cool-min": num(health["COOLDOWN_MIN_S"]),
        "03-llm-cool-max": num(health["COOLDOWN_MAX_S"]),
        "03-llm-cool-default": num(health["DEFAULT_COOLDOWN_S"]),
        "03-llm-failures": num(health["FAILURES_BEFORE_COOLDOWN"]),
        "03-llm-failure-window": num(health["FAILURE_WINDOW_S"]),
        "03-llm-notfound-min": num(health["MODEL_NOT_FOUND_COOLDOWN_S"] / 60),
        "03-llm-invalid-retries": num(client["MAX_INVALID_OUTPUT_RETRIES"]),
        "03-llm-request-timeout": num(groq["request_timeout_s"]),
        "03-rate-window": num(rate["window_seconds"]),
        "03-rate-searches": num(rate["searches_per_window"]),
        "03-rate-requests": num(rate["requests_per_window"]),
        "03-run-workers": num(runs["DEFAULT_WORKERS"]),
        "03-run-workers-max": num(runs["MAX_WORKERS"]),
        "03-run-ping": num(runs["DEFAULT_PING_SECONDS"]),
        "03-run-max-kept": num(runs["DEFAULT_MAX_KEPT"]),
        "03-run-retry-after": num(runs["RETRY_AFTER_SECONDS"]),
        "03-run-keep": num(lim["DEFAULT_KEEP_MINUTES"]),
        "03-run-keep-min": num(lim["MIN_KEEP_MINUTES"]),
        "03-run-keep-max": num(lim["MAX_KEEP_MINUTES"]),
        "03-sweep-min": num(lim["SWEEP_EVERY_S"] / 60),
        "03-early-keep-min": num(lim["EARLY_KEEP_S"] / 60),
        "03-early-read-min": num(early["EARLY_READ_S"] / 60),
        "03-reddit-ttl-h": num(rc["DEFAULT_TTL"] / 3600),
        "03-serve-margin": num(rc["SERVE_MARGIN"]),
        "03-serve-limit": duration(serve),
        "03-page-ttl-h": num(research_cache["DEFAULT_TTL"] / 3600),
        "03-enrich-ttl-days": num(research_cache["ENRICH_TTL"] / 86400),
        "03-session-ttl-h": num(sessions["SESSION_TTL_S"] / 3600),
        "03-max-sessions": num(sessions["MAX_SESSIONS"]),
        "03-share-days": num(share["SHARE_DAYS"]),
        "03-share-bytes": num(p.call_argument(rel(root, SHARE), "token_urlsafe")),
        "03-share-bits": num(p.call_argument(rel(root, SHARE), "token_urlsafe") * 8),
        "03-keys-keep-min": num(keys["KEYS_KEEP_S"] / 60),
        "03-keys-fetch": num(keys["FETCH_DEADLINE_S"]),
        "03-token-leeway": num(verify["LEEWAY_S"]),
        "03-token-max-chars": num(verify["MAX_TOKEN_CHARS"]),
        "03-nli-remote-timeout": num(nli_remote["CALL_TIMEOUT_S"]),
        "03-nli-max-pairs": num(nli_remote["MAX_PAIRS"]),
        "03-nli-max-chars": num(nli_remote["MAX_CHARS"]),
        "03-nli-time-limit": num(nli["time_limit_s"]),
        "03-memory-share": num(memory["time_share_s"]),
        "03-memory-dims": num(memory["dimensions"]),
        "03-memory-top-k": num(memory["top_k"]),
        "03-extract-workers": num(pipeline["EXTRACT_WORKERS"]),
        "03-research-deadline": num(research["deadline_s"]),
        "03-research-pool": num(research["pool_size"]),
        "03-source-tokens": num(research["max_source_tokens"]),
        "03-reddit-tokens": num(models["pool"]["reddit_tokens_per_search"]),
        "03-fe-step-timeout": num(fe["REQUEST_TIMEOUT_MS"] / 1000),
        "03-fe-research-timeout": num(fe["RESEARCH_TIMEOUT_MS"] / 1000),
        "03-fe-quiet": num(fe["QUIET_AFTER_MS"] / 1000),
        "03-fe-reconnect-waits": ", ".join(num(w / 1000) for w in fe["RECONNECT_WAITS_MS"]),
        "03-fe-reconnect-tries": num(fe["RECONNECT_TRIES"]),
        "03-route-count": len(ops),
        "03-path-count": len(api["paths"]),
        "03-schema-version": api["info"]["version"],
        "03-table-count": sum(1 for name in tables if name.startswith("public.")),
        "03-migration-count": len(list(rel(root, MIGRATIONS).glob("*.sql"))),
        "03-speed-briefs": num(s["briefs_recorded"]),
        "03-speed-turns": num(s["turns"]),
        "03-speed-turns-5s": Raw(gh.format_percent(s["turns_within_5s"], 0)),
        "03-speed-searches-120s": Raw(gh.format_percent(s["searches_within_120s"], 0)),
        "03-speed-repeats": num(s["repeats"]),
        "03-speed-repeats-cached": num(s["repeats_cached"]),
        "03-speed-repeats-3s": num(s["repeats_within_3s"]),
        "03-speed-slowest": s["slowest_stage"],
        "03-speed-date": gh.format_date(speed["runs"][0]["date"]),
        "03-speed-commit": speed["runs"][0]["commit"],
        "03-speed-turn-mark": mark(s, "turns_within_"),
        "03-speed-search-mark": mark(s, "searches_within_"),
        "03-speed-repeat-mark": mark(s, "repeats_within_"),
        "03-typed-mark": mark(t, "within_"),
        "03-typed-pct": mark(t, "p", "_seconds"),
        "03-typed-turns": num(t["turns"]),
        "03-typed-5s": Raw(gh.format_percent(t["within_5s"], 0)),
        "03-typed-median": num(t["median_seconds"]),
        "03-typed-p90": num(t["p90_seconds"]),
        "03-typed-date": gh.format_date(speed["typed"]["runs"][0]["date"]),
        "03-status-met": counts["met"],
        "03-status-partly": counts["partly"],
        "03-status-not": counts["not"],
        "03-status-cancelled": counts["cancelled"],
        "03-staging-time": f"{timed.group(1)} minute {timed.group(2)} seconds",
        "03-staging-schema": staging["schema_version"],
        "03-staging-database": staging["database"],
        "03-render-mb": num(int(plan_mb.group(1))),
        "03-render-services": len(render["services"]),
        "03-python-version": next(e["value"] for e in render["services"][0]["envVars"] if e["key"] == "PYTHON_VERSION"),
        "03-worst-count": len(worst),
        "03-ci-runs": len(ci),
        "03-ci-jobs": sum(len(r["jobs"]) for r in ci),
    }


# --------------------------------------------------------------------------------------------- the search pipeline


def module_rows(root: Path) -> list[dict[str, str]]:
    return next(rows for rows in p.md_tables(rel(root, MODULES_MD)) if rows and "Module" in rows[0])


def _types(text: str) -> str:
    """A cell of contract names such as "InterviewState, Rubric", each one a name that may break."""
    return ", ".join(
        str(path_cell(t.strip())) if " " not in t.strip() else gh.latex_escape(t.strip()) for t in text.split(",")
    )


def stage_tables(root: Path, out: Path) -> list[Path]:
    """The stages in order (with their time limits checked against the code) and the supporting modules."""
    limits = p.py_constants(rel(root, COMMON))["STAGE_TIME_LIMITS_S"]
    stage_rows: list[list[object]] = []
    other_rows: list[list[object]] = []
    for row in module_rows(root):
        name = row["Module"]
        io = Raw(rf"{_types(row['Input'])} $\rightarrow$ {_types(row['Output'])}")
        cells: list[object] = [name, path_cell(f"backend/{row['Code']}"), io]
        if name in limits:
            if leading_number(row["Time limit"]) != limits[name]:
                raise ValueError(f"{MODULES_MD} gives {name} {row['Time limit']}, but {COMMON} gives {limits[name]}")
            stage_rows.append([*cells, row["Time limit"], row["Fallback"], Raw(_types(row["Config"]))])
        else:
            other_rows.append([*cells, row["Time limit"], row["Fallback"]])
    common = [
        "Stage",
        "Code",
        "Input and output contract",
        "Time limit",
        "Fallback",
    ]
    return [
        gh.write_table(
            out / "stages.tex",
            [*common, "Config"],
            stage_rows,
            caption="Every stage in order: its contracts, time limit, fallback and configuration. The time limits "
            "agree with STAGE_TIME_LIMITS_S.",
            source=[MODULES_MD, COMMON],
            label="03:tab:stages",
            generator=GENERATOR,
            colspec=r"L{0.09\linewidth} L{0.11\linewidth} L{0.18\linewidth} L{0.08\linewidth} L{0.2\linewidth} "
            r"L{0.17\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "modules.tex",
            ["Module", "Code", "Input and output", "Time limit", "Fallback"],
            other_rows,
            caption="The modules that serve the stages: memory, database, sign-in and the LLM client.",
            source=MODULES_MD,
            label="03:tab:modules",
            generator=GENERATOR,
            colspec=r"L{0.09\linewidth} L{0.11\linewidth} L{0.23\linewidth} L{0.14\linewidth} L{0.28\linewidth}",
            long=True,
        ),
    ]


def caps_table(root: Path, out: Path) -> Path:
    caps = gh.read_data(rel(root, RESEARCH))["caps"]
    rows = []
    for name, cap in caps.items():
        rows.append(
            [
                code_cell(name),
                num(cap["per_search"]),
                num(cap["per_day"]),
                num(cap["total"]) if "total" in cap else "none",
            ]
        )
    return gh.write_table(
        out / "caps.tex",
        ["Provider counter", "Per search", "Per day", "In total"],
        rows,
        caption="Research's caps on outside calls, per search, per day and in total.",
        source=RESEARCH,
        label="03:tab:caps",
        generator=GENERATOR,
        colspec="l r r r",
    )


def budget_table(root: Path, out: Path) -> Path:
    """What each stage may spend besides its time limit, read from the config and the code's constants."""
    research = gh.read_data(rel(root, RESEARCH))
    models = gh.read_data(rel(root, MODELS))
    memory = gh.read_data(rel(root, MEMORY_YAML))
    nli = gh.read_data(rel(root, NLI_YAML))
    caps = research["caps"]
    pipeline = p.py_constants(rel(root, PIPELINE))
    enrich = p.py_constants(rel(root, ENRICH_CONTRACT))
    batch = p.py_constants(rel(root, ENRICH_BATCH))
    facts = p.py_constants(rel(root, ENRICH_FACTS))
    commerce = p.py_constants(rel(root, COMMERCE))
    remote = p.py_constants(rel(root, NLI_REMOTE))
    per_search = ", ".join(f"{name} {num(c['per_search'])}" for name, c in caps.items())
    rows = [
        ["interview", f"Memory recall may take {num(memory['time_share_s'])} s of a turn."],
        [
            "research",
            f"Its own deadline of {num(research['deadline_s'])} s; {num(research['pool_size'])} fetch threads; "
            f"{num(research['max_source_tokens'])} tokens a source. Caps a search: {per_search} "
            "(some counters are shared with enrich or commerce).",
        ],
        [
            "extract",
            f"{num(pipeline['EXTRACT_WORKERS'])} sources at once; Reddit sources may use "
            f"{num(models['pool']['reddit_tokens_per_search'])} tokens of the Groq pool a search.",
        ],
        [
            "enrich",
            f"At most {num(enrich['MAX_ENRICH_SEARCHES'])} web searches a search, of which at most "
            f"{num(batch['MAX_BATCH_SEARCHES'])} are price batches; {num(facts['MAX_READS_AT_ONCE'])} page reads "
            "at once.",
        ],
        [
            "explain",
            f"The citation check: {num(nli['time_limit_s'])} s with the model in the backend; remote, "
            f"{num(remote['CALL_TIMEOUT_S'])} s a call and {num(remote['MAX_PAIRS'])} pairs a call.",
        ],
        ["commerce", f"At most {num(commerce['MAX_STORE_SEARCHES'])} searches for a store's own page a search."],
    ]
    return gh.write_table(
        out / "budgets.tex",
        ["Stage", "Budget besides the time limit"],
        rows,
        caption="What each stage may spend besides its time limit.",
        source=[
            RESEARCH,
            MODELS,
            MEMORY_YAML,
            NLI_YAML,
            PIPELINE,
            ENRICH_CONTRACT,
            ENRICH_BATCH,
            ENRICH_FACTS,
            COMMERCE,
            NLI_REMOTE,
        ],
        label="03:tab:budgets",
        generator=GENERATOR,
        colspec=r"L{0.12\linewidth} L{0.8\linewidth}",
    )


# --------------------------------------------------------------------------------------------- AI routing


def route_providers(models: dict[str, Any], data_class: str) -> list[str]:
    seen: list[str] = []
    for chain in models["routes"][data_class].values():
        for name in chain:
            if name not in seen:
                seen.append(name)
    return seen


def provider_limits(pr: dict[str, Any]) -> str:
    parts = []
    for key, label in (
        ("requests_per_minute", "requests a minute"),
        ("requests_per_day", "requests a day"),
        ("tokens_per_minute", "tokens a minute"),
        ("daily_tokens", "tokens a day"),
    ):
        if key in pr:
            parts.append(f"{num(pr[key])} {label}")
    return "; ".join(parts)


def llm_tables(root: Path, out: Path) -> list[Path]:
    models = gh.read_data(rel(root, MODELS))
    on_route = {c: route_providers(models, c) for c in models["routes"]}
    prov_rows = []
    for pr in models["providers"]:
        name = pr["name"]
        classes = [c for c, names in on_route.items() if name in names]
        model_ids = [m["model"] for m in models["models"] if m["provider"] == name]
        prov_rows.append(
            [
                name,
                "yes" if pr["trains_on_inputs"] else "no",
                "no" if pr.get("available") is False else "yes",
                ", ".join(classes) if classes else "none",
                Raw(", ".join(str(path_cell(m)) for m in model_ids)),
                provider_limits(pr),
            ]
        )
    route_rows = [
        [c, *(", ".join(models["routes"][c][d]) for d in ("short", "medium", "long"))] for c in models["routes"]
    ]
    pool_rows = [
        [
            path_cell(m["model"]),
            num(m["requests_per_minute"]),
            num(m["tokens_per_minute"]),
            num(m["requests_per_day"]),
            num(m["tokens_per_day"]),
        ]
        for m in models["pool"]["members"]
    ]
    return [
        gh.write_table(
            out / "providers.tex",
            ["Provider", "Trains on inputs", "Available", "Routes it is on", "Models", "Limits as configured"],
            prov_rows,
            caption="Each LLM provider as configured: whether its plan may train on what is sent, the data classes "
            "whose routes name it, its models and the limits the client holds itself to.",
            source=MODELS,
            label="03:tab:providers",
            generator=GENERATOR,
            colspec=r"L{0.11\linewidth} L{0.09\linewidth} L{0.09\linewidth} L{0.13\linewidth} L{0.24\linewidth} "
            r"L{0.17\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "routes.tex",
            ["Data class", "Short", "Medium", "Long"],
            route_rows,
            caption="The providers each call may try, in order, by data class and difficulty.",
            source=MODELS,
            label="03:tab:routes",
            generator=GENERATOR,
            colspec=r"L{0.14\linewidth} L{0.22\linewidth} L{0.25\linewidth} L{0.25\linewidth}",
        ),
        gh.write_table(
            out / "pool.tex",
            ["Pool member (Groq)", "Requests a minute", "Tokens a minute", "Requests a day", "Tokens a day"],
            pool_rows,
            caption="The Groq model pool: each member's own limits, which the client paces itself to.",
            source=MODELS,
            label="03:tab:pool",
            generator=GENERATOR,
            colspec=r"L{0.26\linewidth} L{0.13\linewidth} L{0.13\linewidth} L{0.13\linewidth} L{0.13\linewidth}",
        ),
    ]


def _env_names(text: str) -> Raw:
    """Text that names environment variables, with each name as a code name that may break."""
    parts = re.split(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b", text)
    return Raw("".join(str(code_cell(t)) if i % 2 else gh.latex_escape(t) for i, t in enumerate(parts)))


def services_table(root: Path, out: Path) -> Path:
    rows = next(r for r in p.md_tables(rel(root, API_SETUP)) if r and "Service" in r[0])
    body = [
        [
            p.plain(r["Service"]),
            p.plain(r["What ShopSense uses it for"]),
            _env_names(p.plain(r["Env var(s)"])),
        ]
        for r in rows
    ]
    return gh.write_table(
        out / "services.tex",
        ["Service", "What ShopSense uses it for", "Settings"],
        body,
        caption="Every outside service the app calls, what it is used for and the settings that name it.",
        source=API_SETUP,
        label="03:tab:services",
        generator=GENERATOR,
        colspec=r"L{0.18\linewidth} L{0.44\linewidth} L{0.28\linewidth}",
        long=True,
    )


# --------------------------------------------------------------------------------------------- data


def data_class_table(root: Path, out: Path) -> Path:
    models = gh.read_data(rel(root, MODELS))
    meaning = p.enum_comments(rel(root, LLM_CONTRACT), "DataClass")
    v = values(root)
    kept = {
        "private": (
            f"Pre-search sessions in memory, dropped after {v['03-session-ttl-h']} hours unused. Saved rows in "
            "public.requests, public.searches and public.preferences until deleted; a guest's rows are never "
            "linked to an account (D-36)."
        ),
        "reddit": (
            f"Caches serve it for at most {v['03-serve-limit']}; a finished run holds it in memory for "
            f"{v['03-run-keep']} minutes by default. Never in a saved row, a cached result or a share link: the "
            "text becomes a marker (D-53). YouTube comments are treated the same way (D-70)."
        ),
        "public": (
            f"Page caches for {v['03-page-ttl-h']} hours (enrich's fact pages {v['03-enrich-ttl-days']} days); "
            "saved with the result."
        ),
    }
    rows = [[c, meaning[c], ", ".join(route_providers(models, c)), kept[c]] for c in models["routes"]]
    return gh.write_table(
        out / "dataclasses.tex",
        ["Data class", "What it holds", "Providers that may read it", "Where it may be kept, and for how long"],
        rows,
        caption="The three data classes: what each holds, which providers its route allows, and how long it is kept.",
        source=[LLM_CONTRACT, MODELS, SESSIONS, REDDIT_CACHE, RESEARCH_CACHE, RUN_LIMITS],
        label="03:tab:dataclasses",
        generator=GENERATOR,
        colspec=r"L{0.1\linewidth} L{0.2\linewidth} L{0.15\linewidth} L{0.42\linewidth}",
    )


def _keys(c: p.Column) -> str:
    notes = []
    if c.primary:
        notes.append("primary key")
    if c.references:
        notes.append(f"references {c.references}")
    if c.unique:
        notes.append("unique")
    if c.not_null and not c.primary:
        notes.append("not null")
    return ", ".join(notes)


def _triggers(triggers: list[str]) -> Raw:
    cells = []
    for text in triggers:
        name, _, rest = text.partition(" ")
        cells.append(f"{code_cell(name)} {gh.latex_escape(rest)}")
    return Raw("; ".join(cells) or "none")


def schema_tables(root: Path, out: Path) -> list[Path]:
    tables = p.read_migrations(rel(root, MIGRATIONS))
    rows: list[list[object]] = []
    for t in tables.values():
        for i, c in enumerate(t.columns):
            rows.append(
                [
                    path_cell(t.name) if i == 0 else "",
                    code_cell(c.name),
                    path_cell(c.type),
                    _keys(c),
                ]
            )
    rls_rows: list[list[object]] = []
    for t in tables.values():
        if not t.name.startswith("public."):
            continue
        policies = "; ".join(
            f"{code_cell(n)} ({cmd}, {role}, {code_cell(col)} = auth.uid())" for n, cmd, role, col in t.policies
        )
        rls_rows.append(
            [
                path_cell(t.name),
                "on" if t.rls else "off",
                Raw(policies) if policies else "none (no access through the Data API)",
                ", ".join(t.grants) or "nothing",
                _triggers(t.triggers),
                Raw(", ".join(str(path_cell(m.split("_", 1)[0])) for m in t.migrations)),
            ]
        )
    return [
        gh.write_table(
            out / "schema.tex",
            ["Table", "Column", "Type", "Keys and rules"],
            rows,
            caption="Every table and column the migrations make, in the order they make them. auth.users is "
            "Supabase's own table; on a plain Postgres the migration makes a stand-in with its id only.",
            source=MIGRATIONS + "/",
            label="03:tab:schema",
            generator=GENERATOR,
            colspec=r"L{0.22\linewidth} L{0.2\linewidth} L{0.22\linewidth} L{0.25\linewidth}",
            long=True,
        ),
        gh.write_table(
            out / "rls.tex",
            [
                "Table",
                "RLS",
                "Policies (name, command, role, rule)",
                "Granted to authenticated",
                "Owner-fixed trigger",
                "Migrations",
            ],
            rls_rows,
            caption="Row-level security on each table: its policies, what signed-in users are granted, the trigger "
            "that keeps a row's owner fixed, and the migrations (by timestamp) that shape it. anon is granted "
            "nothing on any table.",
            source=MIGRATIONS + "/",
            label="03:tab:rls",
            generator=GENERATOR,
            colspec=r"L{0.13\linewidth} L{0.05\linewidth} L{0.22\linewidth} L{0.13\linewidth} L{0.17\linewidth} "
            r"L{0.13\linewidth}",
            long=True,
        ),
    ]


def er_diagram(root: Path, path: Path) -> Path:
    """The entity-relationship diagram, drawn from the migrations, as Mermaid."""
    tables = p.read_migrations(rel(root, MIGRATIONS))
    names = ["supabase/migrations"]
    lines = [
        "%% Generated by docs/submission/tools/gen_03_system_design.py from supabase/migrations/. Do not edit by hand.",
        "erDiagram",
    ]
    for t in tables.values():
        ent = t.name.replace(".", "_")
        lines.append(f'  {ent}["{t.name}"] {{')
        for c in t.columns:
            kind = " PK" if c.primary else (" FK" if c.references else (" UK" if c.unique else ""))
            ctype = c.type.split(".")[-1].replace("(", "_").replace(")", "")
            lines.append(f"    {ctype} {c.name}{kind}")
            names.append(c.name)
        lines.append("  }")
    for t in tables.values():
        for c in t.columns:
            if c.references:
                ent, ref = t.name.replace(".", "_"), c.references.replace(".", "_")
                card = "||--||" if c.primary else "||--o{"
                lines.append(f'  {ref} {card} {ent} : "{c.name}"')
    lines.insert(1, "%% names: " + ", ".join(dict.fromkeys(names)))
    return gh.write_text(path, "\n".join(lines) + "\n")


def caches_table(root: Path, out: Path) -> Path:
    v = values(root)
    serve, day = v["03-serve-limit"], f"{v['03-page-ttl-h']} hours"
    rows: list[list[object]] = []
    for line in rel(root, RESEARCH_CACHE).read_text(encoding="utf-8").splitlines():
        m = re.match(r'^[A-Z_]+ = "(\w+)"\s*#\s*(.+?)[:,]\s*(serve_limit\(\)|24 hours)$', line)
        if m:
            kept = serve if m.group(3).startswith("serve") else day
            rows.append([path_cell(f".cache/research/{m.group(1)}/"), m.group(2), kept])
    rows += [
        [
            path_cell(".cache/enrich/"),
            "Enrich's fact look-ups: public pages and links only",
            f"{v['03-enrich-ttl-days']} days",
        ],
        [path_cell(".cache/reddit/"), "Reddit answers: the cleaned sources, never the raw reply or a username", serve],
        [
            path_cell(".cache/results/"),
            "Whole finished searches for an exact repeat, without Reddit text (RESULT_CACHE)",
            serve,
        ],
        [path_cell(".cache/criteria/"), "Generated criteria per category and use (never a fallback set)", "no expiry"],
        [
            Raw(", ".join(str(path_cell(f".cache/{n}/")) for n in ("matcher", "nli", "memory"))),
            "Downloaded model files, pinned by revision and checked by hash",
            "no expiry",
        ],
    ]
    return gh.write_table(
        out / "caches.tex",
        ["Folder (under backend/)", "What it holds", "Served or kept for"],
        rows,
        caption="The caches on disk and how long each entry is served. The serve limit is computed from the "
        "constants as serve_limit() does, at the default settings.",
        source=[RESEARCH_CACHE, REDDIT_CACHE, "backend/app/cache/results.py", "backend/app/criteria/store.py"],
        label="03:tab:caches",
        generator=GENERATOR,
        colspec=r"L{0.28\linewidth} L{0.44\linewidth} L{0.18\linewidth}",
    )


# --------------------------------------------------------------------------------------------- deployment


def _secret_marks(root: Path) -> tuple[dict[str, str], set[str], set[str]]:
    """From docs/deploy.md: each variable's "Secret?" mark, the names on Render and the names on Vercel."""
    secret: dict[str, str] = {}
    render: set[str] = set()
    vercel: set[str] = set()
    for rows in p.md_tables(rel(root, DEPLOY)):
        if not rows or "Variable" not in rows[0]:
            continue
        for r in rows:
            name = p.plain(r["Variable"])
            secret[name] = p.plain(r.get("Secret?", ""))
            (vercel if "Production" in r else render).add(name)
    return secret, render, vercel


# Names the code reads that neither example file nor the blueprint lists: the file that reads each, and what it is.
CODE_ONLY_ENV = {
    "FRONTEND_ORIGIN": (
        "backend/app/main.py",
        "The older one-origin name; it still works when FRONTEND_ORIGINS is not set.",
    ),
    "RENDER": (
        "backend/app/api/rate_limits.py",
        "Set on Render: with no trusted proxies given, the rate limits then trust Render's private networks.",
    ),
    "MATCHER_FORCE_FAIL": ("backend/app/entities/settings.py", "1 makes the trained matcher fail on purpose."),
    "NLI_CACHE_DIR": ("nli_service/model.py", "Where the citation service keeps its model files."),
    "SHOPSENSE_DOCTOR_DB": (
        "scripts/doctor.py",
        "Set by the set-up check for its own child process, to pass the database address without printing it.",
    ),
}

_SECRET_NAME = re.compile(r"(_API_KEY|_SECRET|_SALT|_TOKEN|SERVICE_ROLE_KEY|SECRET_KEY|DATABASE_URL)$")


def env_entries(path: Path) -> list[tuple[str, str, str]]:
    """(section, name, purpose) for each variable in an .env.example: its purpose is the comment lines above it, or
    the one before's when it has none."""
    out: list[tuple[str, str, str]] = []
    section, last = "", ""
    comment: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        head = re.match(r"^# -+ (.+?) -+$", line)
        if head:
            section, comment = head.group(1), []
        elif line.startswith("#"):
            comment.append(line.lstrip("#").strip())
        elif "=" in line:
            name = line.split("=", 1)[0].strip()
            purpose = " ".join(c for c in comment if c) or last
            out.append((section, name, purpose))
            last, comment = purpose, []
        else:
            comment = []
    return out


def env_table(root: Path, out: Path) -> Path:
    secret, render, vercel = _secret_marks(root)
    blueprint = yaml.safe_load(rel(root, RENDER).read_text(encoding="utf-8"))
    on_render = {e["key"] for s in blueprint["services"] for e in s["envVars"]}
    rows: list[list[object]] = []
    seen: set[str] = set()
    entries = [(s.split(" (")[0], n, pp) for s, n, pp in env_entries(rel(root, ENV_EXAMPLE))]
    entries += [("Frontend", n, pp) for _, n, pp in env_entries(rel(root, FE_ENV_EXAMPLE))]
    entries += [("Render only", n, "Set on Render (render.yaml, docs/deploy.md).") for n in sorted(on_render)]
    for section, name, purpose in entries:
        if name in seen:
            continue
        seen.add(name)
        where = [w for w, ok in (("Render", name in on_render | render), ("Vercel", name in vercel)) if ok]
        if secret.get(name):
            mark = secret[name]
        elif name.startswith("VITE_") or name == "SUPABASE_ANON_KEY":
            mark = "no (public)"
        else:
            mark = "yes" if _SECRET_NAME.search(name) else "no"
        rows.append([code_cell(name), section, ", ".join(where) or "local", mark, _env_names(purpose)])
    for name, (source, purpose) in CODE_ONLY_ENV.items():
        if name not in rel(root, source).read_text(encoding="utf-8"):
            raise ValueError(f"{source}: {name} is no longer named there")
        rows.append(
            [
                code_cell(name),
                "Read by code only",
                "local",
                "yes" if name.endswith("_DB") else "no",
                Raw(rf"{gh.latex_escape(purpose)} ({path_cell(source)})"),
            ]
        )
    return gh.write_table(
        out / "env.tex",
        ["Variable", "Group", "Hosted on", "Secret", "What it is for"],
        rows,
        caption="Every environment variable, by name only: its group, where staging sets it, whether it is a secret, "
        "and what it is for (the comment beside it in the example file). No value is shown.",
        source=[ENV_EXAMPLE, FE_ENV_EXAMPLE, RENDER, DEPLOY, *(s for s, _ in CODE_ONLY_ENV.values())],
        label="03:tab:env",
        generator=GENERATOR,
        colspec=r"L{0.23\linewidth} L{0.13\linewidth} L{0.09\linewidth} L{0.08\linewidth} L{0.33\linewidth}",
        long=True,
    )


def environments_table(root: Path, out: Path) -> Path:
    render = yaml.safe_load(rel(root, RENDER).read_text(encoding="utf-8"))
    ci = yaml.safe_load(rel(root, CI_YML).read_text(encoding="utf-8"))
    jobs = ", ".join(ci["jobs"])
    image = ci["jobs"]["backend"]["services"]["postgres"]["image"]
    services = ", ".join(f"{s['name']} ({s['plan']}, {s['region']})" for s in render["services"])
    rows = [
        [
            "Laptop",
            "python scripts/dev.py starts both servers (--mock, --no-db); the root .env holds the keys; Postgres "
            "is optional.",
            "The member's own keys; the frontend in mock or live mode.",
        ],
        [
            "CI (GitHub Actions)",
            f"Jobs: {jobs}. The database tests run on the service image {image}.",
            "No real keys: recorded fixtures and fake LLM clients only.",
        ],
        [
            "Staging",
            f"Render services: {services}. Vercel serves the frontend; Supabase holds the database and sign-in.",
            "Keys only in the Render and Vercel dashboards (sync: false).",
        ],
    ]
    return gh.write_table(
        out / "environments.tex",
        ["Environment", "What runs", "Keys and data"],
        rows,
        caption="The three environments.",
        source=[RENDER, CI_YML, "docs/setup.md", DEPLOY],
        label="03:tab:environments",
        generator=GENERATOR,
        colspec=r"L{0.14\linewidth} L{0.48\linewidth} L{0.27\linewidth}",
    )


# --------------------------------------------------------------------------------------------- API


PURPOSE_FROM_DOCS = {
    "GET /api/health": "Is the backend up; is the database ok, off or down.",
    "POST /api/search": "Runs the search with the finished rubric and answers when it ends.",
    "POST /api/search/runs": "Starts the same search in the background.",
    "GET /api/search/runs/{search_id}": "The run's state, and its result once it has finished.",
    "GET /api/search/runs/{search_id}/events": "The run's progress, live (Server-Sent Events).",
    "DELETE /api/search/runs/{search_id}": "Cancels the run.",
}


def _auth(path: str, op: dict[str, Any]) -> str:
    params = {x["name"] for x in op.get("parameters", [])}
    if "401" in op["responses"]:
        return "signed in"
    if "token" in params:
        return "link token"
    if "authorization" in params:
        return "optional"
    return "none"


def _response(op: dict[str, Any]) -> Raw:
    codes = [c for c in op["responses"] if c.startswith("2")]
    content = op["responses"][codes[0]].get("content", {})
    label = " or ".join(codes)
    if not content:
        return Raw(f"{label} (empty)")
    kind, body = next(iter(content.items()))
    ref = body.get("schema", {}).get("$ref")
    return Raw(f"{label} {path_cell(ref.rsplit('/', 1)[-1] if ref else kind)}")


def api_table(root: Path, out: Path) -> Path:
    rows: list[list[object]] = []
    for method, path, op in openapi_ops(root):
        desc = op.get("description") or PURPOSE_FROM_DOCS[f"{method} {path}"]
        errors = ", ".join(c for c in op["responses"] if not c.startswith("2"))
        rows.append(
            [
                method,
                path_cell(path),
                p.first_sentences(desc, 150),
                _auth(path, op),
                _response(op),
                errors,
            ]
        )
    return gh.write_table(
        out / "api.tex",
        ["Method", "Path", "Purpose", "Sign-in", "Success", "Other answers"],
        rows,
        caption="Every route of the backend, from its OpenAPI export. Purpose is the route's own description; the "
        "six routes without one take docs/frontend-api.md's words.",
        source=[OPENAPI, "docs/frontend-api.md"],
        label="03:tab:api",
        generator=GENERATOR,
        colspec=r"L{0.08\linewidth} L{0.2\linewidth} L{0.19\linewidth} L{0.07\linewidth} "
        r"L{0.22\linewidth} L{0.07\linewidth}",
        long=True,
    )


# --------------------------------------------------------------------------------------------- technology stack


def _py_requirements(lines: list[str]) -> list[tuple[str, str]]:
    out = []
    for line in lines:
        spec = line.split("#", 1)[0].strip().strip('",')
        if spec and not spec.startswith("-"):
            m = re.match(r"([A-Za-z0-9_.\-]+(?:\[[^\]]+\])?)\s*(.*)$", spec)
            if m:
                out.append((m.group(1), m.group(2)))
    return out


def _pyproject_deps(text: str, start: str) -> list[str]:
    block = text.split(start, 1)[1].split("]", 1)[0] if start in text else ""
    return [line for line in block.splitlines() if line.strip().startswith('"')]


def stack_table(root: Path, out: Path) -> Path:
    pkg = json.loads(rel(root, PACKAGE).read_text(encoding="utf-8"))
    lock = json.loads(rel(root, PACKAGE_LOCK).read_text(encoding="utf-8"))["packages"]
    pyproject = rel(root, PYPROJECT).read_text(encoding="utf-8")
    render = yaml.safe_load(rel(root, RENDER).read_text(encoding="utf-8"))
    ci = yaml.safe_load(rel(root, CI_YML).read_text(encoding="utf-8"))
    supabase_cli = re.search(r"npx supabase@([\d.]+)", rel(root, DATABASE_MD).read_text(encoding="utf-8"))
    py = next(e["value"] for e in render["services"][0]["envVars"] if e["key"] == "PYTHON_VERSION")
    image = ci["jobs"]["backend"]["services"]["postgres"]["image"]
    requires = re.search(r'requires-python = "([^"]+)"', pyproject)
    rows: list[list[object]] = [
        ["Runtime", "Python", f"requires {requires.group(1) if requires else 'nothing'}", f"{py} (render.yaml)"],
        ["Runtime", "Node.js", f"engines {pkg['engines']['node']}", pkg["engines"]["node"]],
        ["Database", "Postgres with pgvector (CI image)", path_cell(image), image.split(":", 1)[1]],
        [
            "Tool",
            "Supabase CLI (migrations)",
            f"npx supabase@{supabase_cli.group(1)}" if supabase_cli else "",
            supabase_cli.group(1) if supabase_cli else "not found",
        ],
    ]
    for group in ("dependencies", "devDependencies"):
        for name, declared in pkg[group].items():
            resolved = lock.get(f"node_modules/{name}", {}).get("version", "not in lock")
            area = "Frontend" if group == "dependencies" else "Frontend (dev)"
            rows.append([area, path_cell(name), declared, resolved])
    for area, deps in (
        ("Backend", _pyproject_deps(pyproject, "dependencies = [")),
        ("Backend (dev)", _pyproject_deps(pyproject, "dev = [")),
    ):
        for name, spec in _py_requirements(deps):
            exact = spec[2:] if spec.startswith("==") else "not locked (range)"
            rows.append([area, path_cell(name), spec, exact])
    for area, path in (("Citation service", NLI_REQS), ("ML scripts", ML_REQS)):
        for name, spec in _py_requirements(rel(root, path).read_text(encoding="utf-8").splitlines()):
            rows.append([area, path_cell(name), spec, spec.lstrip("=")])
    return gh.write_table(
        out / "stack.tex",
        ["Area", "Language, framework or library", "Declared", "Exact version"],
        rows,
        caption="The technology stack with exact versions: the frontend's from its lock file; the backend's, the "
        "citation service's and the ML scripts' from their pins (the backend has no lock file, so a range is "
        "marked as not locked).",
        source=[PACKAGE, PACKAGE_LOCK, PYPROJECT, NLI_REQS, ML_REQS, RENDER, CI_YML, DATABASE_MD],
        label="03:tab:stack",
        generator=GENERATOR,
        colspec=r"L{0.16\linewidth} L{0.34\linewidth} L{0.22\linewidth} L{0.16\linewidth}",
        long=True,
    )


# --------------------------------------------------------------------------------------------- decisions


def cited_decisions(root: Path) -> dict[str, int]:
    """Each D-xx or P-xx the code cites, with the number of code files that cite it."""
    files: list[Path] = [rel(root, f) for f in CODE_FILES]
    for d in CODE_DIRS:
        files += [
            f
            for f in sorted(rel(root, d).rglob("*"))
            if f.suffix in CODE_SUFFIXES
            and f.is_file()
            and "node_modules" not in f.parts
            and "tests" not in f.parts
            and ".test." not in f.name
        ]
    counts: dict[str, int] = {}
    for f in files:
        for ident in set(re.findall(r"\b(D-\d{2,3}|P-\d{2})\b", f.read_text(encoding="utf-8", errors="replace"))):
            counts[ident] = counts.get(ident, 0) + 1
    return counts


def decisions_table(root: Path, out: Path) -> list[Path]:
    reg = p.register(rel(root, REGISTER))
    cited = cited_decisions(root)
    ids = sorted((i for i in cited if i in reg), key=lambda i: int(i[2:]))
    rows: list[list[object]] = []
    for ident in ids:
        row = reg[ident]
        if ident in NAMED_ONLY:
            text, why = "The hosted database project and how to connect to it (see the register).", ""
        else:
            text = p.first_sentences(row["Decision"], 230)
            why = "The register's row gives no reason." if row.get("_short") else p.first_sentences(row["Why"], 170)
        rows.append([Raw(rf"\decision{{{ident}}}"), num(cited[ident]), text, why])
    not_in_register = sorted((i for i in cited if i not in reg), key=lambda i: (i[0], int(i[2:])))
    vals = gh.write_values(
        out / "decision-values.tex",
        {
            "03-decisions-cited": len(ids),
            "03-proposals-cited": len(not_in_register),
            "03-proposals-list": ", ".join(not_in_register),
        },
        source=[REGISTER, *CODE_DIRS, *CODE_FILES],
        generator=GENERATOR,
    )
    table = gh.write_table(
        out / "decisions.tex",
        ["ID", "Files", "Decision (first sentences)", "Why (first sentences)"],
        rows,
        caption="Every decision in the register that the code cites, with the number of code files citing it, and "
        "the register's own words, shortened to their first sentences.",
        source=[REGISTER, *CODE_DIRS, *CODE_FILES],
        label="03:tab:decisions",
        generator=GENERATOR,
        colspec=r"L{0.07\linewidth} L{0.05\linewidth} L{0.43\linewidth} L{0.32\linewidth}",
        long=True,
    )
    return [table, vals]


# --------------------------------------------------------------------------------------------- evidence


def worst_case_table(root: Path, out: Path) -> Path:
    rows = [r for t in p.md_tables(rel(root, DRILLS)) for r in t if "Test" in r and "Row" in r]
    body = [
        [p.plain(r["Row"]), path_cell(p.plain(r["Test"])), p.plain(r["State"]), p.plain(r["Checked"])] for r in rows
    ]
    return gh.write_table(
        out / "worst-case.tex",
        ["Worst-case row", "Test (tests/worst_case/test_worst_case.py)", "State", "Checked"],
        body,
        caption="The worst-case suite: one automated test per row of the worst-case table.",
        source=DRILLS,
        label="03:tab:worst-case",
        generator=GENERATOR,
        colspec=r"L{0.3\linewidth} L{0.34\linewidth} L{0.12\linewidth} L{0.13\linewidth}",
        long=True,
    )


def speed_table(root: Path, out: Path) -> Path:
    speed = gh.read_data(rel(root, SPEED))
    s = speed["summary"]
    rows = [[f"Median time in {stage}", f"{num(sec)} s"] for stage, sec in s["stage_median_seconds"].items()]
    return gh.write_table(
        out / "speed.tex",
        ["Measure (live searches)", "Value"],
        rows,
        caption=f"Median seconds per search stage over the {num(s['searches'])} live searches of the speed run.",
        source=SPEED,
        label="03:tab:speed",
        generator=GENERATOR,
        colspec="l r",
    )


def ci_table(root: Path, out: Path) -> Path:
    runs = json.loads(rel(root, CI_RUNS).read_text(encoding="utf-8"))
    rows = [
        [
            r["name"],
            str(r["databaseId"]),
            r["headSha"][:7],
            gh.format_datetime(r["createdAt"]),
            r["conclusion"],
            ", ".join(f"{j['name']} ({j['conclusion']})" for j in r["jobs"]),
        ]
        for r in runs
    ]
    return gh.write_table(
        out / "ci.tex",
        ["Workflow", "Run", "Commit", "Started", "Result", "Jobs"],
        rows,
        caption="The CI runs on the commit this document describes, saved with gh run view.",
        source=CI_RUNS,
        label="03:tab:ci",
        generator=GENERATOR,
        colspec=r"L{0.1\linewidth} L{0.13\linewidth} L{0.09\linewidth} L{0.14\linewidth} "
        r"L{0.09\linewidth} L{0.28\linewidth}",
    )


def coverage_table(root: Path, out: Path) -> Path:
    def ref(label: str) -> Raw:
        return Raw(rf"Section~\ref{{{label}}}")

    items: list[list[object]] = [
        ["Goals and design principles", ref("03:sec:principles")],
        ["Architecture: component diagram and one paragraph per component", ref("03:sec:architecture")],
        ["Deployment: diagram, environments and every environment variable", ref("03:sec:deployment")],
        ["The search pipeline: stages, contracts, limits, budgets, fallbacks, sequence", ref("03:sec:pipeline")],
        ["Data: data classes, retention, schema, ER diagram, row-level security", ref("03:sec:data")],
        ["External services and AI routing: providers, limits, circuit breakers, fallbacks", ref("03:sec:services")],
        ["Security: sign-in, row-level security, limits, secrets, share links, logging", ref("03:sec:security")],
        ["Performance and reliability: caches, early research, resume, worst case, measures", ref("03:sec:perf")],
        ["API: every route", ref("03:sec:api")],
        ["Technology stack with versions", ref("03:sec:stack")],
        ["Key design decisions", ref("03:sec:decisions")],
    ]
    items += [[f"Module: {r['Module']}", ref("03:sec:pipeline")] for r in module_rows(root)]
    items += [
        [Raw(rf"Table: {path_cell(name)}"), ref("03:sec:data")] for name in p.read_migrations(rel(root, MIGRATIONS))
    ]
    return gh.write_table(
        out / "coverage.tex",
        ["Item in scope", "Covered in"],
        items,
        caption="Coverage of this document: each item of the system design's scope, every module and every table, "
        "and the section that covers it.",
        source=[MODULES_MD, MIGRATIONS + "/"],
        label="03:tab:coverage",
        generator=GENERATOR,
        colspec=r"L{0.7\linewidth} L{0.22\linewidth}",
        long=True,
    )


# --------------------------------------------------------------------------------------------- main


def generate(root: Path, out: Path) -> list[Path]:
    written = [
        gh.write_values(
            out / "values.tex",
            values(root),
            source=[
                COMMON,
                DB_SETTINGS,
                BREAKER,
                HEALTH,
                CLIENT,
                RUNS,
                RUN_LIMITS,
                EARLY,
                REDDIT_CACHE,
                RESEARCH_CACHE,
                SESSIONS,
                SHARE,
                SHARE_CONTRACT,
                AUTH_KEYS,
                AUTH_VERIFY,
                NLI_REMOTE,
                PIPELINE,
                RATE_LIMITS,
                RESEARCH,
                MODELS,
                NLI_YAML,
                MEMORY_YAML,
                FE_INTERVIEW,
                FE_RESULTS,
                FE_LIVE,
                SPEED,
                OPENAPI,
                RELEASE,
                STAGING_HEALTH,
                RENDER,
                MIGRATIONS,
                DRILLS,
                CI_RUNS,
            ],
            generator=GENERATOR,
        ),
        *stage_tables(root, out),
        budget_table(root, out),
        caps_table(root, out),
        *llm_tables(root, out),
        services_table(root, out),
        data_class_table(root, out),
        *schema_tables(root, out),
        er_diagram(root, out.parent / "diagrams" / "er.mmd"),
        caches_table(root, out),
        env_table(root, out),
        environments_table(root, out),
        api_table(root, out),
        stack_table(root, out),
        *decisions_table(root, out),
        worst_case_table(root, out),
        speed_table(root, out),
        ci_table(root, out),
        coverage_table(root, out),
    ]
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="the repository's top folder")
    parser.add_argument("--out", type=Path, default=None, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    out = args.out if args.out is not None else args.root / DOC / "generated"
    for path in generate(args.root, out):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
